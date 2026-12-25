#!/usr/bin/env bash
# Build Noobia's local runtimes in this folder from the pinned recipes beside
# this script. Safe to re-run: each part is rebuilt to the same pinned versions.
#
#   common/runtime/install.sh            # everything
#   common/runtime/install.sh codex      # Dushich's and Aigel's Codex CLI
#   common/runtime/install.sh codex-sync # ... brought to the version of the global Codex (Aria's)
#   common/runtime/install.sh forge      # forge-db meaning search (fastembed)
#   common/runtime/install.sh web        # Playwright and its Chromium
#   common/runtime/install.sh gh         # GitHub's own command, for what an SSH key cannot do (needs Tom's login once)
#   common/runtime/install.sh batch      # noobia-batch: HyperQueue (MIT), numpy, CuPy
#   common/runtime/install.sh composer   # Rose's composer: Demucs, Beat This!, Basic Pitch
#
# Needs: node/npm, uv (https://docs.astral.sh/uv/), /usr/bin/python3, network.
set -euo pipefail
NOOBIA="${NOOBIA:-/noobia}"
R="$NOOBIA/common/runtime"
UV="$(command -v uv || echo "$HOME/.local/bin/uv")"

step() { printf '== %s\n' "$*"; }

codex() {
    step "Codex CLI (pinned in codex/package-lock.json)"
    npm ci --prefix "$R/codex" --no-audit --no-fund --loglevel=error
    "$R/codex/node_modules/.bin/codex" --version
}

codex_sync() {  # follow the global Codex without a second download; used at boot by update_agents.sh
    local want have src stage
    src="$(dirname "$(dirname "$(readlink -f "${NOOBIA_GLOBAL_CODEX:-/usr/local/bin/codex}")")")"
    want="$(node -p 'require(process.argv[1]).version' "$src/package.json")"
    have="$(node -p 'require(process.argv[1]).version' "$R/codex/node_modules/@openai/codex/package.json" 2>/dev/null || echo none)"
    if [[ "$want" == "$have" ]]; then echo "Dushich's Codex is up to date ($have)"; return 0; fi
    stage="$(mktemp -d "$R/codex/.sync.XXXXXX")"
    # shellcheck disable=SC2064
    trap "rm -rf -- '$stage'" EXIT
    cp "$R/codex/package.json" "$R/codex/package-lock.json" "$stage/"
    npm install --prefix "$stage" --package-lock-only --ignore-scripts --no-audit --no-fund --loglevel=error "@openai/codex@^$want"
    sed -i '0,/"name": "[^"]*"/s//"name": "codex"/' "$stage/package-lock.json"   # not the temporary folder's name
    mkdir -p "$stage/node_modules/@openai/codex" "$stage/node_modules/.bin"
    tar -C "$src" --exclude=./node_modules -cf - . | tar -C "$stage/node_modules/@openai/codex" -xf -
    cp -a "$src"/node_modules/@openai/codex-* "$stage/node_modules/@openai/"
    ln -s ../@openai/codex/bin/codex.js "$stage/node_modules/.bin/codex"
    [[ "$("$stage/node_modules/.bin/codex" --version)" == *" $want" ]] || { echo "staged Codex does not report $want; kept $have" >&2; return 1; }
    # The old copy stays as node_modules.previous (rollback: move it back, git checkout the two JSON files).
    rm -rf -- "$R/codex/node_modules.previous"
    [[ ! -d "$R/codex/node_modules" ]] || mv "$R/codex/node_modules" "$R/codex/node_modules.previous"
    mv "$stage/node_modules" "$R/codex/node_modules"
    cp "$stage/package.json" "$stage/package-lock.json" "$R/codex/"
    echo "Dushich's Codex: $have -> $want (commit common/runtime/codex/package*.json)"
}

venv() {  # venv NAME: build NAME-venv from NAME-requirements.txt
    step "$1-venv (pinned in $1-requirements.txt)"
    "$UV" venv --quiet --allow-existing --python /usr/bin/python3 "$R/$1-venv"
    "$UV" pip install --quiet --python "$R/$1-venv/bin/python" -r "$R/$1-requirements.txt"
    "$R/$1-venv/bin/python" -c "import sys; print(sys.prefix)"
}

