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
sys.path.insert(0, str(HERE.parent / "scripts"))

import chopchop_tasks  # noqa: E402
from chopchoplib import board, events, features, plain, tasks  # noqa: E402
from chopchoplib.config import load_config  # noqa: E402


def task_text(tid, slug, repo="api", wave=1, deps=(), touches=("src/x/**",), size="M", status="todo",
              done="- [ ] Unit test `does_the_thing`: it works.", summary=None):
    meta = {"id": tid, "title": slug.replace("-", " ").title(), "repo": repo, "wave": wave, "size": size,
            "status": status, "owner": None, "depends_on": list(deps), "touches": list(touches),
            "stories": [], "pr": None}
    body = ("# %s\n\n%s## Goal\n\nIt works.\n\n## Context\n\n> From the design.\n\n## Done when\n\n%s\n\n"
            "## Branch\n\n_Written by chopchop._\n" % (tid, "## Summary\n\n%s\n\n" % summary if summary else "", done))
    return features.render_front_matter(meta) + body


def git(path, *args):
    return subprocess.run(["git"] + list(args), cwd=str(path), check=True, capture_output=True, text=True).stdout.strip()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.ws = self.root / "_chopchop"
        self.design = self.root / "docs" / "design.md"
        self.design.parent.mkdir()
        self.design.write_text("# Refunds design\n\nA refund can be full or partial.\n")

    def tearDown(self):
        self.tmp.cleanup()

    def cli(self, *argv, code=0):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            got = chopchop_tasks.main(list(argv) + ["--workspace", str(self.ws)])
        self.assertEqual(got, code, "exit %s\nstdout:\n%s\nstderr:\n%s" % (got, out.getvalue(), err.getvalue()))
        return out.getvalue() + err.getvalue()

    def init(self, base="dev", repos=("api=.",)):
        """chopchop.yaml the way init writes it. A repo path is relative to the folder that holds _chopchop/."""
        self.ws.mkdir(parents=True, exist_ok=True)
        lines = ["project:", "  base_branch: %s" % base, "repos:"]
        for r in repos:
            name, path = r.split("=", 1)
            full = Path(path) if Path(path).is_absolute() else self.root / path
            lines += ["  %s:" % name, "    path: %s" % os.path.relpath(str(full), str(self.ws))]
        (self.ws / "chopchop.yaml").write_text("\n".join(lines) + "\n")

    def feature_dir(self, name="refunds"):
        return self.ws / "features" / ("001-%s" % name)

    def new_feature(self, name="refunds"):
        self.cli("--new", str(self.design), "--name", name)
        return self.feature_dir(name) / "tasks"

    def write(self, tdir, *items):
        for tid, slug, kw in items:
            (tdir / ("%s-%s.md" % (tid, slug))).write_text(task_text(tid, slug, **kw))


class ConfigTest(Base):
    def test_repos_come_from_the_config(self):
        self.init(repos=("api=../payments-api", "web=../payments-web"))
        self.assertEqual(chopchop_tasks.repos_of(load_config(self.ws), self.ws)[0],
                         {"api": "../payments-api", "web": "../payments-web"})
        self.assertEqual(chopchop_tasks.base_of(load_config(self.ws), self.ws), "dev")

    def test_the_config_is_written_by_init_not_here(self):
        for arg in (["--init"], ["--repo", "api=../api"]):
            with self.assertRaises(SystemExit):
                with contextlib.redirect_stderr(io.StringIO()):
                    chopchop_tasks.main(arg + ["--workspace", str(self.ws)])


