"""Land step 5: ready to merge (never merged by chopchop), and merged with lesson candidates."""

import json
import unittest

from helpers import Base, check, inline
from test_review import DECLINE, FIX, item


class FinishTest(Base):
    def no_merge_calls(self):
        self.assertFalse([c for c in self.calls() if c[:2] in (["pr", "merge"], ["pr", "close"])])

    def test_ready_when_green_approved_and_nothing_open(self):
        self.set_pr(draft=False, checks=[check("build"), check("lint", run=200)], decision="APPROVED",
                    merge_state="CLEAN")
        out = self.run_land("--start", "1")
        land = self.land()
        self.assertEqual((land["state"], land["waiting_on"]), ("ready", "you"))
        self.assertIn("A person merges", land["text"])
        self.assertIn("tell the user: ready to merge", out)
        self.assertTrue(any("Ready to merge" in e["text"] for e in self.events()))
        self.no_merge_calls()

    def test_not_ready_while_changes_are_requested_or_a_comment_is_open(self):
        self.set_pr(draft=False, checks=[check("build")], decision="CHANGES_REQUESTED")
        self.run_land("--start", "1")
        self.assertEqual(self.land()["state"], "waiting")
        self.set_pr(draft=False, checks=[check("build")], decision="APPROVED", merge_state="CLEAN",
                    threads=[inline(2001, "asha", "Why keep it?")])
        self.run_land("--refresh")
        self.assertEqual(self.land()["state"], "working")  # the comment is checked first

    def test_a_draft_is_never_ready(self):
        self.set_pr(draft=True, checks=[check("build")], decision="APPROVED", merge_state="CLEAN")
        self.run_land("--start", "1")
        self.assertEqual(self.land()["next"]["cmd"], "--ready app#12")

    def run_to_merge(self):
        self.world["logs"]["101"] = "FAIL"
        self.set_pr(draft=False, checks=[check("build", "FAILURE", run=101)],
                    threads=[inline(2001, "asha", "Reason can be empty.", path="src/refund.py"),
                             inline(2002, "lee", "This name is odd.", line=1)])
        self.run_land("--start", "1")
        # the check: fixed in code
        self.run_land("--fix-check", "app#12", "build")
        (self.repo / "src" / "refund.py").write_text("def refund(reason):\n    return reason or None\n")
        with open(self.pr()["checks"][0]["answer"], "w") as fh:
            json.dump({"cause": "A null reason broke the build.", "kind": "code"}, fh)
        self.run_land("--check-done", "app#12", "build")
        # the comments: one fix, one decline
        self.run_land("--pack")
        path = self.root / "triage.json"
        path.write_text(json.dumps({"items": {"app#12:r2001": item("fix", FIX, "G1", fix="Refuse an empty reason."),
                                              "app#12:r2002": item("decline", DECLINE)},
                                    "groups": [{"id": "G1", "title": "Empty reason"}]}))
        self.run_land("--triage", str(path))
        self.run_land("--fix-group", "G1")
        (self.repo / "src" / "refund.py").write_text("def refund(reason):\n    assert reason\n    return reason\n")
        self.run_land("--commit-group", "G1", "--message", "fix: refuse an empty reason")
        self.run_land("--post")
        self.set_pr(draft=False, state="MERGED", checks=[check("build", run=102)], decision="APPROVED")
        return self.run_land("--refresh")

    def test_merged_writes_lesson_candidates_and_finishes_the_tasks(self):
        out = self.run_to_merge()
        land = self.land()
        self.assertEqual((land["state"], land["prs"][0]["state"]), ("merged", "merged"))
        self.assertIn("/chopchop:factory 1 sorts the lessons", out)
        self.assertIn("refreshes the system map", out)
        self.assertNotIn("/chopchop:learn", out)  # trial 2, row 11: never a hidden skill to type
        inbox = self.ws / "lessons" / "inbox"
        found = [json.loads(f.read_text()) for f in sorted(inbox.glob("*.json"))]
        self.assertEqual(sorted(x["signal"] for x in found), ["ci_after_local", "decline_accepted", "review_fix"])
        fix = next(x for x in found if x["signal"] == "review_fix")
        self.assertEqual(fix["proposal"]["lands_in"], "rules/learned.yaml")
        self.assertEqual(fix["proposal"]["for"], "src/**")
        self.assertEqual(fix["feature"], "001-PAY-120-refund-reason")
        self.assertRegex(fix["id"], r"^\d{8}-\d{6}-001-\d$")
        self.assertEqual(fix["state"], "candidate")
        task = (self.fpath / "tasks" / "T01-reason.md").read_text()
        self.assertIn("status: \"done\"", task)
        kinds = [e["kind"] for e in self.events()]
        for kind in ("land", "check", "comment", "reply", "merge", "lesson"):
            self.assertIn(kind, kinds)
        self.no_merge_calls()
        # a second look writes nothing twice
        self.run_land("--refresh")
        self.assertEqual(len(list(inbox.glob("*.json"))), 3)

    def test_lessons_off_writes_nothing(self):
        cfg = (self.ws / "chopchop.yaml").read_text() + "learning:\n  lessons: off\n"
        (self.ws / "chopchop.yaml").write_text(cfg)
        self.run_to_merge()
        self.assertEqual(self.land()["state"], "merged")
        self.assertFalse((self.ws / "lessons" / "inbox").exists())

    def test_closed_without_merge_stops(self):
        self.run_land("--start", "1")
        self.set_pr(state="CLOSED")
        self.run_land("--refresh")
        self.assertEqual((self.land()["state"], self.land()["waiting_on"]), ("stopped", "you"))


if __name__ == "__main__":
    unittest.main()
