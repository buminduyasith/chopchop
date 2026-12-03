"""Worktrees per feature and repo, and the git helpers around them. Local repos with bare remotes, no network."""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))

from chopchoplib import events, features, gitops, worktrees  # noqa: E402

BRANCH = "feature/PAY-1-refunds"


def git(path, *args):
    out = subprocess.run(["git"] + list(args), cwd=str(path), capture_output=True, text=True)
    if out.returncode != 0:
        raise AssertionError("git %s failed: %s" % (" ".join(args), out.stderr))
    return out.stdout.strip()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        self.ws = self.root / "_chopchop"
        self.feature = self.ws / "features" / "001-PAY-1-refunds"
        self.feature.mkdir(parents=True)
        (self.feature / "requirement.md").write_text(features.render_front_matter({"title": "Refunds"}) + "# R\n")
        self.repo = self.make_repo("app")

    def tearDown(self):
        self.tmp.cleanup()

    def make_repo(self, name, remote=True):
        repo = self.root / name
        repo.mkdir()
        git(repo, "init", "-q", "-b", "dev")
        git(repo, "config", "user.name", "dev-a")
        git(repo, "config", "user.email", "a@acme.test")
        (repo / "README.md").write_text(name + "\n")
        git(repo, "add", ".")
        git(repo, "commit", "-q", "-m", "start")
        if remote:
            bare = self.root / ("%s.git" % name)
            git(self.root, "init", "--bare", "-q", str(bare))
            git(repo, "remote", "add", "origin", str(bare))
            git(repo, "push", "-q", "origin", "dev")
        return repo

    def make(self, **kw):
        return worktrees.make(self.ws, self.feature, "app", self.repo, kw.pop("branch", BRANCH), "dev", **kw)


