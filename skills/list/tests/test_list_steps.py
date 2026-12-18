"""The list step machine on local repos: --next, the review and fix rounds, stacking and --drop.

The writer, the reviewer and spec --build are faked: a test writes the files an agent would write.
"""

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
PLUGIN = HERE.parents[2]
sys.path.insert(0, str(HERE.parent / "scripts"))
sys.path.insert(0, str(PLUGIN / "skills" / "tasks" / "scripts"))

import chopchop_list  # noqa: E402
import liststeps  # noqa: E402
from chopchoplib import features, lists, reviewed  # noqa: E402

TITLES = ["Refund reason", "Refund export", "Order notes", "Search the shop", "Wish list"]
PR = "https://github.com/o/r/pull/7"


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
    CONFIG = ""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.ws = self.root / "_chopchop"
        self.ws.mkdir()
        self.repos = {n: self.make_repo(n) for n in ("app", "web", "notify", "ledger")}
        self.config()
        self.ready = True
        patch = mock.patch.object(liststeps, "spec_ready", side_effect=lambda ws, feature: self.ready)
        patch.start()
        self.addCleanup(patch.stop)

    def tearDown(self):
        self.tmp.cleanup()

    def make_repo(self, name):
        path = self.root / name
        path.mkdir()
        git(path, "init", "-q", "-b", "dev")
        git(path, "config", "user.email", "t@example.com")
        git(path, "config", "user.name", "t")
        (path / "README.md").write_text("# %s\n" % name)
        git(path, "add", ".")
        git(path, "commit", "-q", "-m", "first")
        return path

    def config(self, extra=""):
        (self.ws / "chopchop.yaml").write_text("team: t\nbase_branch: dev\nrepos:\n" + "".join(
            "  %s:\n    path: %s\n" % (n, p) for n, p in self.repos.items()) + extra)

    # -- the list and its features

    def make_list(self, *steps, needs=None, status="running", first=2):
        """A locked list with one item per step name, and a feature folder for each (the first is feature 2)."""
        fl = lists.create(self.ws, "Add a refund reason and a refund export for support", "refund-extras")
        needs = needs or {}
        items = []
        for i, step in enumerate(steps, 1):
            title = TITLES[i - 1]
            folder = self.ws / ("%03d-IDEA-%d-%s" % (first + i - 1, first + i - 1, features.slugify(title)))
            (folder / "requirements").mkdir(parents=True)
            (folder / "requirements" / "requirement.md").write_text(
                features.render_front_matter({"title": title, "epic": "IDEA-%d" % (first + i - 1)}))
            items.append({"n": i, "title": title, "slug": features.slugify(title), "needs": needs.get(i, []),
                          "feature": first + i - 1, "step": step, "tries": 0, "round": 0, "review_tries": 0,
                          "result": None, "reason": None})
        fl.state.update(status=status, approved_by="Asha", approved_on="2026-11-28", saved=1, items=items, first_feature=first)
        fl.save()
        return fl

    def state(self):
        return json.loads((self.ws / "lists" / "001-refund-extras" / "list.json").read_text(encoding="utf-8"))

    def item(self, n):
        return self.state()["items"][n - 1]

    def edit(self, n, **changes):
        fl = lists.find(self.ws, 1)
        fl.state["items"][n - 1].update(changes)
        fl.save()

    def set_status(self, status):
        fl = lists.find(self.ws, 1)
        fl.state["status"] = status
        fl.save()

    def feature(self, n):
        return features.resolve(self.ws, str(n))

    def nxt(self, code=0):
        return run("--next", ws=self.ws, code=code)

    def brief(self, name):
        return (self.ws / "lists" / "001-refund-extras" / "briefs" / name).read_text(encoding="utf-8")

    # -- the files an agent would write

    def docs(self, n, size="small", repos=("app",), mark=True):
        folder = self.feature(n).path
        (folder / "design").mkdir(exist_ok=True)
        (folder / "spec").mkdir(exist_ok=True)
        (folder / "design" / "design.md").write_text(
            features.render_front_matter({"title": "d", "status": "draft", "size": size}) + "# Design\n\nWords.\n")
        (folder / "spec" / "spec.md").write_text(features.render_front_matter({"title": "s"}) + "# Spec\n\nWords.\n")
        (folder / "spec" / "spec.json").write_text(json.dumps({"packages": [
            {"id": "P%d" % i, "repo": r} for i, r in enumerate(repos, 1)], "journeys": [], "checks": []}))
        if mark:
            for doc in liststeps.marked_docs(self.feature(n)):
                reviewed.mark(doc, "chopchop:reviewer")

    def cut(self, n, repos=("app",), branch="feature/IDEA-%d-x"):
        folder = self.feature(n).path / "tasks"
        folder.mkdir(parents=True, exist_ok=True)
        for i, repo in enumerate(repos, 1):
            (folder / ("T%02d-x.md" % i)).write_text(features.render_front_matter(
                {"id": "T%02d" % i, "title": "x", "repo": repo, "wave": 0, "size": "S", "status": "todo", "depends_on": []}) + "# x\n")
        (folder / "plan.md").write_text(features.render_front_matter({"feature_branch": branch % n}) + "# Plan\n")

    def auto(self, n, committed=("app",), also=(), stopped=None, current=None, finished=None, prs=None, branch=None):
        branch = branch or "feature/IDEA-%d/build" % n
        tasks = {"T%02d" % i: {"repo": r, "state": "committed"} for i, r in enumerate(committed, 1)}
        if stopped:
            tasks[stopped[0]] = {"repo": "app", "state": "stopped", "why": stopped[1]}
        if current:
            tasks[current] = {"repo": "app", "state": "building"}
        repos = {r: {"path": str(self.repos[r]), "build_branch": branch, "pushed": False} for r in list(committed) + list(also)}
        for name, url in (prs or {}).items():
            repos[name]["pr"] = url
        (self.feature(n).path / "work").mkdir(exist_ok=True)
        (self.feature(n).path / "work" / "auto.json").write_text(json.dumps(
            {"tasks": tasks, "repos": repos, "finished": finished, "options": {"pr": "draft"}}))

    def branch(self, repo, name):
        git(self.repos[repo], "branch", name)


