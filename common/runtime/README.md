# Local runtimes

Third-party software that Noobia's own tools run on. It is all built here,
inside `/noobia`, from recipes kept in Git. The built files themselves stay
out of Git: the Codex binary alone is 281 MB, over GitHub's 100 MB limit, and
a Python virtual environment only works at the path where it was built.

| Folder (built, ignored) | Recipe (in Git) | Used by |
| --- | --- | --- |
| `codex/node_modules/` | [`codex/package.json`](codex/package.json), [`package-lock.json`](codex/package-lock.json) (Codex CLI, same version as Aria's) | Dushich (helper, solo, task runner) and Aigel, both on local Ollama |
| `forge-venv/` | [`forge-requirements.txt`](forge-requirements.txt) (fastembed, numpy, onnxruntime) | `forge-db` meaning search and `nexus_detect` CPU object detection |
| `models/` | downloaded on first use / pinned in `install.sh` | `forge-db`: `bge-small-en-v1.5` (65 MB); `nexus_detect`: `yolov8n.onnx` (12 MB, Ultralytics YOLOv8n, AGPL-3.0); Argus's Ryan Piper voice in `models/piper/` (run `install.sh piper-voice-argus`) |
| `vision-venv/` | [`vision-requirements.txt`](vision-requirements.txt) (CPU PyTorch, Ultralytics, Transformers) | `nexus_vision` (:5051): YOLO11x + Florence-2-large in parallel for `nexus_detect`; weights in `models/` (`yolo11x.pt` AGPL-3.0, Florence-2 MIT) |
| `web-venv/` | [`web-requirements.txt`](web-requirements.txt) (Playwright) | Checking apps and pages in a headless browser |
| `batch-venv/` | [`batch-requirements.txt`](batch-requirements.txt) (numpy, CuPy with its CUDA libraries, about 2 GB) | `noobia-batch` jobs on Nexus, also on the graphics card |
| `auris-venv/` | [`auris-requirements.txt`](auris-requirements.txt) (CPU PyTorch, librosa, openSMILE, Praat/Parselmouth, Silero VAD, transformers) | `nexus_auris` (:5054) and `auris` CLI: local voice & acoustic perception |
| `composer-venv/` | [`composer-requirements.txt`](composer-requirements.txt) (CPU PyTorch, Demucs, Beat This!, Basic Pitch on ONNX, pyloudnorm) | `rose-composer`: song to stems, loudness, MIDI, tempo and 4-beat sequences; weights in `models/hf` and `models/torch` |
| `hyperqueue/` | version and SHA-256 pinned in `install.sh` (HyperQueue, MIT) | `noobia-batch`: the queue and scheduler |
| `playwright/` | `playwright install chromium` | Playwright's Chromium (`PLAYWRIGHT_BROWSERS_PATH`) |

Build or rebuild everything, or one part:

```sh
common/runtime/install.sh              # all
common/runtime/install.sh codex        # or forge, detect, web, vision
```

Dushich's Codex follows the global one at each boot (`install.sh codex-sync`,
run by `common/tools/update_agents.sh`). To roll back, move
`codex/node_modules.previous` back to `codex/node_modules` and
`git checkout` the two JSON files. To upgrade it by hand, change the version in `codex/package.json`, run
`npm install --prefix common/runtime/codex` to refresh the lock file, test
Dushich, and commit both files.

Software that lives outside `/noobia` on purpose: the operating system and its
packages (`apt`), the Ollama service and its models, and the cloud agents' own
CLIs (Codex, Antigravity, Claude Code), which their vendors' installers keep
up to date (see `common/tools/update_agents.sh`), and `uv` in `~/.local/bin`,
which `install.sh` uses to build the Python environments.
