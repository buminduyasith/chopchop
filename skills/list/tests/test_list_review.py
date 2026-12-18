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


class ReviewBase(steps.Base):
    """The fakes and helpers. No tests here, so a subclass does not run them twice."""

    def setUp(self):
        super().setUp()
        self.errors = ["- [high] spec.json: P1 has no tests."]
        for target, effect in (("spec_ready", lambda ws, feature: self.ready),
                               ("build_errors", lambda ws, feature: list(self.errors))):
            patch = mock.patch.object(listreview, target, side_effect=effect)
            patch.start()
            self.addCleanup(patch.stop)

    def reviewed(self, text, n=1, by=BY, code=0):
        argv = ["--reviewed", str(n)] + (["--by", by] if by is not None else [])
        with mock.patch("sys.stdin", io.StringIO(text)):
            return steps.run(*argv, ws=self.ws, code=code)

    def answer(self, text, n=1, code=0):
        return steps.run("--answer", str(n), "--text", text, ws=self.ws, code=code)

    def round_file(self, n, round_no=1):
        return (self.feature(n).path / "work" / "list-review" / ("round-%d.md" % round_no))

    def meta(self, n, doc):
        folder = {"design.md": "design", "spec.md": "spec"}[doc]
        return features.read_front_matter(self.feature(n).path / folder / doc)


class Review(ReviewBase):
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
        self.assertIn("1 high finding still open after 2 fix rounds", out)
        self.assertEqual((self.item(1)["step"], self.item(1)["reason"]), ("failed", "1 high finding still open after 2 fix rounds"))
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
        self.assertIn('--answer 1 --text "<the person\'s answer>"', again)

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
        self.assertEqual(self.round_file(2).read_text(encoding="utf-8"), "No findings.\n- [high] spec.json: P1 has no tests.\n")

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
        self.assertEqual(self.meta(2, "spec.md")["design_status"], "agent-reviewed")   # not the stale draft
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
        self.assertIn("Item 1 (feature 002) is not waiting for an answer", out)
        self.assertEqual(self.state(), before)
        out = self.answer("go on", n=9, code=2)
        self.assertIn("List 001 has no item 9.", out)

    def test_reviewed_on_an_item_that_is_not_reviewing_is_refused(self):
        self.make_list("writing")
        before = self.state()
        out = self.reviewed("No findings.\n", code=2)
        self.assertIn("Item 1 (feature 002) is writing, not reviewing", out)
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



HIGH = "- [high] P1 writes the reason to the wrong table."
LOW = "- [low] spec.md section 4 cites line 40, it is line 42."
LOW2 = "- [low] The manual check runs at 11:58, which leaves 2 minutes."


