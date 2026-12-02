#!/usr/bin/env python3
# NOOBIA_TOOL: {"description":"Lynx's Music Box & personal melody library! Compose, play, and save melodies in your own music DB (/var/lib/noobia/music/music_box.db). Pitch scale: C5=0, 0..11 is one octave, 12=C6, -12=C4, '.' is a pause. Unlimited pattern length. Pass name+period+instrument+pattern to play & save; pass just name to replay a saved song; or action='list'/'delete'.","parameters":{"type":"object","properties":{"name":{"type":"string","description":"Name of the melody (first arg). Saves/updates when period+instrument+pattern are given, or replays a saved melody when given alone."},"action":{"type":"string","enum":["play","save","list","delete"],"description":"Optional action (defaults to 'play'). 'play' plays (and saves if pattern given), 'save' saves without playing, 'list' lists all saved songs, 'delete' removes a song by name."},"period":{"type":"number","description":"Duration of each beat/step in seconds (e.g. 0.5). Required for new melodies; optional when replaying a saved song by name."},"instrument":{"type":"string","enum":["chime","bell","pluck","sine"],"description":"Instrument timbre ('chime', 'bell', 'pluck', 'sine'). Required for new melodies; optional when replaying by name."},"pattern":{"type":"string","description":"Space-separated notes and '.' pauses of unlimited length, e.g. '0 4 7 12 . 7 4 0'."}},"required":[],"additionalProperties":false},"timeout":15}
"""Drop-in Noobia tool & CLI: Lynx's music_box synthesizer + SQLite melody library!

CLI usage:
    music_box <name> <period> <instrument> <pattern...>   # play & save song
    music_box <name>                                      # replay saved song by name
    music_box --list                                      # list saved songs
    music_box <period> <instrument> <pattern...>          # play unnamed melody

Drop-in tool usage (JSON on stdin):
    {"name": "sunrise", "period": 0.5, "instrument": "chime", "pattern": "0 4 7 12 . 7 4 0"}
    {"name": "sunrise"}                    # replay saved song
    {"action": "list"}                     # list all saved melodies
    {"action": "delete", "name": "sunrise"}

Pitch convention (exact):
    0   = C5 (523.2511 Hz)
    1   = C#5 ... 11 = B5
    12  = C6 (1046.5023 Hz)
    -12 = C4 (261.6256 Hz)
    .   = pause for one period
"""

from __future__ import annotations

from array import array
import json
import math
import os
from pathlib import Path
import re
import socket
import sqlite3
import subprocess
import sys
import time
from typing import Any, Iterable

SOCK_PATH = Path(os.environ.get("LYNX_MIXER_SOCK", "/run/lynx/audio_mixer.sock"))
MUSIC_DB = Path(os.environ.get("LYNX_MUSIC_DB", "/var/lib/noobia/music/music_box.db"))
SAMPLE_RATE = 48000
C5_HZ = 523.2511306011972
VOLUME = 0.14
VALID_INSTRUMENTS = ("chime", "bell", "pluck", "sine")
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _().-]{0,63}$")


def _open_db(db_path: Path = MUSIC_DB) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(db_path))
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS songs (
            name TEXT PRIMARY KEY,
            period REAL NOT NULL,
            instrument TEXT NOT NULL,
            pattern TEXT NOT NULL,
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL,
            play_count INTEGER NOT NULL DEFAULT 0
        )
        """
    )
    con.commit()
    return con


def clean_song_name(name: str) -> str:
    s = " ".join(str(name or "").split()).strip()
    if not s or not NAME_RE.match(s):
        raise ValueError(f"Invalid song name {name!r} (use 1..64 letters, digits, spaces, _, -, .)")
    return s


def save_song(name: str, period: float, instrument: str, pattern_str: str,
              *, increment_plays: bool = False, db_path: Path = MUSIC_DB) -> dict[str, Any]:
    """Save a melody without EVER overwriting a different existing composition.

    - If `name` already exists with the exact same (period, instrument, pattern),
      increments play_count and returns it.
    - If `name` already exists with different music, saves the new composition under
      a unique versioned name (`<name> (2)`, `<name> (3)`, ...) so nothing is ever lost.
    """
    base_name = clean_song_name(name)
    now = round(time.time(), 2)
    with _open_db(db_path) as con:
        cname = base_name
        existing = con.execute(
            "SELECT period, instrument, pattern, created_at, play_count FROM songs WHERE name = ?",
            (cname,),
        ).fetchone()
        if existing is not None:
            same = (
                abs(float(existing[0]) - float(period)) < 1e-6
                and existing[1] == instrument
                and existing[2] == pattern_str
            )
            if same:
                plays = existing[4] + (1 if increment_plays else 0)
                con.execute(
                    "UPDATE songs SET updated_at = ?, play_count = ? WHERE name = ?",
                    (now, plays, cname),
                )
                con.commit()
                return {
                    "name": cname, "period": period, "instrument": instrument,
                    "pattern": pattern_str, "play_count": plays,
                }
            # Different music under an existing name -> pick next free versioned name
            n = 2
            while True:
                cand = f"{base_name[:56]} ({n})"
                if not con.execute("SELECT 1 FROM songs WHERE name = ?", (cand,)).fetchone():
                    cname = cand
                    break
                n += 1

        plays = 1 if increment_plays else 0
        con.execute(
            """
            INSERT INTO songs (name, period, instrument, pattern, created_at, updated_at, play_count)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (cname, period, instrument, pattern_str, now, now, plays),
        )
        con.commit()
    return {"name": cname, "period": period, "instrument": instrument, "pattern": pattern_str, "play_count": plays}


