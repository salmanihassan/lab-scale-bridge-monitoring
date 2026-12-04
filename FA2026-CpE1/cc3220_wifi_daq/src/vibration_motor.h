#ifndef VIBRATION_MOTOR_H_
#define VIBRATION_MOTOR_H_

/*
 * Vibration motor on P18: PWM strength inside an on/off pulse envelope, the
 * same drive as ME-2's Arduino sketch (analogWrite(strength) while on, 0 while
 * off, toggled every half period).
 *
 * One condition per build: see DT_MOTOR_PWM and DT_MOTOR_HZ in board_config.h.
 */

#include <stdbool.h>
#include <stdint.h>

#include "board_config.h"

/* Holds P18 low. Call once at startup, also in a motor-off build. */
void VibrationMotor_init(void);

/* Starts the drive. Either value at 0 means off (the Arduino sketch treats
 * frequency 0 the same way). Returns false if the timer could not be started, in
 * which case P18 stays low and VibrationMotor_pwm() and _hz() return 0, so the
 * packets never claim a condition that did not run. */
bool VibrationMotor_start(uint8_t hz, uint8_t pwm);

/* The pulse state (the on half of the envelope), not the PWM level at this
 * instant. This is what ME-2's Motor column records. Safe from any task. */
bool VibrationMotor_isOn(void);

/* The condition actually running: 0 and 0 when the motor is off. */
uint8_t VibrationMotor_pwm(void);
uint8_t VibrationMotor_hz(void);

/* One 1 ms envelope step. Toggles 2 * hz times per 1000 steps, so the mean
 * frequency is exact and never drifts. Half periods that are not a whole number
 * of ms alternate (16 Hz: 31 and 32 ms), which puts the on time at 49.6 % at
 * 8 and 16 Hz and 50.0 % at the other sweep frequencies. */
static inline bool VibrationMotor_envelopeStep(uint32_t *phase, uint32_t hz, bool on)
{
    *phase += 2u * hz;
    if (*phase >= DT_MOTOR_PWM_HZ) {
        *phase -= DT_MOTOR_PWM_HZ;
        return !on;
    }
    return on;
}

/* High time of one PWM cycle in timer counts, pwm / 255 of the cycle. */
static inline uint32_t VibrationMotor_pulseCounts(uint8_t pwm)
{
    return ((uint32_t)pwm * DT_MOTOR_COUNTS_PER_CYCLE) / 255u;
}

#endif /* VIBRATION_MOTOR_H_ */
