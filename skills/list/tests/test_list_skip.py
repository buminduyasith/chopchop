"""--skip on real local git repos with a bare remote: save a stopped build on its feature branch, in its
worktree, and never push. The user's own checkout is never touched.

auto.json is written by hand (the state a stopped build leaves). The auto --close call is the real script.
"""

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
PLUGIN = HERE.parents[2]
sys.path.insert(0, str(HERE.parent / "scripts"))
sys.path.insert(0, str(PLUGIN / "skills" / "tasks" / "scripts"))

import chopchop_list  # noqa: E402
from chopchoplib import events, features, lists  # noqa: E402

BRANCH = "feature/IDEA-2-refund-export"
WIP = "wip: feature 2 failed, saved by chopchop"
TITLES = ["Refund reason", "Refund export", "Order notes"]


def git(path, *args):
    out = subprocess.run(["git"] + list(args), cwd=str(path), capture_output=True, text=True)
    if out.returncode != 0:
        raise AssertionError("git %s failed: %s" % (" ".join(args), out.stderr))
    return out.stdout.strip()


def run(*argv, code=0, ws=None):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        got = chopchop_list.main(list(argv) + ["--workspace", str(ws)])
    text = out.getvalue() + err.getvalue()
    assert got == code, "exit %s, wanted %s:\n%s" % (got, code, text)
    return text


class Base(unittest.TestCase):
    INSIDE = False          # the workspace lives inside the app repo

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.remote = self.root / "app.git"
        git(self.root, "init", "--bare", "-q", str(self.remote))
        self.app = self.root / "app"
        self.app.mkdir()
        git(self.app, "init", "-q", "-b", "dev")
        git(self.app, "config", "user.email", "t@example.com")
        git(self.app, "config", "user.name", "t")
        (self.app / "src").mkdir()
        for name in ("a.py", "b.py"):
            (self.app / "src" / name).write_text("one\n")
        git(self.app, "add", ".")
        git(self.app, "commit", "-q", "-m", "first")
        git(self.app, "remote", "add", "origin", str(self.remote))
        git(self.app, "push", "-q", "origin", "dev")
        self.ws = (self.app if self.INSIDE else self.root) / "_chopchop"
        self.ws.mkdir()
        (self.ws / "chopchop.yaml").write_text("project:\n  base_branch: dev\nrepos:\n  app:\n    path: %s\n" % self.app)
        self.tree = self.ws / ".worktrees" / "002-IDEA-2-refund-export" / "app"   # where the run built feature 2
        self.make_list()
        if self.INSIDE:
            git(self.app, "add", ".")
            git(self.app, "commit", "-q", "-m", "workspace")
            git(self.app, "push", "-q", "origin", "dev")
        git(self.app, "worktree", "add", "-q", "-b", BRANCH, str(self.tree), "dev")

    def tearDown(self):
        self.tmp.cleanup()

    def make_list(self):
        """Items 1 done, 2 building and stopped, 3 queued and needs 2. Item n is feature n."""
        fl = lists.create(self.ws, "Add a refund reason and a refund export for support", "refund-extras")
        steps = ["done", "building", "queued"]
        items = []
        for n, step in enumerate(steps, 1):
            folder = features.new_folder(self.ws, n, "IDEA-%d" % n, TITLES[n - 1])
            folder.mkdir(parents=True)
            (folder / "requirement.md").write_text(
                features.render_front_matter({"title": TITLES[n - 1], "epic": "IDEA-%d" % n}))
            items.append({"n": n, "title": TITLES[n - 1], "slug": features.slugify(TITLES[n - 1]),
                          "needs": [2] if n == 3 else [], "feature": n, "step": step, "tries": 0, "round": 0,
                          "review_tries": 0, "result": None,
                          "reason": "T02 stopped: the tests fail" if n == 2 else None})
        fl.state.update(status="running", approved_by="Asha", approved_on="2026-11-28", saved=1, items=items,
                        first_feature=1)
        fl.save()
        self.auto_json = self.ws / "features" / "002-IDEA-2-refund-export" / "work" / "auto.json"
        self.write_run(self.tree, BRANCH)

    def write_run(self, path, branch):
        self.auto_json.parent.mkdir(parents=True, exist_ok=True)
        self.auto_json.write_text(json.dumps({
            "version": 1, "feature": "002-IDEA-2-refund-export", "started": "2026-11-28T10:00:00", "by": "t",
            "finished": None, "feature_branch": "feature/IDEA-2", "base_branch": "dev", "options": {},
            "repos": {"app": {"path": str(path), "build_branch": branch, "online": True, "paused": None,
                              "pushed": None, "pr": None, "worktree": True, "repo_path": str(self.app)}},
            "queue": ["T01", "T02", "T03"], "current": "T02",
            "tasks": {"T01": {"title": "One", "repo": "app", "wave": 0, "state": "committed"},
                      "T02": {"title": "Two", "repo": "app", "wave": 1, "state": "stopped", "why": "the tests fail"},
                      "T03": {"title": "Three", "repo": "app", "wave": 2, "state": "queued"}},
            "left_out": []}))

    def changes(self):
        """The builder's work in the worktree, on the feature branch: 2 changed files and 1 new one."""
        (self.tree / "src" / "a.py").write_text("two\n")
        (self.tree / "src" / "b.py").write_text("two\n")
        (self.tree / "src" / "c.py").write_text("new\n")

    def state(self):
        return json.loads((self.ws / "lists" / "001-refund-extras" / "list.json").read_text(encoding="utf-8"))

    def item(self, n):
        return self.state()["items"][n - 1]

    def run_state(self):
        return json.loads(self.auto_json.read_text(encoding="utf-8"))

    def skip(self, code=0, n="2"):
        return run("--skip", n, ws=self.ws, code=code)

    def count(self, branch):
        return int(git(self.app, "rev-list", "--count", branch))

    def remote_head(self):
        return git(self.remote, "rev-parse", "refs/heads/dev")