class Severity(ReviewBase):
    """Decision 1: high, low and ask. Only high and ask stop an item; low lines become open notes."""

    def notes(self, n=2):
        return self.feature(n).path / "work" / "list-review" / "open-notes.md"

    def test_low_findings_alone_pass_and_are_saved_as_open_notes(self):
        self.make_list("reviewing")
        self.edit(1, round=1, review_tries=1)
        self.docs(2, mark=False)
        out = self.reviewed(LOW + "\n" + LOW2 + "\n")
        self.assertIn("002 passed with 2 low notes open in 002-IDEA-2-refund-reason/work/list-review/open-notes.md", out)
        self.assertEqual(self.item(1)["step"], "reviewed")
        self.assertEqual(self.meta(2, "spec.md")["reviewed_by"], BY)
        text = self.notes().read_text(encoding="utf-8")
        self.assertIn(LOW, text)
        self.assertIn(LOW2, text)
        self.assertNotIn("[high]", text)
        nxt = self.nxt()                                          # the tasks line names the notes
        self.assertIn("tasks (try 1 of 2) · review notes still open: 002-IDEA-2-refund-reason/work/list-review/open-notes.md", nxt)
        self.assertLessEqual(len(nxt.strip().split("\n")), 4)

    def test_high_findings_go_to_the_fixer_and_low_ones_do_not(self):
        self.make_list("reviewing")
        self.edit(1, round=1, review_tries=1)
        out = self.reviewed(HIGH + "\n" + LOW + "\n- [fix] The old word still counts as high.\n")
        self.assertIn("Review:   002 round 1 · 2 to fix, 1 low", out)
        self.assertEqual(self.item(1)["step"], "fixing")
        self.assertIn("002-fix-1.md", self.nxt())
        fix = self.feature(2).path / "work" / "list-review" / "fix-1.md"
        self.assertIn(str(fix), self.brief("002-fix-1.md"))
        text = fix.read_text(encoding="utf-8")
        self.assertIn(HIGH, text)
        self.assertIn("- [high] The old word still counts as high.", text)
        self.assertNotIn("[low]", text)
        self.assertNotIn("11:58", text)

    def test_the_fixer_gets_the_ask_and_its_answer(self):
        self.make_list("reviewing")
        self.edit(1, round=1, review_tries=1)
        self.reviewed(HIGH + "\n" + LOW + "\n" + ASK + "\n", code=1)
        self.answer("Keep the old report")
        self.nxt()
        text = (self.feature(2).path / "work" / "list-review" / "fix-1.md").read_text(encoding="utf-8")
        self.assertEqual(text, HIGH + "\n" + ASK + "\n- [answer] Keep the old report\n")

    def test_low_lines_of_every_round_are_kept_once(self):
        self.make_list("reviewing")
        self.edit(1, round=1, review_tries=1)
        self.docs(2, mark=False)
        self.reviewed(HIGH + "\n" + LOW + "\n")
        self.edit(1, step="reviewing", round=2, review_tries=1)
        self.reviewed(LOW + "\n" + LOW2 + "\n")                 # the same low again counts once
        text = self.notes().read_text(encoding="utf-8")
        self.assertEqual(text.count(LOW), 1)
        self.assertIn(LOW2, text)
        self.assertNotIn(HIGH, text)                             # fixed in round 1, not open
        self.assertEqual(self.item(1)["step"], "reviewed")

    def test_no_findings_writes_no_notes(self):
        self.make_list("reviewing")
        self.edit(1, round=1, review_tries=1)
        self.docs(2, mark=False)
        out = self.reviewed("No findings.\n")
        self.assertIn("002 passed. Design and spec marked", out)
        self.assertFalse(self.notes().exists())

    def test_round_two_reviewer_checks_the_fixes_and_new_high_findings_only(self):
        self.make_list("writing")
        self.edit(1, tries=1)
        self.docs(2, mark=False)
        self.nxt()
        first = self.brief("002-review-1.md")
        self.assertIn("This is round 1: read it all.", first)
        for words in ("- [high]", "- [low]", "- [ask]", "A low finding never stops the build"):
            self.assertIn(words, first)
        self.reviewed(HIGH + "\n")
        self.nxt()                                                # the fixer
        self.nxt()                                                # ready: round 2
        second = self.brief("002-review-1.md")                 # try 1 of round 2
        self.assertIn("This is round 2.", second)
        self.assertIn("round-1.md", second)
        self.assertIn("Check only that each earlier [high] finding is fixed, and look for NEW [high] findings.", second)
        self.assertIn("Do not add new [low] findings", second)

    def test_the_brief_says_a_change_to_existing_user_content_is_always_an_ask(self):
        self.make_list("writing")
        self.edit(1, tries=1)
        self.docs(2, mark=False)
        self.nxt()
        text = self.brief("002-review-1.md")
        for words in ("Content removal is always an ask.",
                      "removes, renames or changes existing user-facing content or behaviour (text the user sees, a "
                      "screen, a setting, saved data), write `- [ask]`, never `[low]`, unless the list item itself asks "
                      "for that change in plain words.",
                      "For example: the spec swaps the greeting list"):
            self.assertIn(words, text)
        agent = (steps.PLUGIN / "agents" / "reviewer.md").read_text(encoding="utf-8")
        self.assertIn("removes,\nrenames or changes existing user-facing content or behaviour", agent)
        self.assertIn("is always `- [ask]`, never `[low]`, unless the list item itself asks for\nthat change", agent)

    def test_fail_reason_counts_the_open_findings_and_the_real_fix_rounds(self):
        self.make_list("reviewing")
        self.edit(1, round=3, review_tries=1)
        out = self.reviewed(HIGH + "\n" + LOW + "\n" + ASK + "\n", code=1)   # an ask in round 3 still asks
        self.assertIn("round 3 · 1 to fix, 1 low, 1 to ask", out)
        self.answer("Yes")
        self.edit(1, step="reviewing", round=4, review_tries=1)  # the fix after the answer was a 3rd fix round
        out = self.reviewed(HIGH + "\n- [high] Two.\n" + LOW + "\n", code=1)
        why = "2 high findings still open after 3 fix rounds"
        self.assertIn(why, out)
        self.assertEqual(self.item(1)["reason"], why)
        text = self.notes().read_text(encoding="utf-8")
        self.assertIn("The agent review failed: %s." % why, text)
        self.assertIn(HIGH, text)
        self.assertIn(LOW, text)
        self.assertIn('A person may say --accept 1 --by "<name>"', out)