class MakeTest(Base):
    def test_made_from_the_base_and_the_user_checkout_is_left_alone(self):
        (self.repo / "README.md").write_text("my own edit\n")
        (self.repo / "scratch.txt").write_text("mine\n")
        res = self.make()
        self.assertEqual(res["status"], "created", res)
        self.assertTrue(res["branch_made"])
        self.assertIn("cut from origin/dev", res["message"])
        where = Path(res["path"])
        self.assertEqual(where, self.ws / ".worktrees" / "001-PAY-1-refunds" / "app")
        self.assertEqual(git(where, "branch", "--show-current"), BRANCH)
        self.assertEqual(git(self.repo, "branch", "--show-current"), "dev")
        self.assertEqual((self.repo / "README.md").read_text(), "my own edit\n")
        self.assertEqual((self.repo / "scratch.txt").read_text(), "mine\n")
        self.assertEqual((where / "README.md").read_text(), "app\n")
        self.assertEqual(self.make()["status"], "exists")  # safe twice
        info = worktrees.find(self.ws, self.feature, "app", self.repo)
        self.assertEqual((info["branch"], info["registered"], info["pending"]), (BRANCH, True, []))
        self.assertEqual(worktrees.work_path(self.ws, self.feature, "app", self.repo), where)
        self.assertEqual(worktrees.work_path(self.ws, self.feature, "web", self.root / "web"), self.root / "web")
        self.assertEqual([(w["feature"], w["repo"], w["branch"]) for w in worktrees.list_all(self.ws)],
                         [("001-PAY-1-refunds", "app", BRANCH)])
        log = events.read(self.feature)
        self.assertEqual([e["kind"] for e in log], ["worktree"])
        self.assertEqual(log[0]["repo"], "app")

    def test_an_existing_local_branch_is_used(self):
        git(self.repo, "branch", BRANCH, "dev")
        res = self.make()
        self.assertEqual((res["status"], res["branch_made"]), ("created", False))
        self.assertIn("on the existing", res["message"])

    def test_a_branch_only_on_the_remote_is_tracked(self):
        git(self.repo, "push", "-q", "origin", "dev:refs/heads/%s" % BRANCH)
        res = self.make()
        self.assertEqual(res["status"], "created", res)
        self.assertIn("from origin", res["message"])
        self.assertEqual(git(Path(res["path"]), "rev-parse", "--abbrev-ref", "@{u}"), "origin/" + BRANCH)

    def test_a_branch_checked_out_elsewhere_is_not_touched(self):
        git(self.repo, "checkout", "-q", "-b", BRANCH)
        res = self.make()
        self.assertEqual(res["status"], "failed")
        self.assertIn("is checked out in %s" % self.repo, res["message"])
        self.assertEqual(git(self.repo, "branch", "--show-current"), BRANCH)
        self.assertFalse(Path(res["path"]).exists())

    def test_a_stale_folder_is_moved_aside_and_a_deleted_one_is_pruned(self):
        where = worktrees.path(self.ws, self.feature, "app")
        where.mkdir(parents=True)
        (where / "left.txt").write_text("old\n")
        res = self.make()
        self.assertEqual(res["status"], "created", res)
        self.assertIn("moved to", res["message"])
        aside = [p for p in where.parent.iterdir() if p.name.startswith("app.stale-")]
        self.assertEqual(len(aside), 1)
        self.assertEqual((aside[0] / "left.txt").read_text(), "old\n")
        # the folder is deleted by hand: git still holds the branch until a prune
        shutil.rmtree(str(where))
        self.assertEqual(self.make()["status"], "created")
        self.assertEqual(git(where, "branch", "--show-current"), BRANCH)

    def test_a_worktree_on_another_branch_is_left_alone(self):
        where = worktrees.path(self.ws, self.feature, "app")
        git(self.repo, "worktree", "add", "-q", "-b", "feature/other", str(where), "dev")
        res = self.make()
        self.assertEqual(res["status"], "failed")
        self.assertIn("is on feature/other", res["message"])

    def test_a_repo_with_no_remote(self):
        self.repo = self.make_repo("solo", remote=False)
        res = worktrees.make(self.ws, self.feature, "solo", self.repo, BRANCH, "dev")
        self.assertEqual(res["status"], "created", res)
        self.assertIn("cut from dev (no remote)", res["message"])
        self.assertEqual(worktrees.sync(Path(res["path"]), BRANCH), "no remote")

    def test_protected_names_and_a_stacked_start(self):
        self.assertIn("protected", self.make(branch="dev")["message"])
        git(self.repo, "checkout", "-q", "-b", "feature/PAY-0/build")
        (self.repo / "a.txt").write_text("a\n")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-q", "-m", "earlier")
        git(self.repo, "checkout", "-q", "dev")
        res = self.make(start="feature/PAY-0/build")
        self.assertIn("cut from feature/PAY-0/build", res["message"])
        self.assertTrue((Path(res["path"]) / "a.txt").exists())


class SyncAndRemoveTest(Base):
    def test_sync_brings_in_what_someone_else_pushed(self):
        where = Path(self.make()["path"])
        self.assertEqual(worktrees.sync(where, BRANCH), "up to date")  # not pushed yet
        self.assertEqual(gitops.push(where, BRANCH), (True, "pushed"))
        other = self.root / "other"
        git(self.root, "clone", "-q", "-b", BRANCH, str(self.root / "app.git"), str(other))
        git(other, "config", "user.name", "dev-b")
        git(other, "config", "user.email", "b@acme.test")
        (other / "b.txt").write_text("b\n")
        git(other, "add", ".")
        git(other, "commit", "-q", "-m", "their work")
        git(other, "push", "-q", "origin", BRANCH)
        self.assertEqual(worktrees.sync(where, BRANCH), "merged the latest origin/%s" % BRANCH)
        self.assertTrue((where / "b.txt").exists())

    def test_remove_keeps_work_and_the_branch(self):
        where = Path(self.make()["path"])
        (where / "new.txt").write_text("x\n")
        res = worktrees.remove(self.ws, self.feature, "app", self.repo)
        self.assertEqual(res["status"], "kept")
        self.assertIn("new.txt", res["message"])
        (where / "new.txt").unlink()
        out = worktrees.cleanup(self.ws, self.feature, {"app": self.repo})
        self.assertEqual([r["status"] for r in out], ["removed"])
        self.assertFalse(where.exists())
        self.assertFalse(where.parent.exists())  # the feature's folder in .worktrees/ is gone too
        self.assertTrue(gitops.local_branch_exists(self.repo, BRANCH))
        self.assertEqual(worktrees.remove(self.ws, self.feature, "app", self.repo)["status"], "gone")

    def test_cleanup_without_repo_paths_finds_the_repo(self):
        where = Path(self.make()["path"])
        out = worktrees.cleanup(self.ws, "001-PAY-1-refunds")
        self.assertEqual([r["status"] for r in out], ["removed"])
        self.assertFalse(where.exists())
        self.assertEqual([w for w in worktrees.listed(self.repo) if not w["main"]], [])


