"""The new git model end to end: a two-repo v2 feature built in worktrees, one draft PR per repo into the
base branch. Local repos with bare remotes and a fake gh on PATH. No network."""

import contextlib
import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))

import chopchop_auto  # noqa: E402  (puts the code and tasks scripts on the path)
import chopchop_code  # noqa: E402
import chopchop_tasks  # noqa: E402
from codelib import profile  # noqa: E402
from chopchoplib import events, features, worktrees  # noqa: E402

BRANCH = "feature/PAY-1-refunds"
LONG_DASH = "\u2014"

FAKE_GH = r'''#!%s
import json, os, sys
home = os.environ["FAKE_GH"]
argv = sys.argv[1:]
with open(os.path.join(home, "calls.jsonl"), "a") as fh:
    fh.write(json.dumps({"cwd": os.getcwd(), "argv": argv}) + "\n")
if os.path.exists(os.path.join(home, "fail")):
    sys.stderr.write("HTTP 502: Bad Gateway\n")
    sys.exit(1)
if argv[:2] == ["pr", "list"]:
    sys.exit(0)
if argv[:2] == ["pr", "create"]:
    n = len([l for l in open(os.path.join(home, "calls.jsonl")) if '"create"' in l])
    print("https://github.com/acme/%%s/pull/%%d" %% (os.path.basename(os.getcwd()), n))
    sys.exit(0)
if argv[:1] == ["api"] and "PATCH" in argv:
    sys.exit(0)
if argv[:2] == ["pr", "edit"]:
    sys.exit(0)
sys.exit(1)
'''

TEMPLATE = ("## Description\n\n<!-- What does this PR do? -->\nDescribe it here.\n\n## How to test\n\nSteps.\n\n"
            "## Checklist\n\n- [ ] Tests added\n- [ ] Docs updated\n")


def git(path, *args):
    out = subprocess.run(["git"] + list(args), cwd=str(path), capture_output=True, text=True)
    if out.returncode != 0:
        raise AssertionError("git %s failed: %s" % (" ".join(args), out.stderr))
    return out.stdout.strip()


def task_text(tid, slug, repo, wave, deps=(), touches=()):
    meta = {"id": tid, "title": slug.replace("-", " ").title(), "repo": repo, "wave": wave, "size": "S",
            "status": "todo", "owner": None, "depends_on": list(deps), "touches": list(touches),
            "stories": ["PAY-2"], "pr": None}
    return features.render_front_matter(meta) + (
        "# %s\n\n## Goal\n\nIt works.\n\n## Done when\n\n- [ ] Unit test `does_the_thing`: it works.\n\n"
        "## Branch\n\n_Written by chopchop._\n" % tid)