gh() {
    local version=2.108.0 sum=09e70fd99387e52be0194131aafbac111d3404970ccc0a936f77654bba5f691e stage
    step "GitHub CLI $version"
    stage="$(mktemp -d)"
    curl -fsSL -m 300 -o "$stage/gh.tar.gz" "https://github.com/cli/cli/releases/download/v$version/gh_${version}_linux_amd64.tar.gz"
    echo "$sum  $stage/gh.tar.gz" | sha256sum -c --quiet
    mkdir -p "$R/gh"
    tar -C "$R/gh" --strip-components=1 -xzf "$stage/gh.tar.gz"
    rm -r -- "$stage"
    "$R/gh/bin/gh" --version | head -1
}

forge() {
    venv forge
    # The embedding model downloads into models/ on first meaning search.
    mkdir -p "$R/models"
}

detect() {
    step "Object detection model (YOLOv8n ONNX for nexus_detect; AGPL-3.0 Ultralytics)"
    mkdir -p "$R/models"
    # YOLOv8n ONNX export (Ultralytics, AGPL-3.0), pinned by SHA-256:
    local MODEL_URL="https://huggingface.co/s1777/yolo-v8n-onnx/resolve/main/yolov8n.onnx"
    local MODEL_SHA="dd48a79dd7fec8ca25fde4eca742ff7bca23b27e2e903eb23bc1d9f83a459bd2"
    local MODEL_PATH="$R/models/yolov8n.onnx"
    if [ ! -f "$MODEL_PATH" ] || ! echo "$MODEL_SHA  $MODEL_PATH" | sha256sum --check --status 2>/dev/null; then
        step "Downloading $MODEL_PATH..."
        curl -s -L --fail --show-error --max-time 60 -o "$MODEL_PATH.tmp" "$MODEL_URL"
        if ! echo "$MODEL_SHA  $MODEL_PATH.tmp" | sha256sum --check --status; then
            echo "ERROR: Checksum mismatch for $MODEL_PATH.tmp" >&2
            rm -f "$MODEL_PATH.tmp"
            exit 1
        fi
        mv "$MODEL_PATH.tmp" "$MODEL_PATH"
    fi
    echo "yolov8n.onnx verified ($MODEL_SHA)"
}

web() {
    venv web
    step "Chromium for Playwright (into playwright/)"
    PLAYWRIGHT_BROWSERS_PATH="$R/playwright" "$R/web-venv/bin/python" -m playwright install chromium
}

vision() {  # Python 3.12: CPU PyTorch wheels; the 5090 stays reserved for Qwen
    step "vision-venv (pinned in vision-requirements.txt)"
    "$UV" venv --quiet --allow-existing --python 3.12 "$R/vision-venv"
    "$UV" pip install --quiet --python "$R/vision-venv/bin/python" -r "$R/vision-requirements.txt" \
        --index-strategy unsafe-best-match
    step "YOLO11x weights and Florence-2-large (into models/)"
    (cd "$R/models" && "$R/vision-venv/bin/python" -c "from ultralytics import YOLO; YOLO('yolo11x.pt')")
    HF_HOME="$R/models/hf" "$R/vision-venv/bin/python" -c \
        "from huggingface_hub import snapshot_download; snapshot_download('microsoft/Florence-2-large')"
    step "Whisper-small and AST AudioSet classifier for nexus_hear (into models/hf)"
    HF_HOME="$R/models/hf" "$R/vision-venv/bin/python" -c \
        "from huggingface_hub import snapshot_download as d; d('openai/whisper-small'); d('MIT/ast-finetuned-audioset-10-10-0.4593')"
}

batch() {
    venv batch
    step "HyperQueue 0.27.0 (queue and scheduler of noobia-batch)"
    local tgz; tgz="$(mktemp)"
    curl -fsSL --max-time 300 -o "$tgz" https://github.com/It4innovations/hyperqueue/releases/download/v0.27.0/hq-v0.27.0-linux-x64.tar.gz
    echo "919af81ff78ed4bc39ada22c9f647edd8047783ee45a677818e08c102c22a092  $tgz" | sha256sum -c --quiet
    mkdir -p "$R/hyperqueue" && tar xzf "$tgz" -C "$R/hyperqueue" hq && rm -f "$tgz"
    "$R/hyperqueue/hq" --version
}

