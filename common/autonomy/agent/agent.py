#!/usr/bin/env python3
"""The common Noob agent: one turn of SENSE or CHAT on the Responses API (HARNESS.md H4).

Every Noob runs this same code. What makes it hers lives in her one
``noob.json`` (version 2): her description (``agents_md``, and the life-story
aware ``memory.effective``), her inference services (named by contact-book
machine), her tool folders, and an ``agent`` section with her body's
vocabulary (which tools a perception may use, which phrases speak for an
action). Her conversation memory lives in her one ``memory.db``.

    agent.py --stdin            one private prompt on stdin, the reply on stdout
    agent.py "CHAT: hello"      the same, from arguments

Grown from Lynx's own agent (lynx/tools/agent/lynx_agent.py, LNX-73 broker,
Tom's one-call reflexes of 2026-11-24, Banshee's Round-2 data reads and
anti-repetition fix of 2026-12-02); behaviour is unchanged for her.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import ctypes
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request

HERE = Path(__file__).resolve().parent
for _p in (str(HERE.parent), str(HERE.parent.parent)):  # autonomy/ (tool_registry, stream_logger) and its parent
    if _p not in sys.path:
        sys.path.insert(0, _p)

try:
    from autonomy.noob import Noob
    from autonomy.memory.store import MemoryStore
except ImportError:  # on Nexus: common.autonomy.*
    from common.autonomy.noob import Noob  # type: ignore
    from common.autonomy.memory.store import MemoryStore  # type: ignore

NAME = re.compile(r'[a-z][a-z0-9_]{0,63}\Z')
SENSE_PREFIX = 'SENSE:'
CHAT_PREFIX = 'CHAT:'
LEGACY_SENSE_PREFIX = '[sense]'   # jobs queued before 2026-11-24
NO_THINKING = {'effort': 'none'}
EFFECTIVE_MAX_CHARS = 12000
ACTIVE_TURNS_MAX = 12
ACTIVE_CHARS_MAX = 6000
SHIFT_BATCH = 6
SUMMARY_MAX_CHARS = 1800


@dataclass
class Settings:
    """Everything Noob-specific the agent needs, read from her noob.json."""
    name: str = 'noob'
    agents_md: Path = Path('/etc/noobia/AGENTS.md')
    effective: Path | None = None
    memory_db: Path | None = None
    conversation_file: Path = Path('/var/lib/noobia/agent/conversation.json')  # only if memory.db is not writable
    tools_dir: Path = Path('/usr/local/share/noobia/agent-tools')
    dropin_dir: Path | None = Path('/var/lib/noobia/tools')
    broker: Path = Path('/run/noobia-agent/tool-broker.sock')
    audit: Path = Path('/var/log/noobia-agent.jsonl')
    power_mode: Path = Path('/var/lib/noobia/power-mode')
    backends: list = field(default_factory=list)
    one_round: bool = True
    max_tool_rounds: int = 3                     # rounds of tool use per chat turn (agent.max_tool_rounds)
    speak_tool: str | None = None                # her voice tool, when not 'speak' or '<name>_speech'
    speak_replies: bool = False                  # speak every written chat reply aloud (Tom, 2026-12-13, Iris)
    sense_tools: frozenset = frozenset()          # empty = every tool
    sense_excluded: frozenset = frozenset()
    data_tools: frozenset = frozenset()           # a call to one of these earns a second round
    speech_tools: frozenset = frozenset({'speak'})
    action_phrases: dict = field(default_factory=dict)   # tool -> what she says when she acted silently
    feeling_phrases: list = field(default_factory=list)  # [[words], phrase] matched against a SENSE prompt
    context_files: list = field(default_factory=list)    # [{"when": words, "file": path, "max_chars": n, "label": text}]
    allow_cloud_fallback: bool = False                   # G1: explicit consent gate (default off)
    cloud_daily_token_limit: int = 0                     # 0 = track only, no local daily cutoff
    cloud_usage_file: Path | None = None                 # UTC-day/hour/min local token ledger
    token_counter_url: str | None = None                 # shared Nexus token-counter server (services.token_counter)

    @classmethod
    def from_noob(cls, noob: Noob) -> 'Settings':
        cfg = noob.config
        a = cfg.get('agent') or {}
        w = a.get('worker') or {}
        mem = cfg.get('memory') or {}
        tools = cfg.get('tools') or {}
        paths = cfg.get('paths') or {}
        s = cls(name=noob.name, agents_md=noob.agents_md, memory_db=noob.memory_db,
                effective=Path(mem['effective']) if mem.get('effective') else None,
                backends=noob.brain_backends(private=False))
        for attr, value in (('conversation_file', a.get('conversation_file')), ('tools_dir', tools.get('dir')),
                            ('broker', a.get('broker')), ('audit', a.get('audit')),
                            ('power_mode', paths.get('power_mode'))):
            if value:
                setattr(s, attr, Path(value))
        if 'allow_cloud_fallback' in a:
            s.allow_cloud_fallback = bool(a['allow_cloud_fallback'])
        elif 'allow_cloud_fallback' in w:
            s.allow_cloud_fallback = bool(w['allow_cloud_fallback'])
        if 'cloud_daily_token_limit' in a:
            s.cloud_daily_token_limit = max(0, int(a['cloud_daily_token_limit']))
        elif 'cloud_daily_token_limit' in w:
            s.cloud_daily_token_limit = max(0, int(w['cloud_daily_token_limit']))
        if a.get('cloud_usage_file'):
            s.cloud_usage_file = Path(a['cloud_usage_file'])
        else:
            s.cloud_usage_file = s.conversation_file.parent / 'cloud_usage.json'
        s.token_counter_url = noob.url('token_counter')
        if 'dropin' in tools:
            s.dropin_dir = Path(tools['dropin']) if tools['dropin'] else None
        for attr in ('sense_tools', 'sense_excluded', 'data_tools', 'speech_tools'):
            if attr in a:
                setattr(s, attr, frozenset(a[attr]))
        for attr in ('one_round', 'action_phrases', 'feeling_phrases', 'context_files', 'speak_tool', 'speak_replies'):
            if attr in a:
                setattr(s, attr, a[attr])
        if 'max_tool_rounds' in a:
            s.max_tool_rounds = max(2, min(int(a['max_tool_rounds']), 8))
        return s


_SETTINGS: Settings | None = None


def settings() -> Settings:
    global _SETTINGS
    if _SETTINGS is None:
        _SETTINGS = Settings.from_noob(Noob.load())
    return _SETTINGS


def use(new: Settings) -> None:
    """Replace the settings (tests, or a host that builds its own)."""
    global _SETTINGS
    _SETTINGS = new


# -- who she is --------------------------------------------------------------------------
def effective_instructions(path=None):
    """Her life-story-aware description if readable, else her AGENTS.md, else one plain line."""
    s = settings()
    for candidate in ([Path(path)] if path else [s.effective, s.agents_md]):
        if not candidate:
            continue
        try:
            text = Path(candidate).read_text(encoding='utf-8', errors='replace').strip()
        except OSError:
            continue
        if text:
            return text[:EFFECTIVE_MAX_CHARS]
    return f'You are {s.name.capitalize()}, a Noob of Noobia. Speak briefly and plainly.'


def is_sense(prompt):
    p = prompt.lstrip()
    return p.startswith(SENSE_PREFIX) or p.startswith(LEGACY_SENSE_PREFIX)


# -- inference ---------------------------------------------------------------------------
def read_key(path):
    key = Path(path).read_text().strip()
    if not key or len(key) > 512 or '\n' in key or '\r' in key:
        raise RuntimeError('Invalid inference credential')
    return key


def healthy(url, timeout=2.0):
    health = url.rstrip('/')
    health = (health[:-3] if health.endswith('/v1') else health) + '/health'
    try:
        with urllib.request.urlopen(urllib.request.Request(health, headers={'User-Agent': 'NoobAgent/1'}),
                                    timeout=timeout) as response:
            return response.status == 200
    except urllib.error.HTTPError:
        return True   # the host answered; an HTTP failure must not silently spend cloud credits
    except (OSError, urllib.error.URLError):
        return False


def _utc_day(now=None) -> str:
    return time.strftime('%Y-%m-%d', time.gmtime(time.time() if now is None else now))


def _utc_hour(now=None) -> str:
    return time.strftime('%Y-%m-%dT%H', time.gmtime(time.time() if now is None else now))


def _utc_minute(now=None) -> str:
    return time.strftime('%Y-%m-%dT%H:%M', time.gmtime(time.time() if now is None else now))


def _remote_counter_post(endpoint: str, payload: dict, timeout: float = 1.5) -> dict | None:
    base = settings().token_counter_url
    if not base:
        return None
    req = urllib.request.Request(
        base.rstrip('/') + endpoint,
        data=json.dumps(payload, ensure_ascii=True).encode('utf-8'),
        headers={'Content-Type': 'application/json', 'User-Agent': 'NoobAgent/1'},
        method='POST',
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status == 200:
                data = json.load(resp)
                return data if isinstance(data, dict) else None
    except Exception:
        return None
    return None


def _usage_path(path=None) -> Path:
    if path is not None:
        return Path(path)
    s = settings()
    return s.cloud_usage_file or (s.conversation_file.parent / 'cloud_usage.json')


def read_cloud_usage(path=None, now=None) -> dict:
    """UTC-day + UTC-hour + UTC-minute cloud token/request ledger."""
    today = _utc_day(now)
    hour = _utc_hour(now)
    minute = _utc_minute(now)
    p = _usage_path(path)
    try:
        data = json.loads(p.read_text(encoding='utf-8'))
        if isinstance(data, dict) and data.get('date') == today:
            raw_bp = data.get('by_provider') if isinstance(data.get('by_provider'), dict) else {}
            by_provider = {}
            for k, v in raw_bp.items():
                if not isinstance(v, dict):
                    continue
                same_hr = v.get('hour') == hour
                same_min = v.get('minute') == minute
                by_provider[str(k)] = {
                    'tokens': max(0, int(v.get('tokens', 0))),
                    'calls': max(0, int(v.get('calls', 0))),
                    'hour': hour,
                    'hour_tokens': max(0, int(v.get('hour_tokens', 0))) if same_hr else 0,
                    'hour_calls': max(0, int(v.get('hour_calls', 0))) if same_hr else 0,
                    'minute': minute,
                    'minute_calls': max(0, int(v.get('minute_calls', 0))) if same_min else 0,
                }
            return {'date': today, 'tokens': max(0, int(data.get('tokens', 0))),
                    'calls': max(0, int(data.get('calls', 0))), 'by_provider': by_provider}
    except (OSError, ValueError, TypeError):
        pass
    return {'date': today, 'tokens': 0, 'calls': 0, 'by_provider': {}}


def record_cloud_usage(usage, path=None, now=None, provider=None, model='') -> dict:
    """Add one cloud call's usage to the local ledger and shared Nexus token-counter server."""
    state = read_cloud_usage(path=path, now=now)
    hour = _utc_hour(now)
    minute = _utc_minute(now)
    delta = 0
    in_tok = 0
    out_tok = 0
    if isinstance(usage, dict):
        in_tok = max(0, int(usage.get('input_tokens', 0) or 0))
        out_tok = max(0, int(usage.get('output_tokens', 0) or 0))
        total = usage.get('total_tokens')
        if not isinstance(total, int):
            total = in_tok + out_tok
        delta = max(0, int(total))
        state['tokens'] += delta
        state['calls'] += 1
        if provider:
            bp = state.setdefault('by_provider', {})
            cur = bp.get(provider) or {'tokens': 0, 'calls': 0, 'hour': hour, 'hour_tokens': 0,
                                       'hour_calls': 0, 'minute': minute, 'minute_calls': 0}
            same_hr = cur.get('hour') == hour
            same_min = cur.get('minute') == minute
            bp[provider] = {
                'tokens': int(cur.get('tokens', 0)) + delta,
                'calls': int(cur.get('calls', 0)) + 1,
                'hour': hour,
                'hour_tokens': (int(cur.get('hour_tokens', 0)) if same_hr else 0) + delta,
                'hour_calls': (int(cur.get('hour_calls', 0)) if same_hr else 0) + 1,
                'minute': minute,
                'minute_calls': (int(cur.get('minute_calls', 0)) if same_min else 0) + 1,
            }
    p = _usage_path(path)
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix('.tmp')
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(state, f, ensure_ascii=True)
        os.replace(tmp, p)
    except OSError:
        pass
    if provider and path is None and now is None:
        _remote_counter_post('/v1/record', {
            'provider': provider, 'noob': settings().name, 'model': model,
            'input_tokens': in_tok, 'output_tokens': out_tok, 'total_tokens': delta,
        })
    return state


