"""Private, durable job spool for any Noob's supervised agent worker (NA-81).

Generic implementation of the durable filesystem queue with lock serialization,
atomic file swaps, event ID preservation, reply outbox, and crash-safe fsyncs.
"""

from __future__ import annotations

from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import stat
import time
import uuid
from typing import Any, Dict, List, Optional, Tuple

ID = re.compile(r"[0-9a-f]{32}\Z")
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+|\n+")
_SENSE_PREFIXES = ("SENSE:", "[sense]")


def _is_sense_prompt(prompt: str) -> bool:
    return prompt.lstrip().startswith(_SENSE_PREFIXES)


def _strip_sense_prefix(prompt: str) -> str:
    s = prompt.lstrip()
    for pfx in _SENSE_PREFIXES:
        if s.startswith(pfx):
            return s[len(pfx):].strip()
    return s.strip()


def _is_heard_speech_sentence(sentence: str) -> bool:
    return "you heard someone say:" in sentence.lower()


def merge_sense_prompts(prompts: List[str], max_bytes: int = 7800) -> str:
    """Concatenate one or more SENSE prompts into one chunk with unique sentences only.

    Direct heard speech ("You heard someone say: ...") is promoted to the front so
    spoken words are never buried behind routine background chatter or trimmed first.
    """
    seen: set[str] = set()
    speech_lines: List[str] = []
    bg_lines: List[str] = []
    for raw in prompts:
        body = _strip_sense_prefix(raw)
        if not body:
            continue
        for part in _SENTENCE_SPLIT.split(body):
            s = " ".join(part.split()).strip()
            if not s:
                continue
            key = s.rstrip(".!?").lower()
            if not key or key in seen:
                continue
            seen.add(key)
            if _is_heard_speech_sentence(s):
                speech_lines.append(s)
            else:
                bg_lines.append(s)
    if not speech_lines and not bg_lines:
        return prompts[0] if prompts else "SENSE:"

    def _join() -> str:
        return "SENSE: " + " ".join(speech_lines + bg_lines)

    out = _join()
    while len(out.encode("utf-8")) > max_bytes and (len(speech_lines) + len(bg_lines)) > 1:
        if bg_lines:
            bg_lines.pop(0)  # drop oldest background chatter first
        else:
            speech_lines.pop(0)
        out = _join()
    return out


class QueueError(RuntimeError):
    pass


