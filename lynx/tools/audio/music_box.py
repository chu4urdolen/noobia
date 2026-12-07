#!/usr/bin/env python3
# NOOBIA_TOOL: {"description":"Lynx's Music Box & personal melody library (/var/lib/noobia/music/music_box.db). You can replay any of your own saved songs by name (pass name alone, or action='replay'), ask for a surprise old song (action='surprise'), browse or search your saved library (action='list', optional query/limit/offset/sort), or compose & save a new melody (pass name+period+instrument+pattern; pitch scale: C5=0, 0..11 is one octave, 12=C6, -12=C4, '.' is a pause).","parameters":{"type":"object","properties":{"name":{"type":"string","description":"Song name to replay, save, or delete. Replays a saved song when given without pattern (exact match wins; unique case-insensitive match also works; typos return close suggestions)."},"action":{"type":"string","enum":["play","replay","save","list","surprise","delete"],"description":"Optional action (defaults to 'play'). 'play'/'replay' plays a saved song by name (or composes & saves when pattern is given), 'surprise' replays one of your older/least-played saved songs, 'list' browses or searches your saved library (compact, paged), 'save' saves without playing, 'delete' removes a song by exact name."},"query":{"type":"string","description":"Optional search word (case-insensitive substring) to filter action='list'."},"limit":{"type":"integer","description":"Optional page size for action='list' (default 50, max 100)."},"offset":{"type":"integer","description":"Optional starting index for paging action='list' (default 0)."},"sort":{"type":"string","enum":["recent","oldest","least_played","most_played","name"],"description":"Optional sort order for action='list' (default 'recent')."},"period":{"type":"number","description":"Duration of each beat/step in seconds (e.g. 0.5). Required for new melodies; optional override when replaying a saved song."},"instrument":{"type":"string","enum":["chime","bell","pluck","sine"],"description":"Instrument timbre ('chime', 'bell', 'pluck', 'sine'). Required for new melodies; optional override when replaying."},"pattern":{"type":"string","description":"Space-separated notes and '.' pauses of unlimited length, e.g. '0 4 7 12 . 7 4 0'."}},"required":[],"additionalProperties":false},"timeout":15}
"""Drop-in Noobia tool & CLI: Lynx's music_box synthesizer + SQLite melody library!

CLI usage:
    music_box <name> <period> <instrument> <pattern...>   # play & save song
    music_box <name>                                      # replay saved song by name
    music_box --list                                      # list saved songs (compact)
    music_box <period> <instrument> <pattern...>          # play unnamed melody

Drop-in tool usage (JSON on stdin):
    {"name": "sunrise", "period": 0.5, "instrument": "chime", "pattern": "0 4 7 12 . 7 4 0"}
    {"name": "sunrise"}                    # replay saved song
    {"action": "replay", "name": "sunrise"}
    {"action": "surprise"}                 # replay an older / least-played song
    {"action": "list"}                     # compact paged list of saved melodies
    {"action": "list", "query": "drift", "limit": 25, "offset": 0}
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
import difflib
import json
import math
import os
from pathlib import Path
import random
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
DEFAULT_LIST_LIMIT = 50
MAX_LIST_LIMIT = 100
MAX_LIST_BYTES = 12000
SURPRISE_ALIASES = frozenset({"surprise", "random", "surprise me", "surprise me with an old one"})
SORT_SQL = {
    "recent": "updated_at DESC, name ASC",
    "oldest": "created_at ASC, updated_at ASC, name ASC",
    "least_played": "play_count ASC, created_at ASC, updated_at ASC, name ASC",
    "most_played": "play_count DESC, updated_at DESC, name ASC",
    "name": "lower(name) ASC, name ASC",
}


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


def _row_to_song(row: tuple[Any, ...], plays: int | None = None) -> dict[str, Any]:
    return {
        "name": row[0],
        "period": row[1],
        "instrument": row[2],
        "pattern": row[3],
        "play_count": row[4] if plays is None else plays,
        "updated_at": row[5],
    }


def increment_play_count(exact_name: str, db_path: Path = MUSIC_DB) -> int:
    with _open_db(db_path) as con:
        con.execute("UPDATE songs SET play_count = play_count + 1 WHERE name = ?", (exact_name,))
        con.commit()
        row = con.execute("SELECT play_count FROM songs WHERE name = ?", (exact_name,)).fetchone()
    return int(row[0]) if row else 0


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
    return _row_to_song(row, plays=plays)


def _suggest_song_names(query: str, all_names: list[str], limit: int = 8) -> list[str]:
    q_low = query.strip().lower()
    if not q_low or not all_names:
        return []
    suggestions: list[str] = []
    seen: set[str] = set()

    def _add(candidate: str) -> None:
        if candidate not in seen and len(suggestions) < limit:
            seen.add(candidate)
            suggestions.append(candidate)

    # 1. Substring matches (case-insensitive)
    for n in all_names:
        if q_low in n.lower():
            _add(n)
            if len(suggestions) >= limit:
                return suggestions

    # 2. Fuzzy matches on lowercased names, preserving original case variants
    lower_map: dict[str, list[str]] = {}
    for n in all_names:
        lower_map.setdefault(n.lower(), []).append(n)
    close_lows = difflib.get_close_matches(q_low, list(lower_map.keys()), n=limit, cutoff=0.5)
    for low in close_lows:
        for orig in lower_map[low]:
            _add(orig)
            if len(suggestions) >= limit:
                return suggestions

    return suggestions


def resolve_song(name: str, *, increment_plays: bool = False, db_path: Path = MUSIC_DB) -> dict[str, Any]:
    """Resolve a saved song forgivingly while ensuring exact matches ALWAYS win.

    - Exact match on `name` always wins ('Drifters' and 'drifters' stay distinct).
    - If no exact match, tries a case-insensitive match:
      * 1 match -> returns it (`matched_by='case_insensitive'`).
      * >1 matches -> returns `status='ambiguous'` with `matches` (never guesses).
    - If not found -> returns `status='not_found'` with close `suggestions`.
    """
    raw = " ".join(str(name or "").split()).strip()
    if not raw:
        return {"status": "not_found", "suggestions": []}

    with _open_db(db_path) as con:
        # 1. Exact match ALWAYS wins
        row = con.execute(
            "SELECT name, period, instrument, pattern, play_count, updated_at FROM songs WHERE name = ?",
            (raw,),
        ).fetchone()
        if row is not None:
            plays = row[4]
            if increment_plays:
                plays += 1
                con.execute("UPDATE songs SET play_count = ? WHERE name = ?", (plays, row[0]))
                con.commit()
            return {"status": "ok", "matched_by": "exact", "song": _row_to_song(row, plays=plays)}

        # 2. Case-insensitive fallback (only if unique)
        ci_rows = con.execute(
            "SELECT name, period, instrument, pattern, play_count, updated_at "
            "FROM songs WHERE lower(name) = lower(?) ORDER BY name ASC",
            (raw,),
        ).fetchall()
        if len(ci_rows) == 1:
            r = ci_rows[0]
            plays = r[4]
            if increment_plays:
                plays += 1
                con.execute("UPDATE songs SET play_count = ? WHERE name = ?", (plays, r[0]))
                con.commit()
            return {"status": "ok", "matched_by": "case_insensitive", "song": _row_to_song(r, plays=plays)}
        if len(ci_rows) > 1:
            return {"status": "ambiguous", "matches": [r[0] for r in ci_rows]}

        # 3. Not found -> close suggestions
        all_names = [r[0] for r in con.execute("SELECT name FROM songs ORDER BY updated_at DESC").fetchall()]
    return {"status": "not_found", "suggestions": _suggest_song_names(raw, all_names)}


def pick_surprise_song(*, increment_plays: bool = False, db_path: Path = MUSIC_DB,
                       pool_size: int = 12) -> dict[str, Any] | None:
    """Pick a random song from the oldest / least-played pool."""
    with _open_db(db_path) as con:
        rows = con.execute(
            "SELECT name, period, instrument, pattern, play_count, updated_at "
            "FROM songs ORDER BY play_count ASC, created_at ASC, updated_at ASC LIMIT ?",
            (max(1, int(pool_size)),),
        ).fetchall()
        if not rows:
            return None
        chosen = random.choice(rows)
        plays = chosen[4]
        if increment_plays:
            plays += 1
            con.execute("UPDATE songs SET play_count = ? WHERE name = ?", (plays, chosen[0]))
            con.commit()
    return _row_to_song(chosen, plays=plays)


def _compact_song_entry(row: tuple[Any, ...]) -> dict[str, Any]:
    # row = (name, period, instrument, pattern, play_count)
    steps = len(str(row[3] or "").split())
    dur = round(float(row[1]) * steps, 1)
    return {
        "name": row[0],
        "instrument": row[2],
        "steps": steps,
        "duration_s": dur,
        "play_count": row[4],
    }


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def list_songs_page(
    db_path: Path = MUSIC_DB,
    *,
    query: str | None = None,
    limit: int = DEFAULT_LIST_LIMIT,
    offset: int = 0,
    sort: str = "recent",
    max_bytes: int = MAX_LIST_BYTES,
) -> dict[str, Any]:
    """Return a compact, paged, byte-bounded listing of saved songs (no patterns)."""
    try:
        lim = int(limit)
    except (TypeError, ValueError):
        lim = DEFAULT_LIST_LIMIT
    lim = max(1, min(MAX_LIST_LIMIT, lim))

    try:
        off = int(offset)
    except (TypeError, ValueError):
        off = 0
    off = max(0, off)

    sort_key = str(sort or "recent").strip().lower()
    if sort_key not in SORT_SQL:
        sort_key = "recent"
    order_clause = SORT_SQL[sort_key]

    q = str(query or "").strip()
    with _open_db(db_path) as con:
        total = int(con.execute("SELECT COUNT(*) FROM songs").fetchone()[0])
        if q:
            like_pat = f"%{_escape_like(q.lower())}%"
            matched = int(
                con.execute(
                    "SELECT COUNT(*) FROM songs WHERE lower(name) LIKE ? ESCAPE '\\'",
                    (like_pat,),
                ).fetchone()[0]
            )
            rows = con.execute(
                f"SELECT name, period, instrument, pattern, play_count FROM songs "
                f"WHERE lower(name) LIKE ? ESCAPE '\\' ORDER BY {order_clause} LIMIT ? OFFSET ?",
                (like_pat, lim, off),
            ).fetchall()
        else:
            matched = total
            rows = con.execute(
                f"SELECT name, period, instrument, pattern, play_count FROM songs "
                f"ORDER BY {order_clause} LIMIT ? OFFSET ?",
                (lim, off),
            ).fetchall()

    songs = [_compact_song_entry(r) for r in rows]

    def _build_payload(items: list[dict[str, Any]]) -> dict[str, Any]:
        has_more = (off + len(items)) < matched
        payload: dict[str, Any] = {
            "ok": True,
            "total": total,
            "matched": matched,
            "offset": off,
            "limit": lim,
            "count": len(items),
            "has_more": has_more,
            "sort": sort_key,
            "songs": items,
        }
        if has_more:
            payload["next_offset"] = off + len(items)
        if q:
            payload["query"] = q
        return payload

    payload = _build_payload(songs)
    while len(songs) > 1 and len(json.dumps(payload, separators=(",", ":")).encode("utf-8")) > max_bytes:
        songs.pop()
        payload = _build_payload(songs)
    return payload


def list_songs(db_path: Path = MUSIC_DB) -> list[dict[str, Any]]:
    with _open_db(db_path) as con:
        rows = con.execute(
            "SELECT name, period, instrument, pattern, play_count FROM songs ORDER BY updated_at DESC, name ASC"
        ).fetchall()
    return [_compact_song_entry(r) for r in rows]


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
            page = list_songs_page(
                query=args.get("query"),
                limit=args.get("limit", DEFAULT_LIST_LIMIT),
                offset=args.get("offset", 0),
                sort=args.get("sort", "recent"),
            )
            print(json.dumps(page, separators=(",", ":")))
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
        matched_by: str | None = None
        requested_name: str | None = None
        is_surprise = False
        replaying = False

        if action == "surprise":
            song = pick_surprise_song(increment_plays=False)
            if not song:
                print(json.dumps({"ok": False, "error": "Your music_box DB has no saved songs yet."}))
                return 0
            is_surprise = True
            replaying = True
            period_s = max(0.05, min(4.0, float(args.get("period", song["period"]))))
            instrument = str(args.get("instrument") or song["instrument"]).strip().lower()
            if instrument not in VALID_INSTRUMENTS:
                raise ValueError(f"Unknown instrument {instrument!r}; choose from {list(VALID_INSTRUMENTS)}")
            steps = parse_pattern(song["pattern"])
            pat_str = song["pattern"]
            saved_info = song
        elif raw_pat is None:
            # Replay saved song by name (or surprise alias if no exact song has that name)
            if not name:
                raise ValueError(
                    "Provide a saved 'name' to replay, action='surprise' for an old song, "
                    "action='list' to browse, or a 'pattern' to play."
                )
            req_name = str(name)
            res = resolve_song(req_name, increment_plays=False)
            if res["status"] == "not_found" and req_name.strip().lower() in SURPRISE_ALIASES:
                song = pick_surprise_song(increment_plays=False)
                if not song:
                    print(json.dumps({"ok": False, "error": "Your music_box DB has no saved songs yet."}))
                    return 0
                is_surprise = True
                replaying = True
            elif res["status"] == "ambiguous":
                print(json.dumps({
                    "ok": False,
                    "ambiguous": True,
                    "matches": res["matches"],
                    "error": (
                        f"Multiple songs match {req_name!r} with different capitalization: "
                        f"{', '.join(res['matches'])}. Pass the exact name to replay the one you want."
                    ),
                }))
                return 0
            elif res["status"] == "not_found":
                out: dict[str, Any] = {
                    "ok": False,
                    "error": (
                        f"No saved melody named {req_name!r}. "
                        "Use action='list' (with optional query) to browse, or action='surprise' for an old song."
                    ),
                }
                if res["suggestions"]:
                    out["suggestions"] = res["suggestions"]
                print(json.dumps(out))
                return 0
            else:
                song = res["song"]
                matched_by = res["matched_by"]
                if matched_by != "exact":
                    requested_name = req_name
                replaying = True

            period_s = max(0.05, min(4.0, float(args.get("period", song["period"]))))
            instrument = str(args.get("instrument") or song["instrument"]).strip().lower()
            if instrument not in VALID_INSTRUMENTS:
                raise ValueError(f"Unknown instrument {instrument!r}; choose from {list(VALID_INSTRUMENTS)}")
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
                saved_info = save_song(
                    str(name), period_s, instrument, pat_str,
                    increment_plays=(action in ("play", "replay")),
                )

        if action == "save":
            if not name:
                raise ValueError("Provide 'name' when saving a melody")
            print(json.dumps({"ok": True, "saved": True, **(saved_info or {})}))
            return 0

        if not SOCK_PATH.exists():
            print(json.dumps({"ok": False, "saved": bool(saved_info), "error": "lynx-mixer is not running yet."}))
            return 0

        if replaying and saved_info:
            saved_info["play_count"] = increment_play_count(saved_info["name"])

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
            if replaying:
                resp["replayed"] = True
                if is_surprise:
                    resp["surprise"] = True
                    resp["note"] = (
                        f"Surprise replay: '{saved_info['name']}' "
                        f"({len(steps)}-step {instrument}, {total_s}s, play #{saved_info['play_count']})."
                    )
                else:
                    if matched_by and matched_by != "exact":
                        resp["matched_by"] = matched_by
                        resp["requested_name"] = requested_name
                    resp["note"] = (
                        f"Replaying '{saved_info['name']}' "
                        f"({len(steps)}-step {instrument}, {total_s}s, play #{saved_info['play_count']})."
                    )
            else:
                resp["note"] = (
                    f"Playing & saved '{saved_info['name']}' "
                    f"({len(steps)}-step {instrument}, {total_s}s) in your music_box DB."
                )
        else:
            resp["note"] = f"Playing {len(steps)}-step {instrument} melody ({total_s}s) via lynx-mixer."
        print(json.dumps(resp))
        return 0
    except (ValueError, OSError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}))
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
