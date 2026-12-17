"""Seed Iris's interpretable sensory rules using the shared ranker schema."""

from __future__ import annotations

from pathlib import Path
import os
import sys

ROOT = Path(os.environ.get("NOOBIA", "/noobia"))
sys.path.insert(0, str(ROOT / "common" / "autonomy"))

from patterns_build import make_pattern, build_patterns


def rules() -> list[dict]:
    other = "NOOBIA P5 iris_neo log id=iris-" + "f" * 32 + " | Neo service message"
    cases = [
        ("usb-down", "iris_usb", "link_down", "Iris's USB link to Neo went down.", 0),
        ("usb-up", "iris_usb", "link_up", "Iris's USB link to Neo is available.", 0),
        ("neo-journal-error", "iris_neo", "journal_error",
         "Neo could not read Iris's service journal.", 30),
        ("neo-log-alert", "iris_neo", "log_alert",
         "Iris's Neo reported a service warning or error.", 300),
        ("mic-rise", "iris_esp", "mic_rise", "Iris heard a sudden sound.", 5),
        ("mic-loudness-rise", "iris_esp", "mic_loudness_rise", "Iris heard a sudden rise in sound.", 5),
        ("light-change", "iris_esp", "light_change",
         "The light around Iris changed.", 5),
        ("ultrasonic-change", "iris_esp", "ultrasonic_change",
         "Iris noticed a distance change.", 5),
    ]
    output = []
    for pid, sense, event, message, cooldown in cases:
        example = f"NOOBIA P20 {sense} {event} id=iris-{'a' * 32} | observed"
        output.append(make_pattern("iris-" + pid, sense, event, message,
                                   message, [example], [other],
                                   cooldown=cooldown, origin="iris"))
    output.append(make_pattern(
        "iris-dushich-coding-done",
        "dushich",
        "coding.done",
        "{summary}",
        "Dushich finished your coding task.",
        ["NOOBIA P35 dushich coding.done job_id=abc123def456 kind=vm status=done | "
         "Dushich finished your vm task (abc123def456, done): Built breathing.hex."],
        [other],
        cooldown=0,
        origin="iris",
        regex=r"\| (?P<summary>.+)$",
    ))
    ignore = make_pattern("iris-ignore-status-sample", "iris_neo", "status_sample",
                          "Routine status sample", "Routine status sample",
                          [f"NOOBIA P0 iris_neo status_sample id=iris-{'b' * 32} | ok"],
                          [other], to_noob=False, origin="iris")
    ignore["ignore"] = True
    output.append(ignore)
    return output


if __name__ == "__main__":
    output = Path(sys.argv[1]) if len(sys.argv) == 2 else Path(__file__).with_name("patterns.json")
    print(build_patterns(rules(), output_path=output))
