/*
 * Host test for src/attack.c (any gcc):
 *   gcc -std=c99 -Wall -Wextra -I../src -o test_attack test_attack.c ../src/attack.c
 *   ./test_attack
 */
#include <stdio.h>
#include <string.h>

#include "attack.h"

static DT_Batch b;
static int fails;

#define CHECK(cond, msg)                                                      \
    do {                                                                      \
        if (!(cond)) {                                                        \
            puts("FAIL " msg);                                                \
            ++fails;                                                          \
        }                                                                     \
    } while (0)

/* Same shape as the "typical" batch in test_payload.c. */
static void fillTypical(DT_Batch *t)
{
    unsigned i;

    memset(t, 0, sizeof(*t));
    t->seq = 41u;
    t->t0_ms = 123450u;
    t->n = DT_BATCH_SAMPLES;
    t->motor_pwm = 128u;
    t->motor_hz = 10u;
    for (i = 0; i < DT_BATCH_SAMPLES; ++i) {
        t->s[i].dt_ms = (uint16_t)(i * 10u);
        t->s[i].ax = (int16_t)(-130 + (int)(i % 3u));
        t->s[i].ay = 58;
        t->s[i].az = 208;
        t->s[i].l1 = 319500 + (int32_t)(i % 7u);
        t->s[i].l2 = 639400;
        t->s[i].flags = DT_SAMPLE_ACCEL_OK | DT_SAMPLE_L1_VALID;
        if ((i % 8u) == 0u) {
            t->s[i].flags |= DT_SAMPLE_L1_NEW;
        }
        if (i >= 5u) {
            t->s[i].flags |= DT_SAMPLE_L2_VALID;
        }
        if ((i % 10u) >= 5u) {
            t->s[i].flags |= DT_SAMPLE_MOTOR_ON;
        }
    }
    t->s[17].flags &= (uint8_t)~DT_SAMPLE_ACCEL_OK;
    t->temp_c[0] = 30.5f;  t->temp_ok[0] = true;
    t->temp_c[1] = 0.0f;   t->temp_ok[1] = false;
    t->temp_c[2] = 29.25f; t->temp_ok[2] = true;
    t->accel_fail_total = 3u;
    t->late_slots_total = 2u;
}

static void test_off_is_identity(void)
{
    DT_Batch copy;
    AttackConfig cfg;

    memset(&cfg, 0, sizeof(cfg));
    cfg.mode = ATK_OFF;
    fillTypical(&b);
    memcpy(&copy, &b, sizeof(copy));
    Attack_init(&cfg);
    Attack_apply(&b);
    CHECK(memcmp(&copy, &b, sizeof(DT_Batch)) == 0, "off changed the batch");
    CHECK(Attack_currentMode() == ATK_OFF, "mode after init is not off");
}

static void test_setmode_switches_slots(void)
{
    AttackConfig cfg;
    uint32_t g0;

    memset(&cfg, 0, sizeof(cfg));
    Attack_init(&cfg);
    g0 = Attack_generation();
    cfg.mode = ATK_OFFSET;
    cfg.cell = 2u;
    cfg.offset_counts = -500;
    Attack_setMode(&cfg);
    CHECK(Attack_currentMode() == ATK_OFFSET, "mode after setMode");
    CHECK(Attack_generation() != g0, "generation did not change");
    cfg.mode = ATK_OFF;
    Attack_setMode(&cfg);
    CHECK(Attack_currentMode() == ATK_OFF, "mode after second setMode");
    CHECK(Attack_generation() != g0, "generation reverted");
}

static void setup(AttackMode m, uint8_t cell, int32_t off, float sc, int32_t thr)
{
    AttackConfig cfg;

    memset(&cfg, 0, sizeof(cfg));
    cfg.mode = m;
    cfg.cell = cell;
    cfg.offset_counts = off;
    cfg.scale = sc;
    cfg.event_threshold_counts = thr;
    Attack_init(&cfg);
}

/* Only l1/l2 of the selected cell may differ; everything else is identical. */
static int othersUntouched(const DT_Batch *o, const DT_Batch *n, unsigned cell)
{
    DT_Batch x = *n;
    unsigned i;

    for (i = 0; i < o->n; ++i) {
        if (cell == 0u) { x.s[i].l1 = o->s[i].l1; } else { x.s[i].l2 = o->s[i].l2; }
    }
    return memcmp(o, &x, sizeof(DT_Batch)) == 0;
}