def cloud_budget_ok(path=None, limit=None, now=None, provider=None,
                    hourly_token_limit=0, daily_request_limit=0,
                    hourly_request_limit=0, minute_request_limit=0) -> bool:
    cap = settings().cloud_daily_token_limit if limit is None else int(limit)
    h_tok = int(hourly_token_limit or 0)
    d_req = int(daily_request_limit or 0)
    h_req = int(hourly_request_limit or 0)
    m_req = int(minute_request_limit or 0)
    if cap <= 0 and h_tok <= 0 and d_req <= 0 and h_req <= 0 and m_req <= 0:
        return True
    if provider and path is None and now is None:
        remote = _remote_counter_post('/v1/check', {
            'provider': provider, 'noob': settings().name,
            'daily_token_limit': cap, 'hourly_token_limit': h_tok,
            'daily_request_limit': d_req, 'hourly_request_limit': h_req,
            'minute_request_limit': m_req,
        })
        if remote is not None and 'allowed' in remote:
            return bool(remote['allowed'])
    state = read_cloud_usage(path=path, now=now)
    entry = (state.get('by_provider') or {}).get(provider, {}) if provider else state
    used_tok = int(entry.get('tokens', 0))
    used_calls = int(entry.get('calls', 0))
    used_htok = int(entry.get('hour_tokens', 0))
    used_hcalls = int(entry.get('hour_calls', 0))
    used_mcalls = int(entry.get('minute_calls', 0))
    if cap > 0 and used_tok >= cap:
        return False
    if h_tok > 0 and used_htok >= h_tok:
        return False
    if d_req > 0 and used_calls >= d_req:
        return False
    if h_req > 0 and used_hcalls >= h_req:
        return False
    if m_req > 0 and used_mcalls >= m_req:
        return False
    return True


def _provider_name(base: str, model: str) -> str:
    norm = base.rstrip('/')
    for b in settings().backends:
        burl = str(b.get('base_url', '')).rstrip('/')
        burl = burl[:-3] if burl.endswith('/v1') else burl
        if burl == norm and (not model or b.get('model') == model):
            return str(b.get('name') or 'cloud')
    if 'groq.com' in norm:
        return 'groq'
    if 'openrouter.ai' in norm:
        return 'openrouter'
    if 'openai.com' in norm:
        return 'openai'
    if 'deepseek.com' in norm:
        return 'deepseek'
    return 'cloud'


