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

static void test_truth_line_stub(void)
{
    char out[8] = "xxxxxxx";

    fillTypical(&b);
    CHECK(Attack_truthLine(&b, out, sizeof(out)) == 0, "truthLine stub return");
    CHECK(out[0] == '\0', "truthLine stub not empty");
}

int main(void)
{
    test_off_is_identity();
    test_setmode_switches_slots();
    test_truth_line_stub();
    if (fails == 0) {
        puts("test_attack: all passed");
    }
    return fails != 0;
}