def load_song(name: str, *, increment_plays: bool = False, db_path: Path = MUSIC_DB) -> dict[str, Any] | None:
    cname = clean_song_name(name)
    with _open_db(db_path) as con:
        row = con.execute(
            "SELECT name, period, instrument, pattern, play_count, updated_at FROM songs WHERE name = ?",
            (cname,),
        ).fetchone()
        if not row:
            return None
        plays = row[4]
        if increment_plays:
            plays += 1
            con.execute("UPDATE songs SET play_count = ? WHERE name = ?", (plays, cname))
            con.commit()
    return {
        "name": row[0],
        "period": row[1],
        "instrument": row[2],
        "pattern": row[3],
        "play_count": plays,
        "updated_at": row[5],
    }


def list_songs(db_path: Path = MUSIC_DB) -> list[dict[str, Any]]:
    with _open_db(db_path) as con:
        rows = con.execute(
            "SELECT name, period, instrument, pattern, play_count, updated_at FROM songs ORDER BY updated_at DESC"
        ).fetchall()
    return [
        {
            "name": r[0],
            "period": r[1],
            "instrument": r[2],
            "pattern": r[3],
            "play_count": r[4],
            "updated_at": r[5],
        }
        for r in rows
    ]


def delete_song(name: str, db_path: Path = MUSIC_DB) -> bool:
    cname = clean_song_name(name)
    with _open_db(db_path) as con:
        cur = con.execute("DELETE FROM songs WHERE name = ?", (cname,))
        con.commit()
        return cur.rowcount > 0


def semitone_to_hz(semitone: int) -> float:
    """Convert semitone offset from C5 (0=C5, 12=C6, -12=C4) to Hz."""
    clamped = max(-36, min(36, int(semitone)))
    return C5_HZ * (2.0 ** (clamped / 12.0))


def parse_pattern(pattern: str | list) -> list[int | None]:
    """Parse unlimited pattern into a list of semitone ints or None ('.' pause)."""
    if isinstance(pattern, list):
        tokens = [str(t).strip() for t in pattern]
    else:
        tokens = str(pattern or "").replace(",", " ").split()
    out: list[int | None] = []
    for tok in tokens:
        if not tok:
            continue
        if tok in (".", "-", "_", "rest", "pause"):
            out.append(None)
        else:
            try:
                out.append(int(tok))
            except ValueError:
                raise ValueError(f"Invalid note token {tok!r}: use integer semitones (C5=0) or '.' for pause")
    if not out:
        raise ValueError("Pattern must contain at least one note or '.' pause")
    return out