class NewTest(Base):
    def test_new_feature_copies_design(self):
        spec = self.root / "spec"
        (spec / "api").mkdir(parents=True)
        (spec / "api" / "refunds.yaml").write_text("openapi: 3.0.0\n")
        (spec / ".hidden").write_text("skip me")
        out = self.cli("--new", str(self.design), str(spec), "--name", "Refunds for customers")
        self.assertIn("001-refunds-for-customers (new)", out)
        self.assertIn("Base:     NOT SET", out)
        f = self.ws / "features" / "001-refunds-for-customers"
        self.assertEqual((f / "design.md").read_text(), self.design.read_text())
        self.assertTrue((f / "work" / "design" / "api" / "refunds.yaml").is_file())
        self.assertFalse((f / "work" / "design" / ".hidden").exists())
        sources = features.read_front_matter(f / "work" / "design" / "SOURCES.md")["files"]
        self.assertEqual([s["file"] for s in sources], ["api/refunds.yaml", "design.md"])
        for name in ("plan.md", "status.md", "changelog.md"):
            self.assertTrue((f / "tasks" / name).is_file(), name)
            self.assertTrue(plain.has_summary((f / "tasks" / name).read_text()), "%s has no Summary" % name)
        self.assertTrue(plain.has_summary((f / "work" / "design" / "SOURCES.md").read_text()))
        self.assertEqual(list(f.rglob("*.html")), [])  # Markdown only: the dashboard shows it
        self.assertEqual(plain.summary_points((f / "tasks" / "changelog.md").read_text())[1], "Entries: none yet.")
        self.assertEqual(features.read_front_matter(f / "tasks" / "plan.md")["title"], "Refunds for customers")

    def test_rerun_reports_unchanged_and_changed(self):
        self.new_feature()
        self.assertIn("design.md (unchanged)", self.cli("--new", str(self.design), "--feature", "1"))
        self.design.write_text("# Refunds design\n\nNow 14 days.\n")
        self.assertIn("design.md (changed)", self.cli("--new", str(self.design), "--feature", "1"))
        self.assertIn("14 days", (self.feature_dir() / "design.md").read_text())

    def test_new_needs_feature_or_name(self):
        self.assertIn("--name", self.cli("--new", str(self.design), code=2))

    def test_name_clash_between_inputs(self):
        other = self.root / "other"
        other.mkdir()
        (other / "design.md").write_text("x")
        self.assertIn("both be copied", self.cli("--new", str(self.design), str(other / "design.md"),
                                                 "--name", "x", code=2))

    def test_epic_without_requirement_is_remembered(self):
        self.cli("--new", str(self.design), "--name", "refunds", "--epic", "pay-120")
        f = features.find_by_epic(self.ws, "PAY-120")
        self.assertEqual(f.name, "001-PAY-120-refunds")
        self.assertEqual(tasks.feature_branch_name(f), "feature/PAY-120-refunds")
        self.assertIn("already has a folder", self.cli("--new", str(self.design), "--name", "again",
                                                       "--epic", "PAY-120", code=2))

    def test_numbers_follow_existing_features(self):
        (self.ws / "features" / "004-PAY-1-old").mkdir(parents=True)
        self.assertIn("005-next", self.cli("--new", str(self.design), "--name", "next"))


