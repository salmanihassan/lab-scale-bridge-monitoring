/*
 * Attack injection state. Two config slots and a generation word make the
 * switch atomic for the reader: Attack_setMode() fills the inactive slot, then
 * publishes it with one 32-bit store of the generation (low bit = active slot).
 * Attack_apply() copies the active slot into a local, seqlock style, and
 * retries if the generation moved, so a batch never sees a half-written or
 * mixed config.
 *
 * Single writer: only one task may call Attack_setMode(), otherwise two
 * callers could fill the same inactive slot.
 */
#include "attack.h"

#include <stdio.h>
#include <string.h>

/* volatile orders only against other volatile accesses; the slots are plain,
 * so the compiler must be told not to move them across the s_gen access. */
#define ATK_COMPILER_BARRIER() __asm volatile("" ::: "memory")

static AttackConfig s_slot[2];
static volatile uint32_t s_gen;  /* zero: slot 0, mode ATK_OFF */

/* Publisher-side state, touched only by Attack_apply/Attack_truthLine (and
 * Attack_init before the publisher starts). */
static int64_t  s_driftAcc;      /* offset accumulated for drift, int32 range */
static uint32_t s_driftGen;      /* generation the accumulator belongs to */

/* What the most recent Attack_apply did; Attack_truthLine reports this. */
typedef struct {
    AttackConfig cfg;            /* snapshot used by that apply */
    int32_t      param;          /* value applied (offset, drift acc, threshold) */
    uint8_t      valid;          /* 0 until a batch has been processed */
    uint8_t      notArmed;       /* freeze/replay requested, no healthy window yet */
} AttackOutcome;
static AttackOutcome s_last;

/* Healthy window: one batch of honest load values, captured on every apply
 * whose snapshot mode is ATK_OFF, and also on the first freeze/replay pass
 * while no window exists yet (that batch goes out honest, the next is attacked).
 * new1/new2 keep each sample's L1_NEW/L2_NEW bit so replay can restore the
 * cell's NEW flag per sample instead of inventing one. Publisher-owned:
 * Attack_setMode never touches it, only Attack_init (before the publisher
 * starts) clears it. */
static struct {
    int32_t  l1[DT_BATCH_SAMPLES];
    int32_t  l2[DT_BATCH_SAMPLES];
    uint8_t  new1[DT_BATCH_SAMPLES];   /* DT_SAMPLE_L1_NEW bit per stored sample */
    uint8_t  new2[DT_BATCH_SAMPLES];   /* DT_SAMPLE_L2_NEW bit per stored sample */
    unsigned n;                  /* stored_n; armed only when > 0 */
} s_win;

/* Copies a batch's load values and NEW bits into the healthy window. Only
 * reads b, so an ATK_OFF (or not-yet-armed) batch stays byte-identical. */
static void captureWindow(const DT_Batch *b)
{
    const unsigned n = (b->n < DT_BATCH_SAMPLES) ? b->n : DT_BATCH_SAMPLES;
    unsigned i;

    for (i = 0; i < n; ++i) {
        s_win.l1[i] = b->s[i].l1;
        s_win.l2[i] = b->s[i].l2;
        s_win.new1[i] = (uint8_t)(b->s[i].flags & DT_SAMPLE_L1_NEW);
        s_win.new2[i] = (uint8_t)(b->s[i].flags & DT_SAMPLE_L2_NEW);
    }
    s_win.n = n;
}

void Attack_init(const AttackConfig *cfg)
{
    /* Runs before the publisher starts, so plain stores are enough. */
    memset(s_slot, 0, sizeof(s_slot));
    if (cfg != NULL) {
        s_slot[0] = *cfg;
    }
    s_gen = 0u;
    s_driftAcc = 0;
    s_driftGen = 0u;
    memset(&s_last, 0, sizeof(s_last));
    memset(&s_win, 0, sizeof(s_win));
}

void Attack_setMode(const AttackConfig *cfg)
{
    const uint32_t gen = s_gen;

    if (cfg == NULL) {
        return;
    }
    s_slot[(gen + 1u) & 1u] = *cfg;
    ATK_COMPILER_BARRIER();  /* slot write must land before the publish */
    s_gen = gen + 1u;
}

