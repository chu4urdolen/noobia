"""Convert durable Iris relay envelopes to shared Noobia sense lines.

This is a pure conversion step. The original row remains in the relay database.
The event ID stays in the line so later windows can correlate observations.
"""

from __future__ import annotations

import re

from sense import format_line


def sense_line(row: dict) -> str:
    kind = str(row["kind"])
    source = str(row["source"])
    event_id = str(row["id"])
    if not re.fullmatch(r"iris-[0-9a-f]{32}", event_id):
        raise ValueError("invalid Iris event ID")
    if source == "neo.usb":
        sense = "iris_usb"
    elif source == "iris.esp32":
        sense = "iris_esp"
    elif source == "iris.action":
        sense = "iris_action"
    elif source.startswith("neo."):
        sense = "iris_neo"
    else:
        raise ValueError("unrecognized Iris source")
    event = re.sub(r"[^a-z0-9_.]", "_", kind.lower())[:48]
    raw = " ".join(str(row["raw"]).split())
    if kind == "LOG":
        event = "log_alert" if re.search(r"\b(error|failed|failure|warning|critical)\b", raw, re.I) else "status_sample"
    if not event or not re.fullmatch(r"[a-z0-9_.]{1,48}", event):
        raise ValueError("invalid Iris event kind")
    priority = {"LINK_DOWN": 40, "LINK_UP": 10, "OVERSIZE": 35,
                "JOURNAL_ERROR": 30, "LOG": 20 if event == "log_alert" else 0}.get(kind, 20)
    fields = {"id": event_id}
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", str(row.get("utc", ""))):
        fields["utc"] = str(row["utc"])
    return format_line(priority, sense, event, fields, raw)