class JobQueue:
    def __init__(self, root: str | Path):
        self.root = Path(root)
        if self.root.is_symlink():
            raise QueueError("queue directory is a symlink")
        self.root.mkdir(parents=True, mode=0o700, exist_ok=True)
        mode = self.root.lstat().st_mode
        if not stat.S_ISDIR(mode) or stat.S_IMODE(mode) != 0o700:
            raise QueueError("queue directory must be a private directory")

    @staticmethod
    def _id(job_id: str) -> str:
        if not isinstance(job_id, str) or not ID.fullmatch(job_id):
            raise QueueError("invalid job ID")
        return job_id

    def _path(self, job_id: str, suffix: str) -> Path:
        return self.root / (self._id(job_id) + "." + suffix)

    @contextmanager
    def _locked(self):
        flags = os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW
        fd = os.open(self.root / ".lock", flags, 0o600)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise QueueError("invalid queue lock")
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)

    def _sync_dir(self) -> None:
        fd = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    def _write(self, path: Path, data: Dict[str, Any]) -> None:
        temporary = self.root / (".tmp-" + uuid.uuid4().hex)
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump(data, stream, separators=(",", ":"))
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
            self._sync_dir()
        finally:
            temporary.unlink(missing_ok=True)

    @staticmethod
    def _regular(path: Path) -> bool:
        try:
            return stat.S_ISREG(path.lstat().st_mode)
        except FileNotFoundError:
            return False

    def create_job(self, prompt: str, event_ids: Optional[List[str]] = None,
                   job_id: Optional[str] = None) -> str:
        if not isinstance(prompt, str) or not 1 <= len(prompt.encode("utf-8")) <= 8000:
            raise QueueError("prompt must be 1..8000 UTF-8 bytes")
        with self._locked():
            deterministic = job_id is not None
            job_id = self._id(job_id) if deterministic else uuid.uuid4().hex
            path = self._path(job_id, "pending")
            if any(self._path(job_id, suffix).exists() or
                   self._path(job_id, suffix).is_symlink()
                   for suffix in ("pending", "running", "done")):
                if not deterministic:
                    raise QueueError("job ID collision")
                for suffix in ("pending", "running", "done"):
                    existing = self._path(job_id, suffix)
                    if existing.is_symlink():
                        raise QueueError("invalid existing job")
                    if self._regular(existing):
                        with existing.open("r", encoding="utf-8") as stream:
                            old = json.load(stream)
                        if old.get("event_ids") == (list(event_ids) if event_ids else None):
                            return job_id
                        raise QueueError("job ID collision")
            payload = {"prompt": prompt, "created_ns": time.time_ns()}
            if event_ids:
                payload["event_ids"] = list(event_ids)
            self._write(path, payload)
            return job_id

    def get_event_ids(self, job_id: str) -> List[str]:
        for suffix in ("running", "pending", "done"):
            p = self._path(job_id, suffix)
            if p.exists():
                try:
                    with p.open("r", encoding="utf-8") as stream:
                        return json.load(stream).get("event_ids", [])
                except Exception:
                    pass
        return []

    def attempts(self, job_id: str) -> int:
        """Timeout retries already recorded for this job (G3 bounded retry)."""
        with self._locked():
            for suffix in ("running", "pending"):
                path = self._path(job_id, suffix)
                if self._regular(path):
                    with path.open("r", encoding="utf-8") as stream:
                        return int(json.load(stream).get("attempts", 0))
            raise QueueError("job is not queued or running")

    def claim_next(self, max_pending_age_s: Optional[float] = None,
                   max_sense_age_s: Optional[float] = None,
                   coalesce_sense: bool = True) -> Optional[Tuple[str, str]]:
        with self._locked():
            pending = sorted(self.root.glob("*.pending"),
                             key=lambda p: (p.lstat().st_mtime_ns, p.name))
            now_ns = time.time_ns()
            eligible: List[Tuple[Path, dict, str, bool]] = []
            for path in pending:
                self._id(path.stem)
                if not self._regular(path):
                    raise QueueError("invalid pending job file")
                target = self._path(path.stem, "running")
                if target.exists() or target.is_symlink():
                    raise QueueError("job already claimed")
                with path.open("r", encoding="utf-8") as stream:
                    payload = json.load(stream)
                prompt = payload.get("prompt")
                if not isinstance(prompt, str):
                    raise QueueError("malformed job prompt")

                created_ns = payload.get("created_ns", path.lstat().st_mtime_ns)
                if int(payload.get("not_before_ns", 0)) > now_ns:
                    continue
                age_s = (now_ns - created_ns) / 1e9
                is_sense = _is_sense_prompt(prompt)
                if (max_pending_age_s is not None and age_s > max_pending_age_s) or \
                   (max_sense_age_s is not None and is_sense and age_s > max_sense_age_s):
                    path.unlink(missing_ok=True)
                    self._sync_dir()
                    continue
                eligible.append((path, payload, prompt, is_sense))

            if not eligible:
                return None

            # Prioritize interactive prompts (direct CHAT and live heard speech) ahead of
            # background SENSE jobs, served FIFO among themselves so spoken voice is never
            # starved behind later forge_say messages.
            interactive = [
                item for item in eligible
                if (not item[3]) or _is_heard_speech_sentence(item[2])
            ]
            if interactive:
                first_path, first_payload, first_prompt, first_is_sense = interactive[0]
            else:
                first_path, first_payload, first_prompt, first_is_sense = eligible[0]
            target = self._path(first_path.stem, "running")

            if coalesce_sense and first_is_sense:
                sense_batch = [item for item in eligible if item[3]]
                merged_prompt = merge_sense_prompts([item[2] for item in sense_batch])
                merged_eids: List[str] = []
                seen_eids: set[str] = set()
                for _, pl, _, _ in sense_batch:
                    for eid in (pl.get("event_ids") or []):
                        if eid not in seen_eids:
                            seen_eids.add(eid)
                            merged_eids.append(eid)
                if len(sense_batch) > 1 or merged_prompt != first_prompt:
                    first_payload["prompt"] = merged_prompt
                    if merged_eids:
                        first_payload["event_ids"] = merged_eids
                    first_payload["coalesced_count"] = len(sense_batch)
                    self._write(target, first_payload)
                    first_path.unlink(missing_ok=True)
                else:
                    os.replace(first_path, target)
                for extra_path, _, _, _ in sense_batch:
                    if extra_path != first_path:
                        extra_path.unlink(missing_ok=True)
                self._sync_dir()
                return first_path.stem, merged_prompt

            os.replace(first_path, target)
            self._sync_dir()
            return first_path.stem, first_prompt

    def drain_pending_sense(self, into_job_id: Optional[str] = None) -> Tuple[Optional[str], List[str]]:
        """Atomically absorb all ready pending SENSE jobs into an in-flight turn.

        Used right before a Round 2+ inference so events that arrived while a slow
        tool (e.g. take_photo) was running enter the same turn instead of waiting
        for a separate stale turn. Non-sense (CHAT) jobs are left untouched.
        """
        with self._locked():
            pending = sorted(self.root.glob("*.pending"),
                             key=lambda p: (p.lstat().st_mtime_ns, p.name))
            now_ns = time.time_ns()
            sense_batch: List[Tuple[Path, dict, str]] = []
            for path in pending:
                if not self._regular(path):
                    continue
                try:
                    with path.open("r", encoding="utf-8") as stream:
                        payload = json.load(stream)
                except Exception:
                    continue
                prompt = payload.get("prompt")
                if not isinstance(prompt, str) or not _is_sense_prompt(prompt):
                    continue
                if int(payload.get("not_before_ns", 0)) > now_ns:
                    continue
                sense_batch.append((path, payload, prompt))
            if not sense_batch:
                return None, []
            merged_prompt = merge_sense_prompts([item[2] for item in sense_batch])
            merged_eids: List[str] = []
            seen_eids: set[str] = set()
            for _, pl, _ in sense_batch:
                for eid in (pl.get("event_ids") or []):
                    if eid not in seen_eids:
                        seen_eids.add(eid)
                        merged_eids.append(eid)
            if into_job_id and merged_eids:
                try:
                    running = self._path(self._id(into_job_id), "running")
                    if self._regular(running):
                        with running.open("r", encoding="utf-8") as stream:
                            rdata = json.load(stream)
                        existing = list(rdata.get("event_ids") or [])
                        es = set(existing)
                        for eid in merged_eids:
                            if eid not in es:
                                es.add(eid)
                                existing.append(eid)
                        rdata["event_ids"] = existing
                        self._write(running, rdata)
                except Exception:
                    pass
            for path, _, _ in sense_batch:
                path.unlink(missing_ok=True)
            self._sync_dir()
            return merged_prompt, merged_eids

    def retry(self, job_id: str, delay_s: float = 30.0) -> None:
        """Return a failed running job to the durable queue after a bounded delay."""
        if not 0 <= delay_s <= 3600:
            raise QueueError("retry delay must be 0..3600 seconds")
        with self._locked():
            running = self._path(job_id, "running")
            pending = self._path(job_id, "pending")
            if not self._regular(running) or pending.exists() or pending.is_symlink():
                raise QueueError("job is not exclusively running")
            with running.open("r", encoding="utf-8") as stream:
                data = json.load(stream)
            data["attempts"] = int(data.get("attempts", 0)) + 1
            data["not_before_ns"] = time.time_ns() + int(delay_s * 1e9)
            self._write(running, data)
            os.replace(running, pending)
            self._sync_dir()

    def recover_running(self) -> int:
        """Recover after a crashed sole worker; caller must hold its process lock."""
        count = 0
        with self._locked():
            for running in sorted(self.root.glob("*.running")):
                self._id(running.stem)
                if not self._regular(running):
                    raise QueueError("invalid running job file")
                pending = self._path(running.stem, "pending")
                if pending.exists() or pending.is_symlink():
                    raise QueueError("running and pending copies conflict")
                os.replace(running, pending)
                count += 1
            if count:
                self._sync_dir()
        return count

    def finish(self, job_id: str, ok: bool, text: str, reply_pending: bool = False) -> None:
        if (not isinstance(ok, bool) or not isinstance(text, str) or len(text) > 8000
                or not isinstance(reply_pending, bool)):
            raise QueueError("invalid job result")
        with self._locked():
            running = self._path(job_id, "running")
            if not self._regular(running):
                raise QueueError("job is not running")
            done = self._path(job_id, "done")
            if done.exists() or done.is_symlink():
                raise QueueError("job already finished")
            event_ids = []
            try:
                with running.open("r", encoding="utf-8") as stream:
                    event_ids = json.load(stream).get("event_ids", [])
            except Exception:
                pass
            if reply_pending:
                reply = self._path(job_id, "reply")
                if reply.exists() or reply.is_symlink():
                    raise QueueError("reply already queued")
                self._write(reply, {"text": text, "created_ns": time.time_ns()})
            done_payload = {"ok": ok, "text": text, "finished_ns": time.time_ns(),
                            "reply_pending": reply_pending}
            if event_ids:
                done_payload["event_ids"] = event_ids
            self._write(done, done_payload)
            running.unlink()
            self._sync_dir()

    def pending_replies(self, limit: int = 2) -> List[Tuple[str, str]]:
        with self._locked():
            replies = []
            for path in sorted(self.root.glob("*.reply")):
                self._id(path.stem)
                if not self._regular(path):
                    os.replace(path, self._path(path.stem, "reply.bad"))
                    self._sync_dir()
                    raise QueueError("invalid reply quarantined")
                try:
                    with path.open("r", encoding="utf-8") as stream:
                        data = json.load(stream)
                    if not isinstance(data.get("text"), str):
                        raise ValueError("invalid queued reply")
                except (OSError, ValueError):
                    os.replace(path, self._path(path.stem, "reply.bad"))
                    self._sync_dir()
                    raise QueueError("malformed reply quarantined") from None
                replies.append((path.stem, data["text"]))
                if len(replies) >= limit:
                    break
            return replies

    def mark_reply_sent(self, job_id: str) -> None:
        with self._locked():
            reply = self._path(job_id, "reply")
            if not self._regular(reply):
                raise QueueError("reply is not queued")
            done = self._path(job_id, "done")
            if self._regular(done):
                with done.open("r", encoding="utf-8") as stream:
                    data = json.load(stream)
                data["reply_pending"] = False
                data["reply_sent_ns"] = time.time_ns()
                self._write(done, data)
            reply.unlink()
            self._sync_dir()

    def reply_attempts(self, job_id: str) -> int:
        """Delivery attempts already recorded for this queued reply (G11)."""
        with self._locked():
            reply = self._path(job_id, "reply")
            if not self._regular(reply):
                raise QueueError("reply is not queued")
            with reply.open("r", encoding="utf-8") as stream:
                return int(json.load(stream).get("attempts", 0))

    def note_reply_attempt(self, job_id: str, reason: str) -> int:
        """Count one failed delivery attempt; the reply stays queued (G11)."""
        if not isinstance(reason, str) or not 1 <= len(reason) <= 200:
            raise QueueError("invalid reply failure reason")
        with self._locked():
            reply = self._path(job_id, "reply")
            if not self._regular(reply):
                raise QueueError("reply is not queued")
            with reply.open("r", encoding="utf-8") as stream:
                data = json.load(stream)
            data["attempts"] = int(data.get("attempts", 0)) + 1
            data["last_reason"] = reason
            data["last_attempt_ns"] = time.time_ns()
            self._write(reply, data)
            return data["attempts"]

    def quarantine_reply(self, job_id: str, reason: str) -> None:
        """Move a reply past its retry cap to an inspectable dead letter (G11)."""
        if not isinstance(reason, str) or not 1 <= len(reason) <= 200:
            raise QueueError("invalid reply failure reason")
        with self._locked():
            reply = self._path(job_id, "reply")
            if not self._regular(reply):
                raise QueueError("reply is not queued")
            dead = self._path(job_id, "reply.dead")
            if dead.exists() or dead.is_symlink():
                raise QueueError("reply already quarantined")
            with reply.open("r", encoding="utf-8") as stream:
                data = json.load(stream)
            data["attempts"] = int(data.get("attempts", 0)) + 1
            data["last_reason"] = reason
            data["exhausted_ns"] = time.time_ns()
            self._write(dead, data)
            reply.unlink()
            self._sync_dir()

    def cancel(self, job_id: str) -> bool:
        with self._locked():
            pending = self._path(job_id, "pending")
            if pending.is_symlink():
                raise QueueError("invalid pending job file")
            if not self._regular(pending):
                return False
            pending.unlink()
            self._sync_dir()
            return True

    def status(self, job_id: str) -> Dict[str, Any]:
        with self._locked():
            for suffix in ("done", "running", "pending"):
                path = self._path(job_id, suffix)
                if path.is_symlink():
                    raise QueueError("invalid job file")
                if self._regular(path):
                    if suffix == "done":
                        with path.open("r", encoding="utf-8") as stream:
                            return {"status": "finished", "ok": json.load(stream)["ok"]}
                    return {"status": suffix}
            raise QueueError("job not found")