class ModelTest(Base):
    def test_which_git_model(self):
        self.assertEqual(worktrees.model(self.feature), "worktree")
        v1 = self.ws / "002-old"
        (v1 / "design").mkdir(parents=True)
        self.assertEqual(worktrees.model(v1), "build")
        (self.feature / "work").mkdir()
        (self.feature / "work" / "auto.json").write_text(json.dumps(
            {"feature_branch": BRANCH, "repos": {"app": {"build_branch": "feature/PAY-1/build"}}}))
        self.assertEqual(worktrees.model(self.feature), "build")  # a run that started the old way stays old
        (self.feature / "work" / "auto.json").write_text(json.dumps(
            {"feature_branch": BRANCH, "repos": {"app": {"build_branch": BRANCH, "worktree": True}}}))
        self.assertEqual(worktrees.model(self.feature), "worktree")
        (self.feature / "work" / "auto.json").unlink()
        git(self.repo, "branch", "feature/PAY-1/build", "dev")
        self.assertEqual(worktrees.model(self.feature, repo_paths={"app": self.repo},
                                         build_branch="feature/PAY-1/build"), "build")
        (self.feature / "tasks").mkdir()
        (self.feature / "tasks" / "plan.md").write_text(features.render_front_matter({"git_model": "worktree"}))
        self.assertEqual(worktrees.model(self.feature, repo_paths={"app": self.repo},
                                         build_branch="feature/PAY-1/build"), "worktree")


class StyleTest(Base):
    def commits(self, *subjects):
        for i, s in enumerate(subjects):
            (self.repo / ("f%d.txt" % i)).write_text(s)
            git(self.repo, "add", ".")
            git(self.repo, "commit", "-q", "-m", s)

    def test_commit_style(self):
        self.assertIsNone(gitops.commit_style(self.repo)["conventional"])  # one commit: too few to tell
        self.assertEqual(gitops.fit_subject("Add refund reason", gitops.commit_style(self.repo)), "Add refund reason")
        self.commits("feat(refund): add reason", "fix: null check", "chore: bump")
        style = gitops.commit_style(self.repo)
        self.assertTrue(style["conventional"])
        self.assertEqual(gitops.fit_subject("Add refund reason", style), "feat: add refund reason")
        self.assertEqual(gitops.fit_subject("fix(api): x", style), "fix(api): x")
        plain = {"conventional": False}
        self.assertEqual(gitops.fit_subject("feat(api): add refund reason", plain), "Add refund reason")
        self.assertEqual(gitops.fit_subject("Add refund reason", plain), "Add refund reason")

    def test_pr_template(self):
        self.assertIsNone(gitops.pr_template(self.repo))
        (self.repo / ".github").mkdir()
        (self.repo / ".github" / "PULL_REQUEST_TEMPLATE.md").write_text("## What\n")
        self.assertEqual(gitops.pr_template(self.repo).name, "PULL_REQUEST_TEMPLATE.md")
        (self.repo / ".github" / "PULL_REQUEST_TEMPLATE.md").unlink()
        (self.repo / ".github" / "PULL_REQUEST_TEMPLATE").mkdir()
        (self.repo / ".github" / "PULL_REQUEST_TEMPLATE" / "feature.md").write_text("## What\n")
        self.assertEqual(gitops.pr_template(self.repo).name, "feature.md")

    def test_push_refuses_a_protected_branch(self):
        self.assertFalse(gitops.push(self.repo, "dev")[0])
        self.assertFalse(gitops.push(self.repo, "main")[0])


if __name__ == "__main__":
    unittest.main()