AttackMode Attack_currentMode(void)
{
    const uint32_t gen = s_gen;

    ATK_COMPILER_BARRIER();
    return s_slot[gen & 1u].mode;
}

uint32_t Attack_generation(void)
{
    return s_gen;
}

/* Returns the active config. Safe to call from the single Attack_setMode
 * writer (e.g. the command callback): that caller is the only writer, so the
 * active slot cannot change under it, and it uses this to drop a command that
 * matches what is already running instead of re-publishing it. */
AttackConfig Attack_activeConfig(void)
{
    const uint32_t gen = s_gen;
    AttackConfig c;

    ATK_COMPILER_BARRIER();
    c = s_slot[gen & 1u];
    return c;
}

static int32_t clamp64(int64_t v)
{
    if (v > INT32_MAX) {
        return INT32_MAX;
    }
    if (v < INT32_MIN) {
        return INT32_MIN;
    }
    return (int32_t)v;
}

static int32_t scaleCount(int32_t v, float scale)
{
    const float f = (float)v * scale;

    /* Out-of-range float to int is undefined; also rejects NaN. */
    if (!(f < 2147483648.0f)) {
        return (f > 0.0f) ? INT32_MAX : 0;
    }
    if (f <= -2147483648.0f) {
        return INT32_MIN;
    }
    return (int32_t)f;
}

static int32_t *cellPtr(DT_Sample *s, uint8_t cell)
{
    return (cell == 0u) ? &s->l1 : &s->l2;
}

static void addToCell(DT_Batch *b, uint8_t cell, int32_t add)
{
    unsigned i;

    for (i = 0; i < b->n; ++i) {
        int32_t *v = cellPtr(&b->s[i], cell);

        *v = clamp64((int64_t)*v + (int64_t)add);
    }
}

static int suppressCell(DT_Batch *b, uint8_t cell, int32_t threshold)
{
    unsigned i;
    int event = 0;
    int32_t first;

    if (b->n == 0u) {
        return 0;
    }
    first = *cellPtr(&b->s[0], cell);
    for (i = 0; i < b->n; ++i) {
        int64_t dev = (int64_t)*cellPtr(&b->s[i], cell) - (int64_t)first;

        if (dev < 0) {
            dev = -dev;
        }
        if ((dev >= (int64_t)threshold) ||
            ((b->s[i].flags & DT_SAMPLE_MOTOR_ON) != 0u)) {
            event = 1;
            break;
        }
    }
    if (event) {
        for (i = 0; i < b->n; ++i) {
            *cellPtr(&b->s[i], cell) = first;
        }
    }
    return event;
}

