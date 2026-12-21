#!/usr/bin/env bash
set -euo pipefail

TOOLS=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
IRIS_ROOT=$(cd -- "$TOOLS/.." && pwd)
CONFIG=${IRIS_CONFIG_FILE:-"$TOOLS/iris-tools.conf"}
OPT_RUN_DIR=
OPT_STATE=
while (( $# )); do
  case $1 in
    --config) CONFIG=$2; shift 2 ;;
    --run-dir) OPT_RUN_DIR=$2; shift 2 ;;
    --state) OPT_STATE=$2; shift 2 ;;
    --help|-h) echo "usage: $0 [--config FILE] [--run-dir DIR] [--state FILE]"; exit 0 ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
done
[[ ! -r $CONFIG ]] || source "$CONFIG"
SERVICE=${IRIS_BLE_SERVICE_UUID:-6e6f6f62-6961-4e45-5855-530000000001}
DOWNLINK=${IRIS_BLE_DOWNLINK_UUID:-6e6f6f62-6961-4e45-5855-530000000002}
UPLINK=${IRIS_BLE_UPLINK_UUID:-6e6f6f62-6961-4e45-5855-530000000003}
IRIS_DEVICE=${IRIS_BLE_DEVICE_MAC:-}
[[ -z $IRIS_DEVICE ||
   $IRIS_DEVICE =~ ^([[:xdigit:]]{2}:){5}[[:xdigit:]]{2}$ ]] ||
  { echo "IRIS_BLE_DEVICE_MAC is invalid" >&2; exit 2; }
RUN_DIR=${OPT_RUN_DIR:-${IRIS_RUN_DIR:-"$IRIS_ROOT/run"}}
STATE=${OPT_STATE:-"$RUN_DIR/ble-bridge.state"}
LOG="$RUN_DIR/ble-bridge.log"
mkdir -p "$RUN_DIR"
mkdir -p "$(dirname -- "$STATE")"
exec 9>"$RUN_DIR/ble-bridge.lock"
flock -n 9 || { echo "BLE bridge already running" >&2; exit 1; }
# Keep earlier diagnostic history, compressed: a transcript over 10 MB is put aside
# when the bridge starts (never while it runs: irisctl reads it by byte offset).
if [[ -f $LOG ]] && (( $(stat -c %s "$LOG") > 10000000 )); then
  aside="$LOG-$(date +%Y%m%d-%H%M%S)"
  mv "$LOG" "$aside" && { gzip "$aside" 9>&- & }
fi
touch "$LOG"

# Resilience (Tom, 2026-12-13). A re-plugged dongle, a new USB hub or a
# bluetoothd restart deletes the controller and silently drops our GATT
# application and advertisement, while this process stays alive. So: wait for
# a powered adapter before registering, and exit nonzero whenever the
# controller disappears, advertising stops, or bluetoothctl ends. The unit's
# Restart=on-failure then registers everything again from scratch.
ADAPTER_WAIT_S=${IRIS_BLE_ADAPTER_WAIT_S:-30}
HEALTH_EVERY_S=${IRIS_BLE_HEALTH_EVERY_S:-20}
note() { printf "%s %s\n" "$(date '+%F %T')" "$*" | tee -a "$LOG" >&2; }
adapter_powered() { bluetoothctl show 2>/dev/null | grep -q "Powered: yes"; }
advertising() {
  bluetoothctl show 2>/dev/null | grep -Eq "ActiveInstances: 0x[0-9a-f]*[1-9a-f]"
}
waited=0
until adapter_powered; do
  (( waited >= ADAPTER_WAIT_S )) &&
    { note "bridge: no powered Bluetooth adapter after ${ADAPTER_WAIT_S}s; exiting for restart"; exit 1; }
  sleep 1; waited=$((waited + 1))
done

coproc BLUEZ { bluetoothctl; }
bridge_pid=$BLUEZ_PID
socket_pid=
cleanup() {
  [[ -z $socket_pid ]] || kill "$socket_pid" 2>/dev/null || true
  kill "$bridge_pid" 2>/dev/null || true
  rm -f "$STATE"
}
trap cleanup EXIT
trap 'exit 0' INT TERM
for _ in $(seq 1 50); do
  read -r socket_pid _ < "/proc/$bridge_pid/task/$bridge_pid/children" || true
  [[ -n $socket_pid ]] && break
  sleep 0.1
