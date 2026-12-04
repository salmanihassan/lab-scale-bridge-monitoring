/*
 * Host race test for Attack_setMode (control task) against Attack_apply
 * (publisher task), src/attack.c. Not part of run_tests.sh yet.
 *   gcc -std=c99 -D_POSIX_C_SOURCE=200809L -Wall -Wextra -pthread -I../src \
 *       -o test_attack_race test_attack_race.c ../src/attack.c
 *   ./test_attack_race
 *
 * A writer thread flips between two clearly distinguishable configs while the
 * main thread applies the active config to fresh copies of a known batch. Each
 * result must equal exactly one config's effect (only cell 0 shifted by 1000,
 * or only cell 1 shifted by 7), never a mix of the two. A host test can only
 * show the absence of tearing probabilistically: a pass does not prove the
 * swap is atomic on the target, it only fails when a torn read actually lands.
 */
#include <pthread.h>
#include <stdio.h>
#include <string.h>

#include "attack.h"

#define ITERATIONS 200000
#define BASE_L1    319500
#define BASE_L2    639400

static volatile int s_stop;

static const AttackConfig CFG_A = { ATK_OFFSET, 0u, 1000, 1.0f, 0 };
static const AttackConfig CFG_B = { ATK_OFFSET, 1u, 7,    1.0f, 0 };

static void *writer(void *arg)
{
    unsigned n = 0;

    (void)arg;
    while (!s_stop) {
        Attack_setMode(((n++ & 1u) == 0u) ? &CFG_B : &CFG_A);
    }
    return NULL;
}

/* 1 = exactly config A's effect, 2 = exactly config B's, 0 = anything else. */
static int classify(const DT_Batch *b)
{
    unsigned i;
    int isA = 1;
    int isB = 1;

    if (b->n != DT_BATCH_SAMPLES) {
        return 0;
    }
    for (i = 0; i < b->n; ++i) {
        if (!((b->s[i].l1 == BASE_L1 + 1000) && (b->s[i].l2 == BASE_L2))) {
            isA = 0;
        }
        if (!((b->s[i].l1 == BASE_L1) && (b->s[i].l2 == BASE_L2 + 7))) {
            isB = 0;
        }
    }
    return isA ? 1 : (isB ? 2 : 0);
}

int main(void)
{
    static DT_Batch base;
    static DT_Batch work;
    pthread_t th;
    unsigned i;
    long bad = 0;
    long seenA = 0;
    long seenB = 0;

    memset(&base, 0, sizeof(base));
    base.n = DT_BATCH_SAMPLES;
    for (i = 0; i < base.n; ++i) {
        base.s[i].l1 = BASE_L1;
        base.s[i].l2 = BASE_L2;
    }

    Attack_init(&CFG_A);
    if (pthread_create(&th, NULL, writer, NULL) != 0) {
        puts("FAIL cannot start writer thread");
        return 1;
    }

    for (long it = 0; it < ITERATIONS; ++it) {
        int k;

        work = base;
        Attack_apply(&work);
        k = classify(&work);
        if (k == 1) {
            ++seenA;
        } else if (k == 2) {
            ++seenB;
        } else {
            ++bad;
        }
    }

    s_stop = 1;
    pthread_join(th, NULL);

    printf("applies=%d config_A=%ld config_B=%ld torn_or_other=%ld\n", ITERATIONS, seenA, seenB, bad);
    if (bad != 0) {
        printf("FAIL %ld results matched neither config\n", bad);
        return 1;
    }
    if (seenA == 0 || seenB == 0) {
        puts("FAIL test did not observe both configs (race not exercised)");
        return 1;
    }
    puts("test_attack_race: all passed");
    return 0;
}