auris() {  # Python 3.12: CPU PyTorch + acoustic/speech perception stack; 5090 stays for Qwen
    step "auris-venv (pinned in auris-requirements.txt)"
    "$UV" venv --quiet --allow-existing --python 3.12 "$R/auris-venv"
    "$UV" pip install --quiet --python "$R/auris-venv/bin/python" -r "$R/auris-requirements.txt" \
        --index-strategy unsafe-best-match
    step "Auris neural models (accent, expression, voice embeddings into models/hf)"
    HF_HUB_DISABLE_XET=1 HF_HOME="$R/models/hf" "$R/auris-venv/bin/python" -c "
from huggingface_hub import snapshot_download as d
d('dima806/english_accents_classification', ignore_patterns=['*optimizer*', '*checkpoint*'])
d('superb/wav2vec2-base-superb-er', ignore_patterns=['*optimizer*', '*checkpoint*'])
d('microsoft/wavlm-base-plus-sv', ignore_patterns=['*optimizer*', '*checkpoint*'])
"
}

composer() {  # Python 3.12: CPU PyTorch; stems (Demucs), beats (Beat This!), notes (Basic Pitch on ONNX)
    step "composer-venv (pinned in composer-requirements.txt)"
    "$UV" venv --quiet --allow-existing --python 3.12 "$R/composer-venv"
    "$UV" pip install --quiet --python "$R/composer-venv/bin/python" -r "$R/composer-requirements.txt" \
        --index-strategy unsafe-best-match
    "$UV" pip install --quiet --python "$R/composer-venv/bin/python" --no-deps basic-pitch==0.4.0
    step "Composer models (into models/hf and models/torch)"
    HF_HUB_DISABLE_XET=1 HF_HOME="$R/models/hf" TORCH_HOME="$R/models/torch" "$R/composer-venv/bin/python" -c "
from demucs.pretrained import get_model
from beat_this.inference import File2Beats
get_model('htdemucs'); get_model('htdemucs_6s'); File2Beats(checkpoint_path='final0', device='cpu')"
}

piper_voice_argus() {
    step "Argus Piper voice (Ryan medium, pinned model and config)"
    local base="https://huggingface.co/rhasspy/piper-voices/resolve/5512791644e2148e4be301d4c7fc2a4bf51a5057/en/en_US/ryan/medium"
    local dest="$R/models/piper" file sha
    mkdir -p "$dest"
    for file in en_US-ryan-medium.onnx en_US-ryan-medium.onnx.json; do
        case "$file" in
            *.onnx) sha=abf4c274862564ed647ba0d2c47f8ee7c9b717d27bdad9219100eb310db4047a ;;
            *) sha=44034c056cb15681b2ad494307c7f3f2e4499d1253c700c711fa0a4607ffe78d ;;
        esac
        if ! echo "$sha  $dest/$file" | sha256sum --check --status 2>/dev/null; then
            curl -fsSL --retry 3 --max-time 300 -o "$dest/$file.tmp" "$base/$file"
            echo "$sha  $dest/$file.tmp" | sha256sum --check --status
            mv "$dest/$file.tmp" "$dest/$file"
        fi
    done
}

case "${1:-all}" in
    gh) gh ;;
    codex) codex ;;
    codex-sync) codex_sync ;;
    forge) forge ;;
    detect) detect ;;
    web) web ;;
    vision) vision ;;
    batch) batch ;;
    auris) auris ;;
    composer) composer ;;
    piper-voice-argus) piper_voice_argus ;;
    all) codex; forge; detect; web; vision; batch; auris; composer; piper_voice_argus ;;
    *) echo "usage: install.sh [all|gh|codex|codex-sync|forge|detect|web|vision|batch|auris|composer|piper-voice-argus]" >&2; exit 2 ;;
esac
step done