class Accept(ReviewBase):
    """Decision 2: --accept N --by NAME, a person's yes to build a failed or asking item as it is."""

    def failed_review(self, *more, needs=None):
        self.make_list("reviewing", *more, needs=needs)
        self.edit(1, round=3, review_tries=1)
        self.docs(2, mark=False)
        self.reviewed(HIGH + "\n" + LOW + "\n", code=1)
        self.assertEqual(self.item(1)["step"], "failed")

    def accept(self, n=1, by="Asha", code=0):
        argv = ["--accept", str(n)] + (["--by", by] if by is not None else [])
        return steps.run(*argv, ws=self.ws, code=code)

    def test_accept_needs_a_name(self):
        self.failed_review()
        before = self.state()
        for by in (None, "", "  "):
            out = self.accept(by=by, code=2)
            self.assertIn('Who accepts it? Add --by "Name"', out)
        self.assertEqual(self.state(), before)

    def test_accept_marks_both_files_saves_the_notes_and_goes_on_to_tasks(self):
        self.failed_review("queued", "queued", needs={2: [1]})
        self.assertEqual(self.item(2)["step"], "blocked")
        out = self.accept()
        self.assertIn("Accepted: item 1, 002 Refund reason, by Asha. Design and spec marked accepted by Asha.", out)
        self.assertIn("Notes:    2 findings open in 002-IDEA-2-refund-reason/work/list-review/open-notes.md", out)
        self.assertIn("Queued:   003 Refund export", out)
        for doc in ("design.md", "spec.md"):
            meta = self.meta(2, doc)
            self.assertEqual(meta["reviewed_by"], "accepted by Asha")
            self.assertNotIn("approved_by", meta)
        notes = (self.feature(2).path / "work" / "list-review" / "open-notes.md").read_text(encoding="utf-8")
        self.assertIn("Asha accepted the design and the spec as they are", notes)
        self.assertIn(HIGH, notes)
        self.assertIn(LOW, notes)
        self.assertEqual((self.item(1)["step"], self.item(1)["reason"], self.item(1)["accepted_by"]), ("reviewed", None, "Asha"))
        self.assertEqual((self.item(2)["step"], self.item(2)["reason"]), ("queued", None))
        self.assertEqual(self.state()["status"], "running")
        logged = [e for e in events.read(self.ws / "lists" / "001-refund-extras") if "accepted as it is by Asha" in e.get("text", "")]
        self.assertEqual(len(logged), 1)
        self.assertIn("tasks (try 1 of 2)", self.nxt())         # the marks are fresh: the item goes on

    def test_accept_an_asking_item(self):
        self.make_list("reviewing")
        self.edit(1, round=1, review_tries=1)
        self.docs(2, mark=False)
        self.reviewed(HIGH + "\n" + ASK + "\n", code=1)
        self.accept()
        self.assertEqual(self.item(1)["step"], "reviewed")
        self.assertIsNone(self.state()["asking"])
        notes = (self.feature(2).path / "work" / "list-review" / "open-notes.md").read_text(encoding="utf-8")
        self.assertIn(ASK, notes)
        self.assertIn(HIGH, notes)

    def test_accept_refuses_a_build_that_failed(self):
        self.make_list("failed")
        self.edit(1, reason="T02 stopped: the tests fail", failed_at="saving")
        self.docs(2, mark=False)
        out = self.accept(code=2)
        self.assertIn("Item 1 (feature 002) failed in its build, not in its review.", out)
        self.assertIn("/chopchop:factory 2, or --drop 1", out)
        self.edit(1, failed_at=None)                             # an older list.json: the reason says it
        self.assertIn("failed in its build", self.accept(code=2))
        self.assertEqual(self.item(1)["step"], "failed")

    def test_accept_refuses_an_item_that_did_not_fail(self):
        self.make_list("writing")
        out = self.accept(code=2)
        self.assertIn("Item 1 (feature 002) is writing. --accept is only for an item that failed its review", out)

    def test_accept_refuses_when_the_spec_build_is_not_ready(self):
        self.failed_review()
        self.ready = False
        out = self.accept(code=2)
        self.assertIn("cannot be built as it is. spec --build is not ready: spec.json: P1 has no tests.", out)
        self.assertEqual(self.item(1)["step"], "failed")
        self.assertNotIn("reviewed_by", self.meta(2, "spec.md"))


if __name__ == "__main__":
    unittest.main()
