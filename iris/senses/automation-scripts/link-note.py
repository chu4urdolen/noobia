#!/usr/bin/env python3
"""Example local-only Iris automation: report a USB link observation."""
import json
import sys

event = json.load(sys.stdin)
if event.get("source") != "neo.usb" or event.get("kind") != "LINK_DOWN":
    raise SystemExit("unexpected event")
print("Neo observed an ESP USB link loss")
