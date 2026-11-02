#!/bin/zsh
# Starts the whole dashboard-room stack: broker, relay (attacker), live server, recorded-run player, and (optionally) the stand-in rig.
#   ./run_demo.sh            broker + relay + server only (the real CC3220SF publishes from the other room)
#   ./run_demo.sh --sim      also start the stand-in rig, to rehearse without hardware
#   DT_KEYS=/path/to/keys.json ./run_demo.sh   verify (and let the attacker re-sign) with CpE-1's real keys.json instead of the TEST key
cd "$(dirname "$0")"
PY=${PY:-$HOME/Documents/Research/cpe2_env/bin/python3}
MOSQ=${MOSQ:-$(command -v mosquitto || echo /opt/homebrew/opt/mosquitto/sbin/mosquitto)}
mkdir -p logs
KEYS=()
[[ -n "$DT_KEYS" ]] && KEYS=(--keys "$DT_KEYS")      # otherwise secrets/keys.json is used if it exists, else the TEST key
$PY dtbatch.py --make-test-keys > /dev/null      # creates dt_test_keys.json once (the replay player always uses a test key)
python3 build_dashboard.py >/dev/null 2>&1 || true
$MOSQ -c mosquitto_demo.conf > logs/mosq.out 2>&1 &
sleep 1
$PY mitm_relay.py $KEYS > logs/relay.out 2>&1 &
$PY live_server.py $KEYS > logs/server.out 2>&1 &
[[ -f replay_runs.json ]] && $PY replay_node.py > logs/replay.out 2>&1 &
[[ "$1" == "--sim" ]] && $PY sim_bridge.py $KEYS > logs/rig.out 2>&1 &
IP=$(ipconfig getifaddr en0 2>/dev/null || ipconfig getifaddr en1 2>/dev/null)
echo "Dashboard:   http://localhost:8080   (other devices: http://$IP:8080)"
echo "Rig must publish to broker $IP port 1883 on topic bridge/CC3220SF_NODE_01/batch (dt-batch/1.1)"
if [[ -n "$DT_KEYS" ]]; then echo "Signature key: $DT_KEYS"; elif [[ -f secrets/keys.json ]]; then echo "Signature key: secrets/keys.json (CpE-1's real key)"; else echo "Signature key: TEST key (dt_test_keys.json), not the firmware's"; fi
echo "Stop with:   pkill -f 'mosquitto -c mosquitto_demo.conf|mitm_relay|live_server|sim_bridge|replay_node'"
wait
