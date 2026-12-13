#!/usr/bin/env python3
"""Command-line interface for Oculus (Noobia's shared visual perception subsystem)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List, Optional

from .orchestrator import (
    analyse_image,
    compare_images,
    find_in_image,
    format_compare_report,
    format_text_report,
    track_video,
)
from .quality import ImageInputError


def _emit_json(path_opt: Optional[str], data: dict) -> None:
    if path_opt is None:
        return
    if path_opt == "-":
        print(json.dumps(data, indent=2))
        return
    p = Path(path_opt)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="oculus",
        description="Oculus — Noobia's shared local visual perception subsystem",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    # oculus analyse
    p_an = sub.add_parser("analyse", aliases=["analyze"], help="Analyse an image")
    p_an.add_argument("image", help="Path to image file")
    grp = p_an.add_mutually_exclusive_group()
    grp.add_argument("--fast", action="store_const", const="fast", dest="profile")
    grp.add_argument("--night", action="store_const", const="night", dest="profile")
    grp.add_argument("--deep", action="store_const", const="deep", dest="profile")
    grp.add_argument("--all", action="store_const", const="all", dest="profile")
    p_an.set_defaults(profile="auto")
    p_an.add_argument("--source", default="cli", help="Source Noob or camera name")
    p_an.add_argument("--ocr", action="store_true", help="Include Florence-2 OCR")
    p_an.add_argument("--prev", help="Optional previous image path for change detection")
    p_an.add_argument("--json", dest="json_out", nargs="?", const="-", default=None, help="Output JSON (stdout if no path)")

    # oculus compare
    p_cmp = sub.add_parser("compare", help="Compare two images for scene and object changes")
    p_cmp.add_argument("before", help="Earlier image")
    p_cmp.add_argument("after", help="Later image")
    p_cmp.add_argument("--profile", choices=["fast", "night", "deep"], default="fast")
    p_cmp.add_argument("--source", default="cli")
    p_cmp.add_argument("--json", dest="json_out", nargs="?", const="-", default=None)

    # oculus find
    p_find = sub.add_parser("find", help="Text-prompted open-vocabulary object search")
    p_find.add_argument("image", help="Path to image file")
    p_find.add_argument("query", help="What to find (e.g. 'red circuit board')")
    p_find.add_argument("--profile", choices=["auto", "fast", "night", "deep"], default="auto")
    p_find.add_argument("--source", default="cli")
    p_find.add_argument("--json", dest="json_out", nargs="?", const="-", default=None)

    # oculus track
    p_tr = sub.add_parser("track", help="Track objects across video frames")
    p_tr.add_argument("video", help="Path to video file")
    p_tr.add_argument("--fps", type=float, default=1.0, help="Frames per second to sample (default 1.0)")
    p_tr.add_argument("--max-frames", type=int, default=15, help="Maximum sampled frames (default 15)")
    p_tr.add_argument("--source", default="cli")
    p_tr.add_argument("--json", dest="json_out", nargs="?", const="-", default=None)

    # oculus serve
    p_srv = sub.add_parser("serve", help="Run Oculus HTTP service")
    p_srv.add_argument("--port", type=int, default=5056)
    p_srv.add_argument("--bind", default="127.0.0.1")

    args = parser.parse_args(argv)

    try:
        if args.cmd == "serve":
            from .service import serve
            serve(bind=args.bind, port=args.port)
            return 0

        if args.cmd in ("analyse", "analyze"):
            rep = analyse_image(
                args.image,
                profile=args.profile,
                source=args.source,
                include_ocr=args.ocr,
                prev_image_path=args.prev,
            )
            if args.json_out == "-":
                _emit_json("-", rep)
            else:
                print(format_text_report(rep))
                _emit_json(args.json_out, rep)
            return 0

        if args.cmd == "compare":
            comp = compare_images(args.before, args.after, profile=args.profile, source=args.source)
            if args.json_out == "-":
                _emit_json("-", comp)
            else:
                print(format_compare_report(comp))
                _emit_json(args.json_out, comp)
            return 0

        if args.cmd == "find":
            rep = find_in_image(args.image, args.query, profile=args.profile, source=args.source)
            if args.json_out == "-":
                _emit_json("-", rep)
            else:
                print(format_text_report(rep))
                _emit_json(args.json_out, rep)
            return 0

        if args.cmd == "track":
            tr = track_video(args.video, sample_fps=args.fps, max_frames=args.max_frames, source=args.source)
            if args.json_out == "-":
                _emit_json("-", tr)
            else:
                print(f"OCULUS VIDEO TRACKING | {tr['video']['filename']} | {len(tr['tracks'])} track(s)")
                for t in tr["tracks"]:
                    print(f"  #{t['track_id']} {t['label']}: {t['first_seen_s']}s..{t['last_seen_s']}s ({t['frames_seen']} frames, {t['status']})")
                _emit_json(args.json_out, tr)
            return 0

    except (ImageInputError, ValueError, RuntimeError) as exc:
        print(f"oculus error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
