"""Offline contract for Iris's Neo agent catalogue adapter."""

import json
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from build_agent_tools import build
from agent_tool import validate

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "common/autonomy"))
from tool_registry import ToolRegistry  # noqa: E402


class AgentToolsTest(unittest.TestCase):
    def test_build_discovers_all_catalogue_tools(self):
        catalogue = json.loads((HERE / "iris_tools.json").read_text())
        with tempfile.TemporaryDirectory() as tmp:
            stage = build(Path(tmp))
            manifest = (stage / "MANIFEST.json").read_bytes()
            self.assertTrue(stage.name.endswith(hashlib.sha256(manifest).hexdigest()[:12]))
            reg = ToolRegistry([stage / "var/lib/noobia/tools"])
            self.assertEqual(set(reg.discover()), {t["name"] for t in catalogue["tools"]})
            self.assertEqual(len(json.loads(manifest)["files"]), 3 + 2 * len(catalogue["tools"]))
            # Stage F flashed 0.8.0-guardian (2026-12-13): the guardian tools are no longer planned.
            self.assertNotIn("planned", reg.discover()["iris_observe"]["description"])
            with self.assertRaises(FileExistsError):
                build(Path(tmp))
            oled_stage = build(Path(tmp), packet="iris-agent-oled-v1")
            self.assertTrue(oled_stage.name.startswith("iris-agent-oled-v1-"))
            self.assertEqual(json.loads((oled_stage / "MANIFEST.json").read_text())["packet"], "iris-agent-oled-v1")
            with self.assertRaises(ValueError):
                build(Path(tmp), packet="../bad")

    def test_planned_tool_answers_without_calling_the_firmware(self):
        import iris_tools
        tool = {"status": "planned", "nrp": {"function": "FUTURE_FN"}, "inputSchema": {"properties": {}}}
        answer = json.loads(iris_tools._nrp_handler(tool, {"299": {"name": "FUTURE_FN"}})({}))
        self.assertEqual((answer["ok"], answer["status"]), (False, "planned"))
        self.assertIn("function 299", answer["detail"])

    def test_existing_tool_without_a_broker_fails_clearly(self):
        env = os.environ.copy()
        env["IRIS_NRP_SOCKET"] = "/nonexistent/iris.sock"
        proc = subprocess.run([sys.executable, str(HERE / "agent_tool.py"), "iris_observe"],
                              input="{}", text=True, capture_output=True, timeout=5, env=env)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("unavailable", proc.stdout + proc.stderr)

    def test_local_casebook_and_argument_bounds(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = os.environ.copy()
            env["IRIS_CASEBOOK"] = str(Path(tmp) / "casebook.sqlite3")
            proc = subprocess.run([sys.executable, str(HERE / "agent_tool.py"), "iris_case_open"],
                                  input=json.dumps({"title": "An odd light"}), text=True,
                                  capture_output=True, timeout=5, env=env)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(json.loads(proc.stdout)["case_id"], 1)
            self.assertTrue(Path(env["IRIS_CASEBOOK"]).is_file())

            # Evidence add -> update -> list -> visible inside iris_cases
            add = subprocess.run(
                [sys.executable, str(HERE / "agent_tool.py"), "iris_evidence_add"],
                input=json.dumps({
                    "case_id": 1,
                    "path": "/home/iris/rec.wav",
                    "media_type": "audio",
                    "description": "Low hum near the desk",
                }),
                text=True, capture_output=True, timeout=5, env=env,
            )
            self.assertEqual(add.returncode, 0, add.stderr)
            ev_id = json.loads(add.stdout)["evidence_id"]

            upd = subprocess.run(
                [sys.executable, str(HERE / "agent_tool.py"), "iris_evidence_update"],
                input=json.dumps({
                    "evidence_id": ev_id,
                    "status": "analysed",
                    "findings": "Auris found 50 Hz mains hum (+14 dB).",
                }),
                text=True, capture_output=True, timeout=5, env=env,
            )
            self.assertEqual(upd.returncode, 0, upd.stderr)

            lst = subprocess.run(
                [sys.executable, str(HERE / "agent_tool.py"), "iris_evidence_list"],
                input=json.dumps({"case_id": 1, "status": "analysed"}),
                text=True, capture_output=True, timeout=5, env=env,
            )
            self.assertEqual(lst.returncode, 0, lst.stderr)
            ev_items = json.loads(lst.stdout)["evidence"]
            self.assertEqual(len(ev_items), 1)
            self.assertEqual(ev_items[0]["findings"], "Auris found 50 Hz mains hum (+14 dB).")

            case_view = subprocess.run(
                [sys.executable, str(HERE / "agent_tool.py"), "iris_cases"],
                input=json.dumps({"case_id": 1}),
                text=True, capture_output=True, timeout=5, env=env,
            )
            self.assertEqual(case_view.returncode, 0, case_view.stderr)
            self.assertEqual(len(json.loads(case_view.stdout)["evidence"]), 1)
        self.assertRaises(ValueError, validate, {"properties": {"n": {"type": "integer", "minimum": 1}},
                                                "additionalProperties": False}, {"n": 0})
        self.assertRaises(ValueError, validate, {"properties": {}, "additionalProperties": False},
                          {"unexpected": 1})

    def test_a_whole_letter_reaches_the_voice(self):
        runner = Path(__file__).with_name("agent_tool.py")
        env = {**os.environ, "IRIS_VOICE_URL": "http://127.0.0.1:9/say"}       # nobody answers there
        def say(text):
            return subprocess.run([sys.executable, str(runner), "iris_say"], input=json.dumps({"text": text}),
                                  capture_output=True, text=True, env=env, timeout=20)
        done = say("я" * 20000)                                                # 120 kB of escaped JSON
        self.assertIn("voice service unreachable", done.stdout, done.stderr)
        self.assertIn("the limit is 20000", say("я" * 20001).stderr)

    def test_refusals_say_what_is_allowed(self):
        rule = {"properties": {"seconds": {"type": "integer", "minimum": 1, "maximum": 10}}}
        with self.assertRaisesRegex(ValueError, "seconds must be from 1 to 10; you gave 30"):
            validate(rule, {"seconds": 30})
        with self.assertRaisesRegex(ValueError, "must be one of: 1, 2"):
            validate({"properties": {"where": {"type": "integer", "enum": [1, 2]}}}, {"where": 5})

    def test_resting_sensor_is_asked_again_and_a_busy_screen_is_explained(self):
        from unittest import mock
        import iris_tools
        handlers = {spec["name"]: handler for spec, handler in iris_tools.load()}
        rest = "ERR NATIVE_ERROR DHT11 cooldown_ms=2000"
        with mock.patch.object(iris_tools, "transport", return_value="broker"), \
                mock.patch.object(iris_tools.time, "sleep") as sleep:
            with mock.patch.object(iris_tools, "_broker_call", side_effect=[rest, "OK temperature_c=20.5"]):
                self.assertTrue(json.loads(handlers["iris_climate"]({}))["ok"])
            sleep.assert_called_once()
            with mock.patch.object(iris_tools, "_broker_call", return_value=rest) as call:
                self.assertFalse(json.loads(handlers["iris_climate"]({}))["ok"])
                self.assertEqual(call.call_count, 2)
            busy = "ERR NATIVE_ERROR agent=queued oled=Neo: BUSY display channel occupied"
            with mock.patch.object(iris_tools, "_broker_call", return_value=busy) as call:
                said = json.loads(handlers["iris_phrase_say"]({"slot": 1}))
                self.assertEqual(call.call_count, 1)
            self.assertFalse(said["ok"])
            self.assertIn("did reach your agent", said["why"])
            self.assertIn("iris_display_stop", said["next"])

    def test_pictures_lists_makes_and_never_overwrites(self):
        from unittest import mock
        import iris_tools
        with tempfile.TemporaryDirectory() as tmp:
            img, look = Path(tmp) / "img", Path(tmp) / "look"
            img.mkdir(); look.mkdir()
            gif = b"GIF89a" + bytes([128, 0, 128, 0]) + b"rest"
            (img / "Iris_formatted.gif").write_bytes(gif)
            maker = Path(tmp) / "maker"
            maker.write_text("#!/bin/sh\ncp '%s' \"$2\"\n" % (img / "Iris_formatted.gif")); maker.chmod(0o755)
            with mock.patch.multiple(iris_tools, PICTURE_DIR=img, LOOK_DIR=look, PICTURE_MAKER=str(maker)):
                def call(**a):
                    return json.loads(iris_tools._pictures(a))
                self.assertEqual(call()["pictures"], [{"image": "Iris_formatted.gif", "size": "128x128"}])
                self.assertIn("iris_look", call(action="make", name="window")["error"])
                (look / "look-1.jpg").write_bytes(b"x"); (look / "look-2.jpg").write_bytes(b"x")
                made = call(action="make", name="window")
                self.assertEqual((made["image"], made["from"]), ("window.gif", "look-2.jpg"))
                self.assertIn("already have", call(action="make", name="window")["error"])
                self.assertEqual(call(action="make", name="old", photo="look-1.jpg")["from"], "look-1.jpg")
                self.assertIn("no such photo", call(action="make", name="x", photo="/etc/passwd")["error"])
                self.assertFalse(call(action="make", name="../x")["ok"])
                maker.write_text("#!/bin/sh\necho broken >&2; exit 1\n")
                self.assertIn("broken", call(action="make", name="fails")["error"])
                self.assertEqual(sorted(p.name for p in img.iterdir()), ["Iris_formatted.gif", "old.gif", "window.gif"])

    def test_explicit_oled_display_tools_bounds_and_offline_flow(self):
        from unittest import mock
        import iris_tools

        catalogue = json.loads((HERE / "iris_tools.json").read_text())
        by_name = {t["name"]: t for t in catalogue["tools"]}
        for name in ("iris_display_status", "iris_display_stop", "iris_display_start"):
            self.assertIn(name, by_name)
            self.assertEqual(by_name[name]["status"], "existing")
            self.assertEqual(by_name[name]["timeout"], 15)

        start_tool = by_name["iris_display_start"]
        self.assertEqual(
            iris_tools.nrp_command(start_tool["nrp"], start_tool["inputSchema"], {"image": "Iris_formatted.gif"}),
            'CALL_MIXED NEO_DISPLAY_START 5000 "Iris_formatted.gif"',
        )
        self.assertEqual(
            iris_tools.nrp_command(start_tool["nrp"], start_tool["inputSchema"],
                                   {"image": "calm.gif", "interval_ms": 10000}),
            'CALL_MIXED NEO_DISPLAY_START 10000 "calm.gif"',
        )
        self.assertEqual(
            iris_tools.nrp_command(by_name["iris_display_status"]["nrp"],
                                   by_name["iris_display_status"]["inputSchema"], {}),
            "CALL NEO_DISPLAY_STATUS",
        )
        self.assertEqual(
            iris_tools.nrp_command(by_name["iris_display_stop"]["nrp"],
                                   by_name["iris_display_stop"]["inputSchema"], {}),
            "CALL NEO_DISPLAY_STOP",
        )

        # Bounds enforced in both validate() and nrp_argv().
        for bad in (
            {"image": "Iris_formatted.gif", "interval_ms": 999},
            {"image": "Iris_formatted.gif", "interval_ms": 60001},
            {"image": ""},
            {"image": "../evil.gif"},
            {"image": "dir/file.gif"},
            {"image": "a" * 101},
        ):
            self.assertRaises(ValueError, validate, start_tool["inputSchema"], bad)
            self.assertRaises(ValueError, iris_tools.nrp_argv, start_tool["nrp"], start_tool["inputSchema"], bad)
        self.assertRaises(ValueError, validate, by_name["iris_display_stop"]["inputSchema"], {"extra": 1})

        # Offline mocked broker flow: status (busy) -> stop -> status (free) -> screen_text -> start.
        handlers = {spec["name"]: fn for spec, fn in iris_tools.load()}
        replies = iter([
            "OK value=1 detail=value=1 running=1 channel_busy=1 type=thread exit=-1",
            "OK value=0 detail=display stop requested",
            "OK value=0 detail=value=0 running=0 channel_busy=0 type=thread exit=0",
            "OK value=0 detail=text drawn",
            "OK value=1 detail=display requested; retry while Neo boots",
        ])
        seen_calls = []

        def fake_broker(cmd, timeout=15.0):
            seen_calls.append((cmd, timeout))
            return next(replies)

        with mock.patch.object(iris_tools, "transport", return_value="broker"), \
             mock.patch.object(iris_tools, "_broker_call", side_effect=fake_broker):
            st_busy = json.loads(handlers["iris_display_status"]({}))
            self.assertTrue(st_busy["ok"] and st_busy["running"] and st_busy["channel_busy"])
            self.assertEqual((st_busy["type"], st_busy["exit"]), ("thread", -1))

            stopped = json.loads(handlers["iris_display_stop"]({}))
            self.assertTrue(stopped["ok"] and stopped["stop_requested"])
            self.assertIn("iris_display_status", stopped["next"])

            st_free = json.loads(handlers["iris_display_status"]({}))
            self.assertTrue(st_free["ok"])
            self.assertFalse(st_free["running"])
            self.assertFalse(st_free["channel_busy"])

            txt = json.loads(handlers["iris_screen_text"]({"text": "Hello Iris"}))
            self.assertTrue(txt["ok"])

            resumed = json.loads(handlers["iris_display_start"]({"image": "Iris_formatted.gif", "interval_ms": 5000}))
            self.assertTrue(resumed["ok"] and resumed["start_requested"])
            self.assertEqual((resumed["image"], resumed["interval_ms"]), ("Iris_formatted.gif", 5000))

        self.assertEqual(seen_calls, [
            ("CALL NEO_DISPLAY_STATUS", 15.0),
            ("CALL NEO_DISPLAY_STOP", 15.0),
            ("CALL NEO_DISPLAY_STATUS", 15.0),
            ('CALL_MIXED NEO_OLED_TEXT "Hello Iris"', 15.0),
            ('CALL_MIXED NEO_DISPLAY_START 5000 "Iris_formatted.gif"', 15.0),
        ])


if __name__ == "__main__":
    unittest.main()
