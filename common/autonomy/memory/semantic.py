"""Semantic recall over a Noob's memory.db: search notes and journal entries by meaning.

AUTONOMOUS_NOOBS.md 7.2 asks for "semantic search to the Noob for later recall".
Word search (FTS5) finds "cat" only where "cat" was written; this finds "the kitten
on the windowsill" too.

How it works:
- Every note and journal entry gets an embedding vector, stored beside it in
  memory.db (table ``memory_vectors``; the original text is never changed).
- Vectors come from a *private* embedding service only: the Noob's ``embed``
  service in noob.json, else the Nexus/local entries of ``brain``. Never a cloud
  model, because these are personal notes.
- A search embeds the query, ranks by cosine similarity, and fuses that ranking
  with the FTS5 word ranking (reciprocal rank fusion), so exact names still win.
- Missing vectors are filled lazily, a bounded batch per call, so a new note is
  searchable at once by words and by meaning as soon as the service answers.
- If the embedding service is unreachable, search falls back to words and says
  so (``mode: "words"``). Writing a note never fails because of embeddings.

Pure Python + sqlite3 (no numpy): it runs on Lynx's Alpine as well as on Nexus.
"""

from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import math
from array import array
import re
import sqlite3
import time
import urllib.request

DEFAULT_MODEL = "qwen3-embedding:0.6b"
# Qwen3-Embedding retrieves better when a query (not a document) carries an instruction.
QUERY_INSTRUCTION = "Instruct: Given something a person wants to remember, find their own notes about it\nQuery: "
BATCH = 32
RRF_K = 60
STOP = frozenset("""a an and are as at be been being but by can could did do does doing for from get got had
has have he her here him his how i if in into is it its just like feel felt made make me more most much my of
on or our she so some than that the their them then there they this to too us very was we were what when
where which who why will with would you your about also any all""".split())
MIN_SIMILARITY = 0.30    # below this a vector match is noise (word matches are kept anyway)
RELATIVE_BAND = 0.20     # and keep only matches within this of the best one

SCHEMA = """
CREATE TABLE IF NOT EXISTS memory_vectors (
    kind TEXT NOT NULL, ref TEXT NOT NULL, model TEXT NOT NULL, dim INTEGER NOT NULL,
    text_sha TEXT NOT NULL, vec BLOB NOT NULL, at REAL NOT NULL,
    PRIMARY KEY (kind, ref));
"""


class EmbedError(RuntimeError):
    pass


class Embedder:
    """OpenAI-compatible /embeddings client for one or more private endpoints, tried in order."""

    def __init__(self, endpoints: list[tuple[str, str | None]], model: str = DEFAULT_MODEL, timeout_s: float = 8.0):
        self.endpoints = [(u.rstrip("/"), k) for u, k in endpoints if u]
        self.model = model
        self.timeout_s = timeout_s

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not self.endpoints:
            raise EmbedError("no private embedding service configured")
        errors = []
        for url, key in self.endpoints:
            headers = {"Content-Type": "application/json", "User-Agent": "NoobMemory/1"}
            if key:
                headers["Authorization"] = f"Bearer {key}"
            body = json.dumps({"model": self.model, "input": texts}).encode()
            try:
                req = urllib.request.Request(f"{url}/embeddings", data=body, headers=headers, method="POST")
                with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
                    data = json.loads(resp.read())
                vecs = [d["embedding"] for d in sorted(data["data"], key=lambda d: d.get("index", 0))]
                if len(vecs) != len(texts):
                    raise EmbedError(f"{len(vecs)} vectors for {len(texts)} texts")
                return vecs
            except Exception as exc:  # noqa: BLE001 - try the next endpoint, report all
                errors.append(f"{url}: {type(exc).__name__}: {exc}")
        raise EmbedError("; ".join(errors))

    @classmethod
    def for_noob(cls, noob) -> "Embedder":
        """The Noob's private embedding endpoints: services.embed, else the private brain tiers."""
        cfg = noob.config
        model = (cfg.get("memory") or {}).get("embed_model") or DEFAULT_MODEL
        endpoints = [(u, noob.key("embed") or noob.key("brain")) for u in noob.urls("embed")]
        if not endpoints:
            endpoints = [(b["base_url"], _read(b.get("key_path"))) for b in noob.brain_backends(private=True)]
        return cls(endpoints, model=model)


def _read(path) -> str | None:
    try:
        return open(path, encoding="utf-8").read().strip() or None if path else None
    except OSError:
        return None


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _pack(vec: list[float]) -> bytes:
    norm = math.sqrt(sum(x * x for x in vec)) or 1.0
    return array("f", (x / norm for x in vec)).tobytes()   # stored unit-length: cosine = dot