static void test_offset_adds_constant(void)
{
    DT_Batch o;
    unsigned i;
    int ok = 1;

    fillTypical(&o);
    b = o;
    setup(ATK_OFFSET, 0u, 50000, 0.0f, 0);
    Attack_apply(&b);
    for (i = 0; i < o.n; ++i) {
        ok = ok && (b.s[i].l1 == o.s[i].l1 + 50000);
    }
    CHECK(ok, "offset l1 not raised by exactly 50000");
    CHECK(othersUntouched(&o, &b, 0u), "offset touched l2/flags/other fields");
}

static void test_offset_cell1_only(void)
{
    DT_Batch o;

    fillTypical(&o);
    b = o;
    setup(ATK_OFFSET, 1u, -70, 0.0f, 0);
    Attack_apply(&b);
    CHECK(b.s[3].l2 == o.s[3].l2 - 70, "offset cell1 l2");
    CHECK(othersUntouched(&o, &b, 1u), "offset cell1 touched other fields");
}

static void test_offset_clamps(void)
{
    DT_Batch o;

    fillTypical(&o);
    b = o;
    setup(ATK_OFFSET, 0u, INT32_MAX, 0.0f, 0);
    Attack_apply(&b);
    CHECK(b.s[0].l1 == INT32_MAX, "offset +clamp wrapped");
    b = o;
    b.s[0].l1 = -1000;
    setup(ATK_OFFSET, 0u, INT32_MIN, 0.0f, 0);
    Attack_apply(&b);
    CHECK(b.s[0].l1 == INT32_MIN, "offset -clamp wrapped");
}

static void test_scale_multiplies(void)
{
    DT_Batch o;
    unsigned i;
    int ok = 1;

    fillTypical(&o);
    b = o;
    setup(ATK_SCALE, 1u, 0, 1.1f, 0);
    Attack_apply(&b);
    for (i = 0; i < o.n; ++i) {
        ok = ok && (b.s[i].l2 == (int32_t)(o.s[i].l2 * 1.1f));
    }
    CHECK(ok, "scale l2 mismatch");
    CHECK(othersUntouched(&o, &b, 1u), "scale touched other fields");
}

static void test_scale_clamps(void)
{
    DT_Batch o;

    fillTypical(&o);
    b = o;
    setup(ATK_SCALE, 0u, 0, 1000000.0f, 0);
    Attack_apply(&b);
    CHECK(b.s[0].l1 == INT32_MAX, "scale +clamp");
    b = o;
    setup(ATK_SCALE, 0u, 0, -1000000.0f, 0);
    Attack_apply(&b);
    CHECK(b.s[0].l1 == INT32_MIN, "scale -clamp");
}

static void test_drift_grows_per_batch(void)
{
    DT_Batch o;
    int k;

    fillTypical(&o);
    setup(ATK_DRIFT, 0u, 1000, 0.0f, 0);
    for (k = 1; k <= 3; ++k) {
        b = o;
        Attack_apply(&b);
        CHECK(b.s[5].l1 == o.s[5].l1 + 1000 * k, "drift step");
        CHECK(othersUntouched(&o, &b, 0u), "drift touched other fields");
    }
}

static void test_drift_resets_on_setmode(void)
{
    DT_Batch o;
    AttackConfig cfg;

    fillTypical(&o);
    setup(ATK_DRIFT, 0u, 1000, 0.0f, 0);
    b = o; Attack_apply(&b);
    b = o; Attack_apply(&b);
    memset(&cfg, 0, sizeof(cfg));
    cfg.mode = ATK_DRIFT;
    cfg.offset_counts = 1000;
    Attack_setMode(&cfg);
    b = o; Attack_apply(&b);
    CHECK(b.s[5].l1 == o.s[5].l1 + 1000, "drift not reset after setMode");
}

static void test_drift_clamps(void)
{
    DT_Batch o;

    fillTypical(&o);
    setup(ATK_DRIFT, 0u, INT32_MAX, 0.0f, 0);
    b = o; Attack_apply(&b);
    b = o; Attack_apply(&b);
    b = o; Attack_apply(&b);
    CHECK(b.s[0].l1 == INT32_MAX, "drift clamp wrapped");
}

