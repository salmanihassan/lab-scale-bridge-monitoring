#!/bin/sh
# Host tests for the Wi-Fi node (gcc, python3 with paho-mqtt and cryptography;
# mosquitto for --e2e).
#   sh run_tests.sh          HMAC vectors, motor timing, payload encoder + signer
#                            (incl. the attacked fixture), attack module, attack
#                            command parser, attack set/apply race, receiver unit
#                            tests (incl. board-side forgery is accepted), capture replay
#   sh run_tests.sh --e2e    also full round trips through a local mosquitto:
#                            stage 2a (login + ACL) and stage 2b (TLS + login + ACL)
#
# test_capture_replay.py builds and signs its own packets, so it is the one
# stage that needs no compiler. Run it on its own when gcc is not available:
#   python3 test_capture_replay.py
set -e
cd "$(dirname "$0")"
T=$(mktemp -d)
gcc -std=c99 -Wall -Wextra -I../src -o "$T/test_hmac" test_hmac.c ../src/dt_hmac.c
"$T/test_hmac"
gcc -std=c99 -Wall -Wextra -I../src -o "$T/test_motor" test_motor.c
"$T/test_motor"
gcc -std=c99 -Wall -Wextra -I../src -o "$T/test_payload" test_payload.c ../src/payload.c ../src/dt_hmac.c ../src/attack.c
"$T/test_payload" "$T/worst.json" "$T/typical.json" "$T/attacked.json"
gcc -std=c99 -Wall -Wextra -I../src -o "$T/test_attack" test_attack.c ../src/attack.c
"$T/test_attack"
gcc -std=c99 -Wall -Wextra -I../src -o "$T/test_attack_cmd" test_attack_cmd.c ../src/attack_cmd.c ../src/attack.c
"$T/test_attack_cmd"
gcc -std=c99 -D_POSIX_C_SOURCE=200809L -Wall -Wextra -pthread -I../src -o "$T/test_attack_race" test_attack_race.c ../src/attack.c && "$T/test_attack_race"
python3 test_receiver.py "$T/typical.json" "$T/worst.json" "$T/attacked.json" "$@"
python3 test_capture_replay.py
rm -rf "$T"
