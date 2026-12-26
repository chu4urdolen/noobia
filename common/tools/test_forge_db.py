import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock

import forge_db


def run(*argv):
    out = StringIO()
    with redirect_stdout(out):
        code = forge_db.main(list(argv))
    return code, out.getvalue()


class ForgeDbTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        forge_db.DB = Path(self.folder.name) / "forge.db"
        forge_db._model = forge_db._gpu = False  # keyword search only in tests
        db = sqlite3.connect(forge_db.DB)
        db.executescript(forge_db.SCHEMA)
        db.execute("INSERT INTO projects (project_name, executor, receiver, description, hardware_ready, agentic_tools) VALUES ('Rose', 'Aria', 'Rose', 'Rose voice and screen', 0, '[]')")
        db.commit()
        db.close()

    def tearDown(self):
        self.folder.cleanup()

    def test_locks_block_others_on_same_parent_and_child_paths(self):
        code, out = run("lock", "take", "/noobia/lynx/senses", "--by", "Banshee", "--task", "T2")
        self.assertEqual(code, 0, out)
        self.assertEqual(run("lock", "take", "/noobia/lynx/senses/a.py", "--by", "Gwyn", "--task", "T4")[0], 3)
        code, out = run("lock", "take", "/noobia/lynx", "--by", "Gwyn", "--task", "T4")
        self.assertEqual(code, 3)
        self.assertIn("locked by Banshee for T2", out)
        self.assertEqual(run("lock", "take", "/noobia/lynx/sensesX", "--by", "Gwyn", "--task", "T4")[0], 0)
        # the same holder may nest and renew
        self.assertEqual(run("lock", "take", "/noobia/lynx/senses/a.py", "--by", "banshee", "--task", "T2")[0], 0)
        self.assertEqual(run("lock", "take", "/noobia/lynx/senses", "--by", "Banshee", "--task", "T2b")[0], 0)
        listed = json.loads(run("--json", "lock", "list", "--prefix", "/noobia/lynx/senses")[1])
        self.assertEqual([r["path"] for r in listed], ["/noobia/lynx/senses", "/noobia/lynx/senses/a.py"])
        self.assertEqual(listed[0]["task"], "T2b")

    def test_take_is_all_or_nothing(self):
        run("lock", "take", "/noobia/a", "--by", "Aria", "--task", "T1")
        self.assertEqual(run("lock", "take", "/noobia/b", "/noobia/a/x", "--by", "Gwyn", "--task", "T0")[0], 3)
        self.assertEqual(run("--json", "lock", "list", "--prefix", "/noobia/b")[1].strip(), '"no locks held"')

    def test_release_own_force_foreign_and_all(self):
        run("lock", "take", "/noobia/a", "/noobia/b", "--by", "Aria", "--task", "T1")
        self.assertEqual(run("lock", "release", "/noobia/a", "--by", "Gwyn")[0], 2)
        self.assertEqual(run("lock", "release", "/noobia/a", "--by", "Dushich", "--force")[0], 0)
        self.assertEqual(run("lock", "release", "--all", "--by", "Aria")[0], 0)
        self.assertEqual(run("lock", "list")[1].strip(), "no locks held")
        actions = run("lock", "log")[1]
        self.assertIn("forced", actions)
        self.assertIn("by Dushich", actions)
        self.assertIn("released", actions)

    def test_expired_locks_free_the_path(self):
        run("lock", "take", "/noobia/a", "--by", "Aria", "--task", "T1", "--ttl", "1")
        db = sqlite3.connect(forge_db.DB)
        db.execute("UPDATE locks SET expires_at='2000-01-01T00:00:00+00:00'")
        db.commit()
        db.close()
        self.assertEqual(run("lock", "take", "/noobia/a", "--by", "Gwyn", "--task", "T0")[0], 0)
        self.assertIn("expired", run("lock", "log")[1])
        self.assertEqual(run("lock", "take", "/noobia/c", "--by", "Gwyn", "--task", "T0", "--ttl", "48")[0], 2)

    def test_note_archive_copies_up_to_an_id_once(self):
        for text in ("first", "second", "third"):
            self.assertEqual(run("note", "add", "Rose", text, "--by", "Gwyn", "--done")[0], 0)
        code, out = run("--json", "note", "archive", "Rose", "--upto", "2", "--by", "Dushich")
        self.assertEqual(code, 0)
        got = json.loads(out)
        self.assertEqual((got["copied"], got["archived_total"], got["last_id"]), (2, 2, 2))
        code, out = run("--json", "note", "archive", "Rose", "--by", "Dushich")   # all; no duplicates
        self.assertEqual(json.loads(out)["copied"], 1)
        self.assertEqual(json.loads(out)["archived_total"], 3)
        code, out = run("--json", "note", "archived", "Rose")
        rows = json.loads(out)
        self.assertEqual([r["note"] for r in rows], ["first", "second", "third"])
        self.assertEqual({r["archived_by"] for r in rows}, {"Dushich"})
        code, out = run("--json", "note", "list", "Rose")                         # a copy, not a move
        self.assertEqual(len(json.loads(out)), 3)
        self.assertEqual(run("note", "archive", "Nope", "--by", "D")[0], 2)

    def test_note_archive_move_leaves_only_newer_notes(self):
        for text in ("old one", "old two", "current state"):
            self.assertEqual(run("note", "add", "Rose", text, "--by", "Gwyn", "--done")[0], 0)
        code, out = run("--json", "note", "archive", "Rose", "--upto", "2", "--move", "--by", "Dushich")
        self.assertEqual(code, 0)
        got = json.loads(out)
        self.assertEqual((got["copied"], got["moved"], got["notes_left"]), (2, 2, 1))
        code, out = run("--json", "note", "list", "Rose")
        self.assertEqual([r["note"] for r in json.loads(out)], ["current state"])
        code, out = run("--json", "note", "archived", "Rose")
        self.assertEqual([r["note"] for r in json.loads(out)], ["old one", "old two"])
        code, out = run("--json", "note", "archive", "Rose", "--upto", "2", "--move", "--by", "Dushich")
        self.assertEqual((json.loads(out)["copied"], json.loads(out)["moved"]), (0, 0))   # idempotent

    def test_changes_can_include_moved_archived_notes_once(self):
        for value in ("old", "current"):
            self.assertEqual(run("note", "add", "Rose", value, "--by", "Gwyn", "--done")[0], 0)
        self.assertEqual(run("note", "archive", "Rose", "--upto", "1", "--move", "--by", "Dushich")[0], 0)
        _, ordinary = run("--json", "changes", "--since", "2000-01-01")
        self.assertEqual([row["note"] for row in json.loads(ordinary)["notes"]], ["current"])
        _, inclusive = run("--json", "changes", "--since", "2000-01-01", "--include-archived")
        notes = json.loads(inclusive)["notes"]
        self.assertEqual([row["note"] for row in notes], ["old", "current"])
        self.assertEqual([row["id"] for row in notes], [1, 2])
        self.assertNotIn("archived_at", notes[0])

    def test_note_archive_move_never_deletes_a_note_whose_copy_differs(self):
        import sqlite3
        run("note", "add", "Rose", "original", "--by", "Gwyn", "--done")
        run("note", "archive", "Rose", "--by", "Dushich")                  # copy only
        con = sqlite3.connect(forge_db.DB)
        con.execute("UPDATE project_notes SET note='edited after copy' WHERE project_name='Rose'")
        con.commit()
        con.close()
        code, out = run("--json", "note", "archive", "Rose", "--move", "--by", "Dushich")
        self.assertEqual(json.loads(out)["moved"], 0)
        code, out = run("--json", "note", "list", "Rose")
        self.assertEqual([r["note"] for r in json.loads(out)], ["edited after copy"])

    def test_path_roundtrip_and_search(self):
        code, _ = run("path", "set", self.folder.name, "-k", "dir", "-o", "Gwyn",
                      "-d", "Scratch atlas folder", "-t", "temp", "--project", "Rose", "--by", "Gwyn")
        self.assertEqual(code, 0)
        code, out = run("--json", "path", "get", self.folder.name)
        row = json.loads(out)
        self.assertEqual((row["kind"], row["present"], row["project"]), ("dir", 1, "Rose"))
        code, out = run("search", "atlas", "scratch")
        self.assertIn(self.folder.name, out)
        code, out = run("project", "get", "Rose")
        self.assertIn("Scratch atlas folder", out)

    def test_update_keeps_tags_when_omitted(self):
        run("path", "set", "/tmp", "-k", "dir", "-d", "first", "-t", "keep", "--by", "A")
        run("path", "set", "/tmp", "-k", "dir", "-d", "second", "--by", "B")
        _, out = run("--json", "path", "get", "/tmp")
        row = json.loads(out)
        self.assertEqual((row["description"], row["tags"], row["updated_by"]), ("second", "keep", "B"))

    def test_notes_require_known_project_and_absolute_paths(self):
        self.assertEqual(run("note", "add", "Nope", "x", "--by", "D")[0], 2)
        self.assertEqual(run("note", "add", "Rose", "x", "--path", "relative", "--by", "D")[0], 2)
        code, _ = run("note", "add", "Rose", "Beat grid ready", "--path", "/tmp", "--by", "Dushich")
        self.assertEqual(code, 0)
        _, out = run("note", "list", "Rose")
        self.assertIn("Dushich: Beat grid ready", out)

    def test_tags_curated_attach_filter_and_cleanup(self):
        # Attaching an undefined tag fails; names are normalized to UPPERCASE.
        self.assertEqual(run("tag", "attach", "rose", "--project", "Rose", "--by", "G")[0], 2)
        self.assertEqual(run("tag", "add", "rose", "-d", "Rose's world", "--by", "Dushich")[0], 0)
        self.assertEqual(run("tag", "add", "#net-work", "-d", "Networking", "--by", "Dushich")[0], 0)
        self.assertEqual(run("tag", "add", "x", "-d", "too short", "--by", "D")[0], 2)
        run("path", "set", "/tmp", "-k", "dir", "-d", "scratch", "--tag", "ROSE", "--tag", "NET_WORK", "--by", "G")
        code, out = run("tag", "attach", "ROSE", "--project", "Rose", "--path", "/tmp", "--by", "G")
        self.assertIn("attached to 1 new item", out)  # /tmp already had it
        _, out = run("--json", "path", "get", "/tmp")
        self.assertEqual(json.loads(out)["tag_list"], ["NET_WORK", "ROSE"])
        _, out = run("tag", "list")
        self.assertIn("#ROSE (2)", out)
        _, out = run("search", "--tag", "ROSE", "--tag", "NET_WORK")
        self.assertIn("/tmp", out)
        self.assertNotIn("Project Rose", out)
        _, out = run("project", "get", "Rose")
        self.assertIn("#ROSE", out)
        run("tag", "detach", "ROSE", "--path", "/tmp", "--by", "G")
        run("path", "remove", "/tmp", "--by", "G")
        _, out = run("--json", "stats")
        self.assertEqual(json.loads(out)["tag_links"], 1)
        run("tag", "remove", "ROSE", "--by", "G")
        _, out = run("--json", "stats")
        self.assertEqual((json.loads(out)["tags"], json.loads(out)["tag_links"]), (1, 0))

    def test_archive_chosen_ids_keeps_open_notes_live(self):
        for text in ("done one", "still open", "done two"):
            run("note", "add", "Rose", text, "--by", "Gwyn")
        self.assertEqual(run("note", "close", "1", "3", "--by", "Banshee")[0], 0)
        code, out = run("--json", "note", "archive", "Rose", "--ids", "1,2,3", "--move", "--by", "Dushich")
        got = json.loads(out)
        self.assertEqual((code, got["moved"], got["kept_open"]), (0, 2, [2]))   # the open one never leaves
        _, live = run("--json", "note", "list", "Rose")
        self.assertEqual([n["note"] for n in json.loads(live)], ["still open"])
        _, arch = run("--json", "note", "archived", "Rose")
        rows = json.loads(arch)
        self.assertEqual([n["note"] for n in rows], ["done one", "done two"])
        self.assertEqual({n["closed_by"] for n in rows}, {"Banshee"})
        self.assertNotEqual(run("note", "archive", "Rose", "--ids", "99", "--by", "Dushich")[0], 0)  # not Rose's live note

    def test_notes_open_by_default_close_and_reopen(self):
        run("note", "add", "Rose", "to do", "--by", "Gwyn")
        run("note", "add", "Rose", "installed X", "--by", "Gwyn", "--done")
        _, out = run("--json", "note", "list", "Rose", "--open")
        self.assertEqual([n["note"] for n in json.loads(out)], ["to do"])
        run("note", "close", "1", "--by", "Aria")
        _, out = run("--json", "note", "list", "Rose", "--done")
        self.assertEqual([(n["note"], n["closed_by"]) for n in json.loads(out)], [("to do", "Aria"), ("installed X", "Gwyn")])
        run("note", "reopen", "1", "--by", "Aria")
        _, out = run("note", "list", "Rose")
        self.assertIn("#1 [open]", out)
        self.assertNotEqual(run("note", "close", "42", "--by", "Aria")[0], 0)

    def test_replaced_spec_is_kept_in_history(self):
        run("project", "set", "Rose", "--spec", "first truth", "--by", "Dushich")
        run("project", "set", "Rose", "--spec", "second truth", "--by", "Dushich")
        _, hist = run("--json", "project", "spec", "Rose", "--history")
        rows = json.loads(hist)
        self.assertEqual(len(rows), 1)
        _, old = run("project", "spec", "Rose", "--old", str(rows[0]["id"]))
        self.assertIn("first truth", old)
        _, now_spec = run("project", "spec", "Rose")
        self.assertIn("second truth", now_spec)

    def test_archive_feed_has_archived_notes_only(self):
        for text in ("first", "second", "third"):
            self.assertEqual(run("note", "add", "Rose", text, "--by", "Gwyn", "--done")[0], 0)
        run("path", "set", "/tmp", "-k", "dir", "-d", "atlas row", "--by", "Gwyn")
        _, before = run("--json", "changes", "--since", "2000-01-01")
        self.assertEqual(run("note", "archive", "Rose", "--upto", "2", "--move", "--by", "Dushich")[0], 0)
        code, out = run("--json", "archive-feed")
        feed = json.loads(out)
        self.assertEqual((code, feed["paths"], feed["projects"]), (0, [], []))      # never the atlas or projects
        self.assertEqual([n["note"] for n in feed["notes"]], ["first", "second"])  # never live notes
        live_row = json.loads(before)["notes"][0]
        self.assertEqual(feed["notes"][0], {k: live_row[k] for k in feed["notes"][0]})  # same fields as when live
        _, later = run("--json", "archive-feed", "--archived-since", "2999-01-01")
        self.assertEqual(json.loads(later)["notes"], [])

    def test_check_marks_missing_and_changes_since(self):
        gone = os.path.join(self.folder.name, "gone")
        run("path", "set", gone, "-d", "will vanish", "--by", "Gwyn")
        _, out = run("path", "check", "--prefix", self.folder.name)
        self.assertIn(gone, out)
        _, out = run("--json", "changes", "--since", "2000-01-01")
        self.assertEqual(len(json.loads(out)["paths"]), 1)

    def test_hits_count_only_paths_that_exist(self):
        here, gone = self.folder.name, os.path.join(self.folder.name, "gone")
        run("path", "set", here, "-k", "dir", "-d", "real folder", "--by", "G")
        run("path", "set", gone, "-d", "will vanish", "--by", "G")
        code, out = run("path", "hit", here, "--by", "Dushich")
        self.assertEqual((code, out.strip()), (0, f"hit {here} (hits=1)"))
        run("path", "get", here)  # an exact lookup that finds the path is a hit too
        code, out = run("--json", "path", "hit", gone, "/never/recorded", "--by", "Dushich")
        self.assertEqual(code, 1)
        self.assertEqual([r["hit"] for r in json.loads(out)], [False, False])
        _, out = run("--json", "path", "get", here)
        row = json.loads(out)
        self.assertEqual((row["hit_count"], row["last_hit_by"]), (3, "(path get)"))
        _, out = run("--json", "path", "get", gone)
        self.assertEqual((json.loads(out)["hit_count"], json.loads(out)["present"]), (0, 0))
        _, out = run("path", "list", "--prefix", here, "--sort", "hits")
        self.assertTrue(out.startswith(gone), out)  # least-hit first: retirement candidates
        self.assertIn("hits=3", out)
        # Hits are not edits: they do not appear in `changes`.
        _, out = run("--json", "changes", "--since", "2000-01-01")
        self.assertTrue(all(p["updated_by"] == "G" for p in json.loads(out)["paths"]))

    def test_old_atlas_gains_hit_columns(self):
        db = sqlite3.connect(forge_db.DB)
        db.executescript("DROP TABLE nexus_paths; CREATE TABLE nexus_paths (path TEXT PRIMARY KEY, "
                         "kind TEXT NOT NULL, owner TEXT, description TEXT NOT NULL, tags TEXT NOT NULL "
                         "DEFAULT '', project TEXT, updated_by TEXT NOT NULL, updated_at TEXT NOT NULL, "
                         "present INTEGER, checked_at TEXT);"
                         "INSERT INTO nexus_paths VALUES ('/tmp', 'dir', NULL, 'old row', '', NULL, 'A', 'x', 1, 'x');")
        db.commit()
        db.close()
        _, out = run("--json", "path", "hit", "/tmp", "--by", "G")
        self.assertEqual(json.loads(out)[0]["hits"], 1)

    def test_project_activity_warns_when_two_agents_overlap(self):
        code, out = run("project", "touch", "Rose", "--for", "Banshee", "--by", "Dushich")
        self.assertEqual((code, out.strip()), (0, "Rose: working for Banshee"))
        code, out = run("project", "touch", "Rose", "--for", "Gwyn", "--by", "Dushich")
        self.assertEqual(code, 3)
        self.assertIn("BUSY: Rose is busy: work for Banshee", out)
        _, out = run("--json", "project", "list")
        self.assertEqual(json.loads(out)[0]["modified_for"], "Banshee")  # refused touch records nothing
        code, out = run("project", "touch", "Rose", "--for", "Gwyn", "--together", "--by", "Dushich")
        self.assertEqual(code, 0)
        self.assertIn("before: Banshee", out)
        # A note records work too, and warns instead of failing.
        code, out = run("note", "add", "Rose", "Lights", "--for", "Aria", "--by", "Dushich")
        self.assertEqual(code, 0)
        self.assertIn("WARNING: Rose is busy: work for Gwyn", out)
        _, out = run("project", "get", "Rose")
        self.assertIn("for Aria]", out)
        _, out = run("--json", "changes", "--since", "2000-01-01")
        self.assertEqual(len(json.loads(out)["projects"]), 1)

    def test_old_work_is_not_a_conflict_and_projects_can_be_removed(self):
        db = sqlite3.connect(forge_db.DB)
        db.execute("UPDATE projects SET last_modified='2026-01-01T00:00:00+00:00', modified_for='Aria'")
        db.commit()
        db.close()
        self.assertEqual(run("project", "touch", "Rose", "--for", "Gwyn", "--by", "G")[0], 0)
        run("note", "add", "Rose", "x", "--by", "G")
        self.assertEqual(run("project", "remove", "Rose", "--by", "G")[0], 2)  # has notes
        self.assertEqual(run("project", "remove", "Rose", "--with-notes", "--by", "G")[0], 0)
        _, out = run("--json", "stats")
        self.assertEqual((json.loads(out)["projects"], json.loads(out)["project_notes"]), (0, 0))

    def test_fresh_clone_creates_folder_and_schema(self):
        forge_db.DB = Path(self.folder.name) / "new" / "dushich" / "workspace" / "forge.db"
        code, out = run("--json", "stats")
        self.assertEqual((code, json.loads(out)["projects"]), (0, 0))


