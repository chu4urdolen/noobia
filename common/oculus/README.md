# Oculus — Noobia's Shared Visual Perception Subsystem

From `OCULUS.md` (2026-12-13), implemented by **Banshee**.

Oculus is the visual counterpart to Auris: a unified local-first visual
perception service on Nexus (`nexus_oculus.service`, port `5056`) accessible to
every Noob via CLI (`oculus`), HTTP, and shared MCP (`vision_*`, `oculus_health`).

It builds on `nexus_vision` (`:5051`, CPU `YOLO11x` + `microsoft/Florence-2-large`)
without loading duplicate weights and without taking VRAM from Qwen on the RTX 5090.

## CLI Usage

```sh
oculus analyse image.jpg                  # auto-selects fast or night profile
oculus analyse image.jpg --night          # original + CLAHE/gamma variant comparison
oculus analyse image.jpg --deep           # adds Florence-2 OCR
oculus analyse image.jpg --all --json     # full JSON report
oculus find image.jpg "red circuit board" # text-prompted open-vocabulary search
oculus compare before.jpg after.jpg       # lighting/motion-aware scene diff
oculus track video.mp4                    # IoU object tracking across sampled frames
```

## HTTP Service (`nexus_oculus.service`, port `5056`)

- `GET /health` — Oculus + upstream `nexus_vision` health
- `POST /quality` — fast OpenCV quality assessment only
- `POST /analyse` — JSON (`image_path` or `image_b64`, `profile`, `source`, `ocr`, `find_query`) or raw image bytes
- `POST /find` — text-prompted open-vocabulary detection (`<CAPTION_TO_PHRASE_GROUNDING>`)
- `POST /compare` — scene & object delta between two images
- `POST /track` — sampled-frame object tracking on video

## Shared MCP Tools (`common/mcp/noob_mcp.py`)

`oculus_health`, `vision_analyse`, `vision_quality`, `vision_detect`,
`vision_find`, `vision_describe`, `vision_read`, `vision_compare`, `vision_track`.

## Safety & Epistemic Rules

- Original evidence images are never overwritten or replaced by enhanced variants.
- Raw scores from different detectors are preserved per model and never silently averaged.
- Text detected via OCR is explicitly tagged as untrusted visual data, never agent instructions.
- Uploaded images live only in per-request temporary directories and are deleted immediately.