class CheckTest(Base):
    def setUp(self):
        super().setUp()
        self.init(repos=("api=.", "web=../web"))
        self.tdir = self.new_feature()

    def good(self):
        self.write(self.tdir,
                   ("T01", "contracts", {"wave": 0, "touches": ["src/contract/**"], "size": "S"}),
                   ("T02", "refund-api", {"deps": ["T01"], "touches": ["src/refunds/api/**"]}),
                   ("T03", "refund-ui", {"repo": "web", "deps": ["T01"], "touches": ["src/refunds/api/**"]}))

    def test_good_plan_passes_and_fills_branch(self):
        self.good()
        out = self.cli("--check", "1")
        self.assertIn("Result:   OK", out)
        body = (self.tdir / "T02-refund-api.md").read_text()
        self.assertIn("Run the tasks skill (`--branch`) first", body)
        plan = (self.tdir / "plan.md").read_text()
        self.assertIn("T01 --> T02", plan)
        self.assertIn("| 1 | [T02](T02-refund-api.md) |", plan)

    def test_errors(self):
        self.good()
        self.write(self.tdir,
                   ("T04", "two-repos", {"repo": "api,web", "deps": ["T01"], "touches": ["a/**"]}),
                   ("T05", "same-wave-dep", {"deps": ["T02"], "touches": ["b/**"]}),
                   ("T06", "unknown-dep", {"deps": ["T99"], "touches": ["c/**"]}),
                   ("T07", "clash", {"deps": ["T01"], "touches": ["src/refunds/api/Controller.java"]}),
                   ("T08", "too-big", {"size": "L", "deps": ["T01"], "touches": ["d/**"]}),
                   ("T09", "no-test", {"deps": ["T01"], "touches": ["e/**"], "done": "- [ ] It builds."}),
                   ("T10", "bad-repo", {"repo": "mobile", "touches": ["f/**"]}))
        out = self.cli("--check", "1", code=1)
        for needle in ("T04: a task works in one repo only",
                       "T05 (wave 1) depends on T02 (wave 1)",
                       "T06: depends on T99, which does not exist",
                       "T02 and T07 are both in wave 1 and both touch",
                       "T08: size 'L' is too big",
                       "T09: '## Done when' needs at least one",
                       "T10: repo 'mobile' is not in chopchop.yaml repos"):
            self.assertIn(needle, out)
        self.assertNotIn("T03 and", out)  # same paths, but another repo

    def test_missing_section_and_bad_name(self):
        (self.tdir / "T01-x.md").write_text(features.render_front_matter(
            {"id": "T01", "title": "x", "repo": "api", "wave": 0, "size": "M", "status": "todo",
             "depends_on": [], "touches": ["x/**"]}) + "# T01\n")
        (self.tdir / "Tfoo.md").write_text("no front matter")
        out = self.cli("--check", "1", code=1)
        self.assertIn("T01: missing section ## Goal, ## Done when", out)
        self.assertIn("## Branch", (self.tdir / "T01-x.md").read_text())  # the script adds it
        self.assertIn("Tfoo.md: file name must look like", out)

    def test_tiny_task_warns(self):
        self.write(self.tdir, ("T01", "enum", {"wave": 0, "size": "S", "touches": ["src/Status.java"]}))
        self.assertIn("Fold it into the task that uses it", self.cli("--check", "1"))

    def test_no_tasks_is_an_error(self):
        self.assertIn("No task files yet", self.cli("--check", "1", code=1))

    def test_a_task_with_no_summary_is_a_warning_not_an_error(self):
        self.write(self.tdir,
                   ("T01", "contracts", {"wave": 0, "touches": ["src/contract/**"],
                                         "summary": "- **What:** the shared refund types.\n- **Repo:** api, wave 0."}),
                   ("T02", "refund-api", {"deps": ["T01"], "touches": ["src/refunds/api/**"]}))  # cut before the rule
        out = self.cli("--check", "1")  # exit 0: an old task file keeps working
        self.assertIn("Result:   OK", out)
        self.assertIn('Warning:  T02: T02-refund-api.md has no "## Summary" near the top.', out)
        self.assertNotIn("T01: T01-contracts.md has no", out)
        self.assertEqual(plain.summary_points((self.tdir / "T01-contracts.md").read_text())[0],
                         "What: the shared refund types.")

    def test_simple_english_in_a_hand_written_task(self):
        long = " ".join(["word"] * 30) + "."
        p = self.tdir / "T01-contracts.md"
        p.write_text(task_text("T01", "contracts", wave=0, touches=["src/contract/**"], summary="- **What:** types.")
                     .replace("It works.", "We utilize the helper \u2014 always. %s" % long))
        out = self.cli("--check", "1")
        self.assertIn("Warning:  T01: line", out)
        self.assertIn("has a long dash", out)
        self.assertIn('Warning:  T01: "utilize": use "use"', out)
        self.assertIn("Warning:  T01: long sentence, 30 words", out)
        # a task cut from a spec carries the spec's words: no word warnings for it
        meta, body = features.parse_front_matter(p.read_text())
        p.write_text(features.render_front_matter(dict(meta, package="P1")) + body)
        out = self.cli("--check", "1")
        self.assertNotIn("utilize", out)
        self.assertIn("has a long dash", out)


