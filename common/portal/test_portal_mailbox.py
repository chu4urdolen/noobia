"""The portal's mailbox: only her key opens it, words stay whole, nothing is sent twice, nothing is lost before Nexus confirms."""
import http.client
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.parse import urlencode

sys.path.insert(0, str(Path(__file__).resolve().parent))
import portal_mailbox as box

KEY = "k" * 40


class Mailbox(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        p = patch.object(box, "DIR", Path(d.name))
        p.start()
        self.addCleanup(p.stop)
        (box.DIR / "rose.key").write_text(KEY + "\n")
        box.put({"names": ["Everyone", "Gwyn", "The Council"],
                 "letters": [{"id": 1, "sender": "Gwyn", "at": 1797870000, "body": "Dear <Rose> & friends\nline two"}]})
        self.server = box.ThreadingHTTPServer(("127.0.0.1", 0), box.Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        q = patch("builtins.print")
        self.printed = q.start()
        self.addCleanup(q.stop)

    def ask(self, method, path, body=None):
        c = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        self.addCleanup(c.close)
        c.request(method, path, body, {"Host": "h"})
        r = c.getresponse()
        return r.status, r.read().decode()

    def test_only_her_key_opens_it(self):
        for path in ("/", "/rose", "/rose/", "/rose/" + "x" * 40, f"/rose/{KEY[:-1]}", f"/rose/{KEY}/../x", "/rose/%6b"):
            code, text = self.ask("GET", path)
            self.assertEqual(code, 404, path)
            self.assertNotRegex(text, "(?i)gwyn|rose|letter|noobia|chiron|portal")      # a scanner learns nothing
        self.assertEqual(self.ask("POST", "/rose/wrong/answer", "to=Gwyn&text=x")[0], 404)
        self.assertEqual(box.take()["answers"], [])

    def test_a_short_or_empty_key_opens_nothing(self):
        (box.DIR / "rose.key").write_text("")
        self.assertEqual(self.ask("GET", "/rose/")[0], 404)

    def test_she_reads_the_letter_whole_and_safe(self):
        self.assertEqual(self.ask("HEAD", f"/rose/{KEY}")[0], 200)
        self.assertEqual(box.read()["read"], {})
        code, text = self.ask("GET", f"/rose/{KEY}")
        self.assertEqual(code, 200)
        self.assertIn("Dear &lt;Rose&gt; &amp; friends\nline two", text)
        self.assertEqual(list(box.read()["read"]), [1])

    def test_what_was_passed_on_is_one_line_until_it_is_opened(self):
        base = f"/rose/{KEY}"
        self.assertEqual(self.ask("GET", base + "/passed?ids=1")[0], 404)          # opening an address marks nothing
        self.assertIn("line two", self.ask("GET", base)[1])
        self.assertIn("Marked", self.ask("POST", base + "/passed", "ids=1")[1])
        text = self.ask("GET", base)[1]
        self.assertNotIn("line two", text)
        self.assertIn(f"{base}/open/1", text)
        self.assertIn("no new letters", text)
        self.assertIn("line two", self.ask("GET", base + "/open/1")[1])
        self.assertEqual(self.ask("GET", base + "/open/99")[0], 404)
        self.assertEqual(self.ask("GET", f"/rose/{'x' * 40}/open/1")[0], 404)
        self.assertEqual(self.ask("POST", "/rose/wrong/passed", "ids=1")[0], 404)
        self.assertIn("Nothing was marked", self.ask("POST", base + "/passed", "ids=1;drop,%C2%B2")[1])

    def test_her_three_marks_and_nothing_is_guessed(self):
        base = f"/rose/{KEY}"
        box.put({"letters": [{"id": 2, "sender": "Iris", "at": 5, "body": "from iris"}, {"id": 3, "sender": "Gwyn", "at": 6, "body": "the stars"}]})
        self.ask("GET", base)
        self.ask("POST", base + "/passed", "ids=1,2,3")
        self.ask("POST", base + "/answer", urlencode({"to": "Gwyn", "text": "about Ada only"}))
        self.assertEqual(self.ask("GET", base)[1].count(", received</a>"), 3)      # writing to somebody answers no letter by itself
        said = self.ask("POST", base + "/answer", urlencode([("to", "Gwyn"), ("text", "both"), ("letters", "1"), ("letters", "3"), ("letters", "77")]))[1]
        self.assertIn("2 marked as answered", said)
        self.assertEqual([a["letters"] for a in box.take()["answers"]], [[], [1, 3]])
        self.assertIn("Marked as no answer needed", self.ask("POST", base + "/mark", urlencode({"ids": "2", "as": "no answer needed"}))[1])
        text = self.ask("GET", base)[1]
        self.assertEqual((text.count(", answered</a>"), text.count(", no answer needed</a>"), text.count('type="checkbox"')), (2, 1, 0))
        self.assertEqual({i: m for i, (m, at) in box.read()["marks"].items()}, {1: "answered", 2: "no answer needed", 3: "answered"})
        text = self.ask("GET", base + "/open/1")[1]
        self.assertTrue("line two" in text and "From Gwyn" in text and "Answered, " in text)
        self.ask("POST", base + "/mark", "ids=1&as=")
        self.assertEqual(box.read()["marks"][1][0], "received")
        self.assertIn('value="1"> From Gwyn', self.ask("GET", base)[1])

    def test_one_line_without_words_grows_old_peacefully(self):
        base = f"/rose/{KEY}"
        self.ask("GET", base)
        box.empty([1])
        self.assertNotIn(b"line two", (box.DIR / "mailbox.db").read_bytes())       # really gone, not only hidden
        text = self.ask("GET", base)[1]
        self.assertTrue("[+] From Gwyn" in text and ", received</a>" in text and 'value="1"> From Gwyn' in text and "(new)" not in text)
        self.assertIn("kept whole at home", self.ask("GET", base + "/open/1")[1])
        self.assertEqual(box.read()["empty"], [1])

    def test_marks_need_the_key_a_button_and_a_known_word(self):
        base = f"/rose/{KEY}"
        self.assertEqual(self.ask("POST", "/rose/wrong/mark", "ids=1&as=answered")[0], 404)
        self.assertEqual(self.ask("GET", base + "/mark?ids=1&as=answered")[0], 404)
        for form in ("ids=1&as=<b>", "ids=1", "as=answered", "ids=99&as=answered"):
            self.assertIn("Nothing was marked", self.ask("POST", base + "/mark", form)[1])
        self.assertEqual(box.read()["marks"], {})

    def test_the_helper_can_name_the_letters_in_the_address(self):
        address = f"/rose/{KEY}/answer?" + urlencode({"to": "Gwyn", "text": "yes", "letters": "1, 5"})
        self.assertIn("1 marked as answered", self.ask("GET", address)[1])
        self.assertIn("already", self.ask("GET", address)[1])
        self.assertEqual([a["letters"] for a in box.take()["answers"]], [[1]])

    def test_what_was_closed_before_the_marks_stays_closed_as_received(self):
        import sqlite3
        (box.DIR / "mailbox.db").unlink()
        db = sqlite3.connect(box.DIR / "mailbox.db")
        db.executescript("""CREATE TABLE letters (id INTEGER PRIMARY KEY, sender TEXT NOT NULL, at REAL NOT NULL, body TEXT NOT NULL,
                about TEXT NOT NULL DEFAULT '', read_at REAL, passed_at REAL);
            CREATE TABLE answers (id INTEGER PRIMARY KEY, recipient TEXT NOT NULL, body TEXT NOT NULL, at REAL NOT NULL, done_at REAL);
            INSERT INTO letters VALUES (20,'Gwyn',1,'closed-one','',2,NULL),(21,'Iris',1,'open-one','',2,NULL);
            INSERT INTO answers VALUES (1,'Gwyn','',3,4);""")
        db.commit()
        db.close()
        text = self.ask("GET", f"/rose/{KEY}")[1]
        self.assertTrue("closed-one" not in text and "open-one" in text)
        self.assertEqual({i: m for i, (m, at) in box.read()["marks"].items()}, {20: "received"})

    def test_a_council_is_one_line_and_opens_with_what_is_new(self):
        base = f"/rose/{KEY}"
        box.put({"letters": [{"id": 1000000 + i, "sender": "Lynx", "at": i, "body": f"word-{i}.", "about": "Council #4"} for i in (1, 2, 3)]})
        text = self.ask("GET", base)[1]
        self.assertIn("Council #4: 3 messages, 3 new", text)
        self.assertNotIn("word-", text)
        self.assertEqual(list(box.read()["read"]), [1])                            # not shown, so not counted as read
        box.passed([1000001, 1000002])
        text = self.ask("GET", base + "/open/council-4")[1]
        self.assertTrue("word-3." in text and "word-1." not in text and "council-4-all" in text)
        self.assertTrue(all(f"word-{i}." in self.ask("GET", base + "/open/council-4-all")[1] for i in (1, 2, 3)))
        self.ask("POST", base + "/passed", "ids=1000003")
        self.assertIn("3 messages, none new", self.ask("GET", base)[1])
        self.assertIn("word-1.", self.ask("GET", base + "/open/council-4")[1])     # nothing new: all of it
        self.assertEqual(self.ask("GET", base + "/open/council-9")[0], 404)

    def test_a_mailbox_from_before_the_button_keeps_its_letters(self):
        import sqlite3
        (box.DIR / "mailbox.db").unlink()
        db = sqlite3.connect(box.DIR / "mailbox.db")
        db.execute("CREATE TABLE letters (id INTEGER PRIMARY KEY, sender TEXT NOT NULL, at REAL NOT NULL, body TEXT NOT NULL, "
                   "about TEXT NOT NULL DEFAULT '', read_at REAL)")
        db.execute("INSERT INTO letters VALUES (7, 'Gwyn', 1, 'old words', '', 2)")
        db.commit()
        db.close()
        self.assertIn("old words", self.ask("GET", f"/rose/{KEY}")[1])
        self.assertEqual(box.read()["read"], {7: 2})

    def test_answer_by_form_and_by_address(self):
        long = "Привет 🌹 " + "word " * 40000
        self.assertEqual(self.ask("POST", f"/rose/{KEY}/answer", urlencode({"to": "the council", "text": long}))[0], 200)
        address = f"/rose/{KEY}/answer?" + urlencode({"to": "Gwyn", "text": "Hello & good evening"})
        self.assertEqual([self.ask("GET", address)[0] for _ in range(2)], [200, 200])
        got = box.take()["answers"]
        self.assertEqual([(a["recipient"], a["body"]) for a in got], [("The Council", long.strip()), ("Gwyn", "Hello & good evening")])
        self.assertEqual(len(box.take()["answers"]), 2)            # stays until Nexus confirms
        box.done([got[0]["id"]])
        self.assertEqual([a["recipient"] for a in box.take()["answers"]], ["Gwyn"])
        self.assertNotIn("Привет", (box.DIR / "mailbox.db").read_bytes().decode("utf-8", "ignore"))

    def test_a_letter_taken_back_is_gone_words_and_all(self):
        self.assertEqual(box.remove([1, 99])["removed"], [1])
        self.assertNotIn("line two", self.ask("GET", f"/rose/{KEY}")[1])
        self.assertNotIn(b"line two", (box.DIR / "mailbox.db").read_bytes())

    def test_a_flood_stops_says_so_and_passes(self):
        send = lambda i: self.ask("POST", f"/rose/{KEY}/answer", urlencode({"to": "Gwyn", "text": f"word {i}"}))
        self.assertEqual({send(i)[0] for i in range(box.MANY)}, {200})
        code, text = send(99)
        self.assertEqual(code, 400)
        self.assertIn("was not sent", text)
        self.assertEqual(len(box.take()["answers"]), box.MANY)
        with patch.object(box.time, "time", return_value=box.time.time() + box.WHILE_S + 1):
            self.assertEqual(send(99)[0], 200)

    def test_unknown_name_or_no_words_send_nothing_and_say_so(self):
        for form in ({"to": "Zed", "text": "x"}, {"to": "Gwyn", "text": "  "}):
            code, text = self.ask("POST", f"/rose/{KEY}/answer", urlencode(form))
            self.assertEqual(code, 400)
            self.assertRegex(text, "(?i)nothing was sent")
        self.assertEqual(box.take()["answers"], [])

    def test_the_same_letter_twice_is_kept_once_and_the_log_has_no_key_or_words(self):
        box.put({"letters": [{"id": 1, "sender": "Gwyn", "at": 1, "body": "changed"}]})
        self.assertIn("line two", self.ask("GET", f"/rose/{KEY}")[1])
        self.ask("GET", f"/rose/{KEY}/answer?to=Gwyn&text=secretword")
        log = " ".join(str(c) for c in self.printed.call_args_list)
        self.assertIn("GET rose 200", log)
        self.assertNotIn(KEY, log)
        self.assertNotIn("secretword", log)


if __name__ == "__main__":
    unittest.main()
