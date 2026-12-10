#!/usr/bin/env python3
"""noobia-autonomyd: run the autonomy harness on one host from a config file.

    noobia-autonomyd --check            # validate config and wiring, contact nothing
    noobia-autonomyd --once             # one harness step, then exit
    noobia-autonomyd                    # run until SIGTERM / SIGINT

The config is the Noob's one ``noob.json`` (version 2, HARNESS.md): its
``autonomy`` section plus services named by contact-book machine. The older
standalone ``/etc/noobia/autonomy.json`` shape below is still accepted, and is
the default only where no version-2 ``noob.json`` exists (or set
``$NOOBIA_AUTONOMY_CONFIG``). **Secrets are never inline**: only ``*_file``
paths are accepted, the files must not be group- or world-readable, and an
inline ``secret`` / ``token`` / ``key`` value is refused.

Example (Lynx)::

    {"host": "lynx",
     "view": {"backend": "file", "log_file": "/var/log/lynx/messages"},
     "aigel": {"url": "http://192.168.100.106:112/api/v1/chunk",
               "hmac_secret_file": "/etc/noobia/aigel-lynx.secret"},
     "adapter": {"path": "/usr/local/lib/noobia/lynx", "spec": "lynx_aigel_adapter:LynxAdapter",
                 "state_dir": "/var/lib/noobia/autonomy/lynx-adapter"},
     "ranker": {"store_file": "/var/lib/noobia/autonomy/patterns.json",
                "store_capacity": 200, "active_capacity": 100},
     "prioritizer": {"enabled": true, "map_file": "/var/lib/noobia/autonomy/priority_map.json",
                     "sources": ["wpa_supplicant", "kernel"]},
     "trigger": {"window_s": 60, "max_lines": 15},
     "harness": {"heartbeat_s": 300, "silence_s": 900, "max_per_hour": 30, "queue_max": 20},
     "kill_switch": "/etc/noobia/autonomy.disable",
     "interval_s": 1.0}

The prioritizer stage needs a reader with ``read_new_tagged(sources)`` (task V2).
Without one, the stage is disabled and the daemon says so.
"""

from __future__ import annotations

import argparse
import importlib
import json
import os
from pathlib import Path
import queue
import signal
import stat
import sys
import threading
import urllib.error
import urllib.request
try:
    from . import viewlog
except ImportError:
    import viewlog
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import agent_link  # noqa: E402
import aigel_client  # noqa: E402
import harness as harness_mod  # noqa: E402
import ranker as ranker_mod  # noqa: E402
import sense  # noqa: E402
import trigger  # noqa: E402

def _default_config() -> Path:
    if os.environ.get("NOOBIA_AUTONOMY_CONFIG"):
        return Path(os.environ["NOOBIA_AUTONOMY_CONFIG"])
    one = Path(os.environ.get("NOOB_CONFIG", "/etc/noobia/noob.json"))
    try:
        if json.loads(one.read_text(encoding="utf-8")).get("version") == 2:
            return one
    except (OSError, ValueError, AttributeError):
        pass
    return Path("/etc/noobia/autonomy.json")


DEFAULT_CONFIG = _default_config()
FORBIDDEN_INLINE = ("secret", "token", "key", "password", "api_key", "hmac_secret", "bearer")


class ConfigError(ValueError):
    pass


def _walk_inline_secrets(obj, path=""):
    if isinstance(obj, dict):
        for k, v in obj.items():
            where = f"{path}.{k}" if path else k
            if k.lower() in FORBIDDEN_INLINE and not k.endswith("_file"):
                raise ConfigError(f"inline secret '{where}' refused: use '{k}_file' with a private file")
            _walk_inline_secrets(v, where)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            _walk_inline_secrets(v, f"{path}[{i}]")


