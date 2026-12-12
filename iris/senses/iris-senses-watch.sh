#!/bin/sh
# Root-free Neo supervisor. Cron starts this at boot; flock prevents copies.
exec 9>/home/iris/iris-senses-watch.lock
/usr/bin/flock -n 9 || exit 0
export IRIS_NEO_SENSES_DB=/home/iris/iris-senses.sqlite3
attempts=0
window_start=$(date +%s)
while :; do
    /usr/bin/python3 /home/iris/iris-senses-relay.py collect --journal \
        --socket "${IRIS_NRP_SOCKET:-/var/lib/noobia/iris/nrp.sock}"
    status=$?
    now=$(date +%s)
    if [ $((now - window_start)) -ge 600 ]; then
        attempts=0
        window_start=$now
    fi
    attempts=$((attempts + 1))
    if [ "$attempts" -ge 6 ]; then
        delay=300
        attempts=0
        window_start=$now
    else
        delay=$((10 * (1 << (attempts - 1))))
        [ "$delay" -le 300 ] || delay=300
    fi
    /usr/bin/logger -t iris-senses-watch "collector exited status=$status; retrying in ${delay}s"
    sleep "$delay"
done
