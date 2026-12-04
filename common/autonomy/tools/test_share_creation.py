"""Offline tests for share_creation: a local bare repo stands in for GitHub."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import share_creation as sc  # noqa: E402


def run(*args, cwd=None):
    subprocess.run(args, cwd=cwd, check=True, capture_output=True)


class ShareTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        self.remote = t / "remote.git"
        run("git", "init", "-q", "--bare", "-b", "main", str(self.remote))
        seed = t / "seed"
        run("git", "init", "-q", "-b", "main", str(seed))
        (seed / "README").write_text("noobia\n")
        (seed / "common").mkdir()
        (seed / "common" / "big.txt").write_text("not checked out on Lynx\n")
        run("git", "add", "-A", cwd=seed)
        run("git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "seed", cwd=seed)
        run("git", "push", "-q", str(self.remote), "main:main", "main:lynx-creations", cwd=seed)
        self.dir = t / "creations"
        run("git", "clone", "-q", "--depth", "1", "--filter=blob:none", "--sparse", "--branch", "lynx-creations",
            f"file://{self.remote}", str(self.dir / "repo"))
        self.env = mock.patch.dict(os.environ, {"NOOBIA_CREATIONS_DIR": str(self.dir), "NOOB_NAME": "lynx",
                                                "NOOBIA_CREATIONS_SSH": "ssh"})
        self.env.start()
        self.job = {"status": "done", "code": {"windchime.py": "print('ding')\n", "README.md": "A chime.\n"}}

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def share(self, name="neighbor-windchime", job=None):
        with mock.patch.object(sc, "job_files", lambda j: sc_job_files(job or self.job)), \
             mock.patch.object(sc, "noob_name", lambda: "lynx"):
            return sc.share("abc123", name, "wind chime for returning neighbors")

    def remote_ls(self, ref):
        return subprocess.run(["git", "--git-dir", str(self.remote), "ls-tree", "-r", "--name-only", ref],
                              capture_output=True, text=True).stdout.split()

    def test_shares_to_her_branch_only(self):
        out = self.share()
        self.assertTrue(out["shared"], out)
        self.assertIn("lynx/creations/neighbor-windchime/windchime.py", self.remote_ls("lynx-creations"))
        self.assertNotIn("lynx/creations/neighbor-windchime/windchime.py", self.remote_ls("main"))
        author = subprocess.run(["git", "--git-dir", str(self.remote), "log", "-1", "--format=%an %s", "lynx-creations"],
                                capture_output=True, text=True).stdout
        self.assertTrue(author.startswith("Lynx lynx: wind chime"), author)
        self.assertFalse((self.dir / "repo" / "common" / "big.txt").exists(), "sparse: the rest stays unchecked-out")

    def test_sharing_twice_is_quiet(self):
        self.share()
        self.assertFalse(self.share()["shared"])

    def test_refuses_bad_names_and_unfinished_jobs(self):
        with self.assertRaises(ValueError):
            self.share(name="../main")
        with self.assertRaises(ValueError):
            self.share(job={"status": "running", "code": {"a.py": "x"}})
        with self.assertRaises(ValueError):
            self.share(job={"status": "done", "code": {"../evil.py": "x"}})
        with self.assertRaises(ValueError):
            self.share(job={"status": "done", "code": {"long.py": "x" * 16000}})


def sc_job_files(job):
    """Run the real validation in job_files against a canned helper answer."""
    fake = mock.MagicMock()
    fake.get_job_status.return_value = job
    with mock.patch.dict(sys.modules, {"dushich_client": fake}):
        return sc.__dict__["_real_job_files"]("abc123")


sc._real_job_files = sc.job_files

if __name__ == "__main__":
    unittest.main()
