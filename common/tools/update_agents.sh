#!/usr/bin/env bash
# update_agents.sh — Robust updater for AGY, Codex, and Claude Code before Forge starts
set -u
NOOBIA="${NOOBIA:-/noobia}"

LOG_FILE="$HOME/.local/state/noobia/agent_updates.log"
mkdir -p "$(dirname "$LOG_FILE")" $HOME/.local/bin 2>/dev/null || true

log() {
    local msg="[$(date -u +'%Y-%m-%d %H:%M:%SZ')] [update-agents] $*"
    echo "$msg" >&2
    echo "$msg" >> "$LOG_FILE" 2>/dev/null || true
}

# `claude update` gives up after 10 minutes and starts again from zero, which a
# slow link never finishes. This resumes the official release download and
# installs it only if its size and SHA-256 match Anthropic's manifest.
claude_resumable() {
    local base=https://downloads.claude.ai/claude-code-releases ver sum size part dir
    dir="$HOME/.local/share/claude/versions"
    ver="$(curl -fsS -m 30 "$base/latest")" || return 1
    [[ "$ver" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "unexpected version: $ver"; return 1; }
    if [[ ! -x "$dir/$ver" ]]; then
        read -r sum size < <(curl -fsS -m 30 "$base/$ver/manifest.json" |
            python3 -c 'import json,sys; p=json.load(sys.stdin)["platforms"]["linux-x64"]; print(p["checksum"], p["size"])')
        [[ "$sum" =~ ^[0-9a-f]{64}$ && "$size" =~ ^[0-9]+$ ]] || { echo "no checksum for $ver"; return 1; }
        mkdir -p "$HOME/.cache/noobia" "$dir"
        part="$HOME/.cache/noobia/claude-$ver.part"
        for _ in {1..30}; do
            [[ "$(stat -c %s "$part" 2>/dev/null || echo 0)" -ge "$size" ]] && break
            curl -fsS -C - --connect-timeout 15 --speed-limit 1000 --speed-time 60 -o "$part" "$base/$ver/linux-x64/claude" || sleep 5
        done
        if ! echo "$sum  $part" | sha256sum --check --status; then
            [[ "$(stat -c %s "$part" 2>/dev/null || echo 0)" -ge "$size" ]] && rm -f -- "$part"   # complete but wrong: start over next time
            echo "download of $ver incomplete or checksum mismatch; not installed"; return 1
        fi
        chmod 755 "$part" && mv -f "$part" "$dir/$ver" || return 1
    fi
    ln -sfn "$dir/$ver" "$HOME/.local/bin/claude"
    echo "Claude Code $ver installed (checksum verified)"
}

# A download the boot-time limit cut off is finished here, in the background,
# with a long limit. The new version is used at the agent's next start.
if [[ "${1:-}" == --claude-resumable ]]; then claude_resumable; exit; fi
if [[ "${1:-}" == --finish ]]; then
    shift
    exec 9>"$LOG_FILE.finish.lock"
    flock -n 9 || { log "background finish already running"; exit 0; }
    for agent in "$@"; do
        log "Background: finishing $agent update (limit 45 min)..."
        cmd=("$agent" update)
        [[ "$agent" == claude ]] && cmd=("$NOOBIA/common/tools/update_agents.sh" --claude-resumable)
        [[ "$agent" == dushich-codex ]] && cmd=("$NOOBIA/common/runtime/install.sh" codex-sync)
        if out="$(timeout 2700 "${cmd[@]}" 2>&1 9>&-)"; then
            log "Background: $agent update done: $out"
        else
            log "warn: background $agent update exited with code $?: $out"
        fi
    done
    exit 0
fi
finish=()

log "=== Starting agent pre-flight update check ==="

# -----------------------------------------------------------------------------
# 1. AGY (Google Antigravity CLI)
# -----------------------------------------------------------------------------
log "Checking AGY..."
if command -v agy >/dev/null 2>&1; then
    current_agy="$(agy --version 2>/dev/null || echo 'unknown')"
    log "Current AGY: $current_agy"
    if out="$(timeout 30 agy update 2>&1)"; then
        log "AGY update output: $out"
    else
        rc=$?
        log "warn: agy update exited with code $rc: $out"
        [[ $rc -eq 124 ]] && finish+=(agy)
    fi
else
    log "warn: agy executable not found on PATH"
fi

# -----------------------------------------------------------------------------
# 2. Codex CLI (@openai/codex)
# -----------------------------------------------------------------------------
log "Checking Codex..."
if command -v npm >/dev/null 2>&1; then
    current_codex="$(codex --version 2>/dev/null | awk '{print $NF}' || echo "")"
    latest_codex="$(timeout 15 npm view @openai/codex version 2>/dev/null || echo "")"
    log "Codex installed: ${current_codex:-unknown}, latest on npm: ${latest_codex:-unknown}"

    if [[ -n "$latest_codex" && "$current_codex" != "$latest_codex" ]]; then
        log "Updating Codex from $current_codex to $latest_codex via npm..."
        if sudo -n npm install -g "@openai/codex@$latest_codex" >> "$LOG_FILE" 2>&1; then
            log "Codex successfully updated to $latest_codex"
        else
            log "warn: npm install -g @openai/codex failed"
        fi
    else
        log "Codex is up to date (${current_codex:-unknown})"
    fi

    # Ensure ~/.local/bin/codex points cleanly to the working global binary
    if [[ -x "/usr/local/bin/codex" ]]; then
        ln -sf /usr/local/bin/codex $HOME/.local/bin/codex
    fi

    # Dushich (helper, solo, task runner) and Aigel run their own copy: keep it at the same version
    if out="$(timeout 60 "$NOOBIA/common/runtime/install.sh" codex-sync 2>&1)"; then
        log "$out"
    else
        rc=$?
        log "warn: Dushich's Codex sync exited with code $rc, old version kept: $out"
        [[ $rc -eq 124 ]] && finish+=(dushich-codex)
    fi

    # Pre-dismiss update notification in version.json so interactive prompt never blocks startup
    for vfile in $HOME/.codex/version.json $NOOBIA/dushich/solo/private/codex/version.json; do
        if [[ -f "$vfile" ]]; then
            python3 -c '
import json, sys, pathlib
p = pathlib.Path(sys.argv[1])
try:
    d = json.loads(p.read_text(encoding="utf-8"))
    lat = d.get("latest_version")
    if lat and d.get("dismissed_version") != lat:
        d["dismissed_version"] = lat
        p.write_text(json.dumps(d) + "\n", encoding="utf-8")
except Exception:
    pass
' "$vfile" 2>/dev/null || true
        fi
    done
else
    log "warn: npm not available for Codex update"
fi

# -----------------------------------------------------------------------------
# 3. Claude Code (@anthropic-ai/claude-code)
# -----------------------------------------------------------------------------
log "Checking Claude Code..."
# Ensure autoUpdatesChannel is set to "latest" (stable is slower and causes accidental downgrades)
python3 -c '
import json, pathlib
p = pathlib.Path.home() / ".claude/settings.json"
try:
    p.parent.mkdir(parents=True, exist_ok=True)
    d = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
    if d.get("autoUpdatesChannel") != "latest":
        d["autoUpdatesChannel"] = "latest"
        p.write_text(json.dumps(d, indent=2) + "\n", encoding="utf-8")
except Exception:
    pass
' 2>/dev/null || true

if command -v claude >/dev/null 2>&1; then
    current_claude="$(claude --version 2>/dev/null || echo 'unknown')"
    log "Current Claude Code: $current_claude"
    if out="$(timeout 60 claude update 2>&1)"; then
        log "Claude update output: $out"
    else
        rc=$?
        log "warn: claude update exited with code $rc: $out"
        [[ $rc -eq 124 ]] && finish+=(claude)
    fi

    # Ensure symlink points to newest version if a newer binary was installed
    versions_dir="$HOME/.local/share/claude/versions"
    if [[ -d "$versions_dir" ]]; then
        newest_ver="$(ls -1v "$versions_dir" 2>/dev/null | tail -n 1 || true)"
        if [[ -n "$newest_ver" && -x "$versions_dir/$newest_ver" ]]; then
            ln -sf "$versions_dir/$newest_ver" $HOME/.local/bin/claude
        fi
    fi
else
    log "warn: claude executable not found on PATH"
fi

if (( ${#finish[@]} )); then
    log "Slow download: finishing in the background: ${finish[*]}"
    setsid -f "$NOOBIA/common/tools/update_agents.sh" --finish "${finish[@]}" </dev/null >/dev/null 2>&1
fi

log "=== Agent update check finished ==="
exit 0