def _cloud_candidates(key_reader=read_key, exclude_providers=frozenset()):
    """Ordered list of usable (base, model, key, 'cloud', provider_name) cloud backends."""
    s = settings()
    if not s.allow_cloud_fallback:
        return []
    want_provider = os.environ.get('NOOBIA_CLOUD_PROVIDER', '').strip()
    clouds = [b for b in s.backends if b.get('tier') == 'cloud']
    if want_provider:
        clouds = ([b for b in clouds if b.get('name') == want_provider]
                  + [b for b in clouds if b.get('name') != want_provider])
    out = []
    for b in clouds:
        pname = str(b.get('name') or 'cloud')
        if pname in exclude_providers:
            continue
        key_path = b.get('key_path')
        cap = int(b.get('daily_token_limit', 0) or 0) or s.cloud_daily_token_limit
        if not key_path or not cloud_budget_ok(
                limit=cap, provider=pname,
                hourly_token_limit=b.get('hourly_token_limit', 0),
                daily_request_limit=b.get('daily_request_limit', 0),
                hourly_request_limit=b.get('hourly_request_limit', 0),
                minute_request_limit=b.get('minute_request_limit', 0)):
            continue
        try:
            key = key_reader(key_path)
        except (OSError, RuntimeError):
            continue
        base = b.get('base_url', '')
        out.append(((base[:-3] if base.endswith('/v1') else base), b.get('model', ''), key, 'cloud', pname))
    return out


def backend(check=healthy, key_reader=read_key):
    """(base_url without /v1, model, key, tier): first healthy private tier, then gated cloud.

    G1 consent gate: cloud tiers are skipped unless settings().allow_cloud_fallback is True
    and per-provider daily/hourly token and request caps are not exceeded.
    When NOOBIA_CLOUD_SPILLOVER=1 (or NOOBIA_CLOUD_PROVIDER=<name>) is set and cloud fallback
    is allowed, cloud is tried first.
    """
    s = settings()
    allow_cloud = bool(s.allow_cloud_fallback)
    eligible = [b for b in s.backends if b.get('tier') != 'cloud' or allow_cloud]
    want_provider = os.environ.get('NOOBIA_CLOUD_PROVIDER', '').strip()
    if allow_cloud and want_provider:
        eligible = ([b for b in eligible if b.get('tier') == 'cloud' and b.get('name') == want_provider]
                    + [b for b in eligible if not (b.get('tier') == 'cloud' and b.get('name') == want_provider)])
    elif allow_cloud and os.environ.get('NOOBIA_CLOUD_SPILLOVER') == '1':
        eligible = ([b for b in eligible if b.get('tier') == 'cloud']
                    + [b for b in eligible if b.get('tier') != 'cloud'])
    for i, b in enumerate(eligible):
        tier, base = b.get('tier', ''), b.get('base_url', '')
        last = i == len(eligible) - 1
        # The health check only chooses between tiers. With nothing after this one, a slow
        # check (Iris's Wi-Fi, 2026-12-13) must not lose the turn: try the request itself.
        if tier in ('nexus', 'local') and not last and not check(base):
            continue
        key_path = b.get('key_path')
        if tier == 'cloud':
            cap = int(b.get('daily_token_limit', 0) or 0) or s.cloud_daily_token_limit
            if not key_path or not cloud_budget_ok(
                    limit=cap, provider=b.get('name'),
                    hourly_token_limit=b.get('hourly_token_limit', 0),
                    daily_request_limit=b.get('daily_request_limit', 0),
                    hourly_request_limit=b.get('hourly_request_limit', 0),
                    minute_request_limit=b.get('minute_request_limit', 0)):
                continue
        try:
            key = key_reader(key_path) if key_path else ''
        except (OSError, RuntimeError):
            continue
        return (base[:-3] if base.endswith('/v1') else base), b.get('model', ''), key, tier
    raise RuntimeError('All configured brain backends are unavailable or unauthenticated')


def request(base, key, payload, timeout=None):
    url = base.rstrip('/')
    if not url.endswith('/v1'):
        url += '/v1'
    is_cloud = any(h in url for h in ('api.openai.com', 'api.deepseek.com', 'api.groq.com', 'openrouter.ai'))
    headers = {'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json', 'User-Agent': 'NoobAgent/1'}
    ticket = os.environ.pop('NOOBIA_GPU_TICKET', '').strip()
    if ticket and not is_cloud:
        headers['X-Noobia-Ticket'] = ticket
    req_timeout = (45 if is_cloud else 300) if timeout is None else timeout
    query = urllib.request.Request(url + '/responses', data=json.dumps(payload).encode(),
        headers=headers, method='POST')
    try:
        with urllib.request.urlopen(query, timeout=req_timeout) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f'Inference HTTP {exc.code}') from None
    except (urllib.error.URLError, TimeoutError):
        raise RuntimeError('Inference service unavailable') from None


def is_power_saving() -> bool:
    try:
        path = settings().power_mode
        if path.is_file():
            return path.read_text(encoding='utf-8', errors='ignore').strip().lower().startswith('saving')
    except Exception:
        pass
    return False



FREE_TIME_POOL = ('explore_airwaves', 'check_my_body', 'feel_the_room', 'music_box', 'journal',
                  'forge_say', 'take_photo', 'ask_dushich', 'scan_network', 'scan_cellular',
                  'iris_light_pattern_play', 'iris_screen_text', 'iris_display_start',
                  'iris_vm_write', 'iris_sound')


def free_time_picks(entries, exclude, turns, speech=frozenset(), k=4, rng=None):
    """Up to k free-time suggestions, fairly rotated (Gwyn 2026-12-05).

    The old pool always offered its first four names, so the same tools won every quiet moment.
    Now: tools never used in the remembered turns come first, then the least recently used; ties
    are shuffled, so each quiet moment can suggest something different.
    """
    import random
    rng = rng or random
    pool = list(FREE_TIME_POOL) + [n for n in entries
                                   if n.endswith(('_display_pose', '_media_play', '_flashlight_pulse'))]
    if 'iris_vm_write' in entries:
        # Offer creative tools and their read-only companions. Never suggest
        # configuration, surveillance, deletion, or the legacy VM loader.
        pool += ['my_shelf', 'iris_pictures', 'iris_light_pattern_set', 'iris_led',
                 'iris_display_status', 'iris_cases', 'iris_discovery_of_the_day',
                 'iris_phrase_say', 'iris_phrase_set', 'iris_climate', 'iris_distance',
                 'iris_light', 'iris_evidence_list', 'letters']
    avail = [t for t in dict.fromkeys(pool) if t in entries and t not in exclude]
    last_used = {}
    for idx, item in enumerate(turns):
        for t in (item.get('tools') or []):
            if t not in speech:
                last_used[t] = idx
    rng.shuffle(avail)
    avail.sort(key=lambda t: last_used.get(t, -1))
    return avail[:k]