def load_config(path=DEFAULT_CONFIG):
    try:
        config = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ConfigError(f"cannot read config {path}: {exc}") from None
    if not isinstance(config, dict):
        raise ConfigError("config must be a JSON object")
    if config.get("version") == 2:  # the one noob.json: services resolved through the contact book
        _walk_inline_secrets(config)
        try:
            from noob import Noob
        except ImportError:
            from autonomy.noob import Noob
        noob = Noob.load(path)
        config = noob.autonomy_config()
        try:
            brain = noob.url("brain")
        except Exception:
            brain = None
        if isinstance(brain, str) and brain.startswith(("http://", "https://")) and "api.openai.com" not in brain:
            base = brain.rstrip("/")
            if base.endswith("/v1"):
                base = base[:-3]
            config.setdefault("trigger", {}).setdefault("gpu_status_url", base + "/gpu/status")
    _walk_inline_secrets(config)
    for key in ("host", "aigel", "adapter", "view"):
        if key not in config:
            raise ConfigError(f"config needs '{key}'")
    if not agent_link.HOST.match(str(config["host"])):
        raise ConfigError("bad host name")
    if not str(config["aigel"].get("url", "")).startswith(("http://", "https://")):
        raise ConfigError("aigel.url must be an http(s) URL")
    if ":" not in str(config["adapter"].get("spec", "")):
        raise ConfigError("adapter.spec must look like 'module:Class'")
    return config


def read_secret(path):
    p = Path(path)
    try:
        mode = p.stat().st_mode
    except OSError as exc:
        raise ConfigError(f"secret file {p}: {exc.strerror}") from None
    if mode & (stat.S_IRWXG | stat.S_IRWXO):
        raise ConfigError(f"secret file {p} must not be group/world accessible (chmod 600)")
    value = p.read_text(encoding="utf-8").strip()
    if not value or len(value) > 512 or "\n" in value:
        raise ConfigError(f"secret file {p} has an invalid value")
    return value


def syslog_line(line, ident="noobia-sense"):
    """Emit an already-formatted sense line (validated) at notice level."""
    if sense.parse_line(line) is None:
        raise ValueError("not a sense line")
    viewlog.write(ident, line)


def autonomy_logger(ident="noobia-autonomy"):
    def log(line):
        viewlog.write(ident, line[:900])
    return log


DEFAULT_VIEW_STATE = "/var/lib/noobia/autonomy/view-state.json"


def load_adapter(spec, path, state_dir, kill_switch, log):
    if path:
        sys.path.insert(0, str(path))
    module_name, class_name = spec.split(":", 1)
    cls = getattr(importlib.import_module(module_name), class_name)
    if not issubclass(cls, agent_link.Adapter):
        raise ConfigError(f"{spec} is not an agent_link.Adapter")
    return cls(state_dir, kill_switch=kill_switch, log=log)


COUNCIL_PRESENCE_FILE = "/var/lib/noobia/forge-talk/presence.json"
COUNCIL_FRESH_S = 120.0


def _make_council_hold_checker(path: str | None, cache_s: float = 2.0, fresh_s: float = COUNCIL_FRESH_S):
    """True while a Council of Noobia is open (Tom, 2026-12-03): the Noob hears only chat, so her
    senses wait in the window (held, never dropped) and arrive together after the Council.

    Nexus pushes `council` inside presence.json every ~20 s. A stale file (Nexus away for longer
    than `fresh_s`) never holds, so a lost Nexus cannot mute a Noob."""
    if not path:
        return lambda: False
    state = {"ts": -1e9, "hold": False}

    def check() -> bool:
        now = time.monotonic()
        if now - state["ts"] < cache_s:
            return state["hold"]
        hold = False
        try:
            data = json.loads(Path(path).read_text())
            fresh = time.time() - float(data.get("heartbeat") or 0) <= fresh_s
            hold = bool(fresh and data.get("council"))
        except (OSError, ValueError, TypeError):
            hold = False
        state["ts"], state["hold"] = now, hold
        return hold

    return check


def _make_gpu_busy_checker(url: str | None, cache_s: float = 0.4, timeout_s: float = 0.8):
    """Poll Nexus inference proxy /gpu/status with short caching; fail open if unreachable."""
    if not url:
        return lambda: False
    state = {"ts": 0.0, "busy": False}

    def check() -> bool:
        now = time.monotonic()
        if now - state["ts"] < cache_s:
            return state["busy"]
        busy = False
        try:
            with urllib.request.urlopen(url, timeout=timeout_s) as resp:
                if getattr(resp, "status", 200) == 200:
                    data = json.loads(resp.read(2048).decode("utf-8", errors="replace"))
                    busy = bool(data.get("busy", False))
        except (OSError, ValueError, urllib.error.URLError):
            busy = False
        state["ts"] = now
        state["busy"] = busy
        return busy

    return check


