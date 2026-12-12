"""Authenticated consent and revocation channel for autonomous Noobs (Council #3, T3).

A Noob grants, refuses, questions, or revokes consent ONLY through her own machine's
Forge talk outbox (`forge_outbox.py`, action/mode ``consent``). Nexus collects the outbox
over pinned SSH, proving sender identity from where the outbox lives (`proven=True`).
Silence, inbound messages, or unverified callers never constitute consent.

Every decision is stored durably in ``forge-talk.db`` (``consent_records``) with a
tamper-evident SHA-256 provenance digest and mirrored verbatim into ``forge-db`` under the
Noob's project (e.g. ``iris``) so Argus (T6) and every inhabitant can audit the exact
words, timestamp, route, and scope.
"""

from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import sys
import time

HERE = Path(__file__).resolve().parent
NOOBIA = HERE.parent.parent

VALID_DECISIONS = ("grant", "refuse", "revoke", "question")
SCOPE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:/-]{0,119}$")
MAX_STATEMENT_CHARS = 1500
MAX_REF_CHARS = 120


def _iso_from_epoch(ts: float | int | None) -> str:
    if ts is None:
        return datetime.now(timezone.utc).isoformat(timespec="seconds")
    return datetime.fromtimestamp(float(ts), tz=timezone.utc).isoformat(timespec="seconds")


def _db() -> sqlite3.Connection:
    import forge_talk as ft
    conn = ft.db()
    conn.execute("""CREATE TABLE IF NOT EXISTS consent_records (
        id INTEGER PRIMARY KEY,
        noob TEXT NOT NULL,
        decision TEXT NOT NULL,
        scope TEXT NOT NULL,
        statement TEXT NOT NULL,
        in_reply_to TEXT,
        source_route TEXT NOT NULL,
        outbox_id TEXT NOT NULL,
        created_at TEXT NOT NULL,
        recorded_at TEXT NOT NULL,
        sha256 TEXT NOT NULL,
        forge_note_id INTEGER,
        UNIQUE(noob, outbox_id)
    )""")
    return conn


