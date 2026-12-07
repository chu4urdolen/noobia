#!/usr/bin/env bash
# Entry script of noobia_wifi_guard.service; the guard itself is the Python file.
exec /usr/bin/python3 -u -B "${NOOBIA:-/noobia}/common/services/noobia_wifi_guard.py"
