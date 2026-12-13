#!/usr/bin/env python3
"""Command-line interface for Auris (Noobia's auditory perception subsystem)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List, Optional

from .adapters import list_adapters
from .audio_io import AudioInputError
from .orchestrator import (
    analyse_audio,
    audition_voices,
    compare_voices,
    format_audition_report,
    format_compare_report,
    format_text_report,
)


def _write_json(path_str: Optional[str], data: dict) -> None:
    if not path_str:
        return
    if path_str == "-":
        print(json.dumps(data, indent=2))
        return
    p = Path(path_str)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def _parse_csv(val: Optional[str]) -> Optional[List[str]]:
    if not val:
        return None
    return [x.strip() for x in val.split(",") if x.strip()]


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="auris",
        description="Auris — Noobia's local auditory perception subsystem",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    # auris voice ...
    p_voice = sub.add_parser("voice", help="Voice analysis, comparison, and TTS audition")
    vsub = p_voice.add_subparsers(dest="voice_cmd", required=True)

    p_an = vsub.add_parser("analyse", aliases=["analyze"], help="Analyse one audio file")
    p_an.add_argument("audio", help="Path to audio file (WAV, MP3, FLAC, OGG, M4A, ...)")
    p_an.add_argument("--profile", choices=["quick", "full"], default="full", help="Adapter profile (default: full)")
    p_an.add_argument("--adapters", help="Comma-separated list of specific adapters to run")
    p_an.add_argument("--json", dest="json_out", help="Write JSON report to path (or '-' for stdout)")
    p_an.add_argument("--synthetic", action="store_true", help="Mark input as synthetic/TTS speech")
    p_an.add_argument("--keep-temp", action="store_true", help="Keep temporary decoded WAV copies")

    p_cmp = vsub.add_parser("compare", help="Compare two voice recordings")
    p_cmp.add_argument("audio_a", help="First audio file")
    p_cmp.add_argument("audio_b", help="Second audio file")
    p_cmp.add_argument("--profile", choices=["quick", "full"], default="full")
    p_cmp.add_argument("--json", dest="json_out", help="Write JSON comparison to path (or '-')")
    p_cmp.add_argument("--synthetic", action="store_true")

    p_aud = vsub.add_parser("audition", help="Synthesize identical text across Piper voices and compare")
    p_aud.add_argument("--text", required=True, help="Text to synthesize for every candidate voice")
    p_aud.add_argument("--voices", help="Comma-separated voices or aliases (e.g. scottish,english,lessac or all)")
    p_aud.add_argument("--pitch-cents", type=int, default=0, help="SoX pitch shift in cents (-1200..1200)")
    p_aud.add_argument("--rate", type=float, default=1.0, help="Speaking rate multiplier (0.5..2.0)")
    p_aud.add_argument("--profile", choices=["quick", "full"], default="full")
    p_aud.add_argument("--json", dest="json_out", help="Write JSON audition report to path (or '-')")

    # auris adapters
    p_ad = sub.add_parser("adapters", help="List available analysis adapters and licenses")
    p_ad.add_argument("--json", dest="json_out", action="store_true", help="Output JSON")

    # auris serve
    p_srv = sub.add_parser("serve", help="Run Auris HTTP service")
    p_srv.add_argument("--port", type=int, default=5054)
    p_srv.add_argument("--bind", default="127.0.0.1")

    args = parser.parse_args(argv)

    try:
        if args.cmd == "adapters":
            items = list_adapters()
            if args.json_out:
                print(json.dumps({"adapters": items}, indent=2))
            else:
                print(f"{'Adapter':<24} {'Profile':<8} {'Category':<12} {'Kind':<14} {'License'}")
                print("-" * 92)
                for a in items:
                    print(f"{a['name']:<24} {a['profile']:<8} {a['category']:<12} {a['kind']:<14} {a['license']}")
            return 0

        if args.cmd == "serve":
            from .service import serve
            serve(bind=args.bind, port=args.port)
            return 0

        if args.cmd == "voice":
            if args.voice_cmd in ("analyse", "analyze"):
                rep = analyse_audio(
                    args.audio,
                    profile=args.profile,
                    adapters=_parse_csv(args.adapters),
                    keep_temp=args.keep_temp,
                    synthetic_hint=args.synthetic,
                )
                if args.json_out == "-":
                    _write_json("-", rep)
                else:
                    print(format_text_report(rep))
                    _write_json(args.json_out, rep)
                return 0

            if args.voice_cmd == "compare":
                comp = compare_voices(
                    args.audio_a,
                    args.audio_b,
                    profile=args.profile,
                    synthetic_hint=args.synthetic,
                )
                if args.json_out == "-":
                    _write_json("-", comp)
                else:
                    print(format_compare_report(comp))
                    _write_json(args.json_out, comp)
                return 0

            if args.voice_cmd == "audition":
                aud = audition_voices(
                    args.text,
                    voices=_parse_csv(args.voices),
                    pitch_cents=args.pitch_cents,
                    rate=args.rate,
                    profile=args.profile,
                )
                if args.json_out == "-":
                    _write_json("-", aud)
                else:
                    print(format_audition_report(aud))
                    _write_json(args.json_out, aud)
                return 0

    except (AudioInputError, ValueError, RuntimeError) as exc:
        print(f"auris error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