done
[[ -n $socket_pid ]] || { echo "could not locate bluetoothctl process" >&2; exit 1; }
printf "pid=%s\nfd=\nlog=%s\n" "$socket_pid" "$LOG" > "$STATE"

{
  printf "menu gatt\n"
  printf "register-service %s\n" "$SERVICE"
  printf "yes\n"
  printf "register-characteristic %s read,notify\n" "$DOWNLINK"
  printf "00\n"
  printf "register-characteristic %s write\n" "$UPLINK"
  printf "00\n"
  printf "register-application\n"
  printf "back\n"
  printf "advertise peripheral\n"
} >&"${BLUEZ[1]}"

echo "Nexus BLE bridge registering; waiting for Iris." | tee -a "$LOG"

# Mirror BlueZ output to a durable transcript. When Iris subscribes, publish
# the acquired socket descriptor so irisctl can send without process trivia.
stale_reset_sent=
registered=
started=$SECONDS
last_check=$SECONDS
while true; do
  rc=0
  IFS= read -r -t "$HEALTH_EVERY_S" line <&"${BLUEZ[0]}" || rc=$?
  if (( rc != 0 )); then
    (( rc > 128 )) || { note "bridge: bluetoothctl ended; exiting for restart"; exit 1; }
    line=   # read timed out: only the health check below runs
  fi
  if (( SECONDS - last_check >= HEALTH_EVERY_S )); then
    last_check=$SECONDS
    if [[ -n $registered ]]; then
      advertising ||
        { note "bridge: advertising stopped (ActiveInstances 0); exiting for restart"; exit 1; }
    elif (( SECONDS - started > 60 )); then
      note "bridge: advertisement not registered within 60s; exiting for restart"; exit 1
    fi
  fi
  [[ -n $line ]] || continue
  # bluetoothctl redraws its prompt with ANSI codes and carriage returns when
  # service-managed. Convert that stream into the stable lines irisctl parses.
  # In bash itself: a long reply is hundreds of lines, and tr and sed cost two processes for each.
  cleaned=${line//$'\r'/$'\n'}
  while [[ $cleaned =~ $'\033'\[[0-9\;?]*[[:alpha:]] ]]; do cleaned=${cleaned//"${BASH_REMATCH[0]}"/}; done
  while IFS= read -r segment; do
    # Empty lines and bare prompts were half of the transcript.
    [[ $segment =~ [^[:space:]] && ! $segment =~ ^[[:space:]]*\[[^]]*\](\>|\#)[[:space:]]*$ ]] || continue
    if [[ $segment =~ ^[[:space:]]+(([0-9a-f]{2}[[:space:]]+){1,16}) ]]; then
      segment="#   ${BASH_REMATCH[1]}"
    elif [[ $segment =~ \#[[:space:]]+(([0-9a-f]{2}[[:space:]]+){1,16}) ]]; then
      segment="#   ${BASH_REMATCH[1]}"
    fi
    printf "%s\n" "$segment" | tee -a "$LOG"
    if [[ $segment == *"[DEL] Controller"* ]]; then
      note "bridge: Bluetooth controller removed; exiting for restart"; exit 1
    fi
    [[ $segment != *"Advertising object registered"* ]] || registered=1
    if [[ -z $stale_reset_sent &&
          $segment == *"Advertising object registered"* ]]; then
      stale_reset_sent=1
      # A radio link can outlive an earlier GATT process.
      [[ -z $IRIS_DEVICE ]] ||
        printf "disconnect %s\n" "$IRIS_DEVICE" >&"${BLUEZ[1]}"
    fi
    if [[ $segment == *"Notify sock closed"* ]]; then
      printf "pid=%s\nfd=\nlog=%s\n" "$socket_pid" "$LOG" > "$STATE"
    fi
    if [[ $segment == *"Notify sock acquired"* ]]; then
      notify_fd=
      for path in /proc/"$socket_pid"/fd/*; do
        target=$(readlink "$path" 2>/dev/null || true)
        [[ $target == socket:* ]] || continue
        candidate=${path##*/}
        (( candidate > ${notify_fd:-0} )) && notify_fd=$candidate
      done
      printf "pid=%s\nfd=%s\nlog=%s\n" "$socket_pid" "$notify_fd" "$LOG" > "$STATE"
      echo "Iris channel ready: fd=$notify_fd" | tee -a "$LOG"
    fi
  done <<< "$cleaned"
done
