"""HTTP daemon for Nexus Object Detection Service (port 5050)."""

from __future__ import annotations

from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
import json
import logging
from typing import Any
try:
    from .detector import ObjectDetector
except (ImportError, ValueError):
    from detector import ObjectDetector

logger = logging.getLogger("nexus-detect")

# Raw Bayer frames from Lynx's CAMSV camera (Gwyn, 2026-11-22). Lynx has no
# numpy/PIL, so she posts the raw frame here; decoding, the 270 degree
# upright rotation and gray-world white balance reuse the proven C1 code.
BAYER_SIZES = {(1600, 1200), (3264, 2448), (2320, 1744)}   # macro, wide, front (binned)
_C1 = None


def _c1():
    """Import lynx_camera_c1_wrapper lazily (it pulls in PIL/numpy)."""
    global _C1
    if _C1 is None:
        import os
        import sys
        from pathlib import Path
        cam = Path(os.environ.get("NOOBIA", "/noobia")) / "lynx" / "tools" / "camera"
        tools = cam.parent
        for p in (str(cam), str(tools)):
            if p not in sys.path:
                sys.path.insert(0, p)
        import lynx_camera_c1_wrapper as c1  # noqa: E402
        _C1 = c1
    return _C1


OCULUS_URL = "http://127.0.0.1:5056/analyse"
VISION_URL = "http://127.0.0.1:5051/analyze"
DARK_MEAN = 60.0      # 0..255; Lynx's raw sensors have a fixed exposure and no AE
DARK_MIN_CONF = 0.70  # scored labels in brightened (dark) frames must be at least this sure
# ...and found by at least DARK_MIN_SOURCES of the independent sources (fast
# YOLOv8n variants, YOLO11x zoom tiles, strong models), unless at least
# DARK_SURE_CONF. Amplified night noise made single-source phantoms at
# 0.77-0.80 ("person", "umbrella", "sports ball") that Lynx greeted as
# real (Gwyn, 2026-12-10).
DARK_MIN_SOURCES = 2
DARK_SURE_CONF = 0.90


def brighten_if_dark(png: bytes) -> bytes:
    """Levels stretch + gamma lift for dark frames (evening rooms); bright frames untouched.

    Lynx's CAMSV path has no automatic exposure (camera-control ioctls crash
    her kernel), so at night a frame can average 1/255. Stretching the 1..99.5
    percentiles and lifting the mean toward ~0.4 lets the detectors see."""
    import io
    import numpy as np
    from PIL import Image
    img = Image.open(io.BytesIO(png)).convert("RGB")
    arr = np.asarray(img).astype(np.float32)
    if arr.mean() >= DARK_MEAN:
        return png
    lo, hi = np.percentile(arr, 1.0), np.percentile(arr, 99.5)
    arr = np.clip((arr - lo) / max(hi - lo, 1.0), 0.0, 1.0)
    mean = max(float(arr.mean()), 1e-3)
    gamma = min(max(np.log(0.4) / np.log(mean), 0.15), 1.0) if mean < 0.4 else 1.0
    arr = (arr ** gamma) * 255.0
    out = io.BytesIO()
    Image.fromarray(arr.astype(np.uint8)).save(out, format="PNG")
    return out.getvalue()