static void test_suppress_holds_on_event(void)
{
    DT_Batch o;
    unsigned i;
    int ok = 1;

    fillTypical(&o);
    for (i = 0; i < o.n; ++i) {
        o.s[i].l1 = 1000;
        o.s[i].flags &= (uint8_t)~DT_SAMPLE_MOTOR_ON;
    }
    o.s[10].l1 = 1000 + 5000;  /* event */
    b = o;
    setup(ATK_SUPPRESS, 0u, 0, 0.0f, 3000);
    Attack_apply(&b);
    for (i = 0; i < o.n; ++i) {
        ok = ok && (b.s[i].l1 == 1000);
    }
    CHECK(ok, "suppress did not hold first sample");
    CHECK(othersUntouched(&o, &b, 0u), "suppress touched other fields");

    o.s[10].l1 = 1000 + 100;  /* no event */
    b = o;
    Attack_apply(&b);
    CHECK(memcmp(&o, &b, sizeof(o)) == 0, "suppress altered a quiet batch");
    {
        char t[96] = "x";

        CHECK(Attack_truthLine(&b, t, sizeof(t)) == 0 && t[0] == '\0',
              "quiet suppress batch has a truth line");
        o.s[10].l1 = 1000 + 5000;
        b = o;
        Attack_apply(&b);
        Attack_truthLine(&b, t, sizeof(t));
        CHECK(strncmp(t, "ATK mode=suppress", 17) == 0, "event suppress not labelled");
    }
}

static void test_suppress_threshold_edges(void)
{
    DT_Batch o;
    unsigned i;

    fillTypical(&o);
    for (i = 0; i < o.n; ++i) {
        o.s[i].l1 = 1000;
        o.s[i].flags &= (uint8_t)~DT_SAMPLE_MOTOR_ON;
    }
    setup(ATK_SUPPRESS, 0u, 0, 0.0f, 3000);
    o.s[4].l1 = 1000 + 3000;  /* exactly threshold: event */
    b = o;
    Attack_apply(&b);
    CHECK(b.s[4].l1 == 1000, "deviation == threshold not held");
    o.s[4].l1 = 1000 - 3000;  /* negative direction */
    b = o;
    Attack_apply(&b);
    CHECK(b.s[4].l1 == 1000, "negative deviation == threshold not held");
    o.s[4].l1 = 1000 + 2999;
    b = o;
    Attack_apply(&b);
    CHECK(b.s[4].l1 == 1000 + 2999, "deviation == threshold-1 was held");
}

static void test_suppress_motor_on_triggers(void)
{
    DT_Batch o;
    unsigned i;

    fillTypical(&o);
    for (i = 0; i < o.n; ++i) {
        o.s[i].l1 = 1000 + (int32_t)i;  /* tiny deviation */
        o.s[i].flags &= (uint8_t)~DT_SAMPLE_MOTOR_ON;
    }
    setup(ATK_SUPPRESS, 0u, 0, 0.0f, 100000);
    b = o;
    Attack_apply(&b);
    CHECK(memcmp(&o, &b, sizeof(o)) == 0, "quiet batch changed");
    o.s[o.n - 1u].flags |= DT_SAMPLE_MOTOR_ON;
    b = o;
    Attack_apply(&b);
    CHECK(b.s[o.n - 1u].l1 == 1000, "MOTOR_ON did not trigger suppress");
}

static void test_bad_cell_passthrough(void)
{
    DT_Batch o;

    fillTypical(&o);
    b = o;
    setup(ATK_OFFSET, 2u, 500, 0.0f, 0);
    Attack_apply(&b);
    CHECK(memcmp(&o, &b, sizeof(o)) == 0, "cell 2 changed the batch");
}

