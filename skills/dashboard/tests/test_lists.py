"""The dashboard and feature lists: /api/lists, /api/list/<n>, the agent-reviewed gate and the watcher."""

import json
import re
import socket
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
PLUGIN = HERE.parents[2]
sys.path.insert(0, str(HERE.parent / "scripts"))
sys.path.insert(0, str(PLUGIN / "skills" / "tasks" / "scripts"))

import chopchop_dashboard  # noqa: E402
from chopchoplib import reviewed  # noqa: E402
from chopchoplib.features import render_front_matter  # noqa: E402
from dashlib import data, watch  # noqa: E402

PAGE = HERE.parent / "assets" / "dashboard.html"
PULL = "https://github.com/o/r/pull/7"


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def item(n, title, feature=None, step="queued", needs=None):
    return {"n": n, "title": title, "slug": title.lower().replace(" ", "-"), "needs": needs or [], "feature": feature,
            "step": step, "reason": None}


WORDS = ("# Feature list · Refund reason and export\n\n## Summary\n\n- Two features.\n\n"
         "## Feature 1: Refund reason\n\n**What you get:** a reason.\n")


class ListServer(unittest.TestCase):
    """A real server on a free port, over a small workspace made for each test."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ws = Path(self.tmp.name) / "_chopchop"
        self.ws.mkdir()
        self.server = None

    def tearDown(self):
        if self.server:
            self.server.stopping.set()
            self.server.shutdown()
            self.server.close()
        self.tmp.cleanup()

    def start(self):
        self.server = chopchop_dashboard.open_server(self.ws, free_port())
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True).start()
        return self.server.url

    def make_list(self, name="001-refund-extras", items=None, status="draft", words=WORDS, **extra):
        folder = self.ws / "lists" / name
        state = {"version": 1, "number": int(name[:3]), "slug": name[4:], "message": "add a refund reason and an export",
                 "status": status, "approved_by": None, "approved_on": None, "saved": 0,
                 "items": items if items is not None else [item(1, "Refund reason"), item(2, "Refund export", needs=[1])]}
        state.update(extra)
        write(folder / "list.json", json.dumps(state))
        if words:
            write(folder / "list.md", words)
        return folder

    def make_feature(self, number=2, name=None):
        folder = self.ws / (name or "%03d-IDEA-%d-refund-reason" % (number, number))
        write(folder / "requirements" / "requirement.md", "# Refund reason\n")
        return folder

    def get(self, path):
        try:
            with urllib.request.urlopen(self.server.url + path, timeout=10) as r:
                return r.status, json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            try:
                return e.code, json.loads(e.read().decode("utf-8") or "{}")
            finally:
                e.close()

    def test_lists_route_shows_a_draft_list(self):
        self.make_list()
        self.start()
        status, body = self.get("/api/lists")
        self.assertEqual(status, 200)
        row = body["lists"][0]
        self.assertEqual((row["number"], row["status"], row["counts"]["items"]), (1, "draft", 2))
        self.assertEqual(row["title"], "Refund reason and export")
        self.assertEqual(row["folder"], "001-refund-extras")
        status, body = self.get("/api/list/1")
        self.assertEqual(status, 200)
        self.assertIn("<h1", body["words"]["html"])
        self.assertEqual([i["title"] for i in body["items"]], ["Refund reason", "Refund export"])
        self.assertEqual(self.get("/api/list/9"), (404, {"error": "No feature list 9."}))
        self.assertEqual(len(self.get("/api/features")[1]["lists"]), 1)   # the home data has the lists

    def test_list_view_groups_each_features_prs_once(self):
        self.make_list(status="running", items=[item(1, "Refund reason", feature=2, step="building")])
        feature = self.make_feature(2)
        write(feature / "work" / "auto.json", json.dumps({"tasks": {}, "repos": {"app": {"pr": PULL}}}))
        write(feature / "tasks" / "T01-reason.md", render_front_matter(
            {"id": "T01", "title": "Reason", "repo": "app", "wave": 1, "size": "S", "status": "done",
             "depends_on": [], "touches": [], "pr": PULL}) + "\n# T01\n")
        self.start()
        status, body = self.get("/api/list/1")
        self.assertEqual(status, 200)
        links = body["items"][0]["links"]
        self.assertEqual(len(links), 1)
        self.assertEqual((links[0]["url"], links[0]["repo"], links[0]["tasks"]), (PULL, "app", ["T01"]))
        feat = body["items"][0]["feature"]
        self.assertEqual((feat["number"], feat["folder"]), (2, "002-IDEA-2-refund-reason"))
        self.assertIn("label", feat)

    def test_a_broken_list_json_still_shows_the_page(self):
        self.make_feature(2)
        folder = self.ws / "lists" / "001-refund-extras"
        write(folder / "list.json", '{"items": [')
        self.start()
        status, body = self.get("/api/features")
        self.assertEqual(status, 200)
        self.assertTrue(body["lists"][0]["error"].startswith("list.json cannot be read: "), body["lists"][0]["error"])
        self.assertNotIn(str(self.ws), body["lists"][0]["error"])
        self.assertEqual(body["lists"][0]["items"], [])
        self.assertEqual([f["number"] for f in body["features"]], [2])
        status, body = self.get("/api/list/1")
        self.assertEqual(status, 200)
        self.assertTrue(body["error"].startswith("list.json cannot be read"), body["error"])
        self.assertEqual((body["number"], body["items"]), (1, []))

    def test_reviewed_gate_is_agent_reviewed_not_approved(self):
        feature = self.make_feature(2)
        write(feature / "requirements" / "brief.md", render_front_matter({"status": "approved", "approved_by": "Asha"}) + "\n# B\n")
        design = write(feature / "design" / "design.md", render_front_matter({"status": "draft"}) + "\n# Design\n\nWords.\n")
        reviewed.mark(design, "chopchop:reviewer")
        self.start()
        status, body = self.get("/api/feature/2")
        self.assertEqual(status, 200)
        gate = next(g for g in body["gates"] if g["id"] == "design")
        self.assertEqual(gate["state"], "agent-reviewed")
        self.assertIsNone(gate["approved_by"])
        self.assertEqual(gate["reviewed_by"], "chopchop:reviewer")
        doc = next(d for d in body["docs"] if d["key"] == "design")
        self.assertEqual((doc["status"], doc["approved_by"], doc["ok"]), ("agent-reviewed", None, False))
        self.assertEqual(doc["reviewed_by"], "chopchop:reviewer")
        # A change to the words after the mark: the gate is open again.
        design.write_text(design.read_text(encoding="utf-8") + "\nMore words.\n", encoding="utf-8")
        gate = next(g for g in self.get("/api/feature/2")[1]["gates"] if g["id"] == "design")
        self.assertEqual(gate["state"], "open")

    def test_watch_sees_list_changes(self):
        folder = self.make_list()
        watcher = watch.Watcher(self.ws, watch.Hub())
        self.assertIsNone(watcher.changes())
        write(folder / "list.json", (folder / "list.json").read_text(encoding="utf-8").replace("draft", "approved"))
        message = watcher.changes()
        self.assertEqual(message["lists"], ["001-refund-extras"])
        self.assertEqual(message["features"], [])
        self.assertIsNone(watcher.changes())

    def test_list_routes_are_read_only(self):
        folder = self.make_list()
        before = (folder / "list.json").read_text(encoding="utf-8")
        self.start()
        for path in ("/api/lists", "/api/list/1"):
            req = urllib.request.Request(self.server.url + path, method="POST", data=b"x")
            with self.assertRaises(urllib.error.HTTPError) as e:
                urllib.request.urlopen(req, timeout=5)
            self.assertEqual(e.exception.code, 405)
            e.exception.close()
        self.assertEqual((folder / "list.json").read_text(encoding="utf-8"), before)

    def test_list_route_refuses_zero_and_non_numbers(self):
        self.make_list()
        self.start()
        self.assertEqual(self.get("/api/list/0"), (404, {"error": "No feature list 0."}))
        for path in ("/api/list/abc", "/api/list/1/x"):
            status, body = self.get(path)
            self.assertEqual(status, 404, path)
            self.assertIn("Nothing here", body["error"])

    def test_list_view_shows_an_item_whose_feature_folder_is_gone(self):
        self.make_list(items=[item(1, "Refund reason", feature=7, step="building")])
        self.start()
        status, body = self.get("/api/list/1")
        self.assertEqual(status, 200)
        self.assertEqual(body["items"][0]["feature"], {"number": 7, "missing": True})
        self.assertEqual(body["items"][0]["links"], [])

    def test_list_store_outside_the_workspace_is_skipped(self):
        self.make_list()
        outside = Path(self.tmp.name) / "elsewhere"
        write(outside / "list.json", json.dumps({"status": "draft", "items": []}))
        (self.ws / "lists" / "002-x").symlink_to(outside, target_is_directory=True)
        self.start()
        self.assertEqual([r["number"] for r in self.get("/api/lists")[1]["lists"]], [1])
        self.assertEqual(self.get("/api/list/2"), (404, {"error": "No feature list 2."}))
        self.assertEqual([n for n, _ in data.list_stores(self.ws)], [1])

    # A feature made by a list has no lead: the page shows the list's own step.

    def make_child(self, number=2, via="list 001", design=True, built=False):
        folder = self.make_feature(number)
        brief = {"status": "approved", "approved_by": "list 001"}
        if via:
            brief["via"] = via
        write(folder / "requirements" / "brief.md", render_front_matter(brief) + "\n# Brief\n")
        if design:
            write(folder / "design" / "design.md",
                  render_front_matter({"status": "approved", "approved_by": "x"} if built else {"status": "draft"}) + "\n# Design\n\nWords.\n")
        if built:    # every task committed and the repo pushed: the stage is the PR step
            write(folder / "spec" / "spec.md", render_front_matter({"status": "approved", "approved_by": "x"}) + "\n# Spec\n")
            write(folder / "spec" / "spec.json", json.dumps({"status": "approved"}))
            write(folder / "tasks" / "T01-reason.md", render_front_matter(
                {"id": "T01", "title": "Reason", "repo": "app", "wave": 1, "size": "S", "status": "in-progress",
                 "depends_on": [], "touches": [], "pr": None}) + "\n# T01\n")
            write(folder / "work" / "auto.json", json.dumps({"tasks": {"T01": {"state": "committed", "repo": "app"}},
                                                              "repos": {"app": {"pushed": True}}}))
        return folder

    def test_list_child_never_waits_on_a_lead(self):
        self.make_list(status="running", items=[dict(item(1, "Refund reason", feature=2, step="reviewing"), round=2)])
        self.make_child()
        self.start()
        feat = self.get("/api/list/1")[1]["items"][0]["feature"]
        self.assertEqual(feat["waiting"], "In review, round 2")
        row = self.get("/api/feature/2")[1]
        self.assertEqual((row["waiting"], row["waiting_on"], row["next"]), ("In review, round 2", "chopchop", None))
        self.assertEqual(row["list"]["number"], 1)
        self.assertNotIn("lead", json.dumps({k: row[k] for k in ("waiting", "waiting_who", "waiting_on", "next")}).lower())
        self.assertNotIn("waiting", [s["state"] for s in row["steps"]])

    def test_list_child_steps_use_the_lists_words(self):
        want = {"writing": "Writing the design and spec", "reviewed": "Reviewed by an agent", "dropped": "Left out",
                "failed": "Failed: two reviews did not agree", "done": "Done"}
        for step, text in want.items():
            self.make_list(status="running", items=[dict(item(1, "Refund reason", feature=2, step=step),
                                                         reason="two reviews did not agree." if step == "failed" else None)])
            self.make_child()
            self.start()
            self.assertEqual(self.get("/api/feature/2")[1]["waiting"], text, step)
            self.server.stopping.set()
            self.server.shutdown()
            self.server.close()
            self.server = None

    def test_a_normal_feature_keeps_its_lead(self):
        self.make_child(via=None)
        self.start()
        row = self.get("/api/feature/2")[1]
        self.assertEqual((row["waiting_on"], row["list"]), ("lead", None))
        self.assertIn("The lead reads the design", row["waiting"])

    def test_failed_item_with_a_pushed_build_is_built(self):
        self.make_list(status="stopped", items=[item(1, "Refund reason", feature=2, step="failed")])
        self.make_child(built=True)
        self.start()
        body = self.get("/api/list/1")[1]
        self.assertEqual(body["items"][0]["step"], "built")
        self.assertEqual(body["items"][0]["feature"]["waiting"], "Built and pushed")
        self.assertEqual((body["counts"]["failed"], body["counts"]["built"], body["counts"]["done"]), (0, 1, 0))
        self.assertEqual(self.get("/api/lists")[1]["lists"][0]["counts"]["failed"], 0)

    # "Done" is only said once a person set it done or the PRs merged. A pushed build with no PR is not done.

    def child_with(self, step, prs=None, spec_done=False, task_pr=None):
        self.make_list(status="done", items=[item(1, "Refund reason", feature=2, step=step)])
        folder = self.make_child(built=True)
        if task_pr:
            p = folder / "tasks" / "T01-reason.md"
            p.write_text(p.read_text(encoding="utf-8").replace("pr: null", "pr: %s" % task_pr), encoding="utf-8")
        if prs:
            write(folder / "work" / "comments" / "prs.json", json.dumps({"prs": prs}))
        if spec_done:
            write(folder / "spec" / "spec.md", render_front_matter({"status": "done", "done_by": "Asha"}) + "\n# Spec\n")
        self.start()
        return self.get("/api/feature/2")[1], self.get("/api/list/1")[1], self.get("/api/lists")[1]["lists"][0]

    def test_pushed_build_with_no_pr_is_built_and_pushed_not_done(self):
        row, body, card = self.child_with("done")
        self.assertEqual((row["stage"], row["list"]["step"], row["waiting"]), ("prs", "built", "Built and pushed"))
        self.assertEqual(body["items"][0]["step"], "built")
        self.assertEqual((body["counts"]["done"], body["counts"]["built"]), (0, 1))
        self.assertEqual(card["status"], "built")

    def test_a_recorded_pr_says_pr_open(self):
        row, body, card = self.child_with("done", prs=[{"url": PULL, "state": "open", "repo": "app"}])
        self.assertEqual((row["list"]["step"], row["waiting"]), ("pr", "PR open"))
        self.assertEqual((body["items"][0]["step"], body["counts"]["pr"], card["status"]), ("pr", 1, "pr"))

    def test_a_pr_only_on_a_task_says_pr_open(self):
        row, body, card = self.child_with("done", task_pr=PULL)
        self.assertEqual(row["waiting"], "PR open")

    def test_merged_prs_and_a_done_step_say_done(self):
        row, body, card = self.child_with("done", prs=[{"url": PULL, "state": "merged", "repo": "app"}])
        self.assertEqual((row["list"]["step"], row["waiting"]), ("done", "Done"))
        self.assertEqual((body["counts"]["done"], card["status"]), (1, "done"))

    def test_a_person_setting_done_says_done(self):
        row, body, card = self.child_with("built", spec_done=True)
        self.assertEqual((row["status"]["spec"], row["list"]["step"], row["waiting"]), ("done", "done", "Done"))

    def test_the_steps_do_not_reach_done_before_then(self):
        row, _, _ = self.child_with("done")
        self.assertEqual({s["id"]: s["state"] for s in row["steps"]}["prs"], "now")
        self.assertEqual({s["id"]: s["state"] for s in row["steps"]}["done"], "todo")

    def test_failed_item_not_built_stays_failed(self):
        self.make_list(status="stopped", items=[dict(item(1, "Refund reason", feature=2, step="failed"), reason="no good")])
        self.make_child()
        self.start()
        body = self.get("/api/list/1")[1]
        self.assertEqual((body["items"][0]["step"], body["counts"]["failed"]), ("failed", 1))
        self.assertEqual(body["items"][0]["feature"]["waiting"], "Failed: no good")

    def test_page_says_no_lead_and_links_back_for_a_list_child(self):
        text = PAGE.read_text(encoding="utf-8")
        for name in ("statusSentence", "actionSteps", "gateView"):
            m = re.search(r"^function %s\(.*?(?=^function )" % name, text, re.M | re.S)
            self.assertIn("f.list", m.group(0), name)
        self.assertIn('"#/l/" + f.list.number', text)
        self.assertIn("The list's writer writes it", text)
        for name in ("docTab", "compare"):
            m = re.search(r"^function %s\(.*?(?=^function )" % name, text, re.M | re.S)
            self.assertIn("docMissing(f,", m.group(0), name)
            self.assertNotIn("DOC_MISSING[", m.group(0), name)
        self.assertIn("after the lead approves the design", text)   # a normal feature keeps its words
        self.assertIn('built: ["todo", "Built and pushed"]', text)
        self.assertIn('pr: ["run", "PR open"]', text)
        for name in ("waitInfo", "featureCard", "waitLine"):
            m = re.search(r"^function %s\(.*?(?=^function )" % name, text, re.M | re.S)
            self.assertTrue("reallyDone(f)" in m.group(0) or "builtOnly(f)" in m.group(0), name)
        self.assertEqual(text.count("inner" + "HTML"), 3)


if __name__ == "__main__":
    unittest.main()
