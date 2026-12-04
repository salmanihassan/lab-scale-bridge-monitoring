/*
 * Host test for the motor timing in src/vibration_motor.h (any gcc):
 *   gcc -std=c99 -Wall -I../src -o test_motor test_motor.c
 * The interrupts and the pin need the board. This covers the arithmetic that
 * decides the frequency and the strength.
 */
#include <stdio.h>

#include "vibration_motor.h"

static int fails;

static void check(int cond, const char *what, unsigned value)
{
    if (!cond) {
        printf("FAIL %s (%u)\n", what, value);
        ++fails;
    }
}

int main(void)
{
    static const uint32_t sweep[] = { 2u, 4u, 6u, 8u, 10u, 12u, 14u, 16u, 50u };
    unsigned k;

    for (k = 0u; k < sizeof(sweep) / sizeof(sweep[0]); ++k) {
        const uint32_t hz = sweep[k];
        const uint32_t seconds = 60u;
        const uint32_t floor_ms = DT_MOTOR_PWM_HZ / (2u * hz);
        uint32_t phase = 0u, toggles = 0u, on_ms = 0u, since = 0u, first = 0u, t;
        bool on = false;

        for (t = 0u; t < seconds * DT_MOTOR_PWM_HZ; ++t) {
            const bool next = VibrationMotor_envelopeStep(&phase, hz, on);
            ++since;
            if (next != on) {
                /* The first half period may be shorter. Every other one must
                 * be within 1 ms of the ideal, never a longer slip. */
                if ((toggles > 0u) && ((since < floor_ms) || (since > floor_ms + 1u))) {
                    check(0, "half period off by more than 1 ms", since);
                }
                if (toggles == 0u) {
                    first = since;
                }
                ++toggles;
                since = 0u;
            }
            on = next;
            on_ms += on ? 1u : 0u;
        }
        check(toggles == 2u * hz * seconds, "exact toggle count over 60 s", toggles);
        check(first <= floor_ms + 1u, "first half period", first);
        /* 50 % envelope, to within 1 ms per pulse period. The rounding always
         * falls the same way at 8 Hz (on 62 ms, off 63 ms) and 16 Hz, which puts
         * both at 49.6 %. The frequency itself stays exact. */
        check((on_ms + hz * seconds >= seconds * 500u) && (on_ms <= seconds * 500u + hz * seconds),
              "on for half of each period", on_ms);
        printf("%2u Hz: %u toggles in 60 s, on %u ms\n", (unsigned)hz, (unsigned)toggles, (unsigned)on_ms);
    }

    /* ME-2's three strengths, to the count, as a fraction of the 80,000 count cycle. */
    check(VibrationMotor_pulseCounts(64u) == 20078u, "PWM 64 counts", VibrationMotor_pulseCounts(64u));
    check(VibrationMotor_pulseCounts(128u) == 40156u, "PWM 128 counts", VibrationMotor_pulseCounts(128u));
    check(VibrationMotor_pulseCounts(192u) == 60235u, "PWM 192 counts", VibrationMotor_pulseCounts(192u));
    check(VibrationMotor_pulseCounts(1u) > 0u, "PWM 1 is a valid timer period", VibrationMotor_pulseCounts(1u));
    check(VibrationMotor_pulseCounts(254u) < DT_MOTOR_COUNTS_PER_CYCLE, "PWM 254 ends inside the cycle",
          VibrationMotor_pulseCounts(254u));

    printf("%s\n", fails ? "FAILED" : "PASS");
    return fails != 0;
}