static void test_truthline(void)
{
    char out[96];
    int n;

    fillTypical(&b);
    setup(ATK_OFFSET, 1u, 50000, 0.0f, 0);
    Attack_apply(&b);
    n = Attack_truthLine(&b, out, sizeof(out));
    CHECK(strcmp(out, "ATK mode=offset seq=41 cell=1 param=50000") == 0, "truth offset");
    CHECK(n == (int)strlen(out), "truth offset length");

    fillTypical(&b);
    setup(ATK_SCALE, 0u, 0, 1.1f, 0);
    Attack_apply(&b);
    Attack_truthLine(&b, out, sizeof(out));
    CHECK(strcmp(out, "ATK mode=scale seq=41 cell=0 param=1.100") == 0, "truth scale");

    fillTypical(&b);
    setup(ATK_SCALE, 0u, 0, -0.5f, 0);
    Attack_apply(&b);
    Attack_truthLine(&b, out, sizeof(out));
    CHECK(strcmp(out, "ATK mode=scale seq=41 cell=0 param=-0.500") == 0, "truth neg scale");

    fillTypical(&b);
    setup(ATK_DRIFT, 0u, 1000, 0.0f, 0);
    Attack_apply(&b);
    Attack_apply(&b);
    Attack_truthLine(&b, out, sizeof(out));
    CHECK(strcmp(out, "ATK mode=drift seq=41 cell=0 param=2000") == 0, "truth drift");

    fillTypical(&b);
    setup(ATK_SUPPRESS, 0u, 0, 0.0f, 3000);
    Attack_apply(&b);
    Attack_truthLine(&b, out, sizeof(out));
    CHECK(strcmp(out, "ATK mode=suppress seq=41 cell=0 param=3000") == 0, "truth suppress");

    fillTypical(&b);
    setup(ATK_OFF, 0u, 0, 0.0f, 0);
    Attack_apply(&b);
    CHECK(Attack_truthLine(&b, out, sizeof(out)) == 0 && out[0] == '\0', "truth off");

    setup(ATK_OFFSET, 0u, 5, 0.0f, 0);
    fillTypical(&b);
    Attack_apply(&b);
    CHECK(Attack_truthLine(&b, out, 12u) >= 12, "truth truncation return");
    CHECK(strlen(out) == 11u, "truth truncation terminated");
}

static void switchTo(AttackMode m, uint8_t cell)
{
    AttackConfig cfg;

    memset(&cfg, 0, sizeof(cfg));
    cfg.mode = m;
    cfg.cell = cell;
    Attack_setMode(&cfg);
}

static void test_freeze_holds_last_healthy(void)
{
    DT_Batch o;
    unsigned i;
    int ok = 1;
    char t[96];

    fillTypical(&o);
    for (i = 0; i < o.n; ++i) { o.s[i].l1 = 100; }
    setup(ATK_OFF, 0u, 0, 0.0f, 0);
    b = o;
    Attack_apply(&b);
    switchTo(ATK_FREEZE, 0u);
    fillTypical(&o);
    for (i = 0; i < o.n; ++i) { o.s[i].l1 = 900; }
    b = o;
    Attack_apply(&b);
    for (i = 0; i < o.n; ++i) { ok = ok && (b.s[i].l1 == 100); }
    CHECK(ok, "freeze did not hold 100");
    CHECK(b.s[3].l2 == o.s[3].l2, "freeze touched l2");
    Attack_truthLine(&b, t, sizeof(t));
    CHECK(strcmp(t, "ATK mode=freeze seq=41 cell=0 param=100") == 0, "truth freeze");
}

static void test_freeze_uses_last_sample(void)
{
    DT_Batch o;

    fillTypical(&o);
    setup(ATK_OFF, 1u, 0, 0.0f, 0);
    o.s[o.n - 1u].l2 = 777;
    b = o;
    Attack_apply(&b);
    switchTo(ATK_FREEZE, 1u);
    fillTypical(&b);
    Attack_apply(&b);
    CHECK(b.s[0].l2 == 777 && b.s[9].l2 == 777, "freeze not last sample");
}

static void test_replay_plays_healthy_window(void)
{
    DT_Batch o, h;
    unsigned i;
    int ok = 1;

    fillTypical(&h);
    for (i = 0; i < h.n; ++i) { h.s[i].l1 = 1000 + (int32_t)i * 3; }
    setup(ATK_OFF, 0u, 0, 0.0f, 0);
    b = h;
    Attack_apply(&b);
    switchTo(ATK_REPLAY, 0u);
    fillTypical(&o);
    for (i = 0; i < o.n; ++i) {
        o.s[i].l1 = 50000 + (int32_t)i;
        o.s[i].ax = (int16_t)(i + 5u);
        o.s[i].dt_ms = (uint16_t)(i * 7u);
    }
    b = o;
    Attack_apply(&b);
    for (i = 0; i < o.n; ++i) { ok = ok && (b.s[i].l1 == h.s[i].l1); }
    CHECK(ok, "replay l1 != captured ramp");
    CHECK(othersUntouched(&o, &b, 0u), "replay touched other fields");
}