class SkipTest(Base):
    def test_skip_commits_on_the_feature_branch_and_never_pushes(self):
        self.changes()
        before, remote = self.count(BRANCH), git(self.remote, "for-each-ref")
        out = self.skip()
        self.assertEqual(self.count(BRANCH), before + 1)
        self.assertEqual(git(self.app, "log", "-1", "--format=%s", BRANCH), WIP)
        self.assertEqual(sorted(git(self.app, "show", "--name-only", "--format=", BRANCH).splitlines()),
                         ["src/a.py", "src/b.py", "src/c.py"])
        self.assertEqual(git(self.app, "branch", "--show-current"), "dev")   # the user's checkout
        self.assertEqual(git(self.tree, "branch", "--show-current"), BRANCH)
        self.assertEqual(git(self.remote, "for-each-ref"), remote)
        self.assertEqual(git(self.tree, "status", "--porcelain", "--untracked-files=all"), "")
        self.assertIn("app: 3 files on %s. Not pushed." % BRANCH, out)
        self.assertEqual(self.run_state()["closed"], "failed")
        self.assertEqual(self.item(2)["step"], "failed")
        self.assertEqual(self.item(3)["step"], "blocked")
        self.assertEqual(self.item(3)["reason"], "needs 002, which failed")
        self.assertIn("Blocked:  003 needs 002", out)
        self.assertEqual(self.state()["status"], "stopped")
        logged = events.read(self.ws / "lists" / "001-refund-extras")
        self.assertIn(("list", "002 Refund export failed: T02 stopped: the tests fail."),
                      [(e["kind"], e["text"]) for e in logged])

    def test_skip_twice_does_nothing_on_a_clean_tree(self):
        self.changes()
        self.skip()
        after = self.count(BRANCH)
        out = self.skip(code=2)
        self.assertIn("Only a feature whose build stopped is saved and skipped.", out)
        self.assertEqual(self.count(BRANCH), after)
        self.assertEqual(self.item(2)["step"], "failed")

    def test_skip_stops_and_asks_when_the_worktree_is_on_another_branch(self):
        self.changes()
        git(self.tree, "checkout", "-q", "-b", "feature/other")   # the changes come along
        out = self.skip(code=1)
        self.assertIn("app is not on %s. Nothing was changed." % BRANCH, out)
        self.assertEqual((self.tree / "src" / "c.py").read_text(), "new\n")
        self.assertEqual((self.tree / "src" / "a.py").read_text(), "two\n")
        self.assertEqual(git(self.tree, "branch", "--show-current"), "feature/other")
        self.assertEqual(self.count(BRANCH), self.count("dev"))
        self.assertEqual(self.item(2)["step"], "saving")
        self.assertEqual(self.state()["status"], "stopped")
        self.assertEqual(self.state()["asking"]["kind"], "skip")
        self.assertNotIn("closed", self.run_state())

    def test_skip_refuses_a_feature_that_did_not_fail(self):
        fl = lists.find(self.ws, 1)
        fl.state["items"][1]["step"] = "reviewing"
        fl.save()
        before = (self.ws / "lists" / "001-refund-extras" / "list.json").read_text(encoding="utf-8")
        self.skip(code=2)
        self.assertEqual((self.ws / "lists" / "001-refund-extras" / "list.json").read_text(encoding="utf-8"), before)
        self.assertEqual(self.item(2)["step"], "reviewing")
        self.assertNotIn("closed", self.run_state())

    def test_skip_rerun_after_commit_but_before_close_finishes_the_close(self):
        self.changes()
        git(self.tree, "add", "-A")
        git(self.tree, "commit", "-q", "-m", WIP)
        fl = lists.find(self.ws, 1)
        fl.state["items"][1]["step"] = "saving"
        fl.save()
        after = self.count(BRANCH)
        self.skip()
        self.assertEqual(self.count(BRANCH), after)
        self.assertEqual(self.run_state()["closed"], "failed")
        self.assertEqual(git(self.app, "branch", "--show-current"), "dev")
        self.assertEqual(self.item(2)["step"], "failed")
        self.assertEqual(self.item(3)["step"], "blocked")

    def test_skip_with_no_worktree_saves_nothing_and_still_fails_the_item(self):
        git(self.app, "worktree", "remove", "--force", str(self.tree))
        git(self.app, "branch", "-q", "-D", BRANCH)
        (self.app / "src" / "a.py").write_text("two\n")            # the user's own work is never committed
        before = self.count("dev")
        out = self.skip()
        self.assertIn("app: no branch to save on, nothing saved", out)
        self.assertEqual(self.count("dev"), before)
        self.assertEqual((self.app / "src" / "a.py").read_text(), "two\n")
        self.assertEqual(git(self.app, "status", "--porcelain"), "M src/a.py")
        self.assertEqual(self.item(2)["step"], "failed")
        self.assertEqual(self.run_state()["closed"], "failed")

    def test_skip_with_a_failing_commit_hook_leaves_the_work_staged(self):
        self.changes()
        hook = self.app / ".git" / "hooks" / "pre-commit"
        hook.write_text("#!/bin/sh\necho no good >&2\nexit 1\n")
        os.chmod(str(hook), 0o755)
        before = self.count(BRANCH)
        out = self.skip(code=1)
        self.assertIn("the commit failed in app", out)
        self.assertEqual(git(self.tree, "branch", "--show-current"), BRANCH)
        self.assertEqual(self.count(BRANCH), before)
        self.assertEqual(sorted(git(self.tree, "diff", "--cached", "--name-only").splitlines()),
                         ["src/a.py", "src/b.py", "src/c.py"])
        self.assertEqual(self.item(2)["step"], "saving")
        self.assertEqual(self.state()["status"], "stopped")
        self.assertNotIn("closed", self.run_state())


class InsideTest(Base):
    INSIDE = True

    def test_skip_commits_only_the_features_own_files(self):
        self.changes()
        (self.ws / "lists" / "001-refund-extras" / "notes.txt").write_text("mine\n")
        out = self.skip()
        shown = git(self.app, "show", "--name-only", "--format=", BRANCH).splitlines()
        self.assertEqual(sorted(shown), ["src/a.py", "src/b.py", "src/c.py"])
        self.assertFalse([x for x in shown if x.startswith("_chopchop")])
        self.assertEqual(git(self.app, "log", "-1", "--format=%s", BRANCH), WIP)
        self.assertIn("app: 3 files", out)
        self.assertEqual(self.item(2)["step"], "failed")


if __name__ == "__main__":
    unittest.main()