# -- tools ---------------------------------------------------------------------------------
class Catalog:
    def __init__(self, directory=None, dropin_dir=None):
        s = settings()
        self.directory = Path(directory or s.tools_dir)
        if dropin_dir is not None:
            self.dropin_dir = Path(dropin_dir)
        elif directory is None or Path(directory) == s.tools_dir:
            self.dropin_dir = s.dropin_dir
        else:
            self.dropin_dir = None

    def _dropin_registry(self):
        if self.dropin_dir is None or not self.dropin_dir.is_dir():
            return None
        try:
            from tool_registry import ToolRegistry
            return ToolRegistry([self.dropin_dir])
        except Exception:
            return None

    def dropin_names(self):
        reg = self._dropin_registry()
        return frozenset(reg.discover().keys()) if reg is not None else frozenset()

    def entries(self):
        entries = {}
        for manifest in sorted(self.directory.glob('*.json')):
            name = manifest.stem
            script = manifest.with_suffix('.sh')
            if not NAME.fullmatch(name) or script.is_symlink() or not script.is_file():
                continue
            meta = json.loads(manifest.read_text())
            schema = meta.get('inputSchema') or meta.get('parameters')
            if not isinstance(schema, dict):
                continue
            entries[name] = (script, meta)
        reg = self._dropin_registry()
        if reg is not None:
            for name, item in reg.discover().items():
                entries[name] = (item['executable'], {
                    'description': item['description'], 'parameters': item['parameters'],
                    'timeout': item['timeout'], '_dropin': True})
        return entries

    def definitions(self, exclude=frozenset(), notes=None):
        notes = notes or {}
        return [dict(type='function', name=name,
                     description=(meta.get('description', '') + notes.get(name, '')).strip(),
                     parameters=meta.get('inputSchema') or meta.get('parameters', {}), strict=False)
                for name, (_, meta) in self.entries().items() if name not in exclude]

    def media_note(self):
        """The sound and image names, so a one-call reflex need not look them up."""
        catalog_tool = next((n for n in self.entries() if n.endswith('media_catalog')), None)
        if not catalog_tool:
            return ''
        answer = self.run(catalog_tool, {})
        try:
            data = json.loads(answer.get('output', '') or '{}')
        except ValueError:
            return ''
        sounds, images = data.get('sounds') or [], data.get('images') or []
        if not (sounds or images):
            return ''
        return (' Sounds (kind "sound"): ' + ', '.join(sounds) + '.' if sounds else '') + \
               (' Images (kind "image"): ' + ', '.join(images) + '.' if images else '')

    def _similar(self, name, exclude=frozenset()):
        """Tools the Noob may have meant by a name that does not exist ("lyx_media_play", "say")."""
        import difflib
        names = sorted(set(self.entries()) - set(exclude))
        wanted = str(name).lower()
        near = difflib.get_close_matches(wanted, names, n=3, cutoff=0.75)
        near += [n for n in names if wanted in n.split('_')]
        if wanted in ('say', 'talk', 'speech'):
            near = [n for n in names if n == 'speak'] + near
        return list(dict.fromkeys(near))[:4]

    def _dispatch_unchecked(self, name, arguments, exclude=frozenset()):
        result = self._dispatch(name, arguments, exclude)
        error = str(result.get('error', '')).lower()
        # A Noob without a root broker (Iris: every tool is a drop-in) hears "broker unavailable" for a wrong name.
        if error in ('unknown tool', 'invalid tool name') or (
                error.startswith('tool broker unavailable') and name not in self.entries()):
            near = self._similar(name, exclude)
            result = {**result, 'error': f'There is no tool called {str(name)[:60]!r}; nothing was done.'
                      + (' Did you mean ' + ' or '.join(near) + '?' if near else '')}
        return result

    def _dispatch(self, name, arguments, exclude=frozenset()):
        if name in exclude:
            return {'ok': False, 'error': 'Tool not available for this kind of job'}
        reg = self._dropin_registry()
        if reg is not None and name in reg.discover():
            return reg.run(name, arguments, exclude=exclude)
        if os.geteuid() != 0:
            return broker_call(name, arguments, exclude)
        entry = self.entries().get(name)
        if entry is None:
            return {'ok': False, 'error': 'Unknown tool'}
        script, meta = entry
        schema = meta.get('inputSchema') or meta.get('parameters', {})
        if not isinstance(arguments, dict) or set(arguments) - set(schema.get('properties', {})):
            return {'ok': False, 'error': 'Invalid tool arguments'}
        if any(f not in arguments for f in schema.get('required', [])):
            return {'ok': False, 'error': 'Missing tool argument'}
        timeout = min(180, max(1, int(meta.get('timeout', 10))))
        env = {k: v for k, v in os.environ.items()
               if 'KEY' not in k.upper() and not k.startswith(('OPENAI_', 'NOOBIA_INFERENCE_'))}
        try:
            result = subprocess.run(['/bin/sh', str(script)], input=json.dumps(arguments),
                                    capture_output=True, text=True, timeout=timeout, env=env, check=False)
            return {'ok': result.returncode == 0, 'exit_code': result.returncode,
                    'output': (result.stdout + result.stderr)[-8000:]}
        except (OSError, subprocess.TimeoutExpired):
            return {'ok': False, 'error': 'Tool unavailable or timed out'}

    def run(self, name, arguments, exclude=frozenset(), call_id=None, ledger=None):
        """Dispatch one tool/speech call, recording a durable pre-call receipt whenever a
        job ID and action ledger are active (covers model calls and generated speech)."""
        job_id = os.environ.get('NOOBIA_AGENT_JOB_ID', '').strip()
        active_ledger = ledger
        if active_ledger is None and job_id:
            ledger_path = os.environ.get('NOOBIA_ACTION_LEDGER', '').strip()
            if ledger_path:
                try:
                    from autonomy.agent.action_ledger import ActionLedger
                except ImportError:
                    from common.autonomy.agent.action_ledger import ActionLedger  # type: ignore
                active_ledger = ActionLedger(ledger_path)
        if active_ledger is None or not job_id:
            return self._dispatch_unchecked(name, arguments, exclude)

        try:
            from autonomy.agent.action_ledger import args_digest
        except ImportError:
            from common.autonomy.agent.action_ledger import args_digest  # type: ignore

        seq = getattr(self, '_ledger_seq', 0) + 1
        self._ledger_seq = seq
        cid = str(call_id).strip() if call_id else f'local-{seq}-{name}-{args_digest(arguments)[:8]}'
        action, cached = active_ledger.begin(job_id, cid, name, arguments)
        if action != 'run':
            return cached
        res = {'ok': False, 'error': 'Tool execution aborted'}
        try:
            res = self._dispatch_unchecked(name, arguments, exclude)
            return res
        finally:
            active_ledger.finish(job_id, cid, res)


def broker_call(name, arguments, exclude=frozenset(), path=None, timeout=200):
    """Run one tool through the root tool broker (LNX-73): one JSON line each way."""
    import socket
    line = json.dumps({'tool': name, 'args': arguments, 'exclude': sorted(exclude)}) + '\n'
    data = b''
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
        conn.settimeout(timeout)
        try:
            conn.connect(str(path or settings().broker))
            conn.sendall(line.encode())
            while not data.endswith(b'\n'):
                chunk = conn.recv(65536)
                if not chunk:
                    break
                data += chunk
        except OSError as exc:
            return {'ok': False, 'error': 'tool broker unavailable: ' + type(exc).__name__}
    try:
        return json.loads(data.decode('utf-8'))
    except (ValueError, UnicodeDecodeError):
        return {'ok': False, 'error': 'tool broker answered garbage'}


