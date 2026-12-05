"""The dashboard on a realistic factory workspace: one feature at each place a person can meet,
made with the real scripts (see factory_real.py). For each feature the data must say the right
station, who it waits for and what that person should say. The lessons yes and no run the real
lessons script."""

import json
import re
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
PLUGIN = HERE.parents[2]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "scripts"))
sys.path.insert(0, str(PLUGIN / "skills" / "tasks" / "scripts"))

import chopchop_dashboard  # noqa: E402
import factory_real  # noqa: E402
from chopchoplib import layout  # noqa: E402
from dashlib import data, factory  # noqa: E402

LONG_DASH = re.compile("[\\u2013\\u2014]")


class Workspace(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.b = factory_real.build(cls.tmp.name)
        cls.ws = cls.b.ws
        cls.home = data.home(cls.ws)
        cls.rows = {r["number"]: r for r in cls.home["features"]}

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def waits(self, number, kind=None):
        return [w for w in self.home["waiting"] if w.get("number") == number and (kind is None or w["kind"] == kind)]


class Stations(Workspace):
    """Where each feature stands, who it waits for, and the line on top of its page."""

    def check(self, n, stage, who, at, station_state):
        r = self.rows[n]
        self.assertEqual((r["stage"], r["waiting_on"]), (stage, who), r["waiting"])
        self.assertEqual(r["layout"], 2)
        self.assertTrue(r["factory"])
        line = r["line"]
        self.assertEqual(line["at"], at)
        if at:
            st = {s["id"]: s["state"] for s in line["stations"]}
            self.assertEqual(st[at], station_state)
            ids = [s["id"] for s in line["stations"]]
            self.assertTrue(all(st[x] == "done" for x in ids[:ids.index(at)]), st)
            self.assertTrue(all(st[x] == "todo" for x in ids[ids.index(at) + 1:]), st)
        return r

    def test_every_feature_is_on_the_new_layout_with_six_stations(self):
        self.assertEqual(sorted(self.rows), list(range(1, 8)))
        for r in self.rows.values():
            self.assertEqual([s["id"] for s in r["line"]["stations"]],
                             ["intake", "triage", "design", "spec", "build", "land"])
            gates = {s["id"]: s["gate"] for s in r["line"]["stations"] if s["gate"]}
            self.assertEqual(gates, {"triage": "you", "design": "lead", "spec": "you"})

    def test_triage_with_an_open_question(self):
        r = self.check(1, "triage", "you", "triage", "waiting")
        self.assertIn("1 question(s) wait for your answer", r["waiting"])
        (w,) = self.waits(1)
        self.assertEqual((w["kind"], w["who"], w["at"]), ("gate", "you", "triage"))
        self.assertIn("Answer the open questions", w["do"])
        self.assertEqual(w["say"], "/chopchop:factory 1")

    def test_the_scope_gate_waits_for_you(self):
        r = self.check(2, "triage", "you", "triage", "waiting")
        self.assertEqual(r["gate"], "scope")
        (w,) = self.waits(2)
        self.assertEqual(w["kind"], "gate")
        self.assertEqual(w["do"], "Read the scope. Say approve, or say what to change.")
        self.assertEqual(w["say"], "approve the scope")
        self.assertEqual(w["link"], "doc/scope")  # trial 1, issue 5: a v2 scope has the key scope

    def test_the_design_gate_waits_for_the_lead(self):
        r = self.check(3, "design", "lead", "design", "waiting")
        self.assertEqual(r["gate"], "design")
        (w,) = self.waits(3)
        self.assertEqual((w["kind"], w["who"]), ("gate", "lead"))
        self.assertIn("Send the design to your lead", w["do"])
        self.assertEqual(w["say"], "approve the design, approved by <the lead's name>")

    def test_a_stopped_task_in_build(self):
        r = self.check(4, "build", "you", "build", "waiting")
        self.assertEqual(r["line"]["part"], "code")
        (w,) = self.waits(4)
        self.assertEqual((w["kind"], w["link"]), ("task", "tasks/T02"))
        self.assertEqual(w["text"].count("T02 stopped"), 1)
        self.assertIn("The checks failed 3 times", w["text"])
        self.assertEqual(w["say"], "/chopchop:factory 4")

    def test_land_with_a_failing_check_and_a_comment_for_you(self):
        r = self.check(5, "land", "chopchop", "land", "now")
        self.assertIn("Check build of payments-api#251 failed", r["waiting"])
        kinds = [w["kind"] for w in self.waits(5)]
        self.assertEqual(kinds, ["comment"])
        (w,) = self.waits(5)
        self.assertIn("Should finance read the reason too?", w["text"])
        self.assertTrue(w["reply"].startswith("Not in this PR."))
        self.assertEqual(w["say"], "/chopchop:factory 5")

    def test_ready_to_merge(self):
        r = self.check(6, "land", "you", "land", "waiting")
        self.assertTrue(r["waiting"].startswith("Ready to merge"))
        (w,) = self.waits(6)
        self.assertEqual(w["kind"], "merge")
        self.assertIn("payments-api#261, then payments-web#262", w["do"])
        self.assertIn("never chopchop", w["do"])

    def test_merged_with_lessons_waiting(self):
        r = self.check(7, "done", "you", None, None)
        self.assertEqual([s["state"] for s in r["line"]["stations"]], ["done"] * 6)
        self.assertEqual((r["line"]["after"], r["line"]["waiting_on"]), ("lessons", "you"))
        self.assertEqual(self.waits(7, "gate"), [])
        lessons = self.waits(7, "lesson")
        self.assertEqual(sorted(w["id"] for w in lessons), sorted(self.b.lesson_ids))
        self.assertTrue(all(w["say"] == "/chopchop:factory 7" for w in lessons))
        self.assertEqual(self.home["lessons"], {"mode": "ask", "open": 2})

    def test_built_tasks_are_counted_once(self):
        built = {n: (r["tasks"]["built"], r["tasks"]["total"]) for n, r in self.rows.items() if r["tasks"]["total"]}
        self.assertEqual(built, {4: (1, 2), 5: (2, 2), 6: (2, 2), 7: (2, 2)})

    def test_the_waiting_list_order_and_no_long_dash(self):
        kinds = [w["kind"] for w in self.home["waiting"]]
        self.assertEqual(kinds, ["gate", "gate", "gate", "comment", "task", "merge", "lesson", "lesson"])
        self.assertIsNone(LONG_DASH.search(json.dumps(self.home, ensure_ascii=False)))


class Pages(Workspace):
    """What one feature's page gets."""

    def test_scope_page_has_verdicts_and_questions(self):
        f = data.feature(self.ws, 1)
        sc = f["scope"]
        self.assertEqual(sc["counts"]["unclear"], 1)
        self.assertEqual(sc["counts"]["gap"], 1)
        self.assertEqual([(q["id"], q["state"]) for q in sc["questions"]], [("Q1", "open")])
        self.assertEqual(sc["open_questions"], 1)
        f2 = data.feature(self.ws, 2)
        self.assertEqual([g["state"] for g in f2["gates"]], ["open", "missing", "missing"])
        self.assertEqual([d["key"] for d in f2["docs"]][:2], ["requirement", "scope"])

    def test_build_page_has_the_review_report(self):
        f = data.feature(self.ws, 4)
        rep = f["reviews"]["T01"]
        self.assertEqual(rep["verdict"], "fixed")
        results = {r["id"]: r["result"] for r in rep["rules"]}
        self.assertEqual(results["payments-api:R1"], "broken")
        self.assertEqual(results["all:R2"], "note")
        self.assertEqual(len(rep["base"]), 18)
        stopped = [t for t in f["tasks"] if (t["auto"] or {}).get("state") == "stopped"]
        self.assertEqual([t["id"] for t in stopped], ["T02"])
        self.assertIn("failed 3 times", stopped[0]["auto"]["why"])

    def test_a_repo_not_pushed_is_not_pushed(self):
        run = data.feature(self.ws, 4)["run"]
        self.assertEqual({k: r["pushed"] for k, r in run["repos"].items()}, {"payments-api": None, "payments-web": None})
        run = data.feature(self.ws, 6)["run"]
        self.assertTrue(all(r["pushed"] and r["pr"] for r in run["repos"].values()))

    def test_land_page_has_prs_checks_and_comments(self):
        land = data.feature(self.ws, 5)["land"]
        self.assertEqual([p["id"] for p in land["prs"]], ["payments-api#251", "payments-web#252"])
        self.assertEqual(land["counts"]["failing"], 1)
        self.assertEqual(land["counts"]["to_you"], 1)
        self.assertTrue(land["comments"][0]["to_you"])
        self.assertEqual(land["comments"][1]["verdict"], "fix")
        self.assertEqual(land["prs"][0]["checks"][0]["cause"], "RefundServiceTest needs a reason in its fixture.")

    def test_proof_page(self):
        p = data.feature(self.ws, 6)["proof"]
        self.assertEqual(p["state"], "done")
        self.assertEqual(p["tests"]["new"], 6)
        self.assertEqual(p["rules"]["checked"], 21)
        self.assertEqual(p["spec_match"]["items"][0]["result"], "partly")
        docs = [d["key"] for d in data.feature(self.ws, 6)["docs"]]
        self.assertEqual(docs[-2:], ["proof", "land"])

    def test_lessons_page(self):
        d = data.lessons(self.ws)
        self.assertTrue(d["script"])
        self.assertEqual(sorted(x["id"] for x in d["proposals"]), sorted(self.b.lesson_ids))
        self.assertEqual({x["proposal"]["lands_in"] for x in d["proposals"]}, {"rules/learned.yaml", "notes/learned.md"})
        self.assertEqual(len(data.feature(self.ws, 7)["lessons"]), 2)


class Dropped(unittest.TestCase):
    def test_a_dropped_feature_shows_where_it_stopped_and_waits_for_nobody(self):
        with tempfile.TemporaryDirectory() as tmp:
            b = factory_real.Builder(tmp)
            b.workspace()
            f = b.intake(1)
            b.triage(f)
            b.scope(f, approve="Asha")
            factory_real.run(factory_real.SKILLS / "factory" / "scripts" / "chopchop_factory.py", "--drop", "1",
                             "--why", "The team chose another way.", "--by", "Asha", "--workspace", b.ws)
            home = data.home(b.ws)
            (row,) = home["features"]
            self.assertEqual(row["stage"], "dropped")
            self.assertEqual([s["state"] for s in row["line"]["stations"]],
                             ["done", "done", "skipped", "skipped", "skipped", "skipped"])
            self.assertIsNone(row["line"]["waiting_on"])
            self.assertEqual(home["waiting"], [])


class LessonsYesNo(unittest.TestCase):
    """Yes and no from the page call the real lessons script, through the server."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.b = factory_real.build(self.tmp.name)
        self.ws = self.b.ws
        self.server = chopchop_dashboard.open_server(self.ws, 0)
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.close()
        self.tmp.cleanup()

    def post(self, lid, payload):
        req = urllib.request.Request(self.server.url + "/api/lessons/" + lid, method="POST",
                                     data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.status, json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            with e:
                return e.code, json.loads(e.read().decode())

    def test_yes_writes_the_rule_and_no_logs_why(self):
        rule_id, note_id = self.b.lesson_ids
        status, body = self.post(rule_id, {"action": "take", "by": "Asha"})
        self.assertEqual(status, 200, body)
        learned = (self.ws / "rules" / "learned.yaml").read_text(encoding="utf-8")
        self.assertIn("A refund reason is checked for empty text.", learned)
        self.assertRegex(learned, r"id: R1")
        status, body = self.post(note_id, {"action": "drop", "why": "We may add a table later.", "by": "Asha"})
        self.assertEqual(status, 200, body)
        log = layout.workspace(self.ws).lessons_log.read_text(encoding="utf-8")
        self.assertIn("We may add a table later.", log)
        self.assertIn("Asha", log)
        states = {x["id"]: x["state"] for x in factory.inbox(self.ws)}
        self.assertEqual((states[rule_id], states[note_id]), ("taken", "dropped"))
        self.assertEqual(data.home(self.ws)["lessons"]["open"], 0)
        self.assertEqual(self.post(rule_id, {"action": "take"})[0], 409)   # decided already: the script says no


if __name__ == "__main__":
    unittest.main()
