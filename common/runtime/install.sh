#!/usr/bin/env bash
# Build Noobia's local runtimes in this folder from the pinned recipes beside
# this script. Safe to re-run: each part is rebuilt to the same pinned versions.
#
#   common/runtime/install.sh            # everything
#   common/runtime/install.sh codex      # Dushich's and Aigel's Codex CLI
#   common/runtime/install.sh forge      # forge-db meaning search (fastembed)
#   common/runtime/install.sh web        # Playwright and its Chromium
#   common/runtime/install.sh batch      # noobia-batch: HyperQueue (MIT), numpy, CuPy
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

venv() {  # venv NAME: build NAME-venv from NAME-requirements.txt
    step "$1-venv (pinned in $1-requirements.txt)"
    "$UV" venv --quiet --allow-existing --python /usr/bin/python3 "$R/$1-venv"
    "$UV" pip install --quiet --python "$R/$1-venv/bin/python" -r "$R/$1-requirements.txt"
    "$R/$1-venv/bin/python" -c "import sys; print(sys.prefix)"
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

case "${1:-all}" in
    codex) codex ;;
    forge) forge ;;
    detect) detect ;;
    web) web ;;
    vision) vision ;;
    batch) batch ;;
    auris) auris ;;
    all) codex; forge; detect; web; vision; batch; auris ;;
    *) echo "usage: install.sh [all|codex|forge|detect|web|vision|batch|auris]" >&2; exit 2 ;;
esac
step done
