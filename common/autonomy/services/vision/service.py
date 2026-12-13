#!/usr/bin/env python3
"""nexus_vision: strong object detection and captions on Nexus's CPU (port 5051).

Tom, 2026-11-23: "find some really cool model ... run both models
simultaneously, we got tons of CPU and RAM". Two models run in parallel on
every image, CPU only (the RTX 5090 stays reserved for Qwen):

- YOLO11x (Ultralytics, AGPL-3.0): accurate boxes for the 80 COCO classes.
- Florence-2-large (Microsoft, MIT): open-vocabulary objects (<OD>) and a
  detailed caption (<DETAILED_CAPTION>).

    POST /analyze   body: one PNG/JPEG image
      -> {"objects": [{"label", "confidence", "source"}...],
          "caption": "...", "ms": {"yolo": n, "florence": n}, "errors": {...}}
    GET  /health    -> {"status": "ok"|"loading"|"degraded", "models": {...}}

Florence-2 gives no scores; its objects carry confidence 0.5 and
source "florence". One model failing never hides the other's result.
Run: common/runtime/vision-venv/bin/python service.py [--port 5051]
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import io
import json
import os
from pathlib import Path
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
MODELS = NOOBIA / "common" / "runtime" / "models"
YOLO_WEIGHTS = MODELS / "yolo11x.pt"
FLORENCE_ID = os.environ.get("NEXUS_FLORENCE_MODEL", "microsoft/Florence-2-large")
MAX_BODY = 20 * 1024 * 1024
YOLO_MIN_CONF = 0.45   # brightened night frames are noisy; 0.35 produced "kite"

_state = {"yolo": None, "florence": None, "processor": None, "errors": {}, "loading": True}
_yolo_lock = threading.Lock()      # torch CPU inference: one image at a time per model
_florence_lock = threading.Lock()  # Florence-2 runs independently of YOLO11x zoom tiles
QUEUE_WAIT_LIMIT_S = 25.0          # drop stale queued requests before Lynx's 60s client timeout


def label(text: str) -> str:
    return re.sub(r"[^a-z0-9_]+", "_", str(text).strip().lower()).strip("_")[:32] or "unknown"


def load_models() -> None:
    os.environ.setdefault("HF_HOME", str(MODELS / "hf"))
    try:
        import torch
        torch.set_num_threads(max(2, (os.cpu_count() or 4) // 2))
    except Exception as exc:  # noqa: BLE001
        _state["errors"]["torch"] = repr(exc)
    try:
        from ultralytics import YOLO
        _state["yolo"] = YOLO(str(YOLO_WEIGHTS) if YOLO_WEIGHTS.exists() else "yolo11x.pt")
    except Exception as exc:  # noqa: BLE001
        _state["errors"]["yolo"] = repr(exc)
    try:
        from transformers import AutoModelForCausalLM, AutoProcessor
        import transformers.dynamic_module_utils as dmu

        original = dmu.get_imports

        def no_flash_attn(path):   # Florence-2's remote code lists flash_attn; CPU has none
            return [i for i in original(path) if i != "flash_attn"]
        dmu.get_imports = no_flash_attn
        try:
            _state["florence"] = AutoModelForCausalLM.from_pretrained(
                FLORENCE_ID, trust_remote_code=True, attn_implementation="eager").eval()
            _state["processor"] = AutoProcessor.from_pretrained(FLORENCE_ID, trust_remote_code=True)
        finally:
            dmu.get_imports = original
    except Exception as exc:  # noqa: BLE001
        _state["errors"]["florence"] = repr(exc)
    _state["loading"] = False


def run_yolo(img) -> list[dict]:
    if not _yolo_lock.acquire(timeout=QUEUE_WAIT_LIMIT_S):
        raise TimeoutError("yolo busy")
    try:
        res = _state["yolo"].predict(img, conf=YOLO_MIN_CONF, verbose=False, device="cpu")[0]
    finally:
        _yolo_lock.release()
    names = res.names
    w, h = img.size
    out = []
    for c, p, xyxy in zip(res.boxes.cls.tolist(), res.boxes.conf.tolist(), res.boxes.xyxy.tolist()):
        x1, y1, x2, y2 = xyxy
        out.append({
            "label": label(names[int(c)]),
            "confidence": round(float(p), 4),
            "source": "yolo11x",
            "bbox": [
                round(max(0.0, min(1.0, x1 / w)), 4),
                round(max(0.0, min(1.0, y1 / h)), 4),
                round(max(0.0, min(1.0, x2 / w)), 4),
                round(max(0.0, min(1.0, y2 / h)), 4),
            ] if w > 0 and h > 0 else None,
        })
    return out


def _florence_task(model, proc, img, prompt: str, task_key: str, max_tokens: int = 128):
    import torch
    inputs = proc(text=prompt, images=img, return_tensors="pt")
    with torch.no_grad():
        ids = model.generate(input_ids=inputs["input_ids"], pixel_values=inputs["pixel_values"],
                             max_new_tokens=max_tokens, num_beams=1, do_sample=False)
    text = proc.batch_decode(ids, skip_special_tokens=False)[0]
    return proc.post_process_generation(text, task=task_key, image_size=img.size).get(task_key)


def _norm_box(box, w: int, h: int) -> list[float] | None:
    if not box or len(box) != 4 or w <= 0 or h <= 0:
        return None
    x1, y1, x2, y2 = box
    return [
        round(max(0.0, min(1.0, float(x1) / w)), 4),
        round(max(0.0, min(1.0, float(y1) / h)), 4),
        round(max(0.0, min(1.0, float(x2) / w)), 4),
        round(max(0.0, min(1.0, float(y2) / h)), 4),
    ]


def run_florence(img, include_ocr: bool = False, find_query: str | None = None) -> dict:
    if not _florence_lock.acquire(timeout=QUEUE_WAIT_LIMIT_S):
        raise TimeoutError("florence busy")
    try:
        model, proc = _state["florence"], _state["processor"]
        w, h = img.size
        od = _florence_task(model, proc, img, "<OD>", "<OD>") or {}
        cap = _florence_task(model, proc, img, "<DETAILED_CAPTION>", "<DETAILED_CAPTION>") or ""
        ocr_text = None
        if include_ocr:
            ocr_raw = _florence_task(model, proc, img, "<OCR>", "<OCR>", max_tokens=256)
            ocr_text = str(ocr_raw or "").strip()
        found_items = []
        if find_query:
            prompt = f"<CAPTION_TO_PHRASE_GROUNDING>{find_query.strip()[:160]}"
            gr = _florence_task(model, proc, img, prompt, "<CAPTION_TO_PHRASE_GROUNDING>") or {}
            for lbl, box in zip(gr.get("labels", []), gr.get("bboxes", [])):
                found_items.append({
                    "label": label(lbl),
                    "raw_label": str(lbl).strip(),
                    "confidence": None,
                    "source": "florence2_grounding",
                    "bbox": _norm_box(box, w, h),
                })
    finally:
        _florence_lock.release()

    objects = []
    for lbl, box in zip(od.get("labels", []), od.get("bboxes", [])):
        objects.append({
            "label": label(lbl),
            "raw_label": str(lbl).strip(),
            "confidence": 0.5,
            "source": "florence2",
            "bbox": _norm_box(box, w, h),
        })
    return {
        "objects": objects,
        "caption": str(cap).strip(),
        "ocr": ocr_text,
        "found": found_items,
    }


def analyze(image_bytes: bytes, florence: bool = True, include_ocr: bool = False, find_query: str | None = None) -> dict:
    from PIL import Image
    img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
    result = {
        "objects": [],
        "raw_detections": [],
        "caption": "",
        "ocr": None,
        "found": [],
        "image_size": [img.size[0], img.size[1]],
        "ms": {},
        "errors": {},
    }

    def timed(name, fn):
        t = time.monotonic()
        try:
            return fn()
        except Exception as exc:  # noqa: BLE001
            result["errors"][name] = f"{type(exc).__name__}: {str(exc)[:160]}"
            return None
        finally:
            result["ms"][name] = int((time.monotonic() - t) * 1000)

    jobs = {}
    with ThreadPoolExecutor(max_workers=2) as pool:      # both models at the same time
        if _state["yolo"] is not None:
            jobs["yolo"] = pool.submit(timed, "yolo", lambda: run_yolo(img))
        if florence and _state["florence"] is not None:
            jobs["florence"] = pool.submit(
                timed, "florence",
                lambda: run_florence(img, include_ocr=include_ocr, find_query=find_query),
            )
    yolo = jobs["yolo"].result() if "yolo" in jobs else None
    flo = jobs["florence"].result() if "florence" in jobs else None
    flo_objs = (flo or {}).get("objects", [])
    result["raw_detections"] = (yolo or []) + flo_objs

    best: dict[str, dict] = {}
    for o in result["raw_detections"]:
        if o["label"] not in best or (o.get("confidence") or 0) > (best[o["label"]].get("confidence") or 0):
            best[o["label"]] = o
    result["objects"] = sorted(best.values(), key=lambda o: -(o.get("confidence") or 0))
    if flo:
        result["caption"] = flo.get("caption", "")
        result["ocr"] = flo.get("ocr")
        result["found"] = flo.get("found", [])
    return result


class Handler(BaseHTTPRequestHandler):
    def _json(self, code, body):
        data = json.dumps(body).encode()
        try:
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_GET(self):  # noqa: N802
        if self.path == "/health":
            models = {"yolo11x": _state["yolo"] is not None, "florence2": _state["florence"] is not None}
            status = "loading" if _state["loading"] else ("ok" if all(models.values()) else "degraded")
            self._json(200, {"status": status, "models": models, "errors": _state["errors"]})
        else:
            self._json(404, {"error": "not found"})

    def do_POST(self):  # noqa: N802
        path, _, query = self.path.partition("?")
        if path != "/analyze":
            self._json(404, {"error": "not found"})
            return
        from urllib.parse import parse_qs
        qs = parse_qs(query)
        florence = (qs.get("yolo_only") or ["0"])[0] != "1"   # ?yolo_only=1: fast boxes for zoom crops
        include_ocr = (qs.get("ocr") or ["0"])[0] in ("1", "true", "yes")
        find_query = (qs.get("find") or [None])[0]
        n = int(self.headers.get("Content-Length", 0))
        if n <= 0 or n > MAX_BODY:
            self._json(400, {"error": "invalid content length"})
            return
        body = self.rfile.read(n)
        if _state["loading"]:
            self._json(503, {"error": "models still loading"})
            return
        try:
            self._json(200, analyze(body, florence=florence, include_ocr=include_ocr, find_query=find_query))
        except Exception as exc:  # noqa: BLE001
            self._json(422, {"error": f"{type(exc).__name__}: {str(exc)[:160]}"})

    def log_message(self, *a):
        pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=5051)
    ap.add_argument("--bind", default="127.0.0.1")   # only the detect service calls it
    args = ap.parse_args()
    threading.Thread(target=load_models, daemon=True).start()
    ThreadingHTTPServer((args.bind, args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
