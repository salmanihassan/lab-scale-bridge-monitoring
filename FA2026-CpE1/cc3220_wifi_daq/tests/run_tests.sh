#!/bin/sh
# Host tests for the Wi-Fi node (gcc, python3 with paho-mqtt and cryptography;
# mosquitto for --e2e).
#   sh run_tests.sh          HMAC vectors, motor timing, payload encoder + signer,
#                            receiver unit tests, capture replay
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
gcc -std=c99 -Wall -Wextra -I../src -o "$T/test_payload" test_payload.c ../src/payload.c ../src/dt_hmac.c
"$T/test_payload" "$T/worst.json" "$T/typical.json"
python3 test_receiver.py "$T/typical.json" "$T/worst.json" "$@"
python3 test_capture_replay.py
rm -rf "$T"