class Steps(Base):
    def test_whole_list_steps_in_order(self):
        self.make_list("queued", "queued", needs={2: [1]})
        outputs = [self.nxt()]
        self.assertIn("Step:     002 Refund reason · writing (try 1 of 2)", outputs[-1])
        self.assertIn("002-write-1.md", outputs[-1])
        self.assertEqual((self.item(1)["step"], self.item(1)["tries"]), ("writing", 1))
        self.docs(2, mark=False)                                  # the writer finished
        outputs.append(self.nxt())
        self.assertIn("reviewing, round 1", outputs[-1])
        self.assertIn("start chopchop:reviewer", outputs[-1])
        self.assertEqual((self.item(1)["step"], self.item(1)["round"], self.item(1)["review_tries"]), ("reviewing", 1, 1))
        self.edit(1, step="reviewed")                             # the reviewer passed, --reviewed marked both files
        for doc in liststeps.marked_docs(self.feature(2)):
            reviewed.mark(doc, "chopchop:reviewer")
        outputs.append(self.nxt())
        self.assertIn("tasks (try 1 of 2)", outputs[-1])
        self.assertIn("--from-spec 2", self.brief("002-tasks-1.md"))
        self.assertIn("--branch 2 --create", self.brief("002-tasks-1.md"))
        self.cut(2)                                               # the tasks writer finished
        outputs.append(self.nxt())
        self.assertIn("run the auto skill 2 here", outputs[-1])
        self.assertEqual(self.item(1)["step"], "building")
        self.auto(2, finished="2026-11-28T10:00:00", prs={"app": PR})
        outputs.append(self.nxt())
        self.assertEqual((self.item(1)["step"], self.item(1)["result"]), ("done", PR))
        self.assertIn("003 Refund export · writing (try 1 of 2)", outputs[-1])
        for text in outputs:
            self.assertLessEqual(len(text.strip().split("\n")), 4, text)

    def test_list_writer_gets_one_retry_then_the_developer_is_told(self):
        run("--new", "Add a refund reason and a refund export", "--name", "refund-extras", ws=self.ws)
        first = self.nxt()
        self.assertIn("list-writer-1.md", first)
        second = self.nxt()
        self.assertIn("list-writer-2.md", second)
        third = self.nxt(code=1)
        self.assertIn("The list writer did not finish. Tell the developer.", third)
        self.assertEqual(self.nxt(code=1), third)
        self.assertEqual(self.state()["status"], "draft")

    def test_next_on_a_saved_draft_asks_for_the_yes_again(self):
        run("--new", "Add a refund reason and a refund export", "--name", "refund-extras", ws=self.ws)
        (self.ws / "lists" / "001-refund-extras" / "list.md").write_text(
            "# Feature list \u00b7 Refunds\n\n## Summary\n\nOne feature for support.\nNothing else.\n\n"
            "## Feature 1: Refund reason\n\n**What you get:** every refund keeps a reason.\n"
            "**What you see:** a Reason box on the refund form.\n**How to use it:** pick a reason, then ask for the refund.\n"
            "**Needs:** none.\n")
        run("--save", ws=self.ws)
        first = self.nxt(code=1)
        self.assertIn("Do:       show the list and the dashboard link, ask: approve or change it?", first)
        self.assertEqual(self.nxt(code=1), first)
        self.assertEqual(len(first.strip().split("\n")), 4)
        self.assertEqual(self.state()["tries"], 0)

    def test_a_running_agent_has_no_time_limit(self):
        self.make_list("queued")
        self.nxt()                                                # writing
        self.docs(2, mark=False)
        self.nxt()                                                # reviewing
        self.edit(1, step="fixing", tries=0)
        self.nxt()                                                # fixing
        self.edit(1, step="reviewed")
        for doc in liststeps.marked_docs(self.feature(2)):
            reviewed.mark(doc, "chopchop:reviewer")
        self.nxt()                                                # tasks
        folder = self.ws / "lists" / "001-refund-extras"
        texts = [(folder / "list.json").read_text(encoding="utf-8")]
        texts += [p.read_text(encoding="utf-8") for p in (folder / "briefs").glob("*.md")]
        texts += [p.read_text(encoding="utf-8") for p in (PLUGIN / "skills" / "list" / "templates").glob("*.md")]
        self.assertGreaterEqual(len(texts), 8)
        for text in texts:
            for word in ("deadline", "timeout", "time out", "expires"):
                self.assertNotIn(word, text.lower())
        self.edit(1, step="writing", tries=1)
        old = time.time() - 3 * 3600
        os.utime(str(folder / "list.json"), (old, old))
        self.assertRegex(run("--status", ws=self.ws), r"1  002 Refund reason\s+writing")

    def test_writer_gets_one_retry_then_the_feature_fails_and_is_skipped(self):
        self.make_list("queued", "queued")
        self.ready = False
        self.nxt()                                                # writing, try 1
        self.assertIn("002-write-2.md", self.nxt())               # not ready: a fresh writer
        self.assertEqual(self.item(1)["tries"], 2)
        out = self.nxt()                                          # not ready again
        self.assertEqual((self.item(1)["step"], self.item(1)["reason"]),
                         ("failed", "the writer could not finish the design and the spec"))
        self.assertIn("failed", out)
        self.assertIn("003 Refund export · writing (try 1 of 2)", self.nxt())

    def test_a_fresh_writer_goes_on_from_the_files(self):
        self.make_list("writing")
        self.edit(1, tries=1)
        self.docs(2, mark=False)
        self.ready = False
        out = self.nxt()
        self.assertIn("002-write-2.md", out)
        text = self.brief("002-write-2.md").lower()
        self.assertIn("go on from the files", text)
        self.assertIn("run --build again", text)
        self.assertIn("--worker", text)

    def test_reviewer_gets_one_retry_then_the_feature_fails(self):
        self.make_list("writing")
        self.edit(1, tries=1)
        self.docs(2, mark=False)
        self.assertIn("002-review-1.md", self.nxt())
        self.assertIn("002-review-2.md", self.nxt())              # no --reviewed came: a fresh reviewer
        self.assertEqual(self.item(1)["review_tries"], 2)
        self.nxt()
        self.assertEqual((self.item(1)["step"], self.item(1)["reason"]), ("failed", "the review did not finish"))

    def test_tasks_step_waits_for_the_reviewed_mark(self):
        self.make_list("tasks")
        self.docs(2, mark=False)
        before = self.state()
        out = run("--next", ws=self.ws, code=2)
        self.assertIn("002 has no agent review yet", out)
        self.assertEqual(self.state(), before)

    def test_stacked_feature_branch_comes_from_the_earlier_build_branch(self):
        self.make_list("done", "reviewed", needs={2: [1]})
        self.auto(2)
        self.branch("app", "feature/IDEA-2/build")                # local only, never pushed
        self.docs(3)
        out = self.nxt()
        self.assertIn("003-tasks-1.md", out)
        self.assertIn("--branch 3 --create --from app=feature/IDEA-2/build", self.brief("003-tasks-1.md"))
        self.assertEqual(self.item(2)["step"], "tasks")

    def test_a_stopped_build_leads_to_skip(self):
        self.make_list("building")
        self.auto(2, stopped=("T02", "the tests fail"))
        out = self.nxt()
        self.assertIn("Do:       --skip 1", out)
        self.assertEqual(self.item(1)["reason"], "T02 stopped: the tests fail")
        self.assertEqual(self.item(1)["step"], "building")

    def test_building_step_resumes_from_auto_status(self):
        self.make_list("building")
        self.auto(2, current="T03")
        self.assertIn("run the auto skill 2 here", self.nxt())
        self.assertEqual(self.item(1)["step"], "building")
        self.auto(2, finished="2026-11-28T10:00:00", prs={"app": PR})
        out = self.nxt()
        self.assertEqual((self.item(1)["step"], self.item(1)["result"]), ("done", PR))
        self.assertIn("nothing. Every feature has its PRs or a reason.", out)
        self.assertEqual(self.state()["status"], "done")

    def reviewer_brief(self, size):
        self.make_list("writing")
        self.edit(1, tries=1)
        self.docs(2, size=size, mark=False)
        self.nxt()
        return self.brief("002-review-1.md")

    def test_large_design_adds_the_risk_lens(self):
        text = self.reviewer_brief("large")
        self.assertIn("mock-lead, cold-read, test-gaps and risk", text)
        self.assertIn("- risk:", text)

    def test_small_design_has_only_two_lenses(self):
        text = self.reviewer_brief("small")
        self.assertIn("Use the lenses mock-lead and cold-read:", text)
        self.assertNotIn("test-gaps", text)
        self.assertNotIn("risk", text)

    def test_medium_design_adds_the_test_gaps_lens(self):
        text = self.reviewer_brief("medium")
        self.assertIn("mock-lead, cold-read and test-gaps", text)
        gap = next(x for x in text.split("\n") if x.startswith("- test-gaps"))
        self.assertIn("unit and integration tests only", gap)
        self.assertNotIn("risk", text)

    def test_more_than_three_repos_stops_and_asks(self):
        self.make_list("writing")
        self.edit(1, tries=1)
        self.docs(2, repos=("app", "web", "notify", "ledger"), mark=False)
        text = "Feature 2 touches 4 repos. More than 3: I stop here. Say go on, or drop it."
        first = self.nxt(code=1)
        self.assertIn(text, first)
        self.assertEqual((self.item(1)["step"], self.state()["status"]), ("asking", "stopped"))
        self.assertEqual(self.nxt(code=1), first)
        self.assertEqual(len(first.strip().split("\n")), 4)
        self.edit(1, step="writing")                              # three repos go on to review
        fl = lists.find(self.ws, 1)
        fl.state.update(asking=None, status="running")
        fl.save()
        self.docs(2, repos=("app", "web", "notify"), mark=False)
        self.assertIn("reviewing, round 1", self.nxt())

    def test_blocked_list_asks_again_on_every_next(self):
        self.make_list("done", "failed", "blocked", needs={3: [2]})
        self.edit(2, reason="T02 stopped: the tests fail")
        self.edit(3, reason="needs 003, which failed")
        first = self.nxt(code=1)
        self.assertEqual(self.nxt(code=1), first)
        self.assertIn("Ask:      004 needs 003, which failed: T02 stopped: the tests fail.", first)
        self.assertIn("Then:     --drop 3, or build 003 by hand with /chopchop:factory 3, then --next", first)
        self.assertEqual(len(first.strip().split("\n")), 4)

    def test_dropping_an_item_that_a_later_item_needs_blocks_it(self):
        self.make_list("writing", "writing", "writing", needs={3: [2]})
        out = run("--drop", "2", ws=self.ws)                      # item 2 is feature 003
        self.assertIn("Dropped:  item 2, 003 Refund export", out)
        self.assertEqual(self.item(2)["step"], "dropped")
        self.assertEqual((self.item(3)["step"], self.item(3)["reason"]), ("blocked", "needs 003, which dropped"))
        self.assertEqual(self.item(1)["step"], "writing")
        self.assertEqual(self.state()["status"], "running")      # item 1 does not need it, so the list goes on
        self.make_done_pair()

    def make_done_pair(self):
        fl = lists.find(self.ws, 1)
        fl.state["items"][0].update(step="done", result=PR)
        fl.state["items"][1].update(step="queued", reason=None)
        fl.state["items"][2].update(step="done", result=PR, reason=None)
        fl.save()
        out = run("--drop", "1", ws=self.ws, code=2)
        self.assertIn("Item 1 (feature 002) is done and its PRs are open. Close them on GitHub.", out)
        self.assertEqual([x["step"] for x in self.state()["items"]], ["done", "queued", "done"])

    def test_next_at_step_tasks_after_a_crash_reuses_the_existing_feature_branch(self):
        self.make_list("tasks")
        self.edit(1, tries=1)
        self.docs(2)
        plan = self.feature(2).path / "tasks"
        plan.mkdir()
        (plan / "plan.md").write_text(features.render_front_matter({"feature_branch": "feature/IDEA-2-refund-reason"}) + "# Plan\n")
        out = self.nxt()
        self.assertIn("002-tasks-2.md", out)
        text = self.brief("002-tasks-2.md")
        self.assertIn("--branch-name feature/IDEA-2-refund-reason", text)
        self.assertIn("exists", text)
        self.assertEqual(self.item(1)["tries"], 2)

    def test_stacked_item_in_a_repo_the_earlier_item_did_not_touch_starts_from_dev(self):
        self.make_list("done", "reviewed", needs={2: [1]})
        self.auto(2, committed=("app",), also=("web",))           # web was planned, no task of 002 changed it
        self.branch("app", "feature/IDEA-2/build")
        self.docs(3)
        self.nxt()
        text = self.brief("003-tasks-1.md")
        self.assertIn("--from app=feature/IDEA-2/build", text)
        self.assertNotIn("web=", text)
        self.assertNotIn("--from web", text)

    def test_stack_skips_a_repo_the_new_feature_does_not_use(self):
        self.make_list("done", "reviewed", needs={2: [1]})
        self.auto(2, committed=("app", "web"))                    # 002 changed app and web, 003 uses app only
        self.branch("app", "feature/IDEA-2/build")                # web has no such branch: it must not block
        self.docs(3, repos=("app",))
        self.nxt()
        text = self.brief("003-tasks-1.md")
        self.assertIn("--from app=feature/IDEA-2/build", text)
        self.assertNotIn("web=", text)
        self.assertEqual(self.item(2)["step"], "tasks")

    def test_drop_on_a_draft_list_says_it_is_a_draft(self):
        run("--new", "Add a refund reason and a refund export", "--name", "refund-extras", ws=self.ws)
        out = run("--drop", "2", ws=self.ws, code=2)
        self.assertIn("The list is still a draft.", out)

    def test_stack_from_a_missing_build_branch_refuses(self):
        self.make_list("done", "reviewed", needs={2: [1]})
        self.auto(2)                                              # the branch is in neither app nor origin
        self.docs(3)
        out = self.nxt(code=1)
        self.assertIn("feature/IDEA-2/build is not in app: nothing to stack on", out)
        self.assertEqual(self.item(2)["step"], "blocked")
        self.assertFalse((self.ws / "lists" / "001-refund-extras" / "briefs" / "003-tasks-1.md").exists())

    def test_two_earlier_items_in_one_repo_take_the_latest(self):
        self.make_list("done", "done", "reviewed", needs={3: [1, 2]})
        self.auto(2)
        self.auto(3)
        self.branch("app", "feature/IDEA-2/build")
        self.branch("app", "feature/IDEA-3/build")
        self.docs(4)
        out = self.nxt()
        self.assertIn("Stack:    app from feature/IDEA-3/build (item 2, the latest that changed app)", out)
        text = self.brief("004-tasks-1.md")
        self.assertIn("--from app=feature/IDEA-3/build", text)
        self.assertNotIn("--from app=feature/IDEA-2/build", text)

    def test_next_lines_and_exit_codes_follow_the_table(self):
        self.make_list("queued")                                  # queued: a writer, exit 0
        out = self.nxt()
        self.assertRegex(out, r"Do:       start a general-purpose agent \(model sonnet, effort high\) with .*002-write-1\.md")
        self.edit(1, step="saving")                               # saving: --skip, with the item number
        self.assertIn("Do:       --skip 1", self.nxt())
        fl = lists.find(self.ws, 1)                               # asking: the question and the way out, 4 lines
        fl.state["items"][0]["step"] = "asking"
        fl.state.update(status="stopped", asking={"item": 1, "kind": "review", "why": "The export changes the refund report."})
        fl.save()
        asked = self.nxt(code=1)
        self.assertEqual(len(asked.strip().split("\n")), 4)
        self.assertIn("Ask:      The export changes the refund report.", asked)
        self.assertIn('Then:     --answer 1 --text "<the person\'s answer>", --accept 1 --by "<name>" to build it as it is, '
                      'or --drop 1', asked)
        self.assertEqual(self.nxt(code=1), asked)
        self.make_ended()

    def make_ended(self):
        fl = lists.find(self.ws, 1)                               # every item ended
        fl.state.update(asking=None, status="running")
        fl.state["items"][0].update(step="done", result=PR)
        fl.save()
        out = self.nxt()
        self.assertIn("Next:     nothing. Every feature has its PRs or a reason.", out)
        fl = lists.find(self.ws, 1)                               # an approve that stopped before every child was made
        fl.state.update(status="approved")
        fl.state["items"][0].update(step="queued", feature=None)
        fl.save()
        self.assertIn('Do:       run --approve 1 --by "Asha" again', self.nxt())

    def test_drop_leaves_a_blocked_item_out(self):
        self.make_list("done", "failed", "blocked", "queued", needs={3: [2]})
        self.edit(3, reason="needs 003, which failed")
        self.set_status("stopped")
        run("--drop", "3", ws=self.ws)                            # item 3 is feature 004
        self.assertEqual(self.item(3)["step"], "dropped")
        self.assertEqual(self.state()["status"], "running")
        self.assertIn("005 Search the shop · writing (try 1 of 2)", self.nxt())

    def test_building_line_says_no_start_question_and_no_pause(self):
        self.make_list("building")
        out = self.nxt()
        for words in ("the auto skill 2 here with --no-pause", "no Start? question", "no --step or --wave pause",
                      "When it reports a stopped task, do not ask: run --next"):
            self.assertIn(words, out)

    def test_building_line_names_the_model_and_effort_of_builders_and_code_reviewers(self):
        self.make_list("building")
        self.assertIn("Start each builder and code reviewer with model sonnet, effort high, unless auto names its own "
                      "model.", self.nxt())                       # no agents: in chopchop.yaml
        self.config("agents:\n  model: opus\n  effort: medium\n")
        self.assertIn("Start each builder and code reviewer with model opus, effort medium,", self.nxt())
        self.config("agents:\n  model: inherit\n  effort: xhigh\n")
        self.assertIn("Start each builder and code reviewer with model sonnet, effort xhigh,", self.nxt())
        skill = (PLUGIN / "skills" / "list" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("builders and code reviewers too: chopchop.yaml `agents:` when set, else `sonnet`", skill)

    def test_dirty_repo_asks_before_the_build(self):
        self.make_list("tasks")
        self.edit(1, tries=1)
        self.docs(2)
        self.cut(2)
        (self.repos["app"] / "notes.txt").write_text("mine\n")
        out = self.nxt(code=1)
        self.assertIn("app has uncommitted files: notes.txt. Commit or stash them, then --next.", out)
        self.assertEqual(self.item(1)["step"], "tasks")
        git(self.repos["app"], "add", "notes.txt")
        git(self.repos["app"], "commit", "-q", "-m", "notes")
        self.assertIn("run the auto skill 2 here", self.nxt())
        self.assertEqual(self.item(1)["step"], "building")

    def test_agent_lines_name_model_and_effort_from_the_config(self):
        self.config("agents:\n  model: sonnet\n  effort: high\n  roles:\n    reviewer:\n      model: opus\n")
        self.make_list("queued")
        self.assertIn("start a general-purpose agent (model sonnet, effort high) with ", self.nxt())
        self.docs(2, mark=False)
        self.assertIn("start chopchop:reviewer (model opus, effort high) with ", self.nxt())
        self.config("agents:\n  model: inherit\n  effort: inherit\n")   # inherit: the cheaper default, named
        self.edit(1, step="queued")
        self.assertIn("start a general-purpose agent (model sonnet, effort high) with ", self.nxt())
        self.docs(2, mark=False)
        self.assertIn("start chopchop:reviewer (model sonnet, effort high) with ", self.nxt())
        self.config("agents:\n  effort: max\n  roles:\n    reviewer:\n      model: inherit\n")   # a set effort still wins
        self.edit(1, step="queued")
        self.assertIn("start a general-purpose agent (model sonnet, effort max) with ", self.nxt())
        self.docs(2, mark=False)
        self.assertIn("start chopchop:reviewer (model sonnet, effort max) with ", self.nxt())
        self.config("")                                           # no agents: at all
        self.edit(1, step="queued")
        self.assertIn("(model sonnet, effort high)", self.nxt())



class KeepGoing(Base):
    """Decision 3: a failed or dropped item blocks only the items that need it."""

    def test_a_failed_writer_blocks_only_its_dependent_and_the_list_goes_on(self):
        self.make_list("writing", "queued", "queued", needs={2: [1]})
        self.edit(1, tries=2)
        self.ready = False
        out = self.nxt()                                          # 002 fails, 003 needs it, 004 does not
        self.assertIn("Why:      the writer could not finish the design and the spec. Blocked: 003.", out)
        self.assertEqual(self.item(1)["step"], "failed")
        self.assertEqual(self.state()["status"], "running")
        out = self.nxt()
        self.assertIn("004 Order notes · writing (try 1 of 2)", out)
        self.assertEqual((self.item(2)["step"], self.item(2)["reason"]), ("blocked", "needs 002, which failed"))
        self.assertEqual(self.state()["status"], "running")
        status = run("--status", ws=self.ws)
        self.assertIn("Next:     --next (the items that do not need a failed one go on)", status)

    def test_the_list_asks_once_when_nothing_else_can_run(self):
        self.make_list("failed", "queued", "queued", "done", needs={2: [1], 3: [2]})
        self.edit(1, reason="the review did not finish", failed_at="reviewing")
        out = self.nxt(code=1)                                    # 003 and 004 wait, nothing else is left
        self.assertEqual((self.item(2)["step"], self.item(2)["reason"]), ("blocked", "needs 002, which failed"))
        self.assertEqual((self.item(3)["step"], self.item(3)["reason"]), ("blocked", "needs 003, which is blocked"))
        self.assertEqual(self.state()["status"], "stopped")
        self.assertIn("Step:     003 Refund export and 1 more · blocked", out)
        self.assertIn("Ask:      003 needs 002, which failed: the review did not finish. 004 needs 003, which is blocked.", out)
        self.assertIn('Then:     --accept 1 --by "<name>" to build 002 as it is, --drop 2 and --drop 3, '
                      "or build 002 by hand with /chopchop:factory 2, then --next", out)
        self.assertEqual(len(out.strip().split("\n")), 4)
        self.assertEqual(self.nxt(code=1), out)
        status = run("--status", ws=self.ws)
        self.assertIn('Next:     --accept 1 --by "<name>" to build 002 as it is, --drop 2, or build 002 by hand', status)

    def test_a_missing_stack_branch_blocks_the_item_and_the_next_one_goes_on(self):
        self.make_list("done", "reviewed", "queued", needs={2: [1]})
        self.auto(2)                                              # no build branch to stack on
        self.docs(3)
        out = self.nxt()
        self.assertEqual(self.item(2)["step"], "blocked")
        self.assertIn("004 Order notes · writing (try 1 of 2)", out)

    def test_every_item_ended_names_the_failed_review_a_person_may_accept(self):
        self.make_list("done", "failed")
        self.edit(2, reason="1 high finding still open after 2 fix rounds", failed_at="reviewing")
        out = self.nxt()
        self.assertIn('Next:     nothing. Every feature has its PRs or a reason. 003 failed its review: a person may say '
                      '--accept 2 --by "<name>" to build it as it is.', out)
        self.assertEqual(self.state()["status"], "done")


class ItemNumbers(Base):
    """Decision 4: N is always the item number. A feature number gets a hint, never a match."""

    def test_drop_takes_the_item_number_not_the_feature_number(self):
        self.make_list("writing", "writing", "writing")          # items 1, 2, 3 are features 002, 003, 004
        out = run("--drop", "2", ws=self.ws)
        self.assertIn("Dropped:  item 2, 003 Refund export", out)
        self.assertEqual([x["step"] for x in self.state()["items"]], ["writing", "dropped", "writing"])
        out = run("--drop", "4", ws=self.ws, code=2)
        self.assertIn("List 001 has no item 4. Feature 004 is item 3: give 3.", out)
        out = run("--drop", "9", ws=self.ws, code=2)
        self.assertIn("List 001 has no item 9. Give the item number from --status.", out)

    def test_every_command_line_names_the_item_number(self):
        self.make_list("writing", "writing")
        self.edit(2, tries=1)
        self.edit(1, step="done", result=PR)
        self.docs(3, mark=False)
        self.assertIn("then --reviewed 2 --by chopchop:reviewer", self.nxt())
        self.edit(2, step="building")
        self.assertIn("run the auto skill 3 here", self.nxt())   # auto takes the feature
        self.auto(3, stopped=("T02", "the tests fail"))
        self.assertIn("Do:       --skip 2", self.nxt())          # skip takes the item


class HandBuilds(Base):
    """Decision 5: a failed or blocked item built by hand with /chopchop:factory is done."""

    def test_a_failed_item_built_by_hand_is_done_and_frees_its_dependent(self):
        self.make_list("failed", "blocked", needs={2: [1]})
        self.edit(1, reason="1 high finding still open after 2 fix rounds", failed_at="reviewing")
        self.edit(2, reason="needs 002, which failed")
        self.set_status("stopped")
        self.auto(2, finished="2026-11-30T10:00:00", prs={"app": PR})
        status = run("--status", ws=self.ws)
        self.assertRegex(status, r"1  002 Refund reason\s+done\s+built outside the list")
        self.assertRegex(status, r"2  003 Refund export\s+queued")
        self.assertEqual((self.item(1)["step"], self.item(1)["result"]), ("done", "built outside the list"))
        self.assertEqual(self.state()["status"], "running")
        self.assertIn("003 Refund export · writing (try 1 of 2)", self.nxt())

    def test_next_syncs_a_blocked_item_built_by_hand(self):
        self.make_list("failed", "blocked", needs={2: [1]})
        self.edit(2, reason="needs 002, which failed")
        self.auto(3, finished="2026-11-30T10:00:00")
        auto = self.feature(3).path / "work" / "auto.json"
        raw = json.loads(auto.read_text())
        raw["repos"]["app"]["pushed"] = "2026-11-30T10:00:00"   # pushed, no PR (auto.pr: push)
        auto.write_text(json.dumps(raw))
        out = self.nxt()
        self.assertEqual((self.item(2)["step"], self.item(2)["result"]), ("done", "built outside the list"))
        self.assertIn("Every feature has its PRs or a reason", out)

    def test_an_unfinished_unpushed_or_closed_run_is_not_synced(self):
        self.make_list("failed")
        self.auto(2, current="T01")                               # still running
        run("--status", ws=self.ws)
        self.assertEqual(self.item(1)["step"], "failed")
        self.auto(2, finished="2026-11-30T10:00:00")              # finished, never pushed
        run("--status", ws=self.ws)
        self.assertEqual(self.item(1)["step"], "failed")
        self.auto(2, finished="2026-11-30T10:00:00", prs={"app": PR})
        auto = self.feature(2).path / "work" / "auto.json"
        raw = json.loads(auto.read_text())
        raw["closed"] = "failed"
        auto.write_text(json.dumps(raw))
        run("--status", ws=self.ws)
        self.assertEqual(self.item(1)["step"], "failed")


class Briefs(Base):
    """Decisions 8 and 11: the writer sizes a small item, and the approval line says once that a reviewer may ask."""

    def test_the_writer_brief_asks_for_a_short_design_and_spec_for_a_small_item(self):
        self.make_list("queued")
        self.nxt()
        text = self.brief("002-write-1.md")
        for words in ("This is one item of a list", "Do not run groom again", "about half a day",
                      "A short design, under about 80 lines: the Summary, the flow, the one decision and why, and the scope",
                      "A short spec, under about 200 lines: one work package when it fits, and only the sections it needs"):
            self.assertIn(words, text)

    def test_the_approval_line_says_a_reviewer_may_still_ask(self):
        run("--new", "Add a refund reason and a refund export", "--name", "refund-extras", ws=self.ws)
        (self.ws / "lists" / "001-refund-extras" / "list.md").write_text(
            "# Feature list \u00b7 Refunds\n\n## Summary\n\nOne feature for support.\nNothing else.\n\n"
            "## Feature 1: Refund reason\n\n**What you get:** every refund keeps a reason.\n"
            "**What you see:** a Reason box on the refund form.\n**How to use it:** pick a reason, then ask for the refund.\n"
            "**Needs:** none.\n")
        run("--save", ws=self.ws)
        out = self.nxt(code=1)
        self.assertIn("a reviewer may still stop to ask when a change goes against the goal or changes how existing "
                      "code works", out)
        skill = (PLUGIN / "skills" / "list" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("may still stop to ask when a change goes against the goal", skill)
        self.assertIn("git config user.name", skill)


if __name__ == "__main__":
    unittest.main()