if __name__ == "__main__":
    unittest.main()


class ForgeDbNoteIdsTest(ForgeDbTest):
    def test_stats_names_newest_note_and_newest_archived(self):
        self.assertEqual(run("note", "add", "Rose", "first", "--by", "Gwyn")[0], 0)
        self.assertEqual(run("note", "add", "Rose", "second", "--by", "Gwyn", "--done")[0], 0)
        stats = json.loads(run("--json", "stats")[1])
        self.assertEqual((stats["max_note_id"], stats["max_archived_note_id"]), (2, 0))
        self.assertEqual(run("note", "archive", "Rose", "--move", "--by", "Dushich")[0], 0)
        stats = json.loads(run("--json", "stats")[1])
        self.assertEqual((stats["max_note_id"], stats["max_archived_note_id"]), (2, 2))


class ArchivedNoteRangesTest(unittest.TestCase):
    def test_ids_are_packed_as_ranges(self):
        db = forge_db.sqlite3.connect(":memory:")
        db.execute("CREATE TABLE project_notes_archive(id INTEGER PRIMARY KEY)")
        self.assertEqual(forge_db.archived_note_ranges(db), "")
        db.executemany("INSERT INTO project_notes_archive VALUES (?)", [(i,) for i in (7, 1, 2, 3, 9, 10)])
        self.assertEqual(forge_db.archived_note_ranges(db), "1-3,7,9-10")