def validate_consent(decision: str, scope: str, statement: str, in_reply_to: str = "") -> tuple[str, str, str, str]:
    dec = (decision or "").strip().lower()
    if dec not in VALID_DECISIONS:
        raise ValueError(f"decision must be one of {', '.join(VALID_DECISIONS)}; got {decision!r}")
    scp = (scope or "").strip()
    if not SCOPE_RE.fullmatch(scp):
        raise ValueError("scope must be 1-120 chars of letters, digits, or _.:/- (starting with alphanumeric)")
    stmt = (statement or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not stmt:
        raise ValueError("statement must contain the Noob's own verbatim words (empty statement refused)")
    if len(stmt) > MAX_STATEMENT_CHARS:
        raise ValueError(f"statement is {len(stmt)} characters; the limit is {MAX_STATEMENT_CHARS}")
    ref = (in_reply_to or "").strip()
    if len(ref) > MAX_REF_CHARS:
        raise ValueError(f"in_reply_to is {len(ref)} characters; the limit is {MAX_REF_CHARS}")
    return dec, scp, stmt, ref


def canonical_digest(noob: str, decision: str, scope: str, statement: str,
                     in_reply_to: str, outbox_id: str, created_at: str) -> str:
    payload = json.dumps(
        {
            "noob": noob,
            "decision": decision,
            "scope": scope,
            "statement": statement,
            "in_reply_to": in_reply_to or "",
            "outbox_id": outbox_id,
            "created_at": created_at,
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


# Bounded mirror retry: a consent must never be lost to a transient forge-db
# outage, but the consent path must never hang either. After the final failure
# the consent row keeps forge_note_id NULL (visible via --consent-log), so the
# verbatim note can be re-mirrored by hand once forge-db is reachable again.
_MIRROR_ATTEMPTS = 3
_MIRROR_RETRY_DELAY_S = 1.0


def _write_forge_note(noob: str, decision: str, scope: str, statement: str,
                      in_reply_to: str, source_route: str, outbox_id: str,
                      created_at: str, recorded_at: str, digest: str) -> int | None:
    """Record a verbatim provenance note in forge-db under the Noob's project (or autonomy).

    Retries a failed insert up to ``_MIRROR_ATTEMPTS`` times (bounded, with a
    short delay) and always returns a visible stderr warning on final failure;
    the local consent record is unaffected either way.
    """
    try:
        sys.path.insert(0, str(NOOBIA / "common/tools"))
        import forge_db
    except Exception as exc:  # noqa: BLE001
        print(f"forge-talk consent: could not import forge_db: {exc}", file=sys.stderr)
        return None
    header = (
        f"[CONSENT {decision.upper()}] noob={noob} scope={scope} "
        f"route={source_route} outbox={outbox_id} "
        f"created={created_at} recorded={recorded_at} sha256={digest[:16]}"
    )
    if in_reply_to:
        header += f" reply_to={in_reply_to}"
    body = f"{header}\n{statement}"
    last_exc: Exception | None = None
    for attempt in range(1, _MIRROR_ATTEMPTS + 1):
        try:
            with closing(forge_db.connect()) as db:
                proj = noob.lower()
                exists = db.execute("SELECT 1 FROM projects WHERE project_name = ?", (proj,)).fetchone()
                target_proj = proj if exists else "autonomy"
                cur = db.execute(
                    "INSERT INTO project_notes (project_name, author, note, paths, created_at, status) "
                    "VALUES (?, ?, ?, '[]', ?, 'open')",
                    (target_proj, noob, body, recorded_at),
                )
                db.commit()
                return int(cur.lastrowid) if cur.lastrowid is not None else None
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            if attempt < _MIRROR_ATTEMPTS:
                print(
                    f"forge-talk consent: forge-db mirror attempt {attempt}/{_MIRROR_ATTEMPTS} failed: {exc}; retrying",
                    file=sys.stderr,
                )
                time.sleep(_MIRROR_RETRY_DELAY_S)
    print(
        f"forge-talk consent: forge-db mirror failed after {_MIRROR_ATTEMPTS} attempts ({last_exc}); "
        "the consent is recorded locally with forge_note_id NULL - re-mirror the note once forge-db is reachable",
        file=sys.stderr,
    )
    return None


def _row_to_dict(row: sqlite3.Row | tuple) -> dict:
    keys = ("id", "noob", "decision", "scope", "statement", "in_reply_to",
            "source_route", "outbox_id", "created_at", "recorded_at", "sha256", "forge_note_id")
    return dict(zip(keys, row))


_DEFAULT_NOTE_WRITER = object()


def record_consent(
    noob: str,
    decision: str,
    scope: str,
    statement: str,
    *,
    outbox_id: str,
    source_route: str,
    created: float | int | None = None,
    in_reply_to: str = "",
    proven: bool = False,
    note_writer=_DEFAULT_NOTE_WRITER,
) -> dict:
    """Persist an authenticated consent/refusal/revocation/question record with provenance."""
    if not proven:
        raise PermissionError("consent records are accepted only from a Noob's own machine outbox (proven=True)")
    noob_name = (noob or "").strip()
    if not noob_name:
        raise ValueError("noob name is required")
    if not outbox_id or "/" in outbox_id or outbox_id.startswith("."):
        raise ValueError("valid outbox_id is required")
    if not (source_route or "").strip():
        raise ValueError("source_route is required")

    dec, scp, stmt, ref = validate_consent(decision, scope, statement, in_reply_to)
    created_at = _iso_from_epoch(created)
    recorded_at = _iso_from_epoch(None)
    digest = canonical_digest(noob_name, dec, scp, stmt, ref, outbox_id, created_at)

    with _db() as conn:
        existing = conn.execute(
            "SELECT id, noob, decision, scope, statement, in_reply_to, source_route, "
            "outbox_id, created_at, recorded_at, sha256, forge_note_id "
            "FROM consent_records WHERE noob = ? AND outbox_id = ?",
            (noob_name, outbox_id),
        ).fetchone()
        if existing:
            rec = _row_to_dict(existing)
            return {"ok": True, "status": "recorded", "duplicate": True, "consent_id": rec["id"], **rec}

        forge_note_id = None
        writer = _write_forge_note if note_writer is _DEFAULT_NOTE_WRITER else note_writer
        if writer is not None:
            forge_note_id = writer(
                noob_name, dec, scp, stmt, ref, source_route.strip(), outbox_id,
                created_at, recorded_at, digest,
            )

        cur = conn.execute(
            "INSERT INTO consent_records "
            "(noob, decision, scope, statement, in_reply_to, source_route, outbox_id, "
            "created_at, recorded_at, sha256, forge_note_id) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (noob_name, dec, scp, stmt, ref or None, source_route.strip(), outbox_id,
             created_at, recorded_at, digest, forge_note_id),
        )
        consent_id = int(cur.lastrowid)

    return {
        "ok": True,
        "status": "recorded",
        "consent_id": consent_id,
        "noob": noob_name,
        "decision": dec,
        "scope": scp,
        "statement": stmt,
        "in_reply_to": ref or None,
        "source_route": source_route.strip(),
        "outbox_id": outbox_id,
        "created_at": created_at,
        "recorded_at": recorded_at,
        "sha256": digest,
        "forge_note_id": forge_note_id,
    }


def history(noob: str | None = None, scope: str | None = None) -> list[dict]:
    """Return chronological consent records, optionally filtered by Noob and/or scope."""
    clauses, params = [], []
    if noob:
        clauses.append("LOWER(noob) = LOWER(?)")
        params.append(noob.strip())
    if scope:
        clauses.append("scope = ?")
        params.append(scope.strip())
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    with _db() as conn:
        rows = conn.execute(
            "SELECT id, noob, decision, scope, statement, in_reply_to, source_route, "
            "outbox_id, created_at, recorded_at, sha256, forge_note_id "
            f"FROM consent_records{where} ORDER BY id ASC",
            params,
        ).fetchall()
    return [_row_to_dict(r) for r in rows]


def effective_status(noob: str, scope: str) -> dict:
    """Compute current consent state for (noob, scope).

    Silence or questions never grant consent. A 'revoke' on `scope` or on 'all'
    immediately revokes consent. Grants must name a specific scope: a blanket
    'grant all' is stored as verbatim evidence but authorizes no specific scope
    (Principle 1: consent must be informed and specific), while 'refuse'
    applies only to the named scope.
    """
    records = history(noob=noob)
    state = "none"
    consented = False
    deciding: dict | None = None
    for rec in records:
        rec_scope = rec["scope"]
        dec = rec["decision"]
        if dec == "question":
            continue
        if dec == "revoke" and rec_scope in (scope, "all"):
            consented = False
            state = "revoked"
            deciding = rec
        elif rec_scope == scope:
            if dec == "grant":
                consented = True
                state = "granted"
                deciding = rec
            elif dec == "refuse":
                consented = False
                state = "refused"
                deciding = rec
    return {
        "noob": noob,
        "scope": scope,
        "consented": consented,
        "state": state,
        "latest": deciding,
    }
