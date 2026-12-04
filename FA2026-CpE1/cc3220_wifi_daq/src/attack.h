#ifndef ATTACK_H_
#define ATTACK_H_

/*
 * Models a compromised node: alters a batch's sensor values before it is
 * encoded and signed, so the signature is valid over falsified data.
 * Portable C, no SDK headers (host tests build it with plain gcc).
 *
 * Threading: one control task calls Attack_setMode(), the publisher task
 * calls Attack_apply(). Only one task may call Attack_setMode().
 */

#include <stddef.h>
#include <stdint.h>

#include "dt_batch.h"

typedef enum {
    ATK_OFF = 0,
    ATK_OFFSET,
    ATK_SCALE,
    ATK_FREEZE,
    ATK_REPLAY,
    ATK_DRIFT,
    ATK_SUPPRESS
} AttackMode;

typedef struct {
    AttackMode mode;
    uint8_t    cell;                    /* which load cell or channel the attack targets */
    int32_t    offset_counts;           /* ATK_OFFSET, ATK_DRIFT */
    float      scale;                   /* ATK_SCALE */
    int32_t    event_threshold_counts;  /* ATK_SUPPRESS */
} AttackConfig;

/* Sets the config directly. Call before the publisher task starts. */
void Attack_init(const AttackConfig *cfg);

/* Switches the config while the publisher runs. Single caller only. */
void Attack_setMode(const AttackConfig *cfg);

AttackMode Attack_currentMode(void);

/* Changes whenever Attack_setMode() publishes a new config. */
uint32_t Attack_generation(void);

/* Reads the active config. Call only from the single Attack_setMode() writer
 * (so the active slot is stable under the caller), e.g. to skip re-publishing
 * a command identical to the one already running. */
AttackConfig Attack_activeConfig(void);

/* Alters the batch in place per the active config. ATK_OFF leaves it untouched. */
void Attack_apply(DT_Batch *b);

/* Writes the ground-truth text for the batch into out. Returns its length. */
int Attack_truthLine(const DT_Batch *b, char *out, size_t cap);

#endif /* ATTACK_H_ */
