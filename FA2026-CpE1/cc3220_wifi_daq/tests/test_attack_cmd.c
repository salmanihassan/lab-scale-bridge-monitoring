/*
 * Host test for src/attack_cmd.c (any gcc):
 *   gcc -std=c99 -Wall -Wextra -I../src -o test_attack_cmd test_attack_cmd.c ../src/attack_cmd.c ../src/attack.c
 *   ./test_attack_cmd
 */
#include <stdio.h>
#include <string.h>

#include "attack_cmd.h"

static int fails;

#define CHECK(cond, msg)                                                      \
    do {                                                                      \
        if (!(cond)) {                                                        \
            puts("FAIL " msg);                                                \
            ++fails;                                                          \
        }                                                                     \
    } while (0)

#define PARSE(s, cfg) AttackCmd_parse((s), strlen(s), &(cfg))

/* Returns 1 when s is rejected and the sentinel output is untouched. */
static int rejected(const char *s)
{
    AttackConfig c;
    AttackConfig keep;

    memset(&c, 0x5A, sizeof(c));
    keep = c;
    return (AttackCmd_parse(s, strlen(s), &c) == -1) && (memcmp(&c, &keep, sizeof(c)) == 0);
}

int main(void)
{
    AttackConfig c;

    CHECK(PARSE("offset,0,50000", c) == 0 && c.mode == ATK_OFFSET && c.cell == 0 &&
          c.offset_counts == 50000, "offset");
    CHECK(PARSE("offset,1,-123", c) == 0 && c.cell == 1 && c.offset_counts == -123, "offset negative");
    CHECK(PARSE("offset,0,2147483647", c) == 0 && c.offset_counts == 2147483647, "offset int32 max");
    CHECK(PARSE("offset,0,-2147483648", c) == 0 && c.offset_counts == (-2147483647 - 1), "offset int32 min");
    CHECK(PARSE("off", c) == 0 && c.mode == ATK_OFF, "off");
    CHECK(PARSE("scale,1,1.1", c) == 0 && c.mode == ATK_SCALE && c.cell == 1 && c.scale == 1.1f, "scale 1.1");
    CHECK(PARSE("scale,0,2", c) == 0 && c.scale == 2.0f, "scale integer");
    CHECK(PARSE("scale,0,-0.5", c) == 0 && c.scale == -0.5f, "scale negative");
    CHECK(PARSE("scale,0,.25", c) == 0 && c.scale == 0.25f, "scale leading dot");
    CHECK(PARSE("drift,0,15", c) == 0 && c.mode == ATK_DRIFT && c.offset_counts == 15, "drift");
    CHECK(PARSE("suppress,1,400", c) == 0 && c.mode == ATK_SUPPRESS && c.cell == 1 &&
          c.event_threshold_counts == 400, "suppress");
    CHECK(PARSE("freeze,1", c) == 0 && c.mode == ATK_FREEZE && c.cell == 1, "freeze");
    CHECK(PARSE("replay,0", c) == 0 && c.mode == ATK_REPLAY && c.cell == 0, "replay");

    /* Trailing CR/LF is trimmed. */
    CHECK(PARSE("offset,0,5\r\n", c) == 0 && c.offset_counts == 5, "crlf trimmed");
    CHECK(PARSE("off\n", c) == 0 && c.mode == ATK_OFF, "lf trimmed");

    /* len is honoured, the buffer need not be NUL-terminated at len. */
    CHECK(AttackCmd_parse("offset,0,12345", 12, &c) == 0 && c.offset_counts == 123, "len honoured");

    /* Rejection classes. */
    CHECK(rejected("bogus,9"), "unknown mode");
    CHECK(rejected("Off"), "mode is case sensitive");
    CHECK(rejected("offset,0"), "missing param");
    CHECK(rejected("offset"), "missing cell and param");
    CHECK(rejected("freeze"), "freeze missing cell");
    CHECK(rejected("off,0"), "off with extra field");
    CHECK(rejected("freeze,0,1"), "freeze with extra field");
    CHECK(rejected("offset,0,5,6"), "extra field");
    CHECK(rejected("offset,2,5"), "cell out of range");
    CHECK(rejected("offset,-1,5"), "cell negative");
    CHECK(rejected("offset,00,5"), "cell two digits");
    CHECK(rejected("offset,,5"), "empty cell");
    CHECK(rejected("offset,0,"), "empty param");
    CHECK(rejected("offset,0,abc"), "non-numeric param");
    CHECK(rejected("offset,0,12x"), "trailing garbage in param");
    CHECK(rejected("offset,0,1.5"), "decimal where int expected");
    CHECK(rejected("offset,0,-"), "sign only");
    CHECK(rejected("freeze,0x"), "trailing garbage after cell");
    CHECK(rejected("off "), "trailing space");
    CHECK(rejected("offset,0,5\r\n\r\n"), "only one trailing CRLF trimmed");
    CHECK(rejected("offset,0,2147483648"), "int32 overflow positive");
    CHECK(rejected("offset,0,-2147483649"), "int32 overflow negative");
    CHECK(rejected("offset,0,99999999999999999999"), "huge integer");
    CHECK(rejected("suppress,0,3000000000"), "suppress overflow");
    CHECK(rejected("scale,0,1.1.1"), "two dots");
    CHECK(rejected("scale,0,."), "dot only");
    CHECK(rejected("scale,0,1e3"), "exponent not supported");
    CHECK(rejected("scale,0,1.1x"), "scale trailing garbage");
    CHECK(rejected("scale,0,"), "scale empty");
    CHECK(rejected("scale,0,1234567890.123456"), "scale too many digits");
    CHECK(rejected(""), "empty string");
    CHECK(rejected("\r\n"), "only CRLF");

    {
        AttackConfig keep;
        memset(&c, 0x5A, sizeof(c));
        keep = c;
        CHECK(AttackCmd_parse(NULL, 3, &c) == -1 && memcmp(&c, &keep, sizeof(c)) == 0, "NULL msg");
        CHECK(AttackCmd_parse("off", 0, &c) == -1 && memcmp(&c, &keep, sizeof(c)) == 0, "len 0");
        CHECK(AttackCmd_parse("off", 3, NULL) == -1, "NULL out");
    }

    if (fails == 0) {
        puts("test_attack_cmd: all passed");
        return 0;
    }
    printf("test_attack_cmd: %d failed\n", fails);
    return 1;
}
