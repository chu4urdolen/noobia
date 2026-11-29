"""Log views and readers for Noobia autonomy (ARCHITECTURE.md §3).

Deliverable A, task E2.

Views:
- noobia-sense: sense services -> the trigger (strictly isolated)
- noobia-autonomy: trigger, ranker, and router decisions
- noobia-aigel: Aigel's messages and decisions
- noobia-agent: Noob's own actions (never read by the trigger)

Backends:
- journald (systemd hosts like Nexus)
- BusyBox file backend (/var/log/lynx/messages or custom path)
- Fallback in-memory/file backend
"""

from __future__ import annotations

import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
from typing import Generator

KNOWN_VIEWS = ("noobia-sense", "noobia-autonomy", "noobia-aigel", "noobia-agent")
BUSYBOX_SYSLOG_PATH = Path("/var/log/lynx/messages")


class ViewError(Exception):
    pass


class ViewReader:
    def __init__(
        self,
        view: str,
        backend: str = "auto",
        log_file: Path | str | None = None,
        state_file: Path | str | None = None,
        start_at_end: bool = False,
    ):
        if view not in KNOWN_VIEWS and not re.match(r"^[a-z0-9_-]{1,32}\Z", view):
            raise ViewError(f"invalid view name: {view!r}")
        self.view = view
        self.log_file = Path(log_file) if log_file else BUSYBOX_SYSLOG_PATH
        self.state_file = Path(state_file) if state_file else None

        if backend == "auto":
            if shutil.which("journalctl") is not None:
                self.backend = "journald"
            elif self.log_file.exists():
                self.backend = "file"
            else:
                self.backend = "fallback"
        else:
            if backend not in ("journald", "file", "fallback"):
                raise ViewError(f"unknown backend: {backend!r}")
            self.backend = backend

        self._file_offset: int = 0
        self._file_inode: int | None = None
        self._journal_cursor: str | None = None
        self._tagged_file_offset: int = 0
        self._tagged_file_inode: int | None = None
        self._tagged_journal_cursor: str | None = None

        if self.state_file and self.state_file.exists():
            self.load_state()
        elif start_at_end:
            if self.backend in ("file", "fallback") and self.log_file.exists():
                try:
                    st = self.log_file.stat()
                    self._file_offset = st.st_size
                    self._file_inode = st.st_ino
                    self._tagged_file_offset = st.st_size
                    self._tagged_file_inode = st.st_ino
                except OSError:
                    self._file_offset = 0
                    self._file_inode = None
                    self._tagged_file_offset = 0
                    self._tagged_file_inode = None
            elif self.backend == "journald":
                tail_cursor = self._get_journal_tail_cursor()
                self._journal_cursor = tail_cursor
                self._tagged_journal_cursor = tail_cursor

    def read_recent(self, lines: int = 100) -> list[str]:
        """Read up to `lines` recent entries for this view."""
        if lines <= 0:
            return []

        if self.backend == "journald":
            return self._read_journald(lines)
        elif self.backend == "file":
            return self._read_file(lines)
        else:
            return self._read_fallback(lines)

    def read_new(self) -> list[str]:
        """Read only newly arrived lines since last call (V1 view follower)."""
        if self.backend == "journald":
            lines = self._read_new_journald()
        elif self.backend == "file":
            lines = self._read_new_file()
        else:
            lines = self._read_new_fallback()

        # defer_save: the caller (autonomyd with an event store) saves the
        # position itself, after the lines are durably captured.
        if self.state_file and not getattr(self, "defer_save", False):
            self.save_state()
        return lines

    def read_new_tagged(self, sources: list[str] | set[str]) -> list[tuple[str, str]]:
        """Read only newly arrived lines matching any tag in `sources` (V2)."""
        src_set = set(sources)
        if not src_set:
            return []

        if self.backend == "journald":
            lines = self._read_new_tagged_journald(src_set)
        elif self.backend == "file":
            lines = self._read_new_tagged_file(src_set)
        else:
            lines = self._read_new_tagged_fallback(src_set)

        if self.state_file:
            self.save_state()
        return lines

    def follow(self, poll_interval_s: float = 1.0, stop=lambda: False) -> Generator[str, None, None]:
        """Generator yielding new lines as they arrive."""
        while not stop():
            new_lines = self.read_new()
            for line in new_lines:
                yield line
            time.sleep(poll_interval_s)

    def _read_journald(self, lines: int) -> list[str]:
        cmd = ["journalctl", "-t", self.view, "-n", str(lines), "-o", "cat", "--no-pager"]
        try:
            res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=5.0)
            if res.returncode == 0:
                raw_lines = [l.strip() for l in res.stdout.splitlines() if l.strip()]
                return raw_lines
        except Exception:
            pass
        return []

    def _get_journal_tail_cursor(self) -> str | None:
        try:
            res = subprocess.run(
                ["journalctl", "-n", "0", "--show-cursor", "--no-pager"],
                capture_output=True,
                text=True,
                timeout=5.0,
            )
            if res.returncode == 0:
                for line in res.stdout.splitlines():
                    if line.startswith("-- cursor:"):
                        parts = line.split()
                        if len(parts) >= 3:
                            return parts[2].strip()
        except Exception:
            pass
        return None

    def load_state(self) -> None:
        """Load follower state (cursor/offset/inode) from state_file."""
        if not self.state_file or not self.state_file.exists():
            return
        try:
            with open(self.state_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            self._file_offset = int(data.get("file_offset", 0))
            self._file_inode = data.get("file_inode")
            self._journal_cursor = data.get("journal_cursor")
            self._tagged_file_offset = int(data.get("tagged_file_offset", self._file_offset))
            self._tagged_file_inode = data.get("tagged_file_inode", self._file_inode)
            self._tagged_journal_cursor = data.get("tagged_journal_cursor", self._journal_cursor)
        except Exception:
            pass

    def save_state(self) -> None:
        """Save follower state (cursor/offset/inode) atomically to state_file."""
        if not self.state_file:
            return
        tmp = self.state_file.with_suffix(f".tmp.{time.time_ns()}")
        try:
            payload = {
                "file_offset": self._file_offset,
                "file_inode": self._file_inode,
                "journal_cursor": self._journal_cursor,
                "tagged_file_offset": self._tagged_file_offset,
                "tagged_file_inode": self._tagged_file_inode,
                "tagged_journal_cursor": self._tagged_journal_cursor,
            }
            # Gwyn 2026-11-22: the daemon calls this twice a second; writing
            # an unchanged cursor cost Lynx ~170k flash writes a day. Only
            # write when the position actually moved.
            if payload == getattr(self, "_last_saved_state", None):
                return
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(payload, f)
            tmp.replace(self.state_file)
            self._last_saved_state = payload
        except OSError:
            if tmp.exists():
                tmp.unlink(missing_ok=True)

    REANCHOR_AFTER = 3   # consecutive journalctl failures before re-anchoring

    def _journal_failed(self, attr: str, detail: str) -> None:
        """A failing journalctl (e.g. a malformed or foreign cursor) must not leave the
        follower reading nothing forever without a word. After REANCHOR_AFTER
        consecutive failures, restart at the journal's end and say so. Lines between
        the bad cursor and the end are skipped: they cannot be located any more."""
        failures = getattr(self, "_journal_failures", {})
        failures[attr] = failures.get(attr, 0) + 1
        self._journal_failures = failures
        if failures[attr] < self.REANCHOR_AFTER:
            return
        failures[attr] = 0
        setattr(self, attr, self._get_journal_tail_cursor())
        self.reanchored = getattr(self, "reanchored", 0) + 1
        sys.stderr.write(f"views: {self.view} {attr} re-anchored at the journal end after "
                         f"{self.REANCHOR_AFTER} journalctl failures: {detail[:160]}\n")

    def _journal_ok(self, attr: str) -> None:
        failures = getattr(self, "_journal_failures", None)
        if failures:
            failures[attr] = 0

    def _read_new_journald(self) -> list[str]:
        if not self._journal_cursor:
            tail_cur = self._get_journal_tail_cursor()
            if tail_cur:
                self._journal_cursor = tail_cur
                return []

        cmd = ["journalctl", "-t", self.view, "-o", "json", "--no-pager"]
        if self._journal_cursor:
            cmd.extend(["--after-cursor", self._journal_cursor])
        else:
            cmd.extend(["-n", "0"])

        try:
            res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=5.0)
            if res.returncode != 0:
                self._journal_failed("_journal_cursor", res.stderr.strip())
                return []
            self._journal_ok("_journal_cursor")
            lines = []
            for raw_line in res.stdout.splitlines():
                if not raw_line.strip():
                    continue
                try:
                    entry = json.loads(raw_line)
                    cursor = entry.get("__CURSOR")
                    if cursor:
                        self._journal_cursor = cursor
                    msg = entry.get("MESSAGE", "").strip()
                    if msg:
                        lines.append(msg)
                except Exception:
                    pass
            return lines
        except Exception as exc:   # journalctl missing or timed out: counts like a failure
            self._journal_failed("_journal_cursor", type(exc).__name__)
            return []

    def _read_file(self, lines: int) -> list[str]:
        if not self.log_file.exists():
            return []
        try:
            with open(self.log_file, "r", encoding="utf-8", errors="replace") as f:
                all_lines = f.readlines()
        except OSError:
            return []

        matched = []
        for raw in all_lines:
            payload = self.parse_syslog_line(raw)
            if payload is not None:
                matched.append(payload)
        return matched[-lines:]

    def _read_new_file(self) -> list[str]:
        if not self.log_file.exists():
            return []
        matched = []
        try:
            st = self.log_file.stat()
            size = st.st_size
            inode = st.st_ino

            # F4: detect rotation by inode change as well as shrink
            if self._file_inode is not None and inode != self._file_inode:
                # NA-11: follow .0 on inode change so unread tail before rotation is never lost
                rotated = self.log_file.with_name(self.log_file.name + ".0")
                if rotated.exists():
                    try:
                        rst = rotated.stat()
                        if rst.st_ino == self._file_inode:
                            with open(rotated, "rb") as rf:
                                rf.seek(self._file_offset)
                                rot_chunk = rf.read()
                            if rot_chunk:
                                last_nl = rot_chunk.rfind(b"\n")
                                if last_nl != -1:
                                    rot_lines = rot_chunk[:last_nl + 1].decode("utf-8", errors="replace").splitlines()
                                    for raw in rot_lines:
                                        payload = self.parse_syslog_line(raw)
                                        if payload is not None:
                                            matched.append(payload)
                    except OSError:
                        pass
                self._file_offset = 0
            elif size < self._file_offset:
                self._file_offset = 0
            self._file_inode = inode

            # F3: open file in binary mode and keep byte offsets
            with open(self.log_file, "rb") as f:
                f.seek(self._file_offset)
                chunk = f.read()

            if not chunk:
                return matched

            # F1: SPLIT LINES - consume only up to the last newline
            last_nl = chunk.rfind(b"\n")
            if last_nl == -1:
                return matched

            consumed = chunk[:last_nl + 1]
            self._file_offset += len(consumed)

            text = consumed.decode("utf-8", errors="replace")
            new_lines = text.splitlines()
        except OSError:
            return []

        for raw in new_lines:
            payload = self.parse_syslog_line(raw)
            if payload is not None:
                matched.append(payload)
        return matched

    def _read_fallback(self, lines: int) -> list[str]:
        if self.log_file and self.log_file.exists():
            return self._read_file(lines)
        return []

    def _read_new_fallback(self) -> list[str]:
        if self.log_file and self.log_file.exists():
            return self._read_new_file()
        return []

    def _read_new_tagged_file(self, src_set: set[str]) -> list[tuple[str, str]]:
        if not self.log_file.exists():
            return []
        matched = []
        try:
            st = self.log_file.stat()
            size = st.st_size
            inode = st.st_ino

            if self._tagged_file_inode is not None and inode != self._tagged_file_inode:
                rotated = self.log_file.with_name(self.log_file.name + ".0")
                if rotated.exists():
                    try:
                        rst = rotated.stat()
                        if rst.st_ino == self._tagged_file_inode:
                            with open(rotated, "rb") as rf:
                                rf.seek(self._tagged_file_offset)
                                rot_chunk = rf.read()
                            if rot_chunk:
                                last_nl = rot_chunk.rfind(b"\n")
                                if last_nl != -1:
                                    rot_lines = rot_chunk[:last_nl + 1].decode("utf-8", errors="replace").splitlines()
                                    for raw in rot_lines:
                                        res = self.parse_tagged_line(raw, src_set)
                                        if res is not None:
                                            matched.append(res)
                    except OSError:
                        pass
                self._tagged_file_offset = 0
            elif size < self._tagged_file_offset:
                self._tagged_file_offset = 0
            self._tagged_file_inode = inode

            with open(self.log_file, "rb") as f:
                f.seek(self._tagged_file_offset)
                chunk = f.read()

            if not chunk:
                return matched

            last_nl = chunk.rfind(b"\n")
            if last_nl == -1:
                return matched

            consumed = chunk[:last_nl + 1]
            self._tagged_file_offset += len(consumed)

            text = consumed.decode("utf-8", errors="replace")
            new_lines = text.splitlines()
        except OSError:
            return []

        for raw in new_lines:
            res = self.parse_tagged_line(raw, src_set)
            if res is not None:
                matched.append(res)
        return matched

    def _read_new_tagged_journald(self, src_set: set[str]) -> list[tuple[str, str]]:
        if not self._tagged_journal_cursor:
            tail_cur = self._get_journal_tail_cursor()
            if tail_cur:
                self._tagged_journal_cursor = tail_cur
                return []

        cmd = ["journalctl", "-o", "json", "--no-pager"]
        for s in sorted(src_set):
            cmd.extend(["-t", s])
        if self._tagged_journal_cursor:
            cmd.extend(["--after-cursor", self._tagged_journal_cursor])
        else:
            cmd.extend(["-n", "0"])

        try:
            res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=5.0)
            if res.returncode != 0:
                self._journal_failed("_tagged_journal_cursor", res.stderr.strip())
                return []
            self._journal_ok("_tagged_journal_cursor")
            lines = []
            for raw_line in res.stdout.splitlines():
                if not raw_line.strip():
                    continue
                try:
                    entry = json.loads(raw_line)
                    cursor = entry.get("__CURSOR")
                    if cursor:
                        self._tagged_journal_cursor = cursor
                    ident = entry.get("SYSLOG_IDENTIFIER") or entry.get("_COMM")
                    msg = entry.get("MESSAGE", "").strip()
                    if ident and ident in src_set and msg:
                        lines.append((ident, msg))
                except Exception:
                    pass
            return lines
        except Exception as exc:   # journalctl missing or timed out: counts like a failure
            self._journal_failed("_tagged_journal_cursor", type(exc).__name__)
            return []

    def _read_new_tagged_fallback(self, src_set: set[str]) -> list[tuple[str, str]]:
        if self.log_file and self.log_file.exists():
            return self._read_new_tagged_file(src_set)
        return []

    @staticmethod
    def parse_tagged_line(line: str, sources: set[str]) -> tuple[str, str] | None:
        """Extract (ident, text) if line matches any source in `sources`."""
        pattern = re.compile(
            r"^(?:(?:[A-Za-z]{3}\s+\d+\s+\d{2}:\d{2}:\d{2}|\d{4}-\d{2}-\d{2}[T\s]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?)(?:\s+([^\s:]+))?\s+)?([A-Za-z0-9_.-]+)(?:\[\d+\])?:\s*(.*)$"
        )
        m = pattern.match(line.strip())
        if m:
            ident, text = m.group(2), m.group(3).strip()
            if ident in sources:
                return (ident, text)
        return None

    def parse_syslog_line(self, line: str) -> str | None:
        """Extract view message payload from a raw syslog line if it matches this view."""
        # F2: Strict tag match (BSD, ISO-8601, or no header) with optional PID, zero loop risk
        pattern = re.compile(
            rf"^(?:(?:[A-Za-z]{{3}}\s+\d+\s+\d{{2}}:\d{{2}}:\d{{2}}|\d{{4}}-\d{{2}}-\d{{2}}[T\s]\d{{2}}:\d{{2}}:\d{{2}}(?:\.\d+)?(?:Z|[+-]\d{{2}}:?\d{{2}})?)(?:\s+\S+){{0,2}}\s+)?{re.escape(self.view)}(?:\[\d+\])?:\s*(.*)$"
        )
        m = pattern.match(line.strip())
        if m:
            return m.group(1).strip()
        return None