class ForgeDbProjectSetTest(ForgeDbTest):
    """`project set` updates hardware readiness and description."""

    def test_set_updates_hardware_flag_and_description(self):
        code, _ = run("project", "set", "Rose", "--hardware-ready", "--by", "Dushich")
        self.assertEqual(code, 0)
        db = sqlite3.connect(forge_db.DB)
        self.assertEqual(db.execute("SELECT hardware_ready FROM projects").fetchone()[0], 1)
        db.close()
        code, out = run("project", "set", "Rose", "--no-hardware-ready",
                        "--description", "Rose voice, screen, and lights", "--by", "Dushich")
        self.assertEqual(code, 0)
        self.assertIn("Rose voice, screen, and lights", out)
        self.assertIn("hardware not ready", out)

    def test_set_requires_something_to_set_and_known_project(self):
        self.assertEqual(run("project", "set", "Rose", "--by", "D")[0], 2)
        self.assertEqual(run("project", "set", "Nope", "--hardware-ready", "--by", "D")[0], 2)

    def test_spec_set_from_text_and_file_then_read(self):
        code, out = run("project", "spec", "Rose")
        self.assertEqual((code, out.strip()), (0, "Rose has no spec yet"))
        self.assertIn("spec: none yet", run("project", "get", "Rose")[1])
        self.assertEqual(run("project", "set", "Rose", "--spec", "Voice and lights.", "--by", "Dushich")[0], 0)
        code, out = run("project", "spec", "Rose")
        self.assertEqual(code, 0)
        self.assertIn("by Dushich", out)
        self.assertIn("Voice and lights.", out)
        spec_file = Path(self.folder.name) / "spec.md"
        spec_file.write_text("# Rose\nCurrent state: singing.\n", encoding="utf-8")
        self.assertEqual(run("project", "set", "Rose", "--spec-file", str(spec_file), "--by", "Dushich")[0], 0)
        self.assertIn("Current state: singing.", run("project", "spec", "Rose")[1])
        self.assertIn("spec: 30 chars", run("project", "get", "Rose")[1])
        self.assertEqual(run("project", "spec", "Nope")[0], 2)
        self.assertEqual(run("project", "set", "Rose", "--spec-file", "/nonexistent/x", "--by", "D")[0], 2)


