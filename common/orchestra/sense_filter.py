#!/usr/bin/env python3
"""Device-side sense filter for choreography loans (common/orchestra/sense_filter.py).

Runs ON the inhabitant's own device (Lynx's phone, Iris's NanoPi) BEFORE any
sensory line ever leaves the device:
1. If the device-local DeviceLoan is inactive, expired, or stopped -> returns None.
2. Only senses explicitly named in loan.allowed_senses may pass; everything else
   (such as camera when not named) is dropped on the device.
3. Wi-Fi and BLE lines are reduced strictly to counts and signal/nearness
   numbers: neighbour SSIDs, BSSIDs, MAC addresses, IPs, and names are stripped
   (and lines without safe count/signal metrics are dropped).
4. Sound / microphone lines are reduced strictly to numeric level/dB readings:
   speech transcripts or spoken words never leave the device.
5. File paths (images, audio) and control characters are stripped; output is a
   short single-line text summary tagged with the loan's memory_mode
   ('in_the_moment' or 'may_remember').
"""
from __future__ import annotations

import re

from choreography import DeviceLoan

MAX_SUMMARY_CHARS = 240

_MAC_RE = re.compile(r'\b(?:[0-9a-fA-F]{2}[:-]){5}[0-9a-fA-F]{2}\b')
_IP_RE = re.compile(r'\b(?:\d{1,3}\.){3}\d{1,3}\b')
_PATH_RE = re.compile(r'(?:/[\w.\-]+){2,}')
_CTRL_RE = re.compile(r'[\x00-\x1f\x7f]+')

# Safe numeric key=value tokens for Wi-Fi / BLE (counts and signal/nearness only)
_RADIO_SAFE_RE = re.compile(
    r'\b(count|aps|networks|devices|seen|total|near|close|strongest|rssi|dbm|signal|delta|changed|added|removed)'
    r'\s*[=:]\s*(-?\d+(?:\.\d+)?(?:dBm|dbm)?)',
    re.IGNORECASE,
)

# Safe numeric key=value tokens for sound / microphone level (never words)
_SOUND_SAFE_RE = re.compile(
    r'\b(level|db|dbfs|rms|peak|loudness|noise|ambient|quiet|floor)'
    r'\s*[=:]\s*(-?\d+(?:\.\d+)?(?:dB|db|dBFS|dbfs|%)?)',
    re.IGNORECASE,
)

_SPEECH_FORBIDDEN_RE = re.compile(
    r'\b(text|words|transcript|said|speech|utterance|phrase)\s*[=:]',
    re.IGNORECASE,
)


def scrub_line(sense_name: str, raw_line: str) -> str | None:
    """Scrub a single sensory line on the device. Returns clean text or None to drop."""
    if not isinstance(raw_line, str):
        return None
    sense = sense_name.strip().lower()
    cleaned = _CTRL_RE.sub(' ', raw_line).strip()
    if not cleaned:
        return None

    # Never leak local media/file paths or raw identifiers
    if _PATH_RE.search(cleaned):
        cleaned = _PATH_RE.sub('[path-omitted]', cleaned)

    if sense in ('wifi', 'wi-fi', 'ble', 'bluetooth', 'radio'):
        # Neighbours were not asked: keep ONLY counts and signal/nearness numbers
        stripped = _MAC_RE.sub('', _IP_RE.sub('', cleaned))
        pairs = [f'{m.group(1).lower()}={m.group(2)}' for m in _RADIO_SAFE_RE.finditer(stripped)]
        if not pairs:
            return None
        return ' '.join(pairs)[:MAX_SUMMARY_CHARS]

    if sense in ('sound', 'mic', 'microphone', 'audio'):
        # Quiet level reading only, never spoken words
        if _SPEECH_FORBIDDEN_RE.search(cleaned) or '"' in cleaned or "'" in cleaned:
            # Extract numeric level tokens only if present; drop all words
            pairs = [f'{m.group(1).lower()}={m.group(2)}' for m in _SOUND_SAFE_RE.finditer(cleaned)]
            return ' '.join(pairs)[:MAX_SUMMARY_CHARS] if pairs else None
        pairs = [f'{m.group(1).lower()}={m.group(2)}' for m in _SOUND_SAFE_RE.finditer(cleaned)]
        if not pairs:
            return None
        return ' '.join(pairs)[:MAX_SUMMARY_CHARS]

    # Other named physical senses (light, motion, proximity, compass, climate, distance)
    cleaned = _MAC_RE.sub('[redacted]', _IP_RE.sub('[redacted]', cleaned))
    cleaned = ' '.join(cleaned.split())
    return cleaned[:MAX_SUMMARY_CHARS] if cleaned else None


def filter_event(loan: DeviceLoan, sense_name: str, raw_line: str) -> dict | None:
    """Device-side gate + scrubber. Returns a filtered event dict or None (held back)."""
    st = loan.status()
    if not st['active']:
        return None
    sense = sense_name.strip().lower()
    allowed = {s.strip().lower() for s in st['allowed_senses']}
    if sense not in allowed:
        return None
    summary = scrub_line(sense, raw_line)
    if not summary:
        return None
    return {
        'inhabitant': loan.inhabitant,
        'sense': sense,
        'summary': summary,
        'memory_mode': st.get('memory_mode', 'in_the_moment'),
        'created_at': float(loan.clock()),
    }
