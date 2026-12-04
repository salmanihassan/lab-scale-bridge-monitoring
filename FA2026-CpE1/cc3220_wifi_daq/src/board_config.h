#ifndef BOARD_CONFIG_H_
#define BOARD_CONFIG_H_

/*
 * Sensor timing for the Wi-Fi build. Pin routing lives in dt_wifi.syscfg and
 * is the same as the serial stream build (FA2026-CpE1/cc3220_stream_daq).
 */

#define DT_ACCEL_I2C_ADDRESS          0x53u
#define DT_SAMPLE_RATE_HZ             100u
#define DT_SAMPLE_PERIOD_MS           (1000u / DT_SAMPLE_RATE_HZ)
#define DT_BATCH_SAMPLES              100u   /* one MQTT packet per second */
#define DT_TEMPERATURE_PERIOD_MS      1000u
#define DT_DS18B20_CONVERSION_MS      750u   /* 12-bit worst case */

/* HX711: SCK high and low time per bit (us). Must stay well under 60 us. */
#define DT_HX711_HALF_CYCLE_US        1u
#define DT_HX711_READY_TIMEOUT_MS     1000u

/* Vibration motor: one condition per build, off unless both are set, for example
 *   gmake -f makefile all EXTRA_DEFS="-DDT_MOTOR_PWM=128 -DDT_MOTOR_HZ=10"
 * DT_MOTOR_PWM is analogWrite-style strength (ME-2's V01, V02, V03 = 64, 128, 192).
 * DT_MOTOR_HZ is the on/off pulse frequency (ME-2's sweep F02 to F16 = 2 to 16). */
#ifndef DT_MOTOR_PWM
#define DT_MOTOR_PWM                  0
#endif
#ifndef DT_MOTOR_HZ
#define DT_MOTOR_HZ                   0
#endif
#if (DT_MOTOR_PWM < 0) || (DT_MOTOR_PWM > 255)
#error "DT_MOTOR_PWM must be 0 to 255"
#endif
#if (DT_MOTOR_HZ < 0) || (DT_MOTOR_HZ > 50)
#error "DT_MOTOR_HZ must be 0 to 50"
#endif
#define DT_MOTOR_PWM_HZ               1000u  /* also the envelope's 1 ms step */
#define DT_MOTOR_COUNTS_PER_CYCLE     80000u /* 80 MHz timer clock / DT_MOTOR_PWM_HZ */

/* Attack injection (models a compromised node): the publisher alters a batch's
 * load-cell values before signing. Off unless set, one default per build, for example
 *   gmake -f makefile all EXTRA_DEFS="-DDT_ATTACK_MODE=ATK_OFFSET -DDT_ATTACK_CELL=0 -DDT_ATTACK_OFFSET_COUNTS=50000"
 * DT_ATTACK_MODE is an AttackMode enumerator from attack.h (ATK_OFF, ATK_OFFSET,
 * ATK_SCALE, ATK_FREEZE, ATK_REPLAY, ATK_DRIFT, ATK_SUPPRESS); it is only expanded
 * in dt_wifi_app.c, where attack.h is visible. */
#ifndef DT_ATTACK_MODE
#define DT_ATTACK_MODE                ATK_OFF
#endif
#ifndef DT_ATTACK_CELL
#define DT_ATTACK_CELL                0
#endif
#ifndef DT_ATTACK_OFFSET_COUNTS
#define DT_ATTACK_OFFSET_COUNTS       0
#endif
#ifndef DT_ATTACK_SCALE
#define DT_ATTACK_SCALE               1.0f
#endif
#ifndef DT_ATTACK_EVENT_THRESHOLD
#define DT_ATTACK_EVENT_THRESHOLD     0
#endif
/* Live attack control channel (DEMO ONLY). Off (0) unless built with
 *   EXTRA_DEFS="-DDT_ATTACK_CONTROL=1"
 * With 0 the board never subscribes to bridge/<id>/attack_cmd, so a stale
 * retained command cannot touch an honest run; the build-time DT_ATTACK_MODE
 * default still applies. The ground-truth label (console and truth topic) is
 * unaffected: it only fires when a batch is actually altered. */
#ifndef DT_ATTACK_CONTROL
#define DT_ATTACK_CONTROL             0
#endif

/* Task priorities (FreeRTOS, 0 = idle, 9 = SimpleLink spawn task).
 * The sampler sits above MQTT (2) and the connection tasks (1) so network
 * work never delays a 10 ms sample. The publisher sits at the MQTT level. */
#define DT_SAMPLER_TASK_PRIORITY      5
#define DT_SAMPLER_TASK_STACK_BYTES   1536u
#define DT_PUBLISH_TASK_PRIORITY      2
#define DT_PUBLISH_TASK_STACK_BYTES   3072u   /* snprintf + HMAC-SHA256 (about 700 B) */

#endif /* BOARD_CONFIG_H_ */
