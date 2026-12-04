#ifndef ATTACK_CMD_H_
#define ATTACK_CMD_H_

/*
 * Parses a live attack-control command (MQTT payload on bridge/<id>/attack_cmd)
 * into an AttackConfig. Portable C, no SDK headers.
 *
 * DEMO ONLY: the control topic and the truth topic exist for the lab demo.
 * Detectors must never subscribe to either.
 *
 * Grammar (ASCII, comma separated, no spaces; one trailing \r and/or \n is
 * ignored). cell is the decimal digit 0 or 1.
 *
 *   off                      no fields. Disables the attack.
 *   offset,<cell>,<int>      int32 added to every sample (offset_counts).
 *   drift,<cell>,<int>       int32 step added per batch (offset_counts).
 *   scale,<cell>,<decimal>   multiplier, e.g. 1.1, -0.5, 2, .25 (no exponent).
 *   suppress,<cell>,<int>    event threshold in counts (event_threshold_counts).
 *   freeze,<cell>            no param.
 *   replay,<cell>            no param.
 *
 * <int> is an optional sign then decimal digits and must fit in int32.
 * <decimal> is an optional sign, digits with an optional ".digits" part (at
 * least one digit overall, at most 15 digits in all). Parsed by hand rather
 * than with strtof, so it is locale independent and pulls in no float parser.
 *
 * Rejected (-1): NULL msg or out, len 0, unknown mode, missing or extra
 * fields, cell not 0 or 1, empty or non-numeric params, trailing garbage,
 * int32 overflow. On -1 *out is left untouched. Unused fields of a
 * successful parse are zero (scale 1.0f).
 */

#include <stddef.h>

#include "attack.h"

int AttackCmd_parse(const char *msg, size_t len, AttackConfig *out);

#endif /* ATTACK_CMD_H_ */
