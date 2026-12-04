/*
 * Vibration motor on header 19 / P18. P18 has no hardware PWM output, so one
 * 32-bit timer (Timer0, 1 kHz, never stopped) makes the waveform in software:
 *
 *   timeout interrupt  starts each PWM cycle. Advances the pulse envelope and,
 *                      while the envelope is on, raises P18.
 *   match interrupt    pwm / 255 into the cycle. Lowers P18.
 *
 * Why interrupts and not a task: a task cannot place an edge inside a 1 ms tick,
 * and the sampler (priority 5) would delay it.
 *
 * Why the match interrupt and not the Timer driver's one-shot: Timer_stop() does
 * not reload the counter, so a restarted one-shot resumes from whatever it counted
 * after its timeout, and each pulse comes up short by that interrupt's latency.
 * Here both edges come from one free-running count. Latency delays both edges
 * alike, so the strength holds. The Timer driver has no match interrupt, so this
 * file sets the registers itself, the way TimerCC32XX.c does. It takes Timer0
 * through the driver's resource call, so a Timer_open() on it would be refused.
 *
 * The timer stays at the lowest interrupt priority, which the sensor drivers'
 * HwiP_disable() masks, so the motor never stretches an HX711 clock or a 1-Wire
 * slot. The cost falls on the motor: an edge can wait up to about 0.57 ms for a
 * 1-Wire reset, which can lengthen or shorten that one cycle. P18 cannot stick
 * high, because every cycle below PWM 255 has a match and every envelope off half
 * lowers the pin at each tick.
 */
#include "vibration_motor.h"

#include <stddef.h>
#include <ti/drivers/GPIO.h>
#include <ti/drivers/Power.h>
#include <ti/drivers/dpl/HwiP.h>
#include <ti/drivers/power/PowerCC32XX.h>
#include <ti/drivers/timer/TimerCC32XX.h>
#include "ti_drivers_config.h"

#include <ti/devices/cc32xx/inc/hw_types.h>
#include <ti/devices/cc32xx/inc/hw_memmap.h>
#include <ti/devices/cc32xx/inc/hw_ints.h>
#include <ti/devices/cc32xx/inc/hw_timer.h>
#include <ti/devices/cc32xx/driverlib/timer.h>

#define MOTOR_TIMER_BASE    TIMERA0_BASE
#define MOTOR_TIMER_INT     INT_TIMERA0A
#define MOTOR_TIMER_LOAD    (DT_MOTOR_COUNTS_PER_CYCLE - 1u)   /* counts down, load + 1 per cycle */

static uint32_t s_phase;
static volatile bool s_on;
static volatile uint8_t s_hz;
static volatile uint8_t s_pwm;

static void timerIsr(uintptr_t arg)
{
    const unsigned long status = TimerIntStatus(MOTOR_TIMER_BASE, true);

    (void)arg;
    TimerIntClear(MOTOR_TIMER_BASE, status);

    /* Falling edge first: if a masked stretch left both pending, the match
     * belongs to the cycle that is ending and the timeout to the next one. */
    if ((status & TIMER_TIMA_MATCH) != 0u) {
        GPIO_write(CONFIG_MOTOR_EN, 0u);
    }
    if ((status & TIMER_TIMA_TIMEOUT) != 0u) {
        s_on = VibrationMotor_envelopeStep(&s_phase, s_hz, s_on);
        GPIO_write(CONFIG_MOTOR_EN, s_on ? 1u : 0u);
    }
}

void VibrationMotor_init(void)
{
    GPIO_init();
    GPIO_setConfig(CONFIG_MOTOR_EN, GPIO_CFG_OUTPUT | GPIO_CFG_OUT_LOW);
}

bool VibrationMotor_start(uint8_t hz, uint8_t pwm)
{
    HwiP_Params hwiParams;
    unsigned long interrupts = TIMER_TIMA_TIMEOUT;

    if ((hz == 0u) || (pwm == 0u)) {
        return true;
    }
    if (!TimerCC32XX_allocateTimerResource(MOTOR_TIMER_BASE, TimerCC32XX_timer32)) {
        return false;
    }

    s_hz = hz;
    s_pwm = pwm;

    TimerDisable(MOTOR_TIMER_BASE, TIMER_A);
    HWREG(MOTOR_TIMER_BASE + TIMER_O_CFG) = TIMER_CFG_32_BIT_TIMER;
    HWREG(MOTOR_TIMER_BASE + TIMER_O_TAMR) = TIMER_TAMR_TAMR_PERIOD | TIMER_TAMR_TAMIE;
    HWREG(MOTOR_TIMER_BASE + TIMER_O_IMR) = 0u;
    TimerLoadSet(MOTOR_TIMER_BASE, TIMER_A, MOTOR_TIMER_LOAD);
    TimerControlStall(MOTOR_TIMER_BASE, TIMER_A, true);
    TimerIntClear(MOTOR_TIMER_BASE, TIMER_TIMA_TIMEOUT | TIMER_TIMA_MATCH);

    /* At PWM 255 there is no falling edge: P18 stays high for the whole on half. */
    if (pwm != 255u) {
        TimerMatchSet(MOTOR_TIMER_BASE, TIMER_A, MOTOR_TIMER_LOAD - VibrationMotor_pulseCounts(pwm));
        interrupts |= TIMER_TIMA_MATCH;
    }

    HwiP_Params_init(&hwiParams);       /* lowest priority by default */
    if (HwiP_create(MOTOR_TIMER_INT, timerIsr, &hwiParams) == NULL) {
        s_hz = 0u;
        s_pwm = 0u;
        TimerCC32XX_freeTimerResource(MOTOR_TIMER_BASE, TimerCC32XX_timer32);
        return false;
    }

    Power_setConstraint(PowerCC32XX_DISALLOW_LPDS);     /* LPDS would stop the timer */
    TimerIntEnable(MOTOR_TIMER_BASE, interrupts);
    TimerEnable(MOTOR_TIMER_BASE, TIMER_A);
    return true;
}

bool VibrationMotor_isOn(void)
{
    return s_on;
}

uint8_t VibrationMotor_pwm(void)
{
    return s_pwm;
}

uint8_t VibrationMotor_hz(void)
{
    return s_hz;
}