class ForgeDbColumnRemovalTest(ForgeDbTest):
    """Older atlases that still carry conversation_id lose it on open."""

    def test_old_atlas_loses_conversation_id(self):
        db = sqlite3.connect(forge_db.DB)
        db.execute("ALTER TABLE projects ADD COLUMN conversation_id TEXT")
        db.execute("UPDATE projects SET conversation_id='019f0000-0000-7000-8000-000000000000'")
        db.commit()
        db.close()
        code, out = run("--json", "project", "get", "Rose")
        self.assertEqual(code, 0)
        self.assertNotIn("conversation_id", out)
        db = sqlite3.connect(forge_db.DB)
        columns = {r[1] for r in db.execute("PRAGMA table_info(projects)")}
        db.close()
        self.assertNotIn("conversation_id", columns)

    def test_continuity_hands_off_records_with_provenance(self):
        run("project", "set", "Rose", "--spec", "the living state", "--by", "Dushich")
        run("note", "add", "Rose", "OPEN: the voice is still quiet", "--by", "Aria")
        run("note", "add", "Rose", "Decided: Piper stays the voice", "--by", "Dushich")
        run("note", "close", "2", "--by", "Aria")
        run("path", "set", "/noobia/rose", "-k", "dir", "-d", "Rose's home", "--project", "Rose", "--by", "Aria")
        code, out = run("continuity", "Rose", "--for", "Rose")
        self.assertEqual(code, 0, out)
        self.assertIn("Continuity handoff — Rose (for Rose)", out)
        self.assertIn("the living state", out)
        self.assertIn("OPEN: the voice is still quiet", out)
        self.assertIn("Decided: Piper stays the voice", out)
        self.assertIn("(closed", out)
        self.assertIn("/noobia/rose", out)
        self.assertIn("not a claim of identity", out)
        # every note keeps its id, author and date, in its own words
        self.assertLess(out.index("#1 "), out.index("OPEN: the voice"))
        # open work comes first: what needs doing next
        self.assertLess(out.index("## Unfinished"), out.index("## Decisions and finished work"))
        code, out = run("--json", "continuity", "Rose")
        data = json.loads(out)
        self.assertEqual(data["continuity"], "Rose")
        self.assertEqual([n["note"] for n in data["open"]], ["OPEN: the voice is still quiet"])
        self.assertEqual([n["note"] for n in data["done"]], ["Decided: Piper stays the voice"])
        self.assertEqual(data["done"][0]["closed_by"], "Aria")
        self.assertTrue(data["archived_included"])

    def test_continuity_archive_once_limit_and_file(self):
        for text in ("first", "second"):
            run("note", "add", "Rose", text, "--by", "Gwyn", "--done")
        run("note", "archive", "Rose", "--move", "--by", "Dushich")
        for flags, included in (([], True), (["--live-only"], False)):
            code, out = run("continuity", "Rose", *flags)
            self.assertEqual(code, 0, out)
            self.assertEqual("first" in out, included)
        # a note kept live and copied to the archive must appear exactly once
        run("note", "add", "Rose", "third", "--by", "Gwyn", "--done")
        run("note", "archive", "Rose", "--by", "Dushich")
        code, out = run("continuity", "Rose")
        self.assertEqual(code, 0, out)
        self.assertEqual(out.count("third"), 1)
        # strict oldest-first across live done notes and the archive
        code, out = run("--json", "continuity", "Rose")
        self.assertEqual([n["note"] for n in json.loads(out)["done"]], ["first", "second", "third"])
        # --limit keeps the newest of each section
        run("note", "add", "Rose", "open one", "--by", "Gwyn")
        run("note", "add", "Rose", "open two", "--by", "Gwyn")
        code, out = run("--json", "continuity", "Rose", "--limit", "1")
        data = json.loads(out)
        self.assertEqual([n["note"] for n in data["open"]], ["open two"])
        self.assertEqual([n["note"] for n in data["done"]], ["third"])
        # a file, and the failures
        code, out = run("continuity", "Rose", "--out", "handoff.txt")
        self.assertEqual(code, 0, out)
        self.assertIn("Continuity handoff", Path("handoff.txt").read_text())
        os.unlink("handoff.txt")
        self.assertEqual(run("continuity", "nobody")[0], 2)
        self.assertEqual(run("continuity", "Rose", "--limit", "0")[0], 2)

    def test_without_numpy_words_are_searched(self):
        """A fresh clone with Ollama running but no forge venv crashed on its first search (25 December 2026)."""
        forge_db._gpu = True
        with mock.patch.object(forge_db.importlib.util, "find_spec", return_value=None):
            self.assertIsNone(forge_db.active_model())
            code, out = run("search", "voice")
        self.assertEqual(code, 0)
        self.assertIn("Rose", out)