class BranchTest(Base):
    def setUp(self):
        super().setUp()
        self.remote = self.root / "remote.git"
        self.repo = self.root / "app"
        git(self.root, "init", "--bare", "-q", str(self.remote))
        self.repo.mkdir()
        git(self.repo, "init", "-q", "-b", "dev")
        git(self.repo, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "--allow-empty", "-m", "start")
        git(self.repo, "remote", "add", "origin", str(self.remote))
        git(self.repo, "push", "-q", "origin", "dev")
        self.init(repos=("app=%s" % self.repo,))
        self.tdir = self.new_feature()
        self.write(self.tdir, ("T01", "contracts", {"repo": "app", "wave": 0, "touches": ["src/**"]}))

    def remote_branches(self):
        out = subprocess.run(["git", "ls-remote", "--heads", str(self.remote)], capture_output=True, text=True)
        return sorted(line.split("refs/heads/")[1] for line in out.stdout.splitlines())

    def test_suggest_then_create(self):
        out = self.cli("--branch", "1")
        self.assertIn("Branch:   feature/001-refunds (from dev)", out)
        self.assertIn("planned", out)
        self.assertEqual(self.remote_branches(), ["dev"])

        out = self.cli("--branch", "1", "--create")
        self.assertIn("created", out)
        self.assertEqual(self.remote_branches(), ["dev"])  # pushed when the PR opens
        current = subprocess.run(["git", "branch", "--show-current"], cwd=str(self.repo),
                                 capture_output=True, text=True).stdout.strip()
        self.assertEqual(current, "dev")  # never checks out in the user's checkout
        tree = self.ws / ".worktrees" / "001-refunds" / "app"
        self.assertEqual(git(tree, "branch", "--show-current"), "feature/001-refunds")

        body = (self.tdir / "T01-contracts.md").read_text()
        self.assertIn("No task branch: the task is built and committed on the feature branch `feature/001-refunds`", body)
        self.assertIn("goes from `feature/001-refunds` into `dev`", body)
        plan = features.read_front_matter(self.tdir / "plan.md")
        self.assertEqual(plan["feature_branch"], "feature/001-refunds")
        self.assertEqual(plan["branch_repos"], ["app"])
        self.assertIn("- **Feature branch:** `feature/001-refunds`", (self.tdir / "plan.md").read_text())
        self.assertEqual([(e["kind"], e["text"]) for e in events.read(self.tdir.parent)][-1],
                         ("tasks", "Feature branch feature/001-refunds created from dev in app"))
        self.assertEqual(events.read(self.tdir.parent)[0]["kind"], "worktree")

        self.assertIn("exists", self.cli("--branch", "1", "--create"))
        self.assertIn("does not rename", self.cli("--branch", "1", "--branch-name", "feature/other", code=2))

    def test_refuses_protected_names(self):
        self.assertIn("protected", self.cli("--branch", "1", "--create", "--branch-name", "dev", code=2))
        self.assertIn("prefix", self.cli("--branch", "1", "--create", "--branch-name", "refunds", code=2))
        self.assertEqual(self.remote_branches(), ["dev"])

    def test_needs_base_branch(self):
        cfg = self.ws / "chopchop.yaml"
        cfg.write_text(cfg.read_text().replace("base_branch: dev", "base_branch:"))
        self.assertIn("project.base_branch is missing", self.cli("--branch", "1", code=2))

    def earlier_branch(self, push):
        """feature/000-earlier, the branch of an earlier feature, one commit ahead of dev. Returns its commit."""
        git(self.repo, "checkout", "-q", "-b", "feature/000-earlier")
        git(self.repo, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "--allow-empty", "-m", "built")
        sha = git(self.repo, "rev-parse", "HEAD")
        if push:
            git(self.repo, "push", "-q", "origin", "feature/000-earlier")
        git(self.repo, "checkout", "-q", "dev")
        return sha

    def tree_head(self):
        return git(self.ws / ".worktrees" / "001-refunds" / "app", "rev-parse", "HEAD")

    def test_branch_from_cuts_from_the_earlier_branch(self):
        sha = self.earlier_branch(push=True)
        out = self.cli("--branch", "1", "--create", "--from", "app=feature/000-earlier")
        self.assertIn("worktree made on a new feature/001-refunds cut from origin/feature/000-earlier", out)
        self.assertEqual(self.tree_head(), sha)
        plan = features.read_front_matter(self.tdir / "plan.md")
        self.assertEqual(plan["base_branch"], "dev")
        self.assertEqual(plan["stacked_on"], {"app": "feature/000-earlier"})

    def test_branch_from_needs_a_known_repo(self):
        self.earlier_branch(push=True)
        out = self.cli("--branch", "1", "--create", "--from", "shop=x", code=2)
        self.assertIn("--from names shop, which is not one of this feature's repos: app", out)
        self.assertEqual(self.remote_branches(), ["dev", "feature/000-earlier"])
        self.assertFalse((self.ws / ".worktrees" / "001-refunds" / "app").exists())

    def test_branch_from_a_local_only_branch(self):
        sha = self.earlier_branch(push=False)
        out = self.cli("--branch", "1", "--create", "--from", "app=feature/000-earlier")
        self.assertIn("worktree made on a new feature/001-refunds cut from feature/000-earlier", out)
        self.assertEqual(self.tree_head(), sha)

    def test_branch_from_a_repo_that_already_has_the_branch_is_not_stacked(self):
        self.earlier_branch(push=True)
        self.cli("--branch", "1", "--create")  # cut from dev
        out = self.cli("--branch", "1", "--create", "--from", "app=feature/000-earlier")
        self.assertIn("exists", out)
        plan = features.read_front_matter(self.tdir / "plan.md")
        self.assertNotIn("stacked_on", plan)