DEFAULT_REFLEX_DB = "/var/lib/noobia/reflex/reflexes.db"
DEFAULT_POWER_MODE = "/var/lib/noobia/power-mode"


class ReflexRunner:
    """Feeds every captured sense line to the Noob's reflex engine, off the main loop.

    Reflexes are deterministic: a regex on the line runs a local command (see
    reflex/engine.py). They run in one worker thread behind a bounded queue, so a
    slow script never delays the daemon; when the queue is full the oldest line
    is dropped and counted. Reflexes rest while the kill switch exists or the
    power mode is 'saving ...' (Principle 10).
    """

    def __init__(self, engine, *, log, kill_switch: Path, power_mode_file: Path,
                 timeout_s: float = 5.0, max_queue: int = 50, threaded: bool = True):
        self.engine, self.log, self.kill_switch = engine, log, kill_switch
        self.power_mode_file, self.timeout_s = power_mode_file, timeout_s
        self.engine.is_quiet = self.quiet
        self.queue: queue.Queue = queue.Queue(maxsize=max_queue)
        self.dropped = self.fired = self._seq = 0
        self.threaded = threaded
        if threaded:
            threading.Thread(target=self._work, name="reflexes", daemon=True).start()

    def quiet(self) -> bool:
        try:
            return self.power_mode_file.read_text(encoding="utf-8").strip().lower().startswith("saving")
        except OSError:
            return False

    def feed(self, line: str) -> None:
        if self.kill_switch.exists():
            return
        self._seq += 1
        item = (f"{time.time_ns()}-{self._seq}", line)
        if not self.threaded:
            self._run(*item)
            return
        while True:
            try:
                self.queue.put_nowait(item)
                return
            except queue.Full:
                try:
                    self.queue.get_nowait()
                    self.dropped += 1
                except queue.Empty:
                    pass

    def _work(self) -> None:
        while True:
            self._run(*self.queue.get())

    def _run(self, event_id: str, line: str) -> None:
        try:
            for r in self.engine.handle_event(event_id, line, timeout_s=self.timeout_s):
                if r["exit_code"] is not None:
                    self.fired += 1
                self.log(f"autonomyd reflex id={r['reflex_id']} exit={r['exit_code']} "
                         f"| {str(r['output'])[:160]}")
        except Exception as exc:  # a broken rule or database must never stop the daemon
            self.log(f"autonomyd reflex error: {type(exc).__name__}: {str(exc)[:160]}")


class _EventHooks:
    """NA-13/14 (Gwyn 2026-12-10): the harness tells the event store which captured lines
    it dropped on purpose (ignored + reason) and which went to the Noob (delivered, with the
    message ID as batch). The worker then acks the job's event IDs. Lookups only look back
    LOOKBACK_S, so an old identical line is never mistaken for a new one."""

    LOOKBACK_S = 86400.0

    def __init__(self, store, log):
        self.store, self.log = store, log

    def ignored(self, raw, reason):
        self.store.ignore_raw(raw, reason, time.time() - self.LOOKBACK_S)

    def ids_for(self, raw_lines):
        return self.store.captured_ids_for(list(raw_lines), time.time() - self.LOOKBACK_S)

    def delivered(self, event_ids, message_id):
        self.store.mark_delivered(list(event_ids), message_id)


def make_reflex_runner(config, kill_switch: Path, log):
    """A ReflexRunner when the Noob has a reflex database, else None (with the reason logged)."""
    rc = config.get("reflex", {})
    if not rc.get("enabled", True):
        log("autonomyd reflexes disabled in config")
        return None
    db = Path(rc.get("db_path", DEFAULT_REFLEX_DB))
    if not db.exists():
        log(f"autonomyd reflexes off: no reflex database at {db}")
        return None
    try:
        try:
            from reflex.engine import ReflexEngine
        except ImportError:
            from engine import ReflexEngine  # flat install next to autonomyd
        engine = ReflexEngine(db, noob_name=config["host"], cooldown_s=float(rc.get("cooldown_s", 2.0)))
    except Exception as exc:
        log(f"autonomyd reflexes off: {type(exc).__name__}: {str(exc)[:160]}")
        return None
    return ReflexRunner(engine, log=log, kill_switch=kill_switch,
                        power_mode_file=Path(rc.get("power_mode_file", DEFAULT_POWER_MODE)),
                        timeout_s=float(rc.get("timeout_s", 5.0)),
                        max_queue=int(rc.get("max_queue", 50)),
                        threaded=bool(rc.get("threaded", True)))


