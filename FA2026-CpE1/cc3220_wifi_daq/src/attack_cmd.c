#include "attack_cmd.h"

#include <string.h>

#define MAX_FIELDS 3

/* Parses [+-]digits spanning exactly [s, s+n) into int32. */
static int parseInt32(const char *s, size_t n, int32_t *v)
{
    size_t i = 0;
    int neg = 0;
    int64_t acc = 0;

    if (n > 0 && (s[0] == '-' || s[0] == '+')) {
        neg = (s[0] == '-');
        i = 1;
    }
    if (i >= n) {
        return -1;
    }
    for (; i < n; ++i) {
        if (s[i] < '0' || s[i] > '9') {
            return -1;
        }
        acc = acc * 10 + (s[i] - '0');
        if (acc > 2147483648LL) {
            return -1;
        }
    }
    if (neg) {
        acc = -acc;
    }
    if (acc > 2147483647LL || acc < -2147483648LL) {
        return -1;
    }
    *v = (int32_t)acc;
    return 0;
}

/* Parses [+-]digits[.digits] (or [+-].digits) spanning [s, s+n) into float. */
static int parseDecimal(const char *s, size_t n, float *v)
{
    size_t i = 0;
    int neg = 0;
    int digits = 0;
    int seenDot = 0;
    double mant = 0.0;
    double div = 1.0;

    if (n > 0 && (s[0] == '-' || s[0] == '+')) {
        neg = (s[0] == '-');
        i = 1;
    }
    for (; i < n; ++i) {
        if (s[i] == '.' && !seenDot) {
            seenDot = 1;
        } else if (s[i] >= '0' && s[i] <= '9') {
            if (++digits > 15) {
                return -1;
            }
            mant = mant * 10.0 + (double)(s[i] - '0');
            if (seenDot) {
                div *= 10.0;
            }
        } else {
            return -1;
        }
    }
    if (digits == 0) {
        return -1;
    }
    mant /= div;
    *v = (float)(neg ? -mant : mant);
    return 0;
}

static int parseCell(const char *s, size_t n, uint8_t *cell)
{
    if (n != 1 || (s[0] != '0' && s[0] != '1')) {
        return -1;
    }
    *cell = (uint8_t)(s[0] - '0');
    return 0;
}

static int nameIs(const char *s, size_t n, const char *name)
{
    return (strlen(name) == n) && (memcmp(s, name, n) == 0);
}

int AttackCmd_parse(const char *msg, size_t len, AttackConfig *out)
{
    const char *f[MAX_FIELDS];
    size_t fl[MAX_FIELDS];
    int nf = 0;
    size_t start = 0;
    size_t i;
    AttackConfig c;

    if (msg == NULL || out == NULL) {
        return -1;
    }
    if (len > 0 && msg[len - 1] == '\n') {
        --len;
    }
    if (len > 0 && msg[len - 1] == '\r') {
        --len;
    }
    if (len == 0) {
        return -1;
    }

    for (i = 0; i <= len; ++i) {
        if (i == len || msg[i] == ',') {
            if (nf == MAX_FIELDS) {
                return -1;          /* more than 3 fields */
            }
            f[nf] = msg + start;
            fl[nf] = i - start;
            ++nf;
            start = i + 1;
        }
    }

    memset(&c, 0, sizeof(c));
    c.scale = 1.0f;

    if (nameIs(f[0], fl[0], "off")) {
        if (nf != 1) {
            return -1;
        }
        c.mode = ATK_OFF;
    } else if (nameIs(f[0], fl[0], "freeze") || nameIs(f[0], fl[0], "replay")) {
        if (nf != 2 || parseCell(f[1], fl[1], &c.cell) != 0) {
            return -1;
        }
        c.mode = nameIs(f[0], fl[0], "freeze") ? ATK_FREEZE : ATK_REPLAY;
    } else if (nameIs(f[0], fl[0], "offset") || nameIs(f[0], fl[0], "drift") ||
               nameIs(f[0], fl[0], "suppress")) {
        if (nf != 3 || parseCell(f[1], fl[1], &c.cell) != 0) {
            return -1;
        }
        if (nameIs(f[0], fl[0], "suppress")) {
            c.mode = ATK_SUPPRESS;
            if (parseInt32(f[2], fl[2], &c.event_threshold_counts) != 0) {
                return -1;
            }
        } else {
            c.mode = nameIs(f[0], fl[0], "offset") ? ATK_OFFSET : ATK_DRIFT;
            if (parseInt32(f[2], fl[2], &c.offset_counts) != 0) {
                return -1;
            }
        }
    } else if (nameIs(f[0], fl[0], "scale")) {
        if (nf != 3 || parseCell(f[1], fl[1], &c.cell) != 0 ||
            parseDecimal(f[2], fl[2], &c.scale) != 0) {
            return -1;
        }
        c.mode = ATK_SCALE;
    } else {
        return -1;
    }

    *out = c;
    return 0;
}