class StatusTest(Base):
    def setUp(self):
        super().setUp()
        self.init()
        self.tdir = self.new_feature()
        self.write(self.tdir,
                   ("T01", "contracts", {"wave": 0, "touches": ["src/contract/**"]}),
                   ("T02", "refund-api", {"deps": ["T01"], "touches": ["src/api/**"]}))
        (self.tdir / "changelog.md").write_text(
            (self.tdir / "changelog.md").read_text() +
            "\n## C-001 · T01 · 2026-10-28\nChange: amounts are cents.\nWhy: exact values.\nAffects: T02\n")

    def status_md(self):
        return (self.tdir / "status.md").read_text()

    def test_status_writes_markdown_with_a_summary(self):
        out = self.cli("--status", "1")
        self.assertIn("Todo:        T01, T02 (waiting on T01)", out)
        self.assertIn("File:        _chopchop/features/001-refunds/tasks/status.md", out)
        md = self.status_md()
        self.assertEqual(plain.summary_points(md), [
            "Done: 0 of 2 tasks", "Counts: Todo 2 · In progress 0 · In review 0 · Done 0", "Ready to start: T01"])
        self.assertIn("Todo **2**", md)
        self.assertIn("| [T02](T02-refund-api.md) | Refund Api | api | 1 | - | T01 | - |", md)
        self.assertNotIn("| Build |", md)  # no auto run, so no build column
        plan = (self.tdir / "plan.md").read_text()
        self.assertEqual(plain.summary_points(plan, 5)[1:3], ["Tasks: 2 in 2 wave(s), 0 done", "Repos: api"])
        self.assertFalse((self.tdir / "board.html").exists())

    def test_status_shows_the_auto_run(self):
        work = self.tdir.parent / "work"
        work.mkdir(exist_ok=True)
        (work / "auto.json").write_text(json.dumps({
            "repos": {"api": {"build_branch": "feature/001-refunds"}},
            "tasks": {"T01": {"repo": "api", "state": "committed", "commit": "a1b2c3d", "round": 1},
                      "T02": {"repo": "api", "state": "stopped", "why": "the checks still fail", "round": 2}}}))
        self.cli("--status", "1")
        md = self.status_md()
        self.assertIn("- **Build run:** 1 committed, 1 stopped. A person decides on T02", md)
        self.assertIn("| committed `a1b2c3d` |", md)
        self.assertIn("| stopped: the checks still fail |", md)

    def test_set_moves_a_task(self):
        out = self.cli("--set", "t01", "done", "--feature", "1", "--owner", "dev-a", "--pr", "https://x/pr/1")
        self.assertIn("T01 Contracts: todo -> done", out)
        meta = features.read_front_matter(self.tdir / "T01-contracts.md")
        self.assertEqual((meta["status"], meta["owner"], meta["pr"]), ("done", "dev-a", "https://x/pr/1"))
        self.assertIn("- **Ready to start:** T02", self.status_md())
        self.assertIn("## Done\n\n| Task |", self.status_md())
        log = events.read(self.tdir.parent)
        self.assertEqual([(e["kind"], e["text"], e["task"]) for e in log], [("done", "T01 set to done (was todo)", "T01")])
        self.cli("--set", "T01", "done", "--feature", "1")  # nothing changed: nothing logged
        self.assertEqual(len(events.read(self.tdir.parent)), 1)

    def test_set_rejects_unknown_status_and_task(self):
        self.assertIn("Status must be one of", self.cli("--set", "T01", "blocked", code=2))
        self.assertIn("No task T09", self.cli("--set", "T09", "done", code=2))

    def test_open_starts_the_dashboard_or_names_the_file(self):
        fake = self.root / "fake_dashboard.py"
        fake.write_text("import sys\nassert sys.argv[1:3] == ['--start', '--workspace'], sys.argv\n"
                        "print('Dashboard: http://127.0.0.1:4599/')\n")
        real = board.DASHBOARD
        try:
            board.DASHBOARD = fake
            self.assertIn("Dashboard: http://127.0.0.1:4599/", self.cli("--status", "1", "--open"))
            fake.write_text("import sys\nsys.exit(3)\n")  # it did not start: say where the Markdown is
            self.assertIn("status.md (no dashboard skill next to this one)", self.cli("--status", "1", "--open"))
            board.DASHBOARD = self.root / "nope" / "chopchop_dashboard.py"
            out = self.cli("--status", "1", "--open")
            self.assertRegex(out, r"Read:        /\S+/001-refunds/tasks/status\.md \(no dashboard skill next to this one\)")
            self.assertNotIn("Dashboard:", out)
        finally:
            board.DASHBOARD = real

    def test_list(self):
        self.assertIn("001  -          001-refunds", self.cli("--list"))