class Daemon:
    """Everything wired from config; collaborators can be overridden for tests."""

    def __init__(self, config, *, reader=None, client=None, adapter=None, emit=None,
                 log=None, clock=time.monotonic):
        self.config = config
        self.log = log or autonomy_logger()
        self.emit = emit or syslog_line
        kill = Path(config.get("kill_switch", agent_link.DEFAULT_KILL_SWITCH))
        self.kill_switch = kill
        self.reflexes = make_reflex_runner(config, kill, self.log)

        view = config["view"]
        if reader is None:
            import views
            # Start at the END of the view on first run and resume from a saved position
            # after a restart or respawn, so history is never replayed to Aigel as new.
            state_file = view.get("state_file", DEFAULT_VIEW_STATE)
            if state_file:
                try:
                    Path(state_file).parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                except OSError as exc:
                    self.log(f"autonomyd view position NOT persisted ({state_file}: {exc}); "
                             "starting at the end of the view on every start")
                    state_file = None
            reader = views.ViewReader("noobia-sense", backend=view.get("backend", "auto"),
                                      log_file=view.get("log_file"), state_file=state_file,
                                      start_at_end=bool(view.get("start_at_end", True)))
        self.reader = reader

        ev_cfg = config.get("events", {})
        ev_db = ev_cfg.get("db_path", "/var/lib/noobia/autonomy/events.db")
        self.event_store = None
        try:
            import events
            self.event_store = events.EventStore(ev_db, noob_name=config["host"])
        except Exception as exc:
            self.log(f"autonomyd events store not initialized: {exc}")
        if self.event_store is not None and hasattr(self.reader, "save_state"):
            # Commit captured lines before the view position moves (Gwyn 2026-11-29).
            self.reader.defer_save = True
        retain_days = ev_cfg.get("retain_days")
        self._retain_s = float(retain_days) * 86400 if retain_days else None
        self._pruned_at = None

        r = config.get("ranker", {})
        store_file = r.get("store_file")
        caps = {"store_capacity": int(r.get("store_capacity", 200)),
                "active_capacity": int(r.get("active_capacity", 100))}
        if store_file and Path(store_file).exists():
            self.ranker = ranker_mod.Ranker.load_patterns(store_file)
            self.ranker.store_capacity, self.ranker.active_capacity = (caps["store_capacity"],
                                                                       caps["active_capacity"])
        else:
            self.ranker = ranker_mod.Ranker([], **caps)
        self.store_file = store_file

        self.prioritizer, self.map_file, self.sources = None, None, []
        pz = config.get("prioritizer", {})
        if pz.get("enabled"):
            if hasattr(self.reader, "read_new_tagged"):
                import prioritizer as pz_mod
                self.sources = list(pz.get("sources", []))
                self.map_file = pz.get("map_file")
                if self.map_file and Path(self.map_file).exists():
                    self.prioritizer = pz_mod.Prioritizer.load_map(self.map_file, allowlist=set(self.sources))
                else:
                    self.prioritizer = pz_mod.Prioritizer([], sources=self.sources)
            else:
                self.log("autonomyd prioritizer disabled: view reader has no read_new_tagged (V2)")

        a = config["aigel"]
        if client is None:
            secret = read_secret(a["hmac_secret_file"]) if a.get("hmac_secret_file") else None
            client = aigel_client.AigelClient(endpoint_url=a["url"], hmac_secret=secret,
                                              host_id=config["host"],
                                              timeout_s=float(a.get("timeout_s", 15)),
                                              max_retries=int(a.get("max_retries", 2)))
        if adapter is None:
            ad = config["adapter"]
            adapter = load_adapter(ad["spec"], ad.get("path"),
                                   ad.get("state_dir", "/var/lib/noobia/autonomy/adapter"),
                                   kill, self.log)

        t = config.get("trigger", {})
        adapter_busy = getattr(adapter, "is_busy", lambda: False)
        council_hold = _make_council_hold_checker(t.get("council_hold_file", COUNCIL_PRESENCE_FILE))
        # Do NOT hold chunks on Nexus gpu_busy: worker.py reserves a Priority /gpu/ticket
        # BEFORE claiming .pending jobs, so flushing .pending while Secondary holds the GPU
        # is what puts Lynx into high_waiting to preempt Dushich!
        is_busy = lambda: bool(adapter_busy()) or bool(council_hold())
        chunker = trigger.Chunker(
            window_s=float(t.get("window_s", 60)), max_lines=int(t.get("max_lines", 15)),
            volume_resets_priority=bool(t.get("volume_resets_priority", True)),
            uniform_priority=int(t.get("uniform_priority", 0)),
            carry_priority=bool(t.get("carry_priority", True)),
            priority_threshold=int(t.get("priority_threshold", 20)),
            priority_mode=str(t.get("priority_mode", "legacy")),
            disabled=kill.exists,
            is_busy=is_busy)
        h = config.get("harness", {})
        hooks = _EventHooks(self.event_store, self.log) if self.event_store is not None else None
        self.harness = harness_mod.Harness(
            host=config["host"], read_new=self._read_new_and_capture, chunker=chunker,
            client=client, adapter=adapter, ranker=self.ranker, emit=self.emit, log=self.log,
            on_priority_rules=self._accept_rules,
            validate_pattern=lambda p: ranker_mod.validate_pattern(p, self.ranker.corpus),
            clock=clock, heartbeat_s=float(h.get("heartbeat_s", 300)),
            silence_s=float(h.get("silence_s", 900)),
            max_per_hour=int(h.get("max_per_hour", 30)), queue_max=int(h.get("queue_max", 20)),
            extra_heartbeat_fields=self._heartbeat_fields, disabled=kill.exists,
            event_hooks=hooks,
            combine=bool(h.get("combine", False)),
            aigel_enabled=bool(config["aigel"].get("enabled", True)),
            async_aigel=bool(h.get("async_aigel", False)))
        self.interval_s = float(config.get("interval_s", 1.0))
        self._dirty = False
        self._pending_state_file = (
            Path(config["ranker"]["store_file"]).parent / "pending_state.json"
            if config.get("ranker", {}).get("store_file") else None
        )
        self._load_pending_state()

    def _load_pending_state(self):
        if not self._pending_state_file or not self._pending_state_file.is_file():
            return
        try:
            data = json.loads(self._pending_state_file.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                if hasattr(self.harness.chunker, "restore") and data.get("chunker"):
                    self.harness.chunker.restore(data["chunker"])
                if hasattr(self.harness, "restore_pending") and data.get("pending_deliveries"):
                    self.harness.restore_pending(data["pending_deliveries"])
                self.log("autonomyd restored pending chunker/delivery state")
        except Exception as exc:
            self.log(f"autonomyd pending state restore failed: {type(exc).__name__}: {str(exc)[:120]}")

    def _save_pending_state(self):
        if not self._pending_state_file:
            return
        try:
            data = {
                "chunker": self.harness.chunker.snapshot() if hasattr(self.harness.chunker, "snapshot") else {},
                "pending_deliveries": self.harness.snapshot_pending() if hasattr(self.harness, "snapshot_pending") else [],
            }
            self._pending_state_file.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._pending_state_file.with_suffix(".tmp")
            tmp.write_text(json.dumps(data), encoding="utf-8")
            os.replace(tmp, self._pending_state_file)
        except Exception:
            pass

    def _read_new_and_capture(self):
        lines = self.reader.read_new()
        if self.reflexes is not None:
            for line in lines:
                if "autonomy heartbeat" not in line and "status.sample" not in line:
                    self.reflexes.feed(line)
        if self.event_store and lines:
            failed = 0
            for line in lines:
                if "autonomy heartbeat" in line or "status.sample" in line:
                    continue
                try:
                    self.event_store.capture(line, origin=self.config["host"])
                except Exception as exc:
                    failed += 1
                    error = exc
            if failed:
                self.log(f"autonomyd events capture failed for {failed}/{len(lines)} lines: "
                         f"{type(error).__name__}: {str(error)[:160]}")
        if getattr(self.reader, "defer_save", False):
            self.reader.save_state()
        return lines

    def _maybe_prune(self):
        if not self._retain_s or self.event_store is None:
            return
        now = time.monotonic()
        if self._pruned_at is not None and now - self._pruned_at < 3600:
            return
        self._pruned_at = now
        try:
            removed = self.event_store.prune(time.time() - self._retain_s)
            if removed:
                self.log(f"autonomyd events pruned {removed} older than {self._retain_s / 86400:g} days")
        except Exception as exc:
            self.log(f"autonomyd events prune failed: {type(exc).__name__}: {str(exc)[:160]}")

    def _heartbeat_fields(self):
        if not self.prioritizer:
            return {}
        dropped = self.prioritizer.total_dropped
        return {"dropped": dropped} if dropped > 0 else {}

    def _accept_rules(self, rules):
        if self.prioritizer is None:
            self.log(f"autonomyd priority_rules ignored n={len(rules)}: prioritizer not running")
            return
        for rule in rules:
            try:
                self.prioritizer.add_rule(rule, origin="aigel")
                self.log(f"autonomyd priority rule accepted id={rule.get('id')}")
                self._dirty = True
            except (ValueError, TypeError, KeyError) as exc:
                self.log(f"autonomyd priority rule rejected id={rule.get('id') if isinstance(rule, dict) else None}: {str(exc)[:160]}")

    def _prioritize(self, now):
        if self.prioritizer is None:
            return 0
        emitted = 0
        for ident, text in self.reader.read_new_tagged(self.sources):
            line = self.prioritizer.process(ident, text, now)
            if line:
                self.emit(line)
                emitted += 1
        return emitted

    def step(self):
        self._maybe_prune()
        now = self.harness.clock()
        if self.kill_switch.exists():
            # Kill switch: raw lines are read only to be discarded, so the prioritizer
            # emits nothing now and replays nothing when the switch is lifted.
            if self.prioritizer is not None:
                self.reader.read_new_tagged(self.sources)
            summary = self.harness.step()
            summary["prioritized"] = 0
            return summary
        emitted = self._prioritize(now)
        summary = self.harness.step()
        summary["prioritized"] = emitted
        if self._dirty or summary.get("delivered") or summary.get("chunks"):
            self.save()
        if summary.get("lines") or summary.get("chunks") or summary.get("delivered") or summary.get("queued"):
            self._save_pending_state()
        return summary

    def save(self):
        if self.store_file:
            self.ranker.save_patterns(self.store_file)
        if self.prioritizer is not None and self.map_file:
            self.prioritizer.save_map(self.map_file)
        self._save_pending_state()
        self._dirty = False

    def check(self):
        return {"ok": True, "host": self.config["host"],
                "view_backend": getattr(self.reader, "backend", "custom"),
                "aigel_url": self.config["aigel"]["url"],
                "adapter": self.config["adapter"]["spec"],
                "patterns": len(self.ranker.store),
                "prioritizer": (f"{len(self.prioritizer.rules)} rules, sources={self.sources}"
                                if self.prioritizer is not None else "disabled"),
                "kill_switch": str(self.kill_switch),
                "kill_switch_active": self.kill_switch.exists()}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--config", default=str(DEFAULT_CONFIG))
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="validate and print wiring; contact nothing")
    mode.add_argument("--once", action="store_true", help="run one step and exit")
    args = parser.parse_args(argv)
    try:
        daemon = Daemon(load_config(args.config))
    except (ConfigError, ImportError, OSError) as exc:
        print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}))
        return 1
    if args.check:
        print(json.dumps(daemon.check(), sort_keys=True))
        return 0
    if args.once:
        print(json.dumps(daemon.step(), sort_keys=True))
        return 0
    stopping = []
    signal.signal(signal.SIGTERM, lambda *_: stopping.append(1))
    signal.signal(signal.SIGINT, lambda *_: stopping.append(1))
    daemon.log(f"autonomyd started host={daemon.config['host']}")
    while not stopping:
        try:
            daemon.step()
        except Exception as exc:  # never die silently; the supervisor restarts on exit
            daemon.log(f"autonomyd step error: {type(exc).__name__}: {str(exc)[:200]}")
        time.sleep(daemon.interval_s)
    daemon.save()
    daemon.log("autonomyd stopped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