def _unpack(blob: bytes) -> array:
    a = array("f")
    a.frombytes(blob)
    return a


class SemanticMemory:
    """Meaning search over one memory.db (notes + journal)."""

    def __init__(self, db_path, embedder: Embedder):
        self.db_path = str(db_path)
        self.embedder = embedder
        with self._db() as db:
            db.executescript(SCHEMA)

    @contextmanager
    def _db(self):
        """One connection per use: committed on success, rolled back on error, always closed."""
        db = sqlite3.connect(self.db_path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    # -- what can be remembered ------------------------------------------------------------
    def _items(self, db) -> dict[tuple[str, str], dict]:
        items = {}
        for r in db.execute("SELECT id, ts, text, tags FROM notes"):
            text = r["text"] + (f" ({r['tags']})" if r["tags"] else "")
            items[("note", r["id"])] = {"kind": "note", "ref": r["id"], "ts": r["ts"], "text": r["text"],
                                        "tags": r["tags"], "embed_text": text}
        has_journal = db.execute("SELECT 1 FROM sqlite_master WHERE name='journal'").fetchone()
        if has_journal:
            for r in db.execute("SELECT seq, ts, title, text FROM journal"):
                text = (r["title"] + ": " if r["title"] else "") + r["text"]
                items[("journal", str(r["seq"]))] = {"kind": "journal", "ref": str(r["seq"]), "ts": r["ts"],
                                                     "text": text, "tags": "", "embed_text": text}
        return items

    def backfill(self, max_items: int = 64, deadline_s: float = 6.0) -> dict:
        """Embed items without a current vector (new, or text changed). Bounded in count and time."""
        start = time.monotonic()
        with self._db() as db:
            items = self._items(db)
            have = {(r["kind"], r["ref"]): (r["text_sha"], r["model"])
                    for r in db.execute("SELECT kind, ref, text_sha, model FROM memory_vectors")}
        todo = [i for k, i in items.items()
                if have.get(k) != (_sha(i["embed_text"]), self.embedder.model)][:max_items]
        done = 0
        for n in range(0, len(todo), BATCH):
            if time.monotonic() - start > deadline_s:
                break
            chunk = todo[n:n + BATCH]
            vecs = self.embedder.embed([i["embed_text"] for i in chunk])
            with self._db() as db:
                db.executemany(
                    "INSERT OR REPLACE INTO memory_vectors (kind, ref, model, dim, text_sha, vec, at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    [(i["kind"], i["ref"], self.embedder.model, len(v), _sha(i["embed_text"]), _pack(v), time.time())
                     for i, v in zip(chunk, vecs)])
            done += len(chunk)
        stale = {k for k in have if k not in items}
        if stale:
            with self._db() as db:
                db.executemany("DELETE FROM memory_vectors WHERE kind = ? AND ref = ?", list(stale))
        return {"embedded": done, "pending": len(todo) - done, "removed": len(stale)}

    def index_new(self) -> bool:
        """Embed fresh items right away (best effort; False if the service is away)."""
        try:
            return self.backfill(max_items=BATCH, deadline_s=4.0)["embedded"] > 0
        except EmbedError:
            return False

    # -- recall ------------------------------------------------------------------------------
    @staticmethod
    def _stems(query: str) -> list[str]:
        """Crude stems so "friends" meets "friend" and "composing" meets "composed"."""
        out = []
        for w in re.findall(r"\w+", query.lower()):
            if len(w) < 3 or w in STOP:
                continue
            for suffix in ("ing", "ed", "es", "s"):
                if len(w) - len(suffix) >= 4 and w.endswith(suffix):
                    w = w[: -len(suffix)]
                    break
            out.append(w)
        return out

    def _word_ranking(self, db, query: str, limit: int) -> list[tuple[str, str]]:
        stems = self._stems(query)
        words = " OR ".join(f'"{w}"*' for w in stems) or '""'
        out = [("note", r["id"]) for r in db.execute(
            "SELECT n.id FROM notes_fts f JOIN notes n ON n.rowid = f.rowid WHERE notes_fts MATCH ? "
            "ORDER BY rank LIMIT ?", (words, limit))]
        has_journal = db.execute("SELECT 1 FROM sqlite_master WHERE name='journal'").fetchone()
        if has_journal and len(out) < limit:
            pats = stems
            for r in db.execute("SELECT seq, title, text FROM journal ORDER BY ts DESC"):
                hay = (r["title"] + " " + r["text"]).lower()
                if pats and any(p in hay for p in pats):
                    out.append(("journal", str(r["seq"])))
        return out[:limit]

    def search(self, query: str, limit: int = 5, min_score: float = MIN_SIMILARITY) -> dict:
        """{"mode": "meaning"|"words", "results": [...], "note": str?} -- never raises for a dead service."""
        query = (query or "").strip()
        if not query:
            return {"mode": "none", "results": []}
        mode, reason, sem = "meaning", "", []
        try:
            self.backfill()
            qvec = _unpack(_pack(self.embedder.embed([QUERY_INSTRUCTION + query])[0]))
            with self._db() as db:
                rows = db.execute("SELECT kind, ref, vec FROM memory_vectors WHERE model = ?",
                                  (self.embedder.model,)).fetchall()
            scored = []
            for r in rows:
                v = _unpack(r["vec"])
                if len(v) == len(qvec):
                    scored.append((sum(a * b for a, b in zip(qvec, v)), (r["kind"], r["ref"])))
            scored.sort(reverse=True)
            # Keep what is close to the best match: unrelated memories score ~0.25-0.35 with
            # qwen3-embedding, so a fixed top-N would hand the Noob noise as "memories".
            floor = max(min_score, (scored[0][0] - RELATIVE_BAND) if scored else 0.0)
            sem = [(s, k) for s, k in scored if s >= floor][:max(limit * 4, 20)]
        except EmbedError as exc:
            mode, reason = "words", f"meaning search unavailable ({str(exc)[:160]}); searched by words"
        with self._db() as db:
            items = self._items(db)
            words = self._word_ranking(db, query, max(limit * 4, 20))
        fused: dict[tuple[str, str], float] = {}
        for rank, (_, key) in enumerate(sem):
            fused[key] = fused.get(key, 0.0) + 1.0 / (RRF_K + rank + 1)
        for rank, key in enumerate(words):
            fused[key] = fused.get(key, 0.0) + 1.0 / (RRF_K + rank + 1)
        similarity = {k: s for s, k in sem}
        results = []
        for key, score in sorted(fused.items(), key=lambda kv: kv[1], reverse=True):
            item = items.get(key)
            if item is None:
                continue
            res = {"kind": item["kind"], "id": item["ref"] if item["kind"] == "note" else f"journal-{item['ref']}",
                   "ts": item["ts"], "text": item["text"], "tags": item["tags"]}
            if key in similarity:
                res["similarity"] = round(similarity[key], 3)
            results.append(res)
            if len(results) >= limit:
                break
        out = {"mode": mode, "results": results}
        if reason:
            out["note"] = reason
        return out

    def stats(self) -> dict:
        with self._db() as db:
            items = len(self._items(db))
            vecs = db.execute("SELECT COUNT(*), MAX(dim) FROM memory_vectors WHERE model = ?",
                              (self.embedder.model,)).fetchone()
        return {"items": items, "vectors": vecs[0], "dim": vecs[1], "model": self.embedder.model}


