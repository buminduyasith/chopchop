"""The code skill on a new (v2) feature: no task branch, the task is built in the feature's worktree."""

import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))

import chopchop_code  # noqa: E402  (puts the tasks scripts on the path too)
import chopchop_tasks  # noqa: E402
from codelib import profile  # noqa: E402
from chopchoplib import features, worktrees  # noqa: E402

BRANCH = "feature/PAY-1-refunds"


def git(path, *args):
    out = subprocess.run(["git"] + list(args), cwd=str(path), capture_output=True, text=True)
    if out.returncode != 0:
        raise AssertionError("git %s failed: %s" % (" ".join(args), out.stderr))
    return out.stdout.strip()


def cli(main, ws, *argv, code=0):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        got = main(list(argv) + ["--workspace", str(ws)])
    text = out.getvalue() + err.getvalue()
    assert got == code, "exit %s, wanted %s:\n%s" % (got, code, text)
    return text


class WorktreeStartTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        self.ws = self.root / "_chopchop"
        self.repo = self.root / "app"
        git(self.root, "init", "--bare", "-q", str(self.root / "app.git"))
        self.repo.mkdir()
        git(self.repo, "init", "-q", "-b", "dev")
        git(self.repo, "config", "user.name", "dev-a")
        git(self.repo, "config", "user.email", "a@acme.test")
        (self.repo / "README.md").write_text("app\n")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-q", "-m", "start")
        git(self.repo, "remote", "add", "origin", str(self.root / "app.git"))
        git(self.repo, "push", "-q", "origin", "dev")
        self.ws.mkdir()
        (self.ws / "chopchop.yaml").write_text("project:\n  base_branch: dev\nrepos:\n  app:\n    path: %s\n" % self.repo)
        self.fdir = self.ws / "features" / "001-PAY-1-refunds"
        (self.fdir / "tasks").mkdir(parents=True)
        (self.fdir / "requirement.md").write_text(features.render_front_matter({"title": "Refunds", "epic": "PAY-1"}) + "# R\n")
        meta = {"id": "T01", "title": "Contracts", "repo": "app", "wave": 1, "size": "S", "status": "todo",
                "owner": None, "depends_on": [], "touches": ["src/**"], "stories": [], "pr": None}
        (self.fdir / "tasks" / "T01-contracts.md").write_text(
            features.render_front_matter(meta) + "# T01\n\n## Goal\n\nIt works.\n\n## Done when\n\n- [ ] x\n\n## Branch\n\nx\n")
        p = profile.path_for(self.ws, "app")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(features.render_front_matter({"repo": "app", "confirmed": True, "test": "test -f src/a.py"}) + "# x\n")
        cli(chopchop_tasks.main, self.ws, "--branch", "1", "--create")
        self.tree = worktrees.path(self.ws, "001-PAY-1-refunds", "app")

    def tearDown(self):
        self.tmp.cleanup()

    def test_start_and_verify_work_in_the_worktree(self):
        (self.repo / "mine.txt").write_text("not committed\n")
        out = cli(chopchop_code.main, self.ws, "T01", "--start")
        self.assertIn("Worktree: resumed on %s (in app, %s)" % (BRANCH, self.tree), out)
        self.assertIn("The PR of the feature goes into dev.", out)
        self.assertEqual(features.read_front_matter(self.fdir / "tasks" / "T01-contracts.md")["status"], "in-progress")
        self.assertEqual(git(self.repo, "branch", "--show-current"), "dev")  # the user's checkout stays
        self.assertEqual(git(self.repo, "branch", "--list", "feature/PAY-1/*"), "")  # no task branch
        self.assertEqual((self.repo / "mine.txt").read_text(), "not committed\n")

        ctx = json.loads(cli(chopchop_code.main, self.ws, "T01", "--preview", "--json"))
        self.assertEqual(ctx["repo_path"], str(self.tree))
        self.assertEqual(ctx["current_branch"], BRANCH)
        cli(chopchop_code.main, self.ws, "T01", "--verify", code=1)  # src/a.py is not there yet
        (self.tree / "src").mkdir()
        (self.tree / "src" / "a.py").write_text("x = 1\n")
        self.assertIn("all passed", cli(chopchop_code.main, self.ws, "T01", "--verify"))  # the check ran in the worktree
        self.assertIn("resumed on", cli(chopchop_code.main, self.ws, "T01", "--start"))  # own work, resumed

    def test_a_removed_worktree_is_made_again(self):
        worktrees.remove(self.ws, "001-PAY-1-refunds", "app", self.repo)
        out = cli(chopchop_code.main, self.ws, "T01", "--start")
        self.assertIn("Worktree: made on %s" % BRANCH, out)
        self.assertEqual(git(self.tree, "branch", "--show-current"), BRANCH)


if __name__ == "__main__":
    unittest.main()