def render_step_pcm(semitone: int | None, period_s: float, instrument: str = "chime") -> bytes:
    """Render one beat/step as 48 kHz S16_LE stereo PCM."""
    n_frames = max(1, int(round(period_s * SAMPLE_RATE)))
    if semitone is None:
        return b"\x00" * (n_frames * 4)

    freq = semitone_to_hz(semitone)
    two_pi_f = 2.0 * math.pi * freq
    attack_frames = max(1, int(0.006 * SAMPLE_RATE))
    inst = instrument if instrument in VALID_INSTRUMENTS else "chime"
    decay = {"chime": 5.5, "bell": 3.5, "pluck": 9.0, "sine": 2.5}[inst]
    scale = int(32767 * VOLUME)

    out = array("h", [0]) * (n_frames * 2)
    for i in range(n_frames):
        t = i / SAMPLE_RATE
        env = (i / attack_frames) if i < attack_frames else math.exp(-decay * t)
        rem = n_frames - 1 - i
        if rem < 240:
            env *= rem / 240.0

        ph = two_pi_f * t
        if inst == "chime":
            val = (
                0.65 * math.sin(ph)
                + 0.24 * math.sin(2.0 * ph) * math.exp(-3.0 * t)
                + 0.11 * math.sin(2.756 * ph) * math.exp(-8.0 * t)
            )
        elif inst == "bell":
            val = (
                0.55 * math.sin(ph)
                + 0.25 * math.sin(2.0 * ph)
                + 0.15 * math.sin(3.0 * ph) * math.exp(-4.0 * t)
                + 0.05 * math.sin(4.2 * ph) * math.exp(-9.0 * t)
            )
        elif inst == "pluck":
            val = (
                0.60 * math.sin(ph)
                + 0.25 * math.sin(2.0 * ph) * math.exp(-6.0 * t)
                + 0.15 * math.sin(3.0 * ph) * math.exp(-12.0 * t)
            )
        else:
            val = math.sin(ph)

        sample = int(max(-32767, min(32767, val * env * scale)))
        out[i * 2] = sample
        out[i * 2 + 1] = sample
    return out.tobytes()


def stream_melody(steps: Iterable[int | None], period_s: float, instrument: str,
                  sock_path: Path = SOCK_PATH) -> None:
    """Stream unlimited melody chunk-by-chunk into lynx-mixer (O(1) memory)."""
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(30.0)
    s.connect(str(sock_path))
    try:
        for step in steps:
            pcm = render_step_pcm(step, period_s, instrument)
            s.sendall(pcm)
            time.sleep(max(0.0, period_s * 0.85))
        s.shutdown(socket.SHUT_WR)
    finally:
        s.close()


def _play_background(period_s: float, instrument: str, tokens: list[str]) -> None:
    subprocess.Popen(
        [sys.executable, str(Path(__file__).resolve()), "--play-now", str(period_s), instrument, *tokens],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
        close_fds=True,
    )


def _is_float(tok: str) -> bool:
    try:
        float(tok)
        return True
    except ValueError:
        return False


