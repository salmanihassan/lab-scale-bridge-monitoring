/*
 * Attack injection state. Two config slots and a generation word make the
 * switch atomic for the reader: Attack_setMode() fills the inactive slot, then
 * publishes it with one 32-bit store of the generation (low bit = active slot).
 * Attack_apply() reads the generation once and works on a local copy of that
 * slot, so a batch never sees a half-written or mixed config.
 *
 * Single writer: only one task may call Attack_setMode(), otherwise two
 * callers could fill the same inactive slot.
 */
#include "attack.h"

#include <string.h>

static AttackConfig s_slot[2];
static volatile uint32_t s_gen;  /* zero: slot 0, mode ATK_OFF */

void Attack_init(const AttackConfig *cfg)
{
    /* Runs before the publisher starts, so plain stores are enough. */
    memset(s_slot, 0, sizeof(s_slot));
    if (cfg != NULL) {
        s_slot[0] = *cfg;
    }
    s_gen = 0u;
}

void Attack_setMode(const AttackConfig *cfg)
{
    const uint32_t gen = s_gen;

    if (cfg == NULL) {
        return;
    }
    s_slot[(gen + 1u) & 1u] = *cfg;
    s_gen = gen + 1u;
}

AttackMode Attack_currentMode(void)
{
    return s_slot[s_gen & 1u].mode;
}

uint32_t Attack_generation(void)
{
    return s_gen;
}

void Attack_apply(DT_Batch *b)
{
    const uint32_t gen = s_gen;
    const AttackConfig cfg = s_slot[gen & 1u];

    if ((b == NULL) || (cfg.mode == ATK_OFF)) {
        return;
    }
    /* Transforms for the other modes are added later. */
}

int Attack_truthLine(const DT_Batch *b, char *out, size_t cap)
{
    (void)b;
    if ((out != NULL) && (cap > 0u)) {
        out[0] = '\0';
    }
    return 0;
}