def run(main, ws, *argv, code=0):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        got = main(list(argv) + ["--workspace", str(ws)])
    text = out.getvalue() + err.getvalue()
    assert code is None or got == code, "exit %s, wanted %s:\n%s" % (got, code, text)
    return text


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        self.ws = self.root / "_chopchop"
        self.ws.mkdir()
        # web gives the contract, app uses it: web merges first, though app comes first by name
        self.repos = {"app": self.make_repo("app", {".github/pull_request_template.md": TEMPLATE},
                                            ["feat: add orders", "fix(api): null check", "chore: bump deps"]),
                      "web": self.make_repo("web")}
        (self.ws / "chopchop.yaml").write_text(
            "project:\n  name: shop\n  base_branch: dev\nrepos:\n" +
            "".join("  %s:\n    path: %s\n" % (n, p) for n, p in self.repos.items()))
        self.fdir = self.ws / "features" / "001-PAY-1-refunds"
        (self.fdir / "tasks").mkdir(parents=True)
        (self.fdir / "requirement.md").write_text(features.render_front_matter(
            {"title": "Refunds", "epic": "PAY-1"}) + "# Refunds\n")
        (self.fdir / "tasks" / "T01-refund-contract.md").write_text(
            task_text("T01", "refund-contract", "web", 1, touches=["src/contract/**"]))
        (self.fdir / "tasks" / "T02-refund-api.md").write_text(
            task_text("T02", "refund-api", "app", 1, ["T01"], ["src/api/**"]))
        (self.fdir / "work").mkdir()
        (self.fdir / "work" / "spec.json").write_text(json.dumps({"packages": [
            {"id": "P2", "repo": "app", "wave": 1, "depends_on": ["P1"]},
            {"id": "P1", "repo": "web", "wave": 1, "depends_on": []}]}))
        for name in self.repos:
            p = profile.path_for(self.ws, name)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(features.render_front_matter({"repo": name, "confirmed": True, "test": "test ! -f FAIL"}) + "# x\n")
        self.feature = features.resolve(self.ws, "1")
        self.work = self.fdir / "work"
        self.fake_gh()

    def tearDown(self):
        for k, v in self.env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self.tmp.cleanup()

    def fake_gh(self):
        self.gh_home = self.root / "gh"
        self.gh_home.mkdir()
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        exe = bin_dir / "gh"
        exe.write_text(FAKE_GH % sys.executable)
        exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
        self.env = {k: os.environ.get(k) for k in ("PATH", "FAKE_GH")}
        os.environ["PATH"] = "%s%s%s" % (bin_dir, os.pathsep, os.environ.get("PATH", ""))
        os.environ["FAKE_GH"] = str(self.gh_home)

    def gh_calls(self):
        f = self.gh_home / "calls.jsonl"
        return [json.loads(l) for l in f.read_text().splitlines()] if f.exists() else []

    def make_repo(self, name, files=None, subjects=()):
        remote, repo = self.root / ("%s.git" % name), self.root / name
        git(self.root, "init", "--bare", "-q", str(remote))
        repo.mkdir()
        git(repo, "init", "-q", "-b", "dev")
        git(repo, "config", "user.name", "dev-a")
        git(repo, "config", "user.email", "a@acme.test")
        for rel, text in dict({"README.md": name + "\n"}, **(files or {})).items():
            (repo / rel).parent.mkdir(parents=True, exist_ok=True)
            (repo / rel).write_text(text)
        git(repo, "add", ".")
        git(repo, "commit", "-q", "-m", "start")
        for i, subject in enumerate(subjects):
            (repo / ("f%d.txt" % i)).write_text(subject)
            git(repo, "add", ".")
            git(repo, "commit", "-q", "-m", subject)
        # origin names the GitHub repo (gh gets it with --repo); git reaches the bare remote instead
        url = "https://github.com/acme/%s.git" % name
        git(repo, "remote", "add", "origin", url)
        git(repo, "config", "url.%s.insteadOf" % remote, url)
        git(repo, "remote", "add", "upstream", "https://github.com/public/%s.git" % name)
        git(repo, "push", "-q", "origin", "dev")
        return repo

    def tasks(self, *argv, code=0):
        return run(chopchop_tasks.main, self.ws, *argv, code=code)

    def auto(self, *argv, code=0):
        return run(chopchop_auto.main, self.ws, *argv, code=code)

    def state(self):
        return json.loads((self.work / "auto.json").read_text())

    def tree(self, repo):
        return worktrees.path(self.ws, self.feature, repo)

    def whole_task(self, tid, repo, files, commit=None):
        self.assertIn("Task:     %s" % tid, self.auto("--next"))
        where = Path(self.state()["repos"][repo]["path"])
        for rel, text in files.items():
            (where / rel).parent.mkdir(parents=True, exist_ok=True)
            (where / rel).write_text(text)
        (self.work / "auto" / tid / "report.json").write_text(json.dumps(
            {"task": tid, "ok": True, "blocked": None, "files": list(files), "tests": ["does_the_thing"],
             "notes": "%s added %s." % (tid, ", ".join(files)), "commit": commit}))
        run(chopchop_code.main, self.ws, tid, "--verify", "--code-only")
        self.auto("--review", tid)
        pack = Path(self.state()["tasks"][tid]["pack"])
        (pack.parent / "findings.json").write_text(json.dumps({"findings": []}))
        self.auto("--sort", tid)
        self.auto("--test", tid)
        return self.auto("--commit", tid)