void Attack_apply(DT_Batch *b)
{
    uint32_t gen;
    uint32_t again;
    AttackConfig cfg;
    int32_t param = 0;
    unsigned i;

    /* Seqlock-style snapshot. Two setMode calls can land during one copy and
     * recycle the slot being read, so re-read the generation afterwards and
     * retry if it moved. */
    do {
        gen = s_gen;
        ATK_COMPILER_BARRIER();  /* read the generation before the slot */
        cfg = s_slot[gen & 1u];
        ATK_COMPILER_BARRIER();  /* finish the slot copy before re-reading */
        again = s_gen;
    } while (again != gen);

    /* A new generation restarts drift, so setMode need not touch our state. */
    if (gen != s_driftGen) {
        s_driftGen = gen;
        s_driftAcc = 0;
    }

    s_last.cfg = cfg;
    s_last.param = 0;
    s_last.valid = 1u;
    s_last.notArmed = 0u;

    /* Capture only reads the batch, so ATK_OFF stays byte-identical. */
    if ((cfg.mode == ATK_OFF) && (b != NULL) && (b->n > 0u)) {
        captureWindow(b);
    }

    if ((b == NULL) || (cfg.cell > 1u)) {
        s_last.cfg.mode = ATK_OFF;
        return;
    }

    switch (cfg.mode) {
    case ATK_OFFSET:
        param = cfg.offset_counts;
        addToCell(b, cfg.cell, param);
        break;
    case ATK_SCALE:
        for (i = 0; i < b->n; ++i) {
            int32_t *v = cellPtr(&b->s[i], cfg.cell);

            *v = scaleCount(*v, cfg.scale);
        }
        break;
    case ATK_DRIFT:
        s_driftAcc += cfg.offset_counts;
        s_driftAcc = clamp64(s_driftAcc);
        param = (int32_t)s_driftAcc;
        addToCell(b, cfg.cell, param);
        break;
    case ATK_SUPPRESS:
        param = cfg.event_threshold_counts;
        if (!suppressCell(b, cfg.cell, param)) {
            s_last.cfg.mode = ATK_OFF;  /* quiet batch passed through: not attacked */
        }
        break;
    case ATK_FREEZE:
    case ATK_REPLAY: {
        const int32_t *win = (cfg.cell == 0u) ? s_win.l1 : s_win.l2;

        if (s_win.n == 0u) {
            /* No healthy window yet: capture this batch and let it pass through
             * honest, labelled not_armed. The next batch is attacked. */
            if (b->n > 0u) {
                captureWindow(b);
            }
            s_last.notArmed = 1u;
            break;
        }
        if (cfg.mode == ATK_FREEZE) {
            /* param: the frozen value. Freeze leaves the NEW bits live. */
            param = win[s_win.n - 1u];
            for (i = 0; i < b->n; ++i) {
                *cellPtr(&b->s[i], cfg.cell) = param;
            }
        } else {
            /* param: stored_n, the length of the replayed window. Replay also
             * restores the cell's NEW bit per sample so values change only on
             * samples the window marked new; validity bits stay live. */
            const uint8_t *wn = (cfg.cell == 0u) ? s_win.new1 : s_win.new2;
            const uint8_t newBit = (cfg.cell == 0u) ? DT_SAMPLE_L1_NEW : DT_SAMPLE_L2_NEW;

            param = (int32_t)s_win.n;
            for (i = 0; i < b->n; ++i) {
                const unsigned j = i % s_win.n;

                *cellPtr(&b->s[i], cfg.cell) = win[j];
                b->s[i].flags = (uint8_t)((b->s[i].flags & (uint8_t)~newBit) | wn[j]);
            }
        }
        break;
    }
    default:
        /* off, or modes not handled yet: leave the batch alone */
        s_last.cfg.mode = ATK_OFF;
        break;
    }
    s_last.param = param;
}

static const char *modeName(AttackMode m)
{
    switch (m) {
    case ATK_OFFSET:   return "offset";
    case ATK_SCALE:    return "scale";
    case ATK_FREEZE:   return "freeze";
    case ATK_REPLAY:   return "replay";
    case ATK_DRIFT:    return "drift";
    case ATK_SUPPRESS: return "suppress";
    default:           return "off";
    }
}

int Attack_truthLine(const DT_Batch *b, char *out, size_t cap)
{
    const AttackMode m = s_last.cfg.mode;
    const unsigned long seq = (b != NULL) ? (unsigned long)b->seq : 0ul;

    if ((out == NULL) || (cap == 0u)) {
        return -1;
    }
    if ((!s_last.valid) || (m == ATK_OFF)) {
        out[0] = '\0';
        return 0;
    }
    if (s_last.notArmed) {
        return snprintf(out, cap, "ATK mode=%s seq=%lu cell=%u not_armed",
                        modeName(m), seq, (unsigned)s_last.cfg.cell);
    }
    if (m == ATK_SCALE) {
        /* Fixed point: no float printf on the firmware. */
        float k = s_last.cfg.scale * 1000.0f;
        long milli;
        const char *sign = "";

        if (!(k < 1.0e9f)) { k = 1.0e9f; }
        if (!(k > -1.0e9f)) { k = -1.0e9f; }
        milli = (long)((k < 0.0f) ? (k - 0.5f) : (k + 0.5f));
        if (milli < 0) {
            sign = "-";
            milli = -milli;
        }
        return snprintf(out, cap, "ATK mode=scale seq=%lu cell=%u param=%s%ld.%03ld",
                        seq, (unsigned)s_last.cfg.cell, sign,
                        milli / 1000L, milli % 1000L);
    }
    return snprintf(out, cap, "ATK mode=%s seq=%lu cell=%u param=%ld",
                    modeName(m), seq, (unsigned)s_last.cfg.cell,
                    (long)s_last.param);
}
