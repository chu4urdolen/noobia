"""The projects page's data: Noobia's projects from forge memory, read-only through forge-db."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import threading
import time

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
FORGE_DB = NOOBIA / "common/bin/forge-db"
CACHE_S = 30.0
NOTES_SHOWN = 30


class ProjectsUnavailable(Exception):
    pass


def forge_db(*args: str):
    try:
        done = subprocess.run([str(FORGE_DB), "--json", *args], capture_output=True, text=True, timeout=15)
        if done.returncode != 0:
            raise ProjectsUnavailable("forge-db: " + (done.stderr or done.stdout).strip()[:200])
        return json.loads(done.stdout)
    except (OSError, subprocess.TimeoutExpired, ValueError) as exc:
        raise ProjectsUnavailable(f"forge-db did not answer: {type(exc).__name__}") from exc


class Projects:
    """Each answer is kept for CACHE_S seconds, so open pages do not start a process per request."""

    def __init__(self, read=forge_db, cache_s: float = CACHE_S):
        self.read, self.cache_s = read, cache_s
        self.cache: dict = {}
        self.lock = threading.Lock()

    def _cached(self, key, make):
        with self.lock:
            hit = self.cache.get(key)
            if hit and time.monotonic() - hit[0] < self.cache_s:
                return hit[1]
            value = make()
            self.cache[key] = (time.monotonic(), value)
            return value

    def list(self) -> dict:
        return self._cached(None, self._list)

    def _list(self) -> dict:
        notes: dict = {}
        for note in self.read("changes", "--since", "2000-01-01T00:00:00+00:00").get("notes") or []:
            notes[note["project_name"]] = notes.get(note["project_name"], 0) + 1
        rows = [{"name": p["project_name"], "executor": p["executor"], "receiver": p["receiver"],
                 "description": p["description"] or "", "last_modified": p["last_modified"],
                 "modified_for": p["modified_for"], "has_spec": bool(p["spec"]),
                 "notes": notes.get(p["project_name"], 0)} for p in self.read("project", "list")]
        rows.sort(key=lambda r: r["name"].lower())
        rows.sort(key=lambda r: r["last_modified"] or "", reverse=True)
        return {"time": time.time(), "count": len(rows), "projects": rows}

    def get(self, name: str) -> dict | None:
        """One project, or None when forge memory has no project of exactly this name."""
        row = next((p for p in self.list()["projects"] if p["name"] == name), None)
        return row and self._cached(name, lambda: self._get(row))

    def _get(self, row: dict) -> dict:
        p = self.read("project", "get", row["name"], "--notes", str(NOTES_SHOWN))
        notes = sorted(p.get("notes") or [], key=lambda n: n["id"], reverse=True)
        return {**row, "time": time.time(), "tags": p.get("tag_list") or [], "spec": p.get("spec") or "",
                "spec_updated_at": p.get("spec_updated_at"), "spec_updated_by": p.get("spec_updated_by"),
                "paths": [{k: x.get(k) for k in ("path", "kind", "description")} for x in p.get("paths") or []],
                "latest_notes": [{"id": n["id"], "author": n["author"], "time": n["created_at"], "note": n["note"]}
                                 for n in notes]}