class WorktreeFlowTest(Base):
    def test_two_repos_built_in_worktrees_with_one_draft_pr_each_into_the_base(self):
        app, web = self.repos["app"], self.repos["web"]
        # the user's own state: a dirty checkout in app, another branch checked out in web
        (app / "README.md").write_text("my edit, not committed\n")
        (app / "notes.txt").write_text("mine\n")
        git(web, "checkout", "-q", "-b", "my-work")
        before = {n: (git(p, "branch", "--show-current"), git(p, "rev-parse", "HEAD")) for n, p in self.repos.items()}

        out = self.tasks("--branch", "1")
        self.assertIn("Branch:   %s (from dev)" % BRANCH, out)
        self.assertIn("will be cut from origin/dev, in a worktree", out)
        self.assertFalse(self.tree("app").exists())  # showing the plan changes nothing
        out = self.tasks("--branch", "1", "--create")
        self.assertIn("worktree made on a new %s cut from origin/dev" % BRANCH, out)
        self.assertIn("Your own checkouts were not touched.", out)
        for name in self.repos:
            self.assertEqual(git(self.tree(name), "branch", "--show-current"), BRANCH)
        plan = features.read_front_matter(self.fdir / "tasks" / "plan.md")
        self.assertEqual((plan["feature_branch"], plan["git_model"], plan["base_branch"]), (BRANCH, "worktree", "dev"))
        self.assertIn("exists", self.tasks("--branch", "1", "--create"))  # safe twice
        self.assertEqual(git(self.root / "app.git", "branch", "--list", BRANCH), "")  # pushed only when the PR opens

        out = self.auto("--plan")
        self.assertIn("Order:    T01 (web) -> T02 (app)", out)
        self.assertIn("Repo:     web · worktree there on %s in %s" % (BRANCH, self.tree("web")), out)
        self.assertIn("PRs:      one draft PR per repo, from %s into dev. Your own checkouts are not touched." % BRANCH, out)
        self.assertNotIn("uncommitted", out)  # the user's dirty checkout does not block the run
        out = self.auto("--start")
        self.assertIn("Worktree: resumed %s in app" % BRANCH, out)
        st = self.state()
        self.assertEqual((st["git_model"], st["pr_into"], st["options"]["pr"]), ("worktree", "dev", "draft"))
        self.assertEqual(st["repos"]["app"]["path"], str(self.tree("app")))
        self.assertEqual(st["repos"]["app"]["build_branch"], BRANCH)

        out = self.whole_task("T01", "web", {"src/contract/Refund.ts": "export type Refund = {}\n"},
                              commit="add the refund contract")
        brief = (self.work / "auto" / "T01" / "brief.md").read_text()
        self.assertIn("at `%s`, on branch `%s`" % (self.tree("web"), BRANCH), brief)  # the builder works in the worktree
        self.assertEqual(json.loads((self.work / "verify" / "T01.json").read_text())["ok"], True)
        self.assertEqual(git(self.tree("web"), "log", "-1", "--format=%s"), "T01 add the refund contract")
        out = self.whole_task("T02", "app", {"src/api/refund.py": "def refund():\n    return 1\n"},
                              commit="Add the refund API")
        self.assertEqual(git(self.tree("app"), "log", "-1", "--format=%s"), "feat: add the refund API (T02)")  # app's style

        out = self.auto("--finish")
        self.assertIn("Order:    merge web -> app", out)
        self.assertIn("web            pushed, PR opened as a draft: https://github.com/acme/web/pull/1", out)
        self.assertIn("app            pushed, PR opened as a draft: https://github.com/acme/app/pull/2", out)
        for name in self.repos:  # pushed: the remote has the task commits on the feature branch
            self.assertIn("(T0", git(self.root / ("%s.git" % name), "log", "-1", "--format=%s", BRANCH) + " (T0")
        self.assertEqual(git(self.root / "app.git", "log", "-1", "--format=%s", BRANCH), "feat: add the refund API (T02)")
        creates = [c for c in self.gh_calls() if c["argv"][:2] == ["pr", "create"]]
        self.assertEqual(len(creates), 2)
        for c in creates:
            argv = c["argv"]
            self.assertEqual(argv[argv.index("--base") + 1], "dev")
            self.assertEqual(argv[argv.index("--head") + 1], BRANCH)
            self.assertIn("--draft", argv)
        # every PR call names the origin repo, never gh's default (this clone has an upstream too)
        self.assertEqual([c["argv"][c["argv"].index("--repo") + 1] for c in creates], ["acme/web", "acme/app"])
        lists = [c for c in self.gh_calls() if c["argv"][:2] == ["pr", "list"]]
        self.assertTrue(lists)
        self.assertTrue(all("--repo" in c["argv"] for c in lists))
        self.assertEqual([Path(c["cwd"]).name for c in creates], ["web", "app"])  # run in the worktrees, in merge order
        patches = [c["argv"] for c in self.gh_calls() if c["argv"][:1] == ["api"] and "PATCH" in c["argv"]]
        self.assertEqual(len(patches), 2)  # links added after, through the REST API (trial 2, row 4)
        self.assertIn("repos/acme/web/pulls/1", patches[0])
        self.assertFalse([c for c in self.gh_calls() if c["argv"][:2] == ["pr", "edit"]])

        body = (self.work / "auto" / "pr-web.md").read_text()
        self.assertTrue(body.startswith("# PAY-1: Refunds (web)"))
        self.assertIn("- **Into:** `dev`. Only a person merges it.", body)
        self.assertIn("## Other PRs of this feature", body)
        self.assertIn("1. web: https://github.com/acme/web/pull/1 (this PR)\n2. app: https://github.com/acme/app/pull/2",
                      body)
        self.assertNotIn(LONG_DASH, body)
        app_body = (self.work / "auto" / "pr-app.body.md").read_text()
        self.assertTrue(app_body.startswith("## Description"))  # app's PR template, title left out for gh
        self.assertIn("## Description\n\n- **What:** 1 task of Refunds, in app.", app_body)
        self.assertNotIn("## Summary", app_body)
        self.assertNotIn("Describe it here.", app_body)
        self.assertNotIn("<!--", app_body)
        self.assertIn("## How to test\n\n- `test ! -f FAIL` passed", app_body)
        self.assertIn("- [ ] Tests added", app_body)
        self.assertIn("## Details from chopchop", app_body)
        self.assertIn("### Other PRs of this feature", app_body)
        self.assertIn("2. app: https://github.com/acme/app/pull/2 (this PR)", app_body)
        self.assertIn("### Tasks", app_body)

        st = self.state()
        self.assertEqual(st["repos"]["web"]["pr"], "https://github.com/acme/web/pull/1")
        meta = features.read_front_matter(self.fdir / "tasks" / "T02-refund-api.md")
        self.assertEqual((meta["status"], meta["pr"]), ("in-review", "https://github.com/acme/app/pull/2"))
        self.assertIn("nothing. The run is done.", self.auto("--status"))

        # the user's checkouts: same branch, same commit, their own changes still there
        after = {n: (git(p, "branch", "--show-current"), git(p, "rev-parse", "HEAD")) for n, p in self.repos.items()}
        self.assertEqual(after, before)
        self.assertEqual((app / "README.md").read_text(), "my edit, not committed\n")
        self.assertEqual((app / "notes.txt").read_text(), "mine\n")
        self.assertFalse((app / "src").exists())
        kinds = [e["kind"] for e in events.read(self.feature)]
        for kind in ("worktree", "commit", "push", "pr"):
            self.assertIn(kind, kinds)

        # after the merge, stream E cleans up: the worktrees go, the branches stay
        out = worktrees.cleanup(self.ws, self.feature, {n: p for n, p in self.repos.items()})
        self.assertEqual(sorted(r["status"] for r in out), ["removed", "removed"])
        self.assertFalse((self.ws / ".worktrees" / self.feature.name).exists())
        self.assertTrue(all(git(p, "branch", "--list", BRANCH) for p in self.repos.values()))

    def test_a_failing_gh_leaves_the_pr_to_a_person(self):
        self.tasks("--branch", "1", "--create")
        self.auto("--start", "--repo", "web")
        self.whole_task("T01", "web", {"src/contract/Refund.ts": "x\n"})
        (self.gh_home / "fail").write_text("")
        out = self.auto("--finish")
        self.assertIn("web            pushed. PR not opened: gh pr create failed: HTTP 502: Bad Gateway", out)
        self.assertIn("PRs:      open a draft PR from %s into dev for web" % BRANCH, out)
        self.assertIn("open the PR for web, then --pr <repo> <url>", self.auto("--status"))
        (self.gh_home / "fail").unlink()
        self.assertIn("T01 now in review", self.auto("--pr", "web", "https://github.com/acme/web/pull/9"))
        self.assertEqual(self.state()["repos"]["web"]["pr"], "https://github.com/acme/web/pull/9")

    def test_someone_else_pushed_to_the_feature_branch(self):
        self.tasks("--branch", "1", "--create")
        self.auto("--start", "--repo", "web")
        self.whole_task("T01", "web", {"src/contract/Refund.ts": "x\n"})
        other = self.root / "other"
        git(self.root, "clone", "-q", "-b", "dev", str(self.root / "web.git"), str(other))
        git(other, "config", "user.name", "dev-b")
        git(other, "config", "user.email", "b@acme.test")
        git(other, "checkout", "-q", "-b", BRANCH)
        (other / "theirs.txt").write_text("b\n")
        git(other, "add", ".")
        git(other, "commit", "-q", "-m", "their fix")
        git(other, "push", "-q", "origin", BRANCH)
        out = self.auto("--finish")
        self.assertIn("web            pushed, merged the latest origin/%s first" % BRANCH, out)
        log = git(self.root / "web.git", "log", "--format=%s", BRANCH)
        self.assertIn("their fix", log)  # never overwritten
        self.assertIn("T01", log)


class OldModelTest(Base):
    def test_a_v2_feature_already_in_flight_with_a_build_branch_stays_on_it(self):
        self.tasks("--branch", "1", "--create")
        plan = self.fdir / "tasks" / "plan.md"
        meta, body = features.parse_front_matter(plan.read_text())
        meta.pop("git_model")
        plan.write_text(features.render_front_matter(meta) + body)
        for p in self.repos.values():  # what an older run left behind: the build branch, and no worktree
            git(p, "branch", "feature/PAY-1/build", "dev")
        worktrees.cleanup(self.ws, self.feature, self.repos)
        for p in self.repos.values():
            git(p, "push", "-q", "origin", "dev:refs/heads/%s" % BRANCH)
        out = self.auto("--plan")
        self.assertIn("Repo:     web · resume feature/PAY-1/build from %s" % BRANCH, out)
        self.assertIn("into %s. Never into dev." % BRANCH, out)


if __name__ == "__main__":
    unittest.main()