def develop_dark(raw: bytes, width: int, height: int) -> bytes:
    """A dark RGGB frame as PNG: neighbouring colour cells are averaged before brightening.

    Stretching single night pixels turns their grain into coloured noise (a kitten became
    "dog"). Averaging 2x2 cells first halves the grain; the size, a quarter of the frame's
    width, is still about what the detectors look at."""
    import io
    import numpy as np
    from PIL import Image
    a = np.frombuffer(raw, np.uint8).reshape(height, width).astype(np.float32)
    rgb = np.stack([a[0::2, 0::2], (a[0::2, 1::2] + a[1::2, 0::2]) / 2, a[1::2, 1::2]], -1)
    h, w = rgb.shape[0] // 2 * 2, rgb.shape[1] // 2 * 2
    rgb = rgb[:h, :w].reshape(h // 2, 2, w // 2, 2, 3).mean((1, 3))
    rgb = np.clip(rgb - min(np.percentile(rgb, 1, axis=(0, 1))), 0, None)     # one black level: no colour cast
    gain = rgb.mean() / np.maximum(rgb.mean((0, 1)), 0.05)
    rgb *= np.clip(gain, 0.4, 2.5)                                             # grey world, within reason
    rgb = np.clip(rgb / max(float(np.percentile(rgb, 99.3)), 1.0), 0, 1) ** 0.6
    out = io.BytesIO()
    Image.fromarray((rgb * 255).astype(np.uint8)).save(out, format="PNG")
    return out.getvalue()


def zoom_tiles(png: bytes, overlap: float = 0.15) -> list[bytes]:
    """Four overlapping quarter tiles (a 2x digital zoom over the whole frame)."""
    import io
    from PIL import Image
    img = Image.open(io.BytesIO(png))
    w, h = img.size
    tw, th = int(w * (0.5 + overlap / 2)), int(h * (0.5 + overlap / 2))
    tiles = []
    for left in (0, w - tw):
        for top in (0, h - th):
            out = io.BytesIO()
            img.crop((left, top, left + tw, top + th)).convert("RGB").save(out, format="JPEG", quality=90)
            tiles.append(out.getvalue())
    return tiles


def _zoom_tiles(png: bytes) -> tuple[dict | None, str]:
    """YOLO11x over the four zoom tiles; labels merged by max confidence."""
    merged: dict[str, dict] = {}
    notes = []
    for tile in zoom_tiles(png):
        res, note = _strong(tile, 15.0, True)
        notes.append(note.split(" ", 1)[0])
        for o in (res or {}).get("objects", []):
            if o.get("label") not in merged or o["confidence"] > merged[o["label"]]["confidence"]:
                merged[o["label"]] = o
    return {"objects": list(merged.values())}, ",".join(notes)


def center_crop(png: bytes, factor: float = 2.0) -> bytes:
    """The middle 1/factor of the image (a digital zoom), as PNG."""
    import io
    from PIL import Image
    img = Image.open(io.BytesIO(png))
    w, h = img.size
    cw, ch = int(w / factor), int(h / factor)
    left, top = (w - cw) // 2, (h - ch) // 2
    out = io.BytesIO()
    img.crop((left, top, left + cw, top + ch)).save(out, format="PNG")
    return out.getvalue()


def _strong(image: bytes, timeout: float = 35.0, yolo_only: bool = False) -> tuple[dict | None, str]:
    """(result, note) from Oculus (:5056, preferred) or nexus_vision (:5051); (None, why) if down."""
    import urllib.request
    if not yolo_only:
        # "fast" on purpose: a dark frame was already brightened here, and Oculus's own night pass on
        # top took 88 s, longer than Lynx waits (60 s), so in a dark room she saw nothing at all.
        try:
            req = urllib.request.Request(
                f"{OCULUS_URL}?profile=fast&source=lynx",
                data=image,
                headers={"Content-Type": "image/jpeg"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=timeout) as r:
                oc = json.loads(r.read())
            best: dict[str, dict] = {}
            for d in oc.get("detections") or []:
                lbl = d.get("label") or "unknown"
                sc = d.get("raw_score")
                conf = float(sc) if sc is not None else 0.5
                if lbl not in best or conf > best[lbl]["confidence"]:
                    best[lbl] = {"label": lbl, "confidence": round(conf, 4), "source": d.get("source_model", "oculus")}
            cap = (oc.get("scene_description") or {}).get("caption") or ""
            body = {
                "objects": sorted(best.values(), key=lambda o: -o["confidence"]),
                "caption": cap,
                "oculus_profile": oc.get("profile"),
                "oculus_quality": oc.get("quality"),
                "oculus_agreement": oc.get("agreement"),
            }
            return body, f"oculus({oc.get('profile', 'auto')})"
        except TimeoutError:         # busy: asking the same models again would only lengthen the queue
            return None, "unavailable: oculus timed out"
        except Exception:  # noqa: BLE001 - fall back to direct nexus_vision
            pass
    try:
        url = VISION_URL + ("?yolo_only=1" if yolo_only else "")
        req = urllib.request.Request(url, data=image, method="POST")
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = json.loads(r.read())
        return body, "ok " + json.dumps(body.get("ms", {}))
    except Exception as exc:  # noqa: BLE001 - fall back to YOLOv8n alone
        return None, f"unavailable: {type(exc).__name__}"


def detect_bayer(detector, raw: bytes, width: int, height: int, phase: str = "rggb") -> tuple[int, dict]:
    """(HTTP status, body) for one raw Bayer frame. Never an empty success on failure.

    phase: the sensor's 2x2 colour order. "gbrg" (front S5K3P9SP, measured
    2026-11-24: greens on the diagonal, red bottom-left) becomes RGGB by
    dropping the first and last rows."""
    import time
    if (width, height) not in BAYER_SIZES:
        return 400, {"error": f"unsupported size {width}x{height}; allowed: 1600x1200, 3264x2448, 2320x1744"}
    if len(raw) != width * height:
        return 400, {"error": f"expected {width * height} bytes for {width}x{height}, got {len(raw)}"}
    if phase not in ("rggb", "gbrg"):
        return 400, {"error": f"unsupported phase {phase!r}; allowed: rggb, gbrg"}
    if phase == "gbrg":
        raw, height = raw[width:-width], height - 2
    c1 = _c1()
    t0 = time.monotonic()
    try:
        lifted = c1.lift_bayer_to_png(raw, width=width, height=height)
        png = brighten_if_dark(lifted)
        was_dark = png is not lifted
        if was_dark:
            png = develop_dark(raw, width, height)
        variants = c1.get_detection_frame_variants(png)
    except Exception as exc:  # undecodable: say so
        return 422, {"error": f"Bayer decode failed: {type(exc).__name__}: {exc}"}
    t1 = time.monotonic()
    # Strong models (YOLO11x + Florence-2, nexus_vision :5051) on the upright,
    # white-balanced frame, in parallel with the fast YOLOv8n variants below.
    import concurrent.futures
    upright = next((b for n, b in variants if n == "upright_wb"), png)
    pool = concurrent.futures.ThreadPoolExecutor(max_workers=2)
    strong_future = pool.submit(_strong, upright)
    # "Autozoom": the wide camera shrinks a person across the room to a few
    # pixels at 640 px; a 2x centre crop through YOLO11x finds them.
    zoom_future = pool.submit(_zoom_tiles, upright)
    best: dict[str, float] = {}
    sources: dict[str, set] = {}
    for _name, image in variants:
        for obj in detector.detect_raw(image) or []:
            label = c1.normalize_coco_label(str(obj.get("label", "unknown")))
            conf = float(obj.get("confidence", 0.0))
            sources.setdefault(label, set()).add("fast")
            if conf > best.get(label, -1.0):
                best[label] = conf
    strong, strong_note = strong_future.result()
    zoom, zoom_note = zoom_future.result()
    for obj in (zoom or {}).get("objects", []):
        lb = c1.normalize_coco_label(str(obj.get("label", "unknown")))
        conf = float(obj.get("confidence", 0.0))
        sources.setdefault(lb, set()).add("zoom")
        if conf > best.get(lb, -1.0):
            best[lb] = conf
    pool.shutdown(wait=False)
    caption = ""
    if strong:
        for obj in strong.get("objects", []):
            lb = c1.normalize_coco_label(str(obj.get("label", "unknown")))
            conf = float(obj.get("confidence", 0.0))
            sources.setdefault(lb, set()).add("strong")
            if conf > best.get(lb, -1.0):
                best[lb] = conf
        caption = str(strong.get("caption", ""))[:300]
    t2 = time.monotonic()
    caption = honest_caption(caption, best)[:300]          # before the dark filter: a weak sighting still counts
    if was_dark:
        # A brightened night frame is mostly amplified noise: only very sure
        # labels count (0.55 produced "kite" for a person at a desk).
        best, dropped = dark_filter(best, sources)
        if dropped:
            print(f"dark frame: dropped {', '.join(dropped)}", flush=True)
    objects = [{"label": k, "confidence": round(v, 4)}
               for k, v in sorted(best.items(), key=lambda kv: -kv[1])]
    res_body = {
        "objects": objects, "variants": len(variants), "caption": caption, "dark": was_dark,
        "strong_models": strong_note,
        "model_loaded": bool(getattr(detector, "model_loaded", False)),
        "decode_ms": int((t1 - t0) * 1000), "detect_ms": int((t2 - t1) * 1000),
    }
    if strong and strong.get("oculus_profile"):
        res_body["oculus_profile"] = strong["oculus_profile"]
        res_body["oculus_quality"] = strong.get("oculus_quality")
    return 200, res_body


def honest_caption(caption: str, seen) -> str:
    """The caption model likes to add people. Say so when no detector saw one."""
    import re
    if re.search(r"\b(person|people|man|men|woman|women|boy|girl|child)\b", caption, re.I) and "person" not in seen:
        return "Unsure, no person was detected: " + caption
    return caption


def dark_filter(best: dict[str, float], sources: dict[str, set]) -> tuple[dict[str, float], list[str]]:
    """(kept labels, dropped 'label(conf/sources)') for a brightened night frame.

    Unscored Florence-2 labels (exactly 0.5) are kept as before; scored labels
    need DARK_MIN_CONF and agreement of DARK_MIN_SOURCES sources, or DARK_SURE_CONF."""
    kept, dropped = {}, []
    for k, v in best.items():
        n = len(sources.get(k, ()))
        if abs(v - 0.5) < 1e-6 or v >= DARK_SURE_CONF or (v >= DARK_MIN_CONF and n >= DARK_MIN_SOURCES):
            kept[k] = v
        else:
            dropped.append(f"{k}({v:.2f}/{n})")
    return kept, dropped


class DetectRequestHandler(BaseHTTPRequestHandler):
    detector: ObjectDetector = ObjectDetector()

    def do_GET(self):
        if self.path == "/health":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            resp = {
                "status": "ok" if getattr(self.detector, "model_loaded", False) else "degraded",
                "model": bool(getattr(self.detector, "model_loaded", False)),
                "engine": self.detector.engine,
                "tpu": self.detector.tpu_available,
            }
            self.wfile.write(json.dumps(resp).encode("utf-8"))
        else:
            self.send_response(404)
            self.end_headers()

    def _json(self, code: int, body: dict) -> None:
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(body).encode("utf-8"))

    def do_POST(self):
        if self.path.startswith("/detect_bayer"):
            from urllib.parse import parse_qs, urlparse
            q = parse_qs(urlparse(self.path).query)
            try:
                width = int(q.get("w", ["1600"])[0])
                height = int(q.get("h", ["1200"])[0])
                phase = str(q.get("phase", ["rggb"])[0]).lower()
            except ValueError:
                self._json(400, {"error": "w and h must be integers"})
                return
            length = int(self.headers.get("Content-Length", 0))
            if length <= 0 or length > 10 * 1024 * 1024:
                self._json(400, {"error": "invalid content length"})
                return
            raw = self.rfile.read(length)
            code, body = detect_bayer(self.detector, raw, width, height, phase)
            self._json(code, body)
            return
        if self.path.startswith("/detect"):
            content_length = int(self.headers.get("Content-Length", 0))
            if content_length <= 0 or content_length > 10 * 1024 * 1024:  # 10 MB limit
                self.send_response(400)
                self.end_headers()
                self.wfile.write(b'{"error": "invalid content length"}')
                return

            # Read frame strictly in memory
            frame_bytes = self.rfile.read(content_length)
            objects = self.detector.detect_raw(frame_bytes)

            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            resp = {"objects": objects}
            self.wfile.write(json.dumps(resp).encode("utf-8"))
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, format, *args):
        pass


def make_server(host: str = "0.0.0.0", port: int = 5050) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer((host, port), DetectRequestHandler)
    return server


if __name__ == "__main__":
    server = make_server("0.0.0.0", 5050)
    print("Nexus detect service running on :5050")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.server_close()
