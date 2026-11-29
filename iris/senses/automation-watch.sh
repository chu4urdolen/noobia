#!/bin/sh
# Root-free, single-instance Neo automation supervisor. Local disable stops runs.
set -eu
while :; do
    if [ -e /home/noob/iris-automation-disable ]; then
        sleep 5
        continue
    fi
    python3 /home/noob/iris-automation.py loop || true
    sleep 5
done
