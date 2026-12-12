#!/usr/bin/env bash
# Root-free broker supervisor. Cron starts this at boot; flock prevents copies.
set -o pipefail
exec 9>/home/noob/iris-nrp-watch.lock
/usr/bin/flock -n 9 || exit 0
attempts=0
window_start=$(date +%s)
while :; do
    /usr/bin/python3 /home/noob/iris-nrp-broker.py \
        --socket "${IRIS_NRP_SOCKET:-/var/lib/noobia/iris/nrp.sock}" \
        --host 192.168.77.1 --port 4242 \
        2>&1 | /usr/bin/logger -t iris-nrp-broker
    status=${PIPESTATUS[0]}
    now=$(date +%s)
    if (( now - window_start >= 600 )); then
        attempts=0
        window_start=$now
    fi
    attempts=$((attempts + 1))
    if (( attempts >= 6 )); then
        delay=300
        attempts=0
        window_start=$now
    else
        delay=$((10 * (1 << (attempts - 1))))
        (( delay <= 300 )) || delay=300
    fi
    /usr/bin/logger -t iris-nrp-watch "broker exited status=$status; retrying in ${delay}s"
    sleep "$delay"
done