def main() -> int:
    # Internal detached player mode
    if len(sys.argv) >= 4 and sys.argv[1] == "--play-now":
        period_s = max(0.05, min(4.0, float(sys.argv[2])))
        instrument = sys.argv[3].strip().lower()
        steps = parse_pattern(sys.argv[4:])
        stream_melody(steps, period_s, instrument)
        return 0

    # CLI mode:
    #   music_box --list
    #   music_box <name>
    #   music_box <name> <period> <instrument> <pattern...>
    #   music_box <period> <instrument> <pattern...>   (backward-compatible unnamed)
    if len(sys.argv) >= 2:
        try:
            if sys.argv[1] in ("--list", "-l", "list") and len(sys.argv) == 2:
                print(json.dumps({"ok": True, "songs": list_songs()}))
                return 0
            if len(sys.argv) == 2:
                song = load_song(sys.argv[1], increment_plays=True)
                if not song:
                    print(json.dumps({"ok": False, "error": f"Song {sys.argv[1]!r} not found in music_box DB"}))
                    return 1
                steps = parse_pattern(song["pattern"])
                if not SOCK_PATH.exists():
                    print(json.dumps({"ok": False, "error": f"lynx-mixer socket not found at {SOCK_PATH}"}))
                    return 1
                stream_melody(steps, song["period"], song["instrument"])
                print(json.dumps({"ok": True, **song, "steps": len(steps)}))
                return 0
            if len(sys.argv) >= 5 and not _is_float(sys.argv[1]) and _is_float(sys.argv[2]):
                name = clean_song_name(sys.argv[1])
                period_s = max(0.05, min(4.0, float(sys.argv[2])))
                instrument = sys.argv[3].strip().lower()
                if instrument not in VALID_INSTRUMENTS:
                    raise ValueError(f"Unknown instrument {instrument!r}")
                steps = parse_pattern(sys.argv[4:])
                pat_str = " ".join("." if st is None else str(st) for st in steps)
                saved = save_song(name, period_s, instrument, pat_str, increment_plays=True)
                if not SOCK_PATH.exists():
                    print(json.dumps({"ok": False, "saved": saved, "error": f"lynx-mixer socket not found at {SOCK_PATH}"}))
                    return 1
                stream_melody(steps, period_s, instrument)
                print(json.dumps({"ok": True, **saved, "steps": len(steps)}))
                return 0
            if len(sys.argv) >= 4 and _is_float(sys.argv[1]):
                period_s = max(0.05, min(4.0, float(sys.argv[1])))
                instrument = sys.argv[2].strip().lower()
                steps = parse_pattern(sys.argv[3:])
                if not SOCK_PATH.exists():
                    print(json.dumps({"ok": False, "error": f"lynx-mixer socket not found at {SOCK_PATH}"}))
                    return 1
                stream_melody(steps, period_s, instrument)
                print(json.dumps({"ok": True, "instrument": instrument, "period": period_s, "steps": len(steps)}))
                return 0
            raise ValueError("Usage: music_box <name> [<period> <instrument> <pattern...>] | music_box --list")
        except (ValueError, OSError) as exc:
            print(json.dumps({"ok": False, "error": str(exc)}))
            return 1

    # Drop-in Noobia tool mode (JSON on stdin)
    try:
        args = json.loads(sys.stdin.read(65536) or "{}")
    except (OSError, ValueError):
        args = {}
    try:
        action = str(args.get("action") or "play").strip().lower()
        if action == "list":
            songs = list_songs()
            print(json.dumps({"ok": True, "count": len(songs), "songs": songs}))
            return 0
        if action == "delete":
            name = args.get("name")
            if not name:
                raise ValueError("Provide 'name' to delete a song")
            deleted = delete_song(str(name))
            print(json.dumps({"ok": deleted, "name": name, "deleted": deleted}))
            return 0

        name = args.get("name")
        raw_pat = args.get("pattern")
        if raw_pat is None:
            # Replay saved song by name
            if not name:
                raise ValueError("Provide either a saved 'name' or a 'pattern' to play")
            song = load_song(str(name), increment_plays=(action == "play"))
            if not song:
                raise ValueError(f"No saved melody named {name!r}. Use action='list' to see your library.")
            period_s = max(0.05, min(4.0, float(args.get("period", song["period"]))))
            instrument = str(args.get("instrument") or song["instrument"]).strip().lower()
            steps = parse_pattern(song["pattern"])
            pat_str = song["pattern"]
            saved_info = song
        else:
            period_s = max(0.05, min(4.0, float(args.get("period", 0.5))))
            instrument = str(args.get("instrument") or "chime").strip().lower()
            if instrument not in VALID_INSTRUMENTS:
                raise ValueError(f"Unknown instrument {instrument!r}; choose from {list(VALID_INSTRUMENTS)}")
            steps = parse_pattern(raw_pat)
            pat_str = " ".join("." if st is None else str(st) for st in steps)
            saved_info = None
            if name:
                saved_info = save_song(str(name), period_s, instrument, pat_str, increment_plays=(action == "play"))

        if action == "save":
            if not name:
                raise ValueError("Provide 'name' when saving a melody")
            print(json.dumps({"ok": True, "saved": True, **(saved_info or {})}))
            return 0

        if not SOCK_PATH.exists():
            print(json.dumps({"ok": False, "saved": bool(saved_info), "error": "lynx-mixer is not running yet."}))
            return 0
        tokens = ["." if st is None else str(st) for st in steps]
        total_s = round(period_s * len(steps), 2)
        _play_background(period_s, instrument, tokens)
        resp: dict[str, Any] = {
            "ok": True,
            "playing": True,
            "instrument": instrument,
            "period_s": period_s,
            "steps": len(steps),
            "duration_s": total_s,
        }
        if saved_info:
            resp["name"] = saved_info["name"]
            resp["saved"] = True
            resp["play_count"] = saved_info["play_count"]
            resp["note"] = f"Playing & saved '{saved_info['name']}' ({len(steps)}-step {instrument}, {total_s}s) in your music_box DB."
        else:
            resp["note"] = f"Playing {len(steps)}-step {instrument} melody ({total_s}s) via lynx-mixer."
        print(json.dumps(resp))
        return 0
    except (ValueError, OSError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}))
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