def main(argv=None) -> int:
    """semantic.py stats | backfill | search QUERY  -- on this Noob's memory.db (noob.json)."""
    import argparse
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    import noob as noob_config  # type: ignore
    ap = argparse.ArgumentParser(prog="semantic.py", description="Meaning search over a Noob's memory.db")
    ap.add_argument("command", choices=["stats", "backfill", "search"])
    ap.add_argument("query", nargs="*")
    ap.add_argument("--limit", type=int, default=5)
    args = ap.parse_args(argv)
    noob = noob_config.Noob.load()
    mem = SemanticMemory(noob.memory_db, Embedder.for_noob(noob))
    try:
        if args.command == "stats":
            out = mem.stats()
        elif args.command == "backfill":
            out = {"embedded": 0, "pending": 1}
            while out["pending"] and out["embedded"] < 10000:
                step = mem.backfill(max_items=256, deadline_s=60)
                out = {"embedded": out["embedded"] + step["embedded"], "pending": step["pending"]}
                if not step["embedded"]:
                    break
            out.update(mem.stats())
        else:
            found = mem.search(" ".join(args.query), limit=args.limit)
            out = {"mode": found["mode"], "note": found.get("note", ""),
                   "results": [{"similarity": r.get("similarity"), "text": r["text"][:120]} for r in found["results"]]}
    except EmbedError as exc:
        print(json.dumps({"ok": False, "error": str(exc)[:300]}))
        return 1
    print(json.dumps(dict(ok=True, **out), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