class SummaryTest(unittest.TestCase):
    def test_put_summary_adds_then_refreshes(self):
        text = "# Title\n\nSome words.\n\n## Rules\n\n- one\n"
        out = tasks.put_summary(text, [("What", "a thing"), ("Status", "draft")])
        self.assertEqual(out, "# Title\n\n## Summary\n\n- **What:** a thing\n- **Status:** draft\n\nSome words.\n\n## Rules\n\n- one\n")
        again = tasks.put_summary(out.replace("Some words.\n\n", ""), [("What", "a thing"), ("Status", "confirmed")])
        self.assertEqual(again, "# Title\n\n## Summary\n\n- **What:** a thing\n- **Status:** confirmed\n\n## Rules\n\n- one\n")

    def test_an_old_changelog_gets_a_summary_and_keeps_its_entries(self):
        old = ("# Changelog · 001-refunds\n\nChanges found while building the tasks.\n\n<!--\nAdd one entry per change, like this:\n\n"
               "## C-001 · T02 · 2026-10-28\nChange: an example.\n-->\n\n"
               "## C-002 · T03 · 2026-11-02\nChange: seconds, not minutes.\nAffects: T04\n\n"
               "## C-001 · T01 · 2026-11-01\nChange: amounts are cents.\nAffects: none\n")
        new = tasks.changelog_with_summary(old)
        self.assertEqual(plain.summary_points(new), ["What: changes found while building the tasks, newest first.",
                                                     "Entries: 2. The newest is C-002 (T03, 2026-11-02).",
                                                     "Read it: before you start any task."])
        self.assertEqual([c["id"] for c in tasks.parse_changelog(new)], ["C-002", "C-001"])
        self.assertIn("\n## Entries\n\nChanges found while building the tasks.", new)
        self.assertEqual(tasks.changelog_with_summary(new), new)  # the same again


class SectionTest(unittest.TestCase):
    def test_replace_section_keeps_the_rest(self):
        body = "# T\n\n## Goal\n\nA\n\n## Branch\n\nold\n\n## Do not change\n\nB\n"
        out = tasks.replace_section(body, "Branch", "new")
        self.assertEqual(out, "# T\n\n## Goal\n\nA\n\n## Branch\n\nnew\n\n## Do not change\n\nB\n")
        self.assertEqual(tasks.replace_section("# T\n", "Branch", "new"), "# T\n\n## Branch\n\nnew\n")

    def test_paths_overlap(self):
        self.assertTrue(tasks.paths_overlap("src/refunds/**", "src/refunds/api/X.java"))
        self.assertTrue(tasks.paths_overlap("./a/b.py", "a/b.py"))
        self.assertFalse(tasks.paths_overlap("src/**/refunds/api/**", "src/**/refunds/RefundService.*"))


class SharedCopyTest(unittest.TestCase):
    def test_shared_modules_match_chopchop_requirements(self):
        other = HERE.parents[1] / "stories" / "scripts" / "chopchoplib"
        if not other.is_dir():
            self.skipTest("stories is not next to this skill")
        for name in ("config.py", "features.py", "layout.py"):
            mine = (HERE.parent / "scripts" / "chopchoplib" / name).read_text()
            self.assertEqual(mine, (other / name).read_text(), "%s differs from stories" % name)


if __name__ == "__main__":
    unittest.main()