static void test_replay_short_new_batch_and_wrap(void)
{
    DT_Batch h;
    unsigned i;
    int ok = 1;

    fillTypical(&h);
    h.n = 4u;
    for (i = 0; i < 4u; ++i) { h.s[i].l1 = 10 + (int32_t)i; }
    setup(ATK_OFF, 0u, 0, 0.0f, 0);
    b = h;
    Attack_apply(&b);
    switchTo(ATK_REPLAY, 0u);
    fillTypical(&b);  /* n larger than stored_n: wraps i % stored_n */
    Attack_apply(&b);
    for (i = 0; i < b.n; ++i) { ok = ok && (b.s[i].l1 == 10 + (int32_t)(i % 4u)); }
    CHECK(ok, "replay did not wrap modulo stored_n");
    fillTypical(&b);
    b.n = 2u;  /* n smaller than stored_n */
    Attack_apply(&b);
    CHECK(b.s[0].l1 == 10 && b.s[1].l1 == 11, "replay short batch");
    CHECK(b.s[2].l1 == 319500 + 2, "replay wrote past b->n");
}

static void test_stateful_not_armed_passthrough(void)
{
    DT_Batch o;
    char t[96];

    fillTypical(&o);
    b = o;
    setup(ATK_REPLAY, 0u, 0, 0.0f, 0);
    Attack_apply(&b);
    CHECK(memcmp(&o, &b, sizeof(o)) == 0, "replay not armed changed batch");
    CHECK(Attack_truthLine(&b, t, sizeof(t)) > 0, "not_armed line empty");
    CHECK(strstr(t, "not_armed") != NULL, "replay truth lacks not_armed");

    b = o;
    setup(ATK_FREEZE, 1u, 0, 0.0f, 0);
    Attack_apply(&b);
    CHECK(memcmp(&o, &b, sizeof(o)) == 0, "freeze not armed changed batch");
    CHECK(strcmp(t, "ATK mode=replay seq=41 cell=0 not_armed") == 0, "truth replay text");
    Attack_truthLine(&b, t, sizeof(t));
    CHECK(strcmp(t, "ATK mode=freeze seq=41 cell=1 not_armed") == 0, "truth freeze not armed");
}

static void test_no_capture_while_attacking(void)
{
    DT_Batch h;
    unsigned i;

    fillTypical(&h);
    for (i = 0; i < h.n; ++i) { h.s[i].l1 = 100; }
    setup(ATK_OFF, 0u, 0, 0.0f, 0);
    b = h;
    Attack_apply(&b);
    switchTo(ATK_OFFSET, 0u);  /* offset 0: batch unchanged, but not off */
    fillTypical(&b);
    Attack_apply(&b);
    switchTo(ATK_FREEZE, 0u);
    fillTypical(&b);
    Attack_apply(&b);
    CHECK(b.s[0].l1 == 100, "window captured during non-off mode");
}

static void test_init_clears_window(void)
{
    DT_Batch o;

    fillTypical(&o);
    setup(ATK_OFF, 0u, 0, 0.0f, 0);
    b = o;
    Attack_apply(&b);
    setup(ATK_REPLAY, 0u, 0, 0.0f, 0);  /* re-init: window must be gone */
    b = o;
    b.s[0].l1 = 5;
    Attack_apply(&b);
    CHECK(b.s[0].l1 == 5, "init did not clear window");
}

/* R20: freeze/replay with no window captures the first batch while passing it
 * through, then attacks from the next batch on (no honest OFF batch needed). */
static void test_freeze_replay_arm_after_passthrough(void)
{
    DT_Batch h, o;
    unsigned i;
    int ok = 1;

    /* replay: first batch is the healthy window and goes out unchanged. */
    fillTypical(&h);
    for (i = 0; i < h.n; ++i) { h.s[i].l1 = 2000 + (int32_t)i; }
    setup(ATK_REPLAY, 0u, 0, 0.0f, 0);
    b = h;
    Attack_apply(&b);
    CHECK(memcmp(&h, &b, sizeof(h)) == 0, "replay first batch was altered");
    fillTypical(&o);
    for (i = 0; i < o.n; ++i) { o.s[i].l1 = 90000 + (int32_t)i; }
    b = o;
    Attack_apply(&b);                 /* now armed from the captured first batch */
    for (i = 0; i < o.n; ++i) { ok = ok && (b.s[i].l1 == h.s[i].l1); }
    CHECK(ok, "replay did not arm from the first pass-through batch");

    /* freeze: same, holding the last value of the captured first batch. */
    setup(ATK_FREEZE, 1u, 0, 0.0f, 0);
    fillTypical(&h);
    for (i = 0; i < h.n; ++i) { h.s[i].l2 = 333; }
    h.s[h.n - 1u].l2 = 555;
    b = h;
    Attack_apply(&b);
    CHECK(memcmp(&h, &b, sizeof(h)) == 0, "freeze first batch was altered");
    fillTypical(&b);
    Attack_apply(&b);
    CHECK(b.s[0].l2 == 555 && b.s[9].l2 == 555, "freeze did not arm from the first batch");
}