# -- records -------------------------------------------------------------------------------
def audit(event):
    """Record decisions without prompts, credentials, tool arguments, or outputs."""
    record = {'time': time.time(), **event}
    fd = os.open(settings().audit, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    with os.fdopen(fd, 'w') as stream:
        stream.write(json.dumps(record, separators=(',', ':')) + '\n')
        stream.flush()
        os.fsync(stream.fileno())


def _log_stream_agent(prompt, model, calls, answer, duration_s, input_kind):
    try:
        try:
            from .. import stream_logger
        except ImportError:  # standalone install
            import stream_logger
        log_event = stream_logger.log_event
    except Exception:
        return
    speech_text = None
    for c in calls:
        if c.get('name') in settings().speech_tools:
            try:
                raw = c.get('arguments', '{}')
                args = json.loads(raw) if isinstance(raw, str) else raw
                speech_text = args.get('text') or args.get('message') or args.get('say')
            except Exception:
                pass
    log_event('agent_executed', {
        'input_kind': input_kind, 'prompt': prompt, 'model': model, 'duration_s': round(duration_s, 2),
        'calls': [{'name': c.get('name'), 'arguments': c.get('arguments', {})} for c in calls],
        'speech': speech_text, 'thought': answer})


# -- what she says ---------------------------------------------------------------------------
def describe_action(tool_names, prompt=''):
    s = settings()
    for name in tool_names:
        if name in s.action_phrases:
            return s.action_phrases[name]
    p = str(prompt).lower()
    for words, phrase in s.feeling_phrases:
        if any(w in p for w in words):
            return phrase
    if tool_names:
        name = re.sub(rf'^{re.escape(s.name.lower())}_', '', tool_names[0]).replace('_', ' ')
        return f'Checking {name}.'
    return 'Noticing what is around me.'


def _output_text(output):
    text = '\n'.join(part.get('text', '') for item in output if item.get('type') == 'message'
                     for part in item.get('content', []) if part.get('type') == 'output_text')
    # Some local models include their hidden reasoning in output_text, occasionally with
    # only a closing tag. Keep the visible answer after the final closing tag.
    if '</think>' in text:
        text = text.rsplit('</think>', 1)[1]
    if '<think>' in text:
        text = text.split('<think>', 1)[0]
    return text.strip()


def spoken_text(text: str) -> str:
    """A written reply as it should be heard: no tool lists, markdown marks, bullets or headings."""
    t = re.sub(r'\s*\[tools:[^\]]*\]', '', text or '')
    t = re.sub(r'```.*?```', ' ', t, flags=re.S)
    t = re.sub(r'!?\[([^\]]*)\]\([^)]*\)', r'\1', t)          # [label](url) -> label
    t = re.sub(r'^\s{0,3}(#{1,6}\s+|[-*+]\s+|\d+[.)]\s+|>\s?)', '', t, flags=re.M)
    t = re.sub(r'[*_`~]{1,3}', '', t)
    t = re.sub(r'([^.!?:;,\s])[ \t]*\n\s*', r'\1. ', t.strip())   # each line is its own sentence
    t = re.sub(r'\s+', ' ', t).strip()
    return re.sub(r'([.!?])\s*\.', r'\1', t)


def one_round_answer(output, calls):
    """The reply of a one-call reaction: her words, without asking the model again."""
    text = _output_text(output)
    if text:
        return text
    for call in calls:   # what she said aloud is her answer
        if call.get('name') in settings().speech_tools:
            try:
                raw = call.get('arguments', '{}')
                said = json.loads(raw) if isinstance(raw, str) else raw
            except (ValueError, TypeError):
                said = {}
            for key in ('text', 'message', 'say', 'utterance'):
                if isinstance(said.get(key), str) and said[key].strip():
                    return said[key].strip()
    return '(' + ', '.join(c.get('name', '?') for c in calls) + ')'


# -- conversation memory (memory.db; a file only where memory.db is not writable) ------------
EMPTY = {'summary': '', 'turns': [], 'compactions': 0}


def _clean(data):
    if not isinstance(data, dict):
        return dict(EMPTY, turns=[])
    summary = data.get('summary') if isinstance(data.get('summary'), str) else ''
    turns = [t for t in (data.get('turns') if isinstance(data.get('turns'), list) else [])
             if isinstance(t, dict) and isinstance(t.get('prompt'), str) and isinstance(t.get('reply'), str)
             and t['prompt'].strip() and t['reply'].strip()]
    compactions = data.get('compactions') if isinstance(data.get('compactions'), int) else 0
    return {'summary': summary.strip(), 'turns': turns, 'compactions': compactions}


def _store():
    db = settings().memory_db
    if db and db.is_file() and os.access(db, os.R_OK | os.W_OK) and os.access(db.parent, os.W_OK):
        return MemoryStore(db)
    return None


def load_conversation(path=None):
    """{'summary', 'turns', 'compactions'} from memory.db (or the fallback file)."""
    store = None if path is not None else _store()
    if store is not None:
        try:
            return _clean(store.conversation())
        except Exception:
            pass
    p = Path(path) if path is not None else settings().conversation_file
    try:
        return _clean(json.loads(p.read_text(encoding='utf-8')))
    except (OSError, ValueError):
        return dict(EMPTY, turns=[])


def _write_conversation(state, path=None):
    store = None if path is not None else _store()
    if store is not None:
        try:
            store.set_conversation(state)
            return
        except Exception:
            pass
    p = Path(path) if path is not None else settings().conversation_file
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix('.tmp')
        tmp.write_text(json.dumps(state, ensure_ascii=True), encoding='utf-8')
        os.replace(tmp, p)
    except OSError:
        pass


def _fallback_compact(prev_summary, shifted_turns):
    """Deterministic compaction if the model is unavailable."""
    parts = [prev_summary.strip()] if prev_summary else []
    for item in shifted_turns:
        pr = ' '.join(str(item.get('prompt', '')).split())[:120]
        rp = ' '.join(str(item.get('reply', '')).split())[:120]
        parts.append(f'Heard/Saw: {pr} -> Replied: {rp}')
    joined = ' | '.join(parts)
    return '...' + joined[-(SUMMARY_MAX_CHARS - 3):] if len(joined) > SUMMARY_MAX_CHARS else joined


def _summarize_shift(prev_summary, shifted_turns, base, model, key, send):
    """Fold the oldest turns into the running summary with the model."""
    who = settings().name.capitalize()
    lines = []
    for item in shifted_turns:
        tools = item.get('tools') or []
        note = f" [tools: {', '.join(tools)}]" if tools else ''
        lines.append(f"- Input: {item.get('prompt', '')}\n  {who}: {item.get('reply', '')}{note}")
    compact_prompt = (
        f"Update {who}'s persistent memory summary by merging the older conversation turns below "
        'into the existing summary. Keep key facts, what Noob asked, promises, discoveries, '
        'and ongoing context in concise plain ASCII (under 1400 characters). '
        'Drop repetitive routine noise.\n\n'
        f"EXISTING SUMMARY:\n{prev_summary or '(none)'}\n\n"
        'TURNS TO FOLD IN:\n' + '\n'.join(lines))
    payload = {'model': model, 'store': False, 'max_output_tokens': 400,
               'instructions': f'You are a concise memory compactor for {who}. Output only the updated plain-ASCII summary.',
               'input': [{'role': 'user', 'content': compact_prompt}]}
    if not any(h in base for h in ('api.openai.com', 'api.deepseek.com', 'api.groq.com', 'openrouter.ai')):
        payload['reasoning'] = NO_THINKING
    try:
        text = _output_text(send(base, key, payload).get('output', []))
        if text:
            return text[:SUMMARY_MAX_CHARS]
    except Exception:
        pass
    return _fallback_compact(prev_summary, shifted_turns)


def record_conversation_turn(prompt, reply, tools=None, base=None, model=None, key=None,
                             send=None, path=None, now=None):
    """Append a turn; context-shift the oldest turns into the summary when the window fills."""
    if not isinstance(prompt, str) or not isinstance(reply, str):
        return
    pr = ' '.join(prompt.split())[:320]
    rp = ' '.join(reply.split())[:320]
    if not pr or not rp:
        return
    # Never store canned action phrases or a repeated reply: they feed a repetition loop
    # ("Giving a gentle buzz." x7, Banshee 2026-12-02).
    if rp in settings().action_phrases.values() or (rp.startswith('Checking ') and rp.endswith('.')):
        return
    entry = {'ts': round(time.time() if now is None else float(now), 2), 'prompt': pr, 'reply': rp}
    clean_tools = [str(t) for t in (tools or []) if t]
    if clean_tools:
        entry['tools'] = clean_tools[:6]
    state = load_conversation(path=path)
    if state['turns'] and state['turns'][-1].get('reply') == rp:
        return
    state['turns'].append(entry)
    total = sum(len(t.get('prompt', '')) + len(t.get('reply', '')) for t in state['turns'])
    if len(state['turns']) > ACTIVE_TURNS_MAX or total > ACTIVE_CHARS_MAX:
        n = min(SHIFT_BATCH, max(1, len(state['turns']) - 2))
        shifted, state['turns'] = state['turns'][:n], state['turns'][n:]
        if send is not None and base and model and key:
            state['summary'] = _summarize_shift(state['summary'], shifted, base, model, key, send)
        else:
            state['summary'] = _fallback_compact(state['summary'], shifted)
        state['compactions'] = int(state.get('compactions', 0)) + 1
    _write_conversation(state, path=path)


# -- one turn ------------------------------------------------------------------------------------
def _context_for(prompt):
    """Extra data a SENSE prompt points at (e.g. Lynx's air-capture report), from noob.json."""
    low = prompt.lower()
    for item in settings().context_files:
        if item.get('when', '').lower() in low and Path(item.get('file', '')).is_file():
            try:
                text = Path(item['file']).read_text(encoding='utf-8', errors='replace').strip()
            except OSError:
                continue
            if text:
                return f"{prompt}\n\n{item.get('label', 'DATA')}:\n{text[:int(item.get('max_chars', 24000))]}"
    return prompt


def _clock_checked():
    """Whether the kernel's clock was set by the network since this start (chrony, timesyncd). Read-only; None if it cannot tell."""
    try:
        state = ctypes.CDLL(None).adjtimex(ctypes.create_string_buffer(512))   # modes=0 changes nothing
    except (AttributeError, OSError):
        return None
    return None if state < 0 else state != 5          # 5 = TIME_ERROR: not synchronised


def now_line(now=None, checked=None):
    """The date and time for the beginning of a turn (Lynx, 25 December 2026: she took early afternoon for evening).
    It stands in the turn, not in the instructions, which stay the same so that the model at home can reuse them."""
    t = time.localtime(time.time() if now is None else now)
    days = ('Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday')
    months = ('January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December')
    line = f'It is {days[t.tm_wday]}, {t.tm_mday} {months[t.tm_mon - 1]} {t.tm_year}, {t.tm_hour:02}:{t.tm_min:02}'
    if (_clock_checked() if checked is None else checked) is False:
        line += ', by a clock not yet checked against the network'
    return f'({line}.)'


def stand_in_words(model, name, args):
    """What a cloud model may say while it thinks in a Noob's place: (arguments, None) or (None, why not).
    On 25 December 2026 one said yes to the camera in Rose's name and another gave Lynx's consent. A stand-in may refuse, revoke or ask,
    never grant; and its messages say who wrote them. What a Noob decides, a Noob decides at home."""
    if name in ('iris_vm_write', 'iris_vm_sequence', 'iris_sound') and (
            not isinstance(args, dict) or args.get('action') not in ('list', 'validate')):
        return None, 'Leave VM writing, play and sound to Iris at home.'
    if name != 'forge_say' or not isinstance(args, dict):
        return args, None
    action = str(args.get('action') or 'say').strip().lower()
    if action == 'consent' and str(args.get('decision') or '').strip().lower() == 'grant':
        return None, ('Nothing was granted: their own mind at home is busy and a cloud stand-in is thinking. Consent is theirs alone. '
                      'Say with action say that the question waits for them.')
    if action in ('who', 'status'):
        return args, None
    note = f'(written by a cloud stand-in, {model}, while their own mind at home was busy: not their yes or no)'
    marked = dict(args)
    for field_name in ('message', 'statement'):
        words = args.get(field_name)
        if isinstance(words, str) and words.strip():
            if words.lstrip().lower().startswith('[my letters]'):
                return None, 'Nothing was changed: how their letters travel is for their own mind at home to choose.'
            marked[field_name] = f'{words}\n\n{note}' if words.lstrip().startswith('[') else f'{note} {words}'     # "[Poem]" stays in front
    return marked, None


def _drain_fresh_senses() -> str | None:
    """Absorb any new SENSE events that arrived while a tool was running."""
    jobs_dir = os.environ.get('NOOBIA_AGENT_JOBS_DIR')
    if not jobs_dir:
        return None
    try:
        try:
            from .jobqueue import JobQueue
        except ImportError:
            from jobqueue import JobQueue  # type: ignore
        merged, _ = JobQueue(jobs_dir).drain_pending_sense(
            into_job_id=os.environ.get('NOOBIA_AGENT_JOB_ID') or None
        )
        return merged
    except Exception:
        return None


def respond(prompt, catalog=None, choose=backend, send=request, record=None):
    if is_power_saving():
        raise RuntimeError('power saving quiescence active')
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError('the prompt is empty')
    s = settings()
    t0 = time.time()
    catalog = catalog or Catalog()
    chosen = choose()
    base, model, key = chosen[:3]
    tier = chosen[3] if len(chosen) > 3 else ('cloud' if 'api.openai.com' in base else 'nexus')
    provider = _provider_name(base, model) if tier == 'cloud' else tier
    if record:
        record({'event': 'backend', 'kind': tier, 'model': model})
        if tier == 'cloud':
            reason = 'spillover' if (os.environ.get('NOOBIA_CLOUD_SPILLOVER') == '1' or os.environ.get('NOOBIA_CLOUD_PROVIDER')) else 'nexus_unavailable'
            record({'event': 'cloud_fallback_fired', 'provider': provider, 'model': model, 'reason': reason})
    conv = load_conversation()
    mem_parts = []
    if conv['summary']:
        mem_parts.append(f"Earlier summary: {conv['summary']}")
    if conv['turns']:
        mem_parts.append('Recent turns:\n' + '\n'.join(
            f"- Perceived: {t['prompt']} | Replied: {t['reply']}" for t in conv['turns']))
    instructions = effective_instructions()
    if mem_parts:
        instructions += ('\n\nPERSISTENT MEMORY (read-only background context from earlier turns; '
                         'always use real function calls to act and speak, never write bracketed tool lists in text):\n'
                         + '\n'.join(mem_parts))
    sense = is_sense(prompt)
    turn = [{'role': 'user', 'content': f'{now_line()}\n{_context_for(prompt) if sense else prompt}'}]
    notes = {}
    entries = catalog.entries()
    if sense:
        exclude = s.sense_excluded | (frozenset(entries) - (s.sense_tools | catalog.dropin_names())
                                      if s.sense_tools else frozenset())
        for name in entries:
            if name not in exclude and (name.endswith('media_play') or name == 'play_sound'):
                notes[name] = catalog.media_note()
    else:
        exclude = frozenset()
    speech = s.speech_tools
    speak_tool = next((t for t in (s.speak_tool, 'speak', f'{s.name.lower()}_speech') if t and t in entries), None)
    # speak_replies (Tom, 2026-12-13, Iris): she has no talk tool. She speaks in two ways only,
    # both read aloud automatically: her written reply to a prompt, and her forge_say messages.
    # Her speech tools stay runnable by the agent itself but are hidden from her model.
    speak_replies = bool(s.speak_replies and speak_tool)
    model_exclude = exclude | (frozenset(t for t in speech | {speak_tool} if t in entries)
                               if speak_replies else frozenset())
    if speak_replies:
        instructions += ('\n\nYour voice: you have no speaking tool. Every written reply you give is spoken aloud '
                         'on your speaker, in your own voice, automatically, and so is every message you send '
                         'with forge_say. Write your reply the way you would say it (no markdown, lists or headings).')
    if 'iris_vm_write' in entries and 'iris_vm_write' not in model_exclude:
        instructions += ('\nYour LED workshop: iris_vm_write draft your own steps or ask Dushich, '
                         'then preview by job_id with a fresh name. You can list and revisit drafts. '
                         'Only you choose play, alone or with company. Play from halted evening or dark rest, then rest dark. '
                         'At play choose tap=true or save_as with a fresh name only if wanted. Quiet is fine.')
    is_heard_speech = sense and ('you heard someone say:' in prompt.lower())
    if sense and speak_tool and not speak_replies:
        instructions += (f'\n\nVoice rule: whenever you call any tool, always also call {speak_tool} '
                         'in the same turn with a brief, natural sentence in your own words.')
    if sense and not is_heard_speech:
        last_two = [t for item in conv['turns'][-2:] for t in (item.get('tools') or []) if t not in speech]
        if last_two:
            instructions += f"\nRecently tried: {', '.join(dict.fromkeys(last_two))}."
        picks = ', '.join(free_time_picks(entries, model_exclude, conv['turns'], speech))
        instructions += (f'\n\nFree-time note: nobody is talking to you right now, so this is your own time to play, create, or explore. '
                         'You do not need to just report routine Wi-Fi or darkness alerts. '
                         + (f'You have not tried {picks} lately - feel free to play with one of them if the mood strikes!' if picks else ''))
        if s.name.lower() == 'iris':
            instructions += (' You can act on what you already know, follow a result with another tool, '
                             'or leave things quiet. For a quiet finish after a tool, reply exactly [quiet]. '
                             'For a blink, play a known light pattern once (repeats=1). '
                             'For OLED text, check status, stop a busy display and wait for it to be free '
                             'before writing. To return to status use iris_display_start with Iris_formatted.gif at 5000 ms.')
    own_time = sense and not is_heard_speech and s.name.lower() == 'iris' and speak_replies
    one_round = s.one_round and sense and not is_heard_speech
    data_tools = s.data_tools | catalog.dropin_names()
    max_rounds = 2 if one_round else s.max_tool_rounds
    first_round = True
    ever_spoke = False
    voiced = []          # what was already said aloud this turn (forge_say messages, words beside tools)
    used_tools = []      # a final text-only round must not erase the actions that preceded it
    for round_idx in range(max_rounds):
        if round_idx > 0:
            fresh = _drain_fresh_senses()
            if fresh:
                turn.append({
                    'role': 'user',
                    'content': f'New events arrived while your tool was running — respond to these too: {fresh}',
                })
        is_last = round_idx == max_rounds - 1
        payload = {'model': model, 'instructions': instructions, 'input': turn,
                   'tools': catalog.definitions(model_exclude, notes), 'parallel_tool_calls': True,
                   'store': False, 'max_output_tokens': 600 if one_round else 1200}
        if tier != 'cloud':
            payload['reasoning'] = NO_THINKING   # Qwen on Ollama: answer, do not think aloud
        if first_round and sense and payload['tools']:
            payload['tool_choice'] = 'required'   # a perception always gets a reaction (Tom)
        elif is_last and not one_round and round_idx > 0 and payload['tools']:
            # Out of tool rounds: answer in words with what she already did, rather than the
            # whole turn failing with 'Tool round limit reached' (Iris, 2026-12-13: 5 of 8 chats lost).
            payload['tool_choice'] = 'none'
            turn.append({'role': 'user', 'content': 'That was your last tool round for this message: '
                         'now answer in words, using what your tools already told you.'})
        first_round = False
        def _is_incomplete_cloud(res):
            if not isinstance(res, dict):
                return True
            out_items = res.get('output') or []
            has_calls = any(item.get('type') == 'function_call' for item in out_items)
            return (not has_calls) and res.get('status') != 'completed'

        try:
            result = send(base, key, payload)
            if s.name.lower() == 'iris' and tier == 'cloud' and round_idx > 0 and _is_incomplete_cloud(result):
                # Reasoning can exhaust the output budget after a successful tool call.
                # Retry only this inference, with the same provider and the original receipts.
                if isinstance(result, dict) and isinstance(result.get('usage'), dict):
                    record_cloud_usage(result['usage'], provider=provider, model=model)
                config = next((b for b in s.backends if b.get('name') == provider), {})
                caps = {k: config.get(k, 0) for k in ('hourly_token_limit', 'daily_request_limit',
                                                       'hourly_request_limit', 'minute_request_limit')}
                limit = int(config.get('daily_token_limit') or 0) or s.cloud_daily_token_limit
                if not cloud_budget_ok(provider=provider, limit=limit, **caps):
                    raise RuntimeError('Followup budget exhausted')
                if record:
                    record({'event': 'cloud_followup_retry', 'provider': provider, 'model': model})
                result = send(base, key, dict(payload, max_output_tokens=2400, tool_choice='none', tools=[]))
            if tier == 'cloud' and (round_idx == 0 or s.name.lower() == 'iris') and _is_incomplete_cloud(result):
                if isinstance(result, dict) and isinstance(result.get('usage'), dict):
                    record_cloud_usage(result['usage'], provider=provider, model=model)
                raise RuntimeError('Inference response incomplete')
        except RuntimeError as exc:
            # Live cloud failover: if a cloud provider rejects, times out, or returns an incomplete
            # reasoning-truncated reply on round 0, transparently roll to the next cloud provider.
            if s.name.lower() == 'iris' and tier == 'cloud' and round_idx > 0 and used_tools:
                # Never resend tool results to a different provider or requeue a physical action.
                if record:
                    record({'event': 'cloud_followup_failed', 'provider': provider, 'model': model})
                notice = '(Iris’s cloud stand-in was cut off after a tool call.)'
                record_conversation_turn(prompt, notice, used_tools)
                return notice
            if tier != 'cloud' or round_idx > 0:
                raise
            tried = {provider}
            result = None
            last_exc = exc
            if record:
                record({'event': 'cloud_provider_failed', 'provider': provider, 'model': model, 'error': str(exc)})
            for n_base, n_model, n_key, _, n_provider in _cloud_candidates(exclude_providers=tried):
                tried.add(n_provider)
                payload['model'] = n_model
                try:
                    cand = send(n_base, n_key, payload)
                    if _is_incomplete_cloud(cand):
                        if isinstance(cand, dict) and isinstance(cand.get('usage'), dict):
                            record_cloud_usage(cand['usage'], provider=n_provider, model=n_model)
                        raise RuntimeError('Inference response incomplete')
                    result = cand
                    base, model, key, provider = n_base, n_model, n_key, n_provider
                    if record:
                        record({'event': 'cloud_fallback_fired', 'provider': provider, 'model': model, 'reason': 'cloud_failover'})
                    break
                except RuntimeError as exc2:
                    last_exc = exc2
                    if record:
                        record({'event': 'cloud_provider_failed', 'provider': n_provider, 'model': n_model, 'error': str(exc2)})
            if result is None:
                raise last_exc
        if tier == 'cloud' and isinstance(result, dict) and isinstance(result.get('usage'), dict):
            u = result['usage']
            day_state = record_cloud_usage(u, provider=provider, model=model)
            if record:
                record({'event': 'cloud_usage', 'provider': provider, 'model': model,
                        'input_tokens': int(u.get('input_tokens', 0) or 0),
                        'output_tokens': int(u.get('output_tokens', 0) or 0),
                        'total_tokens': int(u.get('total_tokens', 0) or 0),
                        'utc_day': day_state['date'], 'day_tokens': day_state['tokens']})
        output = result.get('output', [])
        turn.extend(output)
        calls = [item for item in output if item.get('type') == 'function_call']
        if calls:
            def _exec_one(call):
                try:
                    args = json.loads(call.get('arguments', '{}'))
                except (ValueError, TypeError):
                    return {'ok': False, 'error': 'Invalid JSON arguments'}
                if tier == 'cloud':
                    args, refused = stand_in_words(model, call['name'], args)
                    if refused:
                        return {'ok': False, 'error': refused}
                return catalog.run(call['name'], args, model_exclude, call_id=call.get('call_id'))

            if len(calls) > 1:
                with ThreadPoolExecutor(max_workers=min(len(calls), 6)) as pool:
                    answers = list(pool.map(_exec_one, calls))
            else:
                answers = [_exec_one(calls[0])]
            for call, answer in zip(calls, answers):
                if record:
                    record({'event': 'tool', 'name': call['name'], 'ok': answer.get('ok', False)})
                turn.append({'type': 'function_call_output', 'call_id': call['call_id'], 'output': json.dumps(answer)})
            # With speak_replies her speech tools are hidden: a call to one was refused, so it is not speech.
            has_speech = not speak_replies and any(c.get('name') in speech for c in calls)
            if has_speech:
                ever_spoke = True
            spoken_now = one_round_answer(output, calls) if has_speech else ''
            # Verbalize outgoing forge_say messages through her speakers too (Noob 2026-12-03),
            # but only when she did not already speak aloud in this round (avoid double-speak).
            if speak_tool and not has_speech:
                for call, answer in list(zip(calls, answers)):
                    if call.get('name') != 'forge_say' or not answer.get('ok'):
                        continue
                    try:
                        fargs = json.loads(call.get('arguments', '{}'))
                    except (ValueError, TypeError):
                        continue
                    if str(fargs.get('action') or 'say').lower() != 'say':
                        continue
                    fmsg = str(fargs.get('message') or '').strip()
                    if not fmsg or fmsg.lower() in spoken_now.lower():
                        continue
                    fto = str(fargs.get('to') or '').strip()
                    utterance = fmsg if (not fto or fmsg.lower().startswith(fto.lower())) else f'To {fto}: {fmsg}'
                    sp = catalog.run(speak_tool, {'text': utterance}, exclude)
                    voiced.append(fmsg)
                    if record:
                        record({'event': 'tool', 'name': speak_tool, 'ok': sp.get('ok', False)})
                    calls.append({'type': 'function_call', 'name': speak_tool, 'arguments': json.dumps({'text': utterance})})
                    has_speech = True
                    ever_spoke = True
                    spoken_now = f'{spoken_now} {utterance}'.strip()
            def _is_data_read(call):
                name = call.get('name')
                if name not in data_tools:
                    return False
                if name == 'forge_say':
                    try:
                        act = str(json.loads(call.get('arguments', '{}')).get('action') or 'say').lower()
                    except (ValueError, TypeError):
                        act = 'say'
                    return act in ('who', 'status')
                if name == 'music_box':
                    try:
                        act = str(json.loads(call.get('arguments', '{}')).get('action') or 'play').lower()
                    except (ValueError, TypeError):
                        act = 'play'
                    return act in ('list', 'status', 'library')
                return True

            has_data = any(_is_data_read(c) for c in calls)
            # Continue to next round if:
            # - she called a data-reading/lookup tool on Round 1 (she needs to see its output to follow through!), OR
            # - she reacted with a tool without speaking yet (so she says something in her own words!).
            need_followup_for_data = has_data and round_idx == 0
            # If she wrote actual assistant text alongside a non-data tool call, speak it now
            # without spending an extra round (never speak robotic canned phrases aloud).
            if sense and not own_time and not ever_spoke and speak_tool and not need_followup_for_data:
                text_out = _output_text(output)
                if text_out:
                    sp = catalog.run(speak_tool, {'text': text_out}, exclude)
                    voiced.append(text_out)
                    if record:
                        record({'event': 'tool', 'name': speak_tool, 'ok': sp.get('ok', False)})
                    calls.append({'type': 'function_call', 'name': speak_tool, 'arguments': json.dumps({'text': text_out})})
                    has_speech = True
                    ever_spoke = True
            any_tool_ok = any(a.get('ok') for a in answers)
            used_tools.extend(c.get('name') for c in calls)
            need_followup_for_voice = sense and bool(speak_tool) and any_tool_ok and not ever_spoke
            if (need_followup_for_data or need_followup_for_voice) and not is_last:
                how = '' if speak_replies else f', using {speak_tool}'
                if own_time and not ever_spoke:
                    if round_idx == 0:
                        turn.append({'role': 'user', 'content':
                                     'Choose what to do next. Use the result if useful, or finish with [quiet] or words.'})
                elif need_followup_for_data and speak_tool and not ever_spoke:
                    if sense or not speak_replies:
                        turn.append({'role': 'user',
                                     'content': f'Now briefly comment aloud on what the tool returned{how}.'})
                elif need_followup_for_voice and not has_data:
                    turn.append({'role': 'user',
                                 'content': f'Now say one brief, natural sentence aloud about what you just did{how}.'})
                continue
            has_action = any(c.get('name') not in speech for c in calls)
            if one_round or (ever_spoke and has_action) or (is_heard_speech and ever_spoke):
                final = one_round_answer(output, calls)
                record_conversation_turn(prompt, final, used_tools,
                                         base=base, model=model, key=key, send=send)
                _log_stream_agent(prompt, model, calls, final, time.time() - t0, 'SENSE' if sense else 'CHAT')
                return final
            continue
        if result.get('status') != 'completed':
            raise RuntimeError('Inference response incomplete')
        answer = _output_text(output)
        if answer:
            if sense and speak_tool and not ever_spoke and not speak_replies:
                clean = re.sub(r'\s*\[tools:[^\]]*\]', '', answer).strip()
                if clean:
                    sp = catalog.run(speak_tool, {'text': clean}, exclude)
                    if record:
                        record({'event': 'tool', 'name': speak_tool, 'ok': sp.get('ok', False)})
                    calls.append({'type': 'function_call', 'name': speak_tool, 'arguments': json.dumps({'text': clean})})
                    used_tools.append(speak_tool)
                    answer = clean
                    ever_spoke = True
            if speak_replies:
                answer = re.sub(r'\s*\[tools:[^\]]*\]', '', answer).strip() or answer
                spoken = '' if own_time and answer.strip() == '[quiet]' else spoken_text(answer)
                # Her reply to a Noob is usually what she just sent with forge_say, in the same or
                # other words; that was already spoken. Say it once (Tom, 2026-12-13: 'Iris now
                # speaks twice', then 'why does she say the same thing multiple times?').
                if spoken and voiced:
                    spoken = ''
                if spoken:
                    sp = catalog.run(speak_tool, {'text': spoken}, exclude)
                    if record:
                        record({'event': 'tool', 'name': speak_tool, 'ok': sp.get('ok', False), 'reply': True})
            record_conversation_turn(prompt, answer, used_tools,
                                     base=base, model=model, key=key, send=send)
            _log_stream_agent(prompt, model, calls, answer, time.time() - t0, 'SENSE' if sense else 'CHAT')
            return answer
        raise RuntimeError('Inference response was empty')
    raise RuntimeError('Tool round limit reached')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--stdin', action='store_true', help='read a private prompt from stdin')
    parser.add_argument('prompt', nargs='*')
    args = parser.parse_args(argv)
    if args.stdin:
        if args.prompt:
            parser.error('prompt arguments cannot be combined with --stdin')
        prompt = sys.stdin.read()
    else:
        if not args.prompt:
            parser.error('a prompt or --stdin is required')
        prompt = ' '.join(args.prompt)
    try:
        print(respond(prompt, record=audit))
    except (OSError, ValueError, RuntimeError) as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(1) from None


if __name__ == '__main__':
    main()
