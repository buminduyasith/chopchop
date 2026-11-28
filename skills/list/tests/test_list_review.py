"""--reviewed and --answer: the reviewer's reply, the rounds, the ask, and the agent mark on design.md and spec.md.

The reviewer is faked: a test gives the reply on stdin. spec --build is faked with self.ready.
"""

import io
import sys
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import listreview  # noqa: E402
import test_list_steps as steps  # noqa: E402
from chopchoplib import events, features, lists, reviewed, stage  # noqa: E402

FIX = "- [fix] spec.md section 8 names cmd_export, but P2 makes export_refunds."
ASK = "- [ask] The export changes the refund report every team uses."
BY = "chopchop:reviewer"


class Review(steps.Base):
    def setUp(self):
        super().setUp()
        self.errors = ["- [fix] spec.json: P1 has no tests."]
        for target, effect in (("spec_ready", lambda ws, feature: self.ready),
                               ("build_errors", lambda ws, feature: list(self.errors))):
            patch = mock.patch.object(listreview, target, side_effect=effect)
            patch.start()
            self.addCleanup(patch.stop)

    def reviewed(self, text, n=2, by=BY, code=0):
        argv = ["--reviewed", str(n)] + (["--by", by] if by is not None else [])
        with mock.patch("sys.stdin", io.StringIO(text)):
            return steps.run(*argv, ws=self.ws, code=code)

    def answer(self, text, n=2, code=0):
        return steps.run("--answer", str(n), "--text", text, ws=self.ws, code=code)

    def round_file(self, n, round_no=1):
        return (self.feature(n).path / "work" / "list-review" / ("round-%d.md" % round_no))

    def meta(self, n, doc):
        folder = {"design.md": "design", "spec.md": "spec"}[doc]
        return features.read_front_matter(self.feature(n).path / folder / doc)

    def test_each_review_round_is_saved_apart(self):
        self.make_list("reviewing")
        self.edit(1, round=1, review_tries=1)
        self.reviewed(FIX + "\n")
        first = self.round_file(2, 1).read_text(encoding="utf-8")
        self.edit(1, step="reviewing", round=2, review_tries=1)
        self.reviewed("- [fix] The checks list is empty.\n")
        self.assertEqual(self.round_file(2, 1).read_text(encoding="utf-8"), first)
        self.assertEqual(first, FIX + "\n")
        self.assertEqual(self.round_file(2, 2).read_text(encoding="utf-8"), "- [fix] The checks list is empty.\n")

    def test_fix_findings_go_back_to_the_writer_up_to_two_rounds(self):
        self.make_list("reviewing", "queued", needs={2: [1]})
        for round_no in (1, 2):
            self.edit(1, step="reviewing", round=round_no, review_tries=1, tries=2)
            out = self.reviewed(FIX + "\n")
            self.assertIn("round %d · 1 to fix" % round_no, out)
            self.assertEqual((self.item(1)["step"], self.item(1)["tries"], self.item(1)["round"]), ("fixing", 0, round_no))
        self.edit(1, step="reviewing", round=3, review_tries=1)
        out = self.reviewed(FIX + "\n", code=1)
        self.assertIn("findings still open after 2 fix rounds", out)
        self.assertEqual((self.item(1)["step"], self.item(1)["reason"]), ("failed", "findings still open after 2 fix rounds"))
        self.assertEqual(self.item(2)["step"], "blocked")
        self.assertEqual(self.state()["status"], "stopped")
        self.assertIn("needs 002, which failed", self.item(2)["reason"])

    def test_ask_finding_stops_the_list(self):
        self.make_list("reviewing")
        self.edit(1, round=1, review_tries=1)
        out = self.reviewed(ASK + "\n", code=1)
        self.assertIn("Ask:      The export changes the refund report every team uses.", out)
        self.assertEqual(self.item(1)["step"], "asking")
        self.assertEqual(self.state()["status"], "stopped")
        self.assertEqual(self.state()["asking"], {"item": 1, "kind": "review", "why": ASK[len("- [ask] "):]})
        again = self.nxt(code=1)
        self.assertIn("Ask:      The export changes the refund report every team uses.", again)
        self.assertIn('--answer 2 --text "<the person\'s answer>"', again)

    def test_reviewed_refuses_when_the_spec_build_is_not_ready(self):
        self.make_list("reviewing")
        self.edit(1, round=1, review_tries=1, tries=2)
        self.docs(2, mark=False)
        self.ready = False
        out = self.reviewed("No findings.\n", code=1)
        self.assertIn("spec --build is not ready", out)
        for doc in ("design.md", "spec.md"):
            self.assertNotIn("reviewed_by", self.meta(2, doc))
        self.assertEqual((self.item(1)["step"], self.item(1)["tries"]), ("fixing", 0))
        self.assertEqual(self.round_file(2).read_text(encoding="utf-8"), "No findings.\n- [fix] spec.json: P1 has no tests.\n")

    def test_reviewed_writes_the_mark_on_design_and_spec(self):
        self.make_list("reviewing")
        self.edit(1, round=1, review_tries=1)
        self.docs(2, mark=False)
        out = self.reviewed("No findings.\n")
        self.assertIn("Design and spec marked reviewed by chopchop:reviewer", out)
        for doc in ("design.md", "spec.md"):
            meta = self.meta(2, doc)
            self.assertEqual(meta["reviewed_by"], BY)
            self.assertTrue(meta["reviewed_on"])
            self.assertNotIn("approved_by", meta)
        self.assertEqual(self.meta(2, "design.md")["status"], "agent-reviewed")
        self.assertEqual(self.item(1)["step"], "reviewed")
        found = [e for e in events.read(self.feature(2)) if e["kind"] == "review"]
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["by"], BY)
        for doc in (self.feature(2).path / "design" / "design.md", self.feature(2).path / "spec" / "spec.md"):
            self.assertTrue(stage.reviewed(features.read_front_matter(doc), doc))

    def test_reviewed_parses_the_reply(self):
        self.make_list("reviewing")
        self.edit(1, round=1, review_tries=1)
        self.docs(2, mark=False)
        reply = FIX + "\n" + ASK + "\nI also checked the flow.\n"
        out = self.reviewed(reply, code=1)
        self.assertIn("Review:   002 round 1 · 1 to fix, 1 to ask", out)
        self.assertIn("Ask:      The export changes the refund report every team uses.", out)
        self.assertEqual(self.item(1)["step"], "asking")
        self.assertEqual(self.state()["status"], "stopped")
        self.assertEqual(self.round_file(2).read_text(encoding="utf-8"), reply)
        self.edit(1, step="reviewing")
        self.reviewed("No findings.\n")
        self.assertEqual(self.item(1)["step"], "reviewed")
        self.assertEqual(self.meta(2, "spec.md")["reviewed_by"], BY)
        self.edit(1, step="reviewing")
        out = self.reviewed("No findings.\n", by="", code=2)
        self.assertIn("--by", out)

    def test_a_reply_with_no_finding_lines_gets_one_fresh_reviewer(self):
        self.make_list("reviewing")
        self.edit(1, round=1, review_tries=1)
        out = self.reviewed("Looks fine to me\n", code=1)
        self.assertIn("--next starts a fresh reviewer", out)
        self.assertEqual(self.item(1)["step"], "reviewing")
        self.assertIn("002-review-2.md", self.nxt())
        self.assertEqual(self.item(1)["review_tries"], 2)
        out = self.reviewed("Looks fine to me\n", code=1)
        self.assertEqual((self.item(1)["step"], self.item(1)["reason"]), ("failed", "the review reply had no finding lines"))
        self.assertIn("the review reply had no finding lines", out)

    def test_reviewed_marks_both_files_even_if_only_one_was_marked_before(self):
        self.make_list("reviewing")
        self.edit(1, round=1, review_tries=1)
        self.docs(2, mark=False)
        design = self.feature(2).path / "design" / "design.md"
        reviewed.mark(design, BY)                            # a crash between the two writes
        before = design.read_text(encoding="utf-8")
        self.assertNotIn("reviewed_by", self.meta(2, "spec.md"))
        self.reviewed("No findings.\n")
        self.assertEqual(self.meta(2, "spec.md")["reviewed_by"], BY)
        self.assertEqual(design.read_text(encoding="utf-8"), before)
        self.assertEqual(self.item(1)["step"], "reviewed")

    def test_answer_goes_to_the_fixer_or_back_to_review(self):
        self.make_list("reviewing")
        self.edit(1, round=1, review_tries=1)
        self.reviewed(FIX + "\n" + ASK + "\n", code=1)
        self.edit(1, tries=2)
        out = self.answer("Keep the old report, add a new one")
        self.assertIn("Answer:   saved for 002", out)
        self.assertEqual((self.item(1)["step"], self.item(1)["tries"]), ("fixing", 0))
        self.assertIsNone(self.state()["asking"])
        self.assertEqual(self.state()["status"], "running")
        self.assertEqual(self.round_file(2).read_text(encoding="utf-8"),
                         FIX + "\n" + ASK + "\n- [answer] Keep the old report, add a new one\n")
        self.assertIn("002-fix-1.md", self.nxt())
        self.assertIn("- [answer] Keep the old report", self.round_file(2).read_text(encoding="utf-8"))
        self.answer("go on", code=2)                               # nothing is asking now
        self.make_repos_ask()
        self.answer("go on")
        self.assertEqual((self.item(1)["step"], self.item(1)["round"], self.item(1)["review_tries"]), ("reviewing", 1, 0))
        self.assertIsNone(self.state()["asking"])
        self.assertIn("reviewing, round 1", self.nxt())
        self.assertEqual(self.item(1)["review_tries"], 1)

    def make_repos_ask(self):
        self.edit(1, step="asking", round=0, review_tries=0, tries=1)
        fl = lists.find(self.ws, 1)
        fl.state.update(status="stopped", asking={"item": 1, "kind": "repos", "why": "Feature 2 touches 4 repos."})
        fl.save()
        self.docs(2, mark=False)

    def test_answer_on_an_item_that_is_not_asking_is_refused(self):
        self.make_list("reviewing", "queued")
        before = self.state()
        out = self.answer("go on", code=2)
        self.assertIn("002 is not waiting for an answer", out)
        self.assertEqual(self.state(), before)
        out = self.answer("go on", n=9, code=2)
        self.assertIn("no item or feature 9", out)

    def test_reviewed_on_an_item_that_is_not_reviewing_is_refused(self):
        self.make_list("writing")
        before = self.state()
        out = self.reviewed("No findings.\n", code=2)
        self.assertIn("002 is writing, not reviewing", out)
        self.assertEqual(self.state(), before)

    def test_an_item_without_a_feature_folder_is_refused(self):
        self.make_list("reviewing")
        self.edit(1, feature=None)
        before = self.state()
        out = self.reviewed("No findings.\n", n=1, code=2)
        self.assertIn("Item 1 has no feature folder.", out)
        out = self.answer("go on", n=1, code=2)
        self.assertIn("Item 1 has no feature folder.", out)
        self.assertEqual(self.state(), before)


if __name__ == "__main__":
    unittest.main()