/* R24: replay restores the captured cell's NEW bit per sample; validity bits
 * and the other cell's NEW bit stay live. */
static void test_replay_restores_new_bits(void)
{
    DT_Batch h, o;
    unsigned i;
    int newOk = 1;
    int otherOk = 1;

    fillTypical(&h);
    for (i = 0; i < h.n; ++i) {
        h.s[i].l1 = 7000 + (int32_t)i;
        h.s[i].flags &= (uint8_t)~DT_SAMPLE_L1_NEW;
        if ((i % 4u) == 0u) { h.s[i].flags |= DT_SAMPLE_L1_NEW; } /* window NEW pattern */
    }
    setup(ATK_OFF, 0u, 0, 0.0f, 0);
    b = h;
    Attack_apply(&b);                 /* capture the window, with its NEW bits */
    switchTo(ATK_REPLAY, 0u);

    fillTypical(&o);
    for (i = 0; i < o.n; ++i) {
        o.s[i].l1 = 10000 + (int32_t)i;
        o.s[i].flags &= (uint8_t)~DT_SAMPLE_L1_NEW;
        if ((i % 3u) == 0u) { o.s[i].flags |= DT_SAMPLE_L1_NEW; } /* different pattern */
    }
    b = o;
    Attack_apply(&b);
    for (i = 0; i < o.n; ++i) {
        uint8_t want = (uint8_t)((i % 4u) == 0u ? DT_SAMPLE_L1_NEW : 0u);
        newOk = newOk && ((b.s[i].flags & DT_SAMPLE_L1_NEW) == want);
        /* every other flag bit, including L1_VALID and L2_NEW, is untouched */
        otherOk = otherOk &&
            ((b.s[i].flags & (uint8_t)~DT_SAMPLE_L1_NEW) ==
             (o.s[i].flags & (uint8_t)~DT_SAMPLE_L1_NEW));
    }
    CHECK(newOk, "replay did not restore the window's L1_NEW bits");
    CHECK(otherOk, "replay changed a bit other than L1_NEW");
}

static void test_active_config(void)
{
    AttackConfig cfg, cur;

    setup(ATK_OFF, 0u, 0, 0.0f, 0);
    cur = Attack_activeConfig();
    CHECK(cur.mode == ATK_OFF, "active config not off after init");

    memset(&cfg, 0, sizeof(cfg));
    cfg.mode = ATK_SUPPRESS;
    cfg.cell = 1u;
    cfg.event_threshold_counts = 4242;
    cfg.scale = 1.0f;
    Attack_setMode(&cfg);
    cur = Attack_activeConfig();
    CHECK(cur.mode == ATK_SUPPRESS && cur.cell == 1u && cur.event_threshold_counts == 4242,
          "active config does not reflect the last setMode");
}

int main(void)
{
    test_freeze_holds_last_healthy();
    test_freeze_uses_last_sample();
    test_replay_plays_healthy_window();
    test_replay_short_new_batch_and_wrap();
    test_stateful_not_armed_passthrough();
    test_no_capture_while_attacking();
    test_init_clears_window();
    test_freeze_replay_arm_after_passthrough();
    test_replay_restores_new_bits();
    test_active_config();
    test_off_is_identity();
    test_setmode_switches_slots();
    test_offset_adds_constant();
    test_offset_cell1_only();
    test_offset_clamps();
    test_scale_multiplies();
    test_scale_clamps();
    test_drift_grows_per_batch();
    test_drift_resets_on_setmode();
    test_drift_clamps();
    test_suppress_holds_on_event();
    test_suppress_threshold_edges();
    test_suppress_motor_on_triggers();
    test_bad_cell_passthrough();
    test_truthline();
    if (fails == 0) {
        puts("test_attack: all passed");
    }
    return fails != 0;
}
