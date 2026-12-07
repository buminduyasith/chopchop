"""Triage on a new (v2) feature: verdicts, questions, the ready rule, scope.md and its gate,
a changed story, decide mode and lesson candidates."""

import contextlib
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
PLUGIN = HERE.parents[2]
sys.path.insert(0, str(HERE.parent / "scripts"))
sys.path.insert(0, str(PLUGIN / "skills" / "tasks" / "scripts"))

import chopchop_groom  # noqa: E402
import triage  # noqa: E402
from chopchoplib import events, features  # noqa: E402

SETUP = PLUGIN / "evals" / "sample-project" / "setup.py"
EV = "payments-api/src/main/java/Refunds.java:12"

NEW_CONFIG = """project:
  name: payments
  base_branch: main
repos:
  payments-api:
    path: ../payments-api
  web-app:
    path: ../web-app
lines:
  factory:
    questions: %s
learning:
  lessons: %s
"""

SCOPE = """# Scope · Refunds for card payments

## Summary

- Customers can ask for their money back for a card payment.
- They do it from their order page, within 30 days.
- Done means the customer sees the refund as pending right away.

## What you get

A customer can ask for a refund without calling support.

## What you see

A new button on the order page. After a click, the order shows the refund as pending.

## How to use it

1. Open the order.
2. Press Ask for a refund.
3. Check that the order says pending.

## In scope

%s

## Out of scope

%s

## Rules

- A refund can be asked for within 30 days of the payment (PAY-121.AC1). For example: asked on day 31, it is refused.

## What we assumed

<!-- chopchop:assumed -->
<!-- /chopchop:assumed -->

## Story by story

<!-- chopchop:verdicts -->
<!-- /chopchop:verdicts -->

## Decisions

<!-- chopchop:answers -->
<!-- /chopchop:answers -->
"""


def run(*argv, code=0, ws=None):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        got = chopchop_groom.main(list(argv) + ["--workspace", str(ws)])
    text = out.getvalue() + err.getvalue()
    assert got == code, "exit %s, wanted %s:\n%s" % (got, code, text)
    return text


def report(**extra):
    """One checker report: PAY-121 fits, PAY-122 clashes, and one gap."""
    data = {"repo": "payments-api", "size": "medium", "size_why": "Two stories and one data change.",
            "has_states": True, "has_states_why": "A refund moves from pending to done or cancelled.",
            "stories": [
                {"id": "PAY-121", "verdict": "fits", "plain": "Refunds can reuse the cancel flow.",
                 "touches": ["refund service"], "evidence": [EV]},
                {"id": "PAY-122", "verdict": "clash", "plain": "A refund cannot be cancelled today once it is sent.",
                 "touches": ["refund service"], "evidence": [EV]},
                {"id": "NEW-1", "verdict": "gap", "plain": "Refunds need a status column.", "evidence": [EV]}],
            "questions": [
                {"story": "PAY-122", "text": "Can support cancel a refund that the bank already took?",
                 "why": "The bank call cannot be undone.", "ask": "dev",
                 "options": ["No, only before it is sent", {"text": "Drop the story", "verdict": "extra"}],
                 "guess": "No, only before it is sent"}],
            "summary": ["Refunds fit the cancel pattern, with one data change."], "risks": ["No refund tests."]}
    data.update(extra)
    return data


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        out = subprocess.run([sys.executable, str(SETUP), "--to", str(Path(self.tmp.name) / "s"), "--json"],
                             capture_output=True, text=True)
        assert out.returncode == 0, out.stderr
        self.ws = Path(json.loads(out.stdout)["workspace"])
        old = next(p for p in self.ws.iterdir() if p.is_dir() and p.name.startswith("001-"))
        new = self.ws / "features" / old.name
        new.mkdir(parents=True)
        shutil.copy(str(old / "requirements" / "requirement.md"), str(new / "requirement.md"))
        shutil.rmtree(str(old))
        self.feature = features.resolve(self.ws, "")
        self.fl = self.feature.layout
        assert self.fl.is_v2, self.fl

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name, data):
        p = Path(self.tmp.name) / name
        p.write_text(json.dumps(data), encoding="utf-8")
        return str(p)

    def config(self, questions="ask", lessons="ask"):
        (self.ws / "chopchop.yaml").write_text(NEW_CONFIG % (questions, lessons), encoding="utf-8")

    def state(self):
        return json.loads(self.fl.triage_json.read_text(encoding="utf-8"))

    def verdicts(self):
        return {s["id"]: s["verdict"] for s in self.state()["stories"]}

    def research(self, code=0, **extra):
        return run("--findings", self.write("f.json", report(**extra)), ws=self.ws, code=code)

    def make_ready(self):
        self.research()
        run("--answer", "Q1", "--text", "No, only before it is sent", ws=self.ws)

    def write_scope(self, ins=None, outs="None.", extra=""):
        ins = ins or "- PAY-121 Customers ask for a refund.\n- PAY-122 Support cancels a pending refund.\n" \
                     "- GAP-1 Refunds keep a status."
        meta, _ = features.parse_front_matter(self.fl.scope.read_text(encoding="utf-8"))
        self.fl.scope.write_text(features.render_front_matter(meta) + SCOPE % (ins, outs) + extra, encoding="utf-8")

    def approved_scope(self):
        self.make_ready()
        run("--scope", ws=self.ws, code=1)
        self.write_scope()
        run("--scope", ws=self.ws)
        run("--approve", "Asha", ws=self.ws)


class Verdicts(Base):
    def test_prepare_on_a_v2_feature(self):
        d = json.loads(run("--prepare", "--json", ws=self.ws))
        self.assertEqual((d["layout"], d["mode"], d["status"], d["ready"]), (2, "locked", "researching", False))
        self.assertEqual(d["requirement"]["stories"], ["PAY-121", "PAY-122"])
        self.assertIn("groomer", d["next"])
        self.assertTrue(d["files"]["triage_json"].endswith("work/triage/triage.json"))
        self.assertEqual(d["questions_mode"], "ask")

    def test_findings_give_each_story_a_verdict_in_the_contract_shape(self):
        text = self.research()
        self.assertIn("1 fit, 1 added, 1 clash", text)
        st = self.state()
        for key in ("version", "updated", "mode", "size", "has_states", "ready", "stories", "questions", "open"):
            self.assertIn(key, st)
        self.assertEqual(self.verdicts(), {"PAY-121": "fits", "PAY-122": "clash", "GAP-1": "gap"})
        gap = [s for s in st["stories"] if s["id"] == "GAP-1"][0]
        self.assertTrue(gap["added"])
        self.assertEqual(gap["repos"], ["payments-api"])
        q = st["questions"][0]
        self.assertEqual((q["id"], q["story"], q["ask"], q["state"], q["blocking"]), ("Q1", "PAY-122", "dev", "open", True))
        self.assertEqual(q["options"], ["No, only before it is sent", "Drop the story"])
        self.assertEqual(st["open"], {"clash": 1, "unclear": 0, "dev": 1, "ba": 0})
        self.assertFalse(st["ready"])
        notes = self.fl.triage_notes.read_text(encoding="utf-8")
        self.assertIn("### PAY-122 · clash", notes)
        self.assertNotRegex(notes, "[\u2013\u2014]")
        self.assertTrue(any(e["kind"] == "scope" for e in events.read(self.feature)))

    def test_extra_needs_a_reason_and_open_mode(self):
        rep = report()
        rep["stories"][0].update(verdict="extra", reason=None)
        text = run("--findings", self.write("x.json", rep), ws=self.ws, code=2)
        self.assertIn("needs reason", text)
        self.assertIn("locked mode", text)
        run("--mode", "open", ws=self.ws)
        rep["stories"][0]["reason"] = "The order page has a refund button already."
        run("--findings", self.write("x.json", rep), ws=self.ws)
        s = [s for s in self.state()["stories"] if s["id"] == "PAY-121"][0]
        self.assertEqual((s["verdict"], s["reason"]), ("extra", "The order page has a refund button already."))

    def test_unclear_needs_a_question_and_questions_come_from_open_stories(self):
        rep = report(questions=[])
        rep["stories"][1].update(verdict="unclear", evidence=[])
        text = run("--findings", self.write("u.json", rep), ws=self.ws, code=2)
        self.assertIn("PAY-122 is unclear but has no question", text)
        rep = report()
        rep["questions"][0]["story"] = "PAY-121"
        text = run("--findings", self.write("q.json", rep), ws=self.ws, code=2)
        self.assertIn("Questions come from clash and unclear stories", text)

    def test_bad_findings_are_refused_with_plain_reasons(self):
        rep = report(size=None)
        rep["stories"][0].update(verdict="gap")
        rep["stories"][1]["evidence"] = []
        rep["stories"].append({"id": "NOPE-1", "verdict": "fits", "plain": "x", "evidence": [EV]})
        text = run("--findings", self.write("b.json", rep), ws=self.ws, code=2)
        self.assertIn("gap is only for work nobody wrote down", text)
        self.assertIn("needs evidence", text)
        self.assertIn("NOPE-1 is not in requirement.md", text)
        self.assertIn("size is missing", text)
        self.assertFalse(self.fl.triage_json.is_file())

    def test_reports_from_two_repos_are_merged(self):
        rdir = Path(self.tmp.name) / "reports"
        rdir.mkdir()
        a = report()
        b = {"repo": "web-app", "size": "large", "size_why": "Three screens.", "has_states": False,
             "has_states_why": "Pages only show data.",
             "stories": [{"id": "PAY-121", "verdict": "fits", "plain": "The order page has room for a button.",
                          "evidence": ["web-app/src/Order.tsx:5"]},
                         {"id": "NEW-1", "verdict": "gap", "plain": "The page needs a pending badge.",
                          "evidence": ["web-app/src/Order.tsx:9"]}],
             "questions": []}
        (rdir / "payments-api.json").write_text(json.dumps(a), encoding="utf-8")
        (rdir / "web-app.json").write_text(json.dumps(b), encoding="utf-8")
        run("--findings", str(rdir), ws=self.ws)
        st = self.state()
        self.assertEqual(self.verdicts(), {"PAY-121": "fits", "PAY-122": "clash", "GAP-1": "gap", "GAP-2": "gap"})
        pay121 = [s for s in st["stories"] if s["id"] == "PAY-121"][0]
        self.assertEqual(pay121["repos"], ["payments-api", "web-app"])
        self.assertEqual(len(pay121["evidence"]), 2)
        self.assertEqual((st["size"], st["has_states"]), ("large", True))


class Questions(Base):
    def test_an_answer_moves_the_story_and_the_ready_rule_holds(self):
        self.research()
        self.assertEqual(run("--scope", ws=self.ws, code=1).count("PAY-122"), 1)  # refused: not ready
        self.assertFalse(self.fl.scope.is_file())
        run("--answer", "Q1", "--text", "No, only before it is sent", ws=self.ws)
        st = self.state()
        s = [x for x in st["stories"] if x["id"] == "PAY-122"][0]
        self.assertEqual((s["verdict"], s["was"], s["moved_by"]), ("fits", "clash", ["Q1"]))
        self.assertTrue(st["ready"])
        self.assertEqual(st["open"], {"clash": 0, "unclear": 0, "dev": 0, "ba": 0})

    def test_a_real_choice_on_a_story_that_fits_is_a_question(self):
        # trial 2, row 6: "a new flag or the existing -s" became an assumption, nobody was asked
        self.make_ready()
        rep = report()
        rep["stories"] = [s for s in rep["stories"] if s["id"] == "PAY-121"]
        rep["questions"] = [{"story": "PAY-121", "text": "Should the refund window be a new setting or the order setting?",
                             "why": "Both work: the order setting exists, a new one is clearer.", "ask": "dev",
                             "options": ["A new setting", "The order setting"], "guess": "The order setting"}]
        out = run("--findings", self.write("c.json", rep), ws=self.ws, code=2)   # not a choice: refused as before
        self.assertIn("real choice", out)
        rep["questions"][0]["choice"] = True
        run("--findings", self.write("c.json", rep), ws=self.ws)
        st = self.state()
        q = [x for x in st["questions"] if x.get("choice")][0]
        self.assertEqual((q["story"], q["state"]), ("PAY-121", "open"))
        self.assertFalse(st["ready"])                         # ask mode: the person picks first
        run("--answer", q["id"], "--text", "The order setting", ws=self.ws)
        self.assertTrue(self.state()["ready"])
        rep["questions"][0]["options"] = ["Only one"]
        self.assertIn("at least two options", run("--findings", self.write("d.json", rep), ws=self.ws, code=2))

    def test_no_question_says_nothing_was_assumed_plainly(self):
        from triage import scope_blocks
        self.assertEqual(scope_blocks({"questions": [], "stories": []})["assumed"], "Nothing.")

    def test_an_option_that_cuts_the_story_makes_it_extra(self):
        self.research()
        run("--answer", "Q1", "--text", "Drop the story", ws=self.ws)
        s = [x for x in self.state()["stories"] if x["id"] == "PAY-122"][0]
        self.assertEqual((s["verdict"], s["reason"]), ("extra", "Drop the story"))
        run("--answer", "Q1", "--text", "Keep it, but only before it is sent.", "--verdict", "fits", ws=self.ws)
        self.assertEqual(self.verdicts()["PAY-122"], "fits")

    def test_ba_questions_become_a_list_and_their_answers_come_back(self):
        rep = report()
        rep["questions"].append({"story": "PAY-122", "text": "Does the customer get an email when support cancels?",
                                 "why": "The story names one email only.", "ask": "ba"})
        run("--findings", self.write("f.json", rep), ws=self.ws)
        run("--answers", self.write("a.json", [{"id": "Q1", "ask": "ba"}]), ws=self.ws)
        st = self.state()
        self.assertEqual([q["state"] for q in st["questions"]], ["to_ba", "to_ba"])
        self.assertEqual(st["open"]["ba"], 2)
        paste = run("--questions", "ba", ws=self.ws)
        self.assertIn("Ref: Q1", paste)
        self.assertIn("Ref: Q2", paste)
        self.assertIn("1. Can support cancel", paste)
        self.assertNotIn("```", paste)
        d = json.loads(run("--prepare", "--json", ws=self.ws))
        self.assertIn("--questions ba", d["next"])
        run("--answers", self.write("b.json", [{"id": "Q1", "text": "No, only before it is sent.", "by": "ba"},
                                               {"id": "Q2", "text": "Yes, one email.", "by": "ba"}]), ws=self.ws)
        st = self.state()
        self.assertTrue(st["ready"])
        self.assertEqual([q["by"] for q in st["questions"]], ["ba", "ba"])

    def test_a_new_question_opens_a_fitting_story_again(self):
        self.make_ready()
        run("--add-question", "--story", "PAY-121", "--text", "Can a customer ask twice for one order?",
            "--why", "The cancel flow allows one try.", "--ask", "ba", ws=self.ws)
        self.assertEqual(self.verdicts()["PAY-121"], "unclear")
        self.assertFalse(self.state()["ready"])
        run("--answer", "Q2", "--text", "No, once per order.", "--by", "ba", ws=self.ws)
        self.assertEqual(self.verdicts()["PAY-121"], "fits")
        self.assertTrue(self.state()["ready"])

    def test_decide_mode_asks_nobody_and_writes_the_assumption(self):
        self.config(questions="decide")
        rep = report()
        rep["questions"][0]["guess"] = None
        text = run("--findings", self.write("f.json", rep), ws=self.ws, code=2)
        self.assertIn("needs guess", text)
        text = self.research()
        self.assertIn("Assumed:  Q1", text)
        st = self.state()
        q = st["questions"][0]
        self.assertEqual((q["state"], q["by"], q["answer"]), ("assumed", "chopchop", "No, only before it is sent"))
        self.assertTrue(st["ready"])
        run("--scope", ws=self.ws, code=1)
        self.assertIn("Q1 Can support cancel a refund that the bank already took? We assume: No, only before it is sent",
                      self.fl.scope.read_text(encoding="utf-8"))
        self.assertEqual(list(self.ws.glob("lessons/inbox/*.json")), [])  # an assumption is no lesson


class SizeAndStates(Base):
    def test_size_and_has_states_are_needed_and_kept(self):
        text = self.research(code=2, size=None, has_states=None)
        self.assertIn("size is missing", text)
        self.assertIn("has_states is missing", text)
        text = self.research(code=2, size="huge")
        self.assertIn("size must be small, medium or large", text)
        self.research()
        st = self.state()
        self.assertEqual((st["size"], st["has_states"]), ("medium", True))
        self.assertIn("pending to done", st["has_states_why"])
        self.assertIn("**States that move:** yes.", self.fl.triage_notes.read_text(encoding="utf-8"))


class Scope(Base):
    def test_scope_from_template_to_approved(self):
        self.make_ready()
        text = run("--scope", ws=self.ws, code=1)
        self.assertIn("started from the template", text)
        meta = features.read_front_matter(self.fl.scope)
        for key in ("status", "approved_by", "approved_on", "changed_since_approval", "size"):
            self.assertIn(key, meta)
        self.assertEqual((meta["status"], meta["size"], meta["changed_since_approval"]), ("draft", "medium", False))
        text = run("--scope", ws=self.ws, code=1)
        self.assertIn('"## What you get" is empty', text)
        run("--approve", "Asha", ws=self.ws, code=2)
        self.write_scope(ins="- PAY-121 Customers ask for a refund.")
        text = run("--scope", ws=self.ws, code=1)
        self.assertIn("GAP-1 is gap, so it goes under In scope", text)
        self.write_scope()
        text = run("--scope", ws=self.ws)
        self.assertIn("ready for approval", text)
        body = self.fl.scope.read_text(encoding="utf-8")
        self.assertIn("| PAY-122 | In | A refund cannot be cancelled today once it is sent. Settled by Q1. |", body)
        self.assertIn("| GAP-1 | Added | Added by triage.", body)
        self.assertIn("| Q1 Can support cancel a refund that the bank already took? | No, only before it is sent "
                      "| developer |", body)
        # The scope a person reads: no long dash, and no technical words in the first part.
        self.assertNotRegex(body, "[\u2013\u2014]")
        first = features.parse_front_matter(body)[1].split("## In scope")[0]
        self.assertEqual(triage.tech_words(first), [])
        run("--approve", "Asha", ws=self.ws)
        meta = features.read_front_matter(self.fl.scope)
        self.assertEqual((meta["status"], meta["approved_by"], meta["changed_since_approval"], meta["size"]),
                         ("approved", "Asha", False, "medium"))
        self.assertTrue(meta["approved_on"])
        self.assertTrue(any(e["kind"] == "approve" and e.get("gate") == "scope" for e in events.read(self.feature)))

    def test_technical_words_in_the_first_part_are_refused(self):
        self.make_ready()
        run("--scope", ws=self.ws, code=1)
        self.write_scope()
        p = self.fl.scope
        p.write_text(p.read_text(encoding="utf-8").replace(
            "A customer can ask for a refund without calling support.",
            "A new endpoint in `RefundController` writes to the refunds table via refund_service."), encoding="utf-8")
        text = run("--scope", ws=self.ws)            # trial 2, row 1: a warning, never a block
        self.assertIn("Warning:", text)
        self.assertIn('"endpoint"', text)
        self.assertIn("RefundController", text)
        self.assertIn("ready for approval", text)
        # a word the requirement uses is the user's own word: no warning for it
        req = self.fl.requirement
        req.write_text(req.read_text(encoding="utf-8") + "\nThe endpoint must stay.\n", encoding="utf-8")
        self.assertNotIn('"endpoint"', run("--scope", ws=self.ws))

    def test_feedback_writes_the_scope_again_and_reopens_the_gate(self):
        self.approved_scope()
        text = run("--feedback", "Say that the button is only on paid orders.", "--by", "Asha", ws=self.ws)
        self.assertIn("must be approved again", text)
        meta = features.read_front_matter(self.fl.scope)
        self.assertTrue(meta["changed_since_approval"])
        text = run("--approve", "Asha", ws=self.ws, code=2)
        self.assertIn("not worked into the scope yet", text)
        d = json.loads(run("--prepare", "--json", ws=self.ws))
        self.assertIn("mode scope", d["next"])
        self.assertEqual(d["scope"]["feedback_open"], ["Say that the button is only on paid orders."])
        self.write_scope(extra="\nThe button shows only on paid orders.\n")
        text = run("--scope", ws=self.ws)
        self.assertIn("N1 worked in", text)
        run("--approve", "Asha", ws=self.ws)
        meta = features.read_front_matter(self.fl.scope)
        self.assertEqual((meta["status"], meta["version"], meta["changed_since_approval"]), ("approved", 2, False))

    def test_a_long_dash_in_an_answer_does_not_reach_the_scope(self):
        self.research()
        run("--answer", "Q1", "--text", "No \u2014 only before it is sent", ws=self.ws)
        run("--scope", ws=self.ws, code=1)
        self.write_scope()
        run("--scope", ws=self.ws)
        self.assertNotRegex(self.fl.scope.read_text(encoding="utf-8"), "[\u2013\u2014]")

    def test_an_answer_after_approval_marks_the_scope_changed(self):
        self.approved_scope()
        run("--add-question", "--story", "PAY-121", "--text", "Can a customer ask twice for one order?",
            "--why", "The cancel flow allows one try.", ws=self.ws)
        run("--answer", "Q2", "--text", "No, once per order.", ws=self.ws)
        self.assertTrue(features.read_front_matter(self.fl.scope)["changed_since_approval"])


    def test_a_recheck_that_only_relabels_stories_keeps_the_approval(self):
        # trial 1, issues 6 and 7: the scope was approved three times though its words never changed
        self.approved_scope()
        meta = features.read_front_matter(self.fl.scope)
        self.assertEqual(meta["hash_of"], "words")
        again = {"repo": "payments-api", "questions": [],
                 "stories": [{"id": "PAY-121", "verdict": "fits", "plain": "It works the same way, checked again.",
                              "evidence": [EV]}]}
        run("--findings", self.write("again.json", again), ws=self.ws)
        run("--scope", ws=self.ws)
        meta = features.read_front_matter(self.fl.scope)
        self.assertFalse(meta["changed_since_approval"])
        self.assertIn("nothing. The scope is approved", json.loads(run("--prepare", "--json", ws=self.ws))["next"])
        # a change to the scope's own words does ask again
        self.write_scope(extra="\nOnly paid orders.\n")
        run("--scope", ws=self.ws)
        self.assertTrue(features.read_front_matter(self.fl.scope)["changed_since_approval"])

    def test_an_old_approval_hash_still_reads(self):
        self.approved_scope()
        meta, body = features.parse_front_matter(self.fl.scope.read_text(encoding="utf-8"))
        meta.pop("hash_of")
        meta["hash"] = triage.body_hash(body)
        self.fl.scope.write_text(features.render_front_matter(meta) + body, encoding="utf-8")
        run("--scope", ws=self.ws)
        self.assertFalse(features.read_front_matter(self.fl.scope)["changed_since_approval"])


class Changed(Base):
    def test_a_changed_story_is_checked_again_and_reopens_the_gate(self):
        self.approved_scope()
        req = self.fl.requirement
        req.write_text(req.read_text(encoding="utf-8").replace("within 30 days", "within 14 days"), encoding="utf-8")
        d = json.loads(run("--prepare", "--json", ws=self.ws))
        self.assertEqual(d["tracker_changes"], {"added": [], "changed": ["PAY-121"], "removed": []})
        self.assertIn("--changed", d["next"])
        text = run("--changed", ws=self.ws)
        self.assertIn("Changed:  PAY-121", text)
        self.assertIn("must be approved again", text)
        st = self.state()
        s = [x for x in st["stories"] if x["id"] == "PAY-121"][0]
        self.assertEqual((s["verdict"], s["recheck"]), ("unclear", True))
        self.assertFalse(st["ready"])
        self.assertTrue(features.read_front_matter(self.fl.scope)["changed_since_approval"])
        self.assertTrue(any(e["kind"] == "intake" for e in events.read(self.feature)))
        d = json.loads(run("--prepare", "--json", ws=self.ws))
        self.assertEqual(d["recheck"], ["PAY-121"])
        self.assertIn("PAY-121", d["next"])
        again = {"repo": "payments-api", "questions": [],
                 "stories": [{"id": "PAY-121", "verdict": "fits", "plain": "14 days works the same way.",
                              "evidence": [EV]}]}
        run("--findings", self.write("again.json", again), ws=self.ws)
        st = self.state()
        self.assertTrue(st["ready"])
        self.assertEqual(self.verdicts(), {"PAY-121": "fits", "PAY-122": "fits", "GAP-1": "gap"})
        self.assertEqual(run("--changed", ws=self.ws).splitlines()[0],
                         "Changes:  none. The stories are the same as when triage checked them.")

    def test_a_removed_story_is_cut(self):
        self.research()
        req = self.fl.requirement
        text = req.read_text(encoding="utf-8")
        req.write_text(re.sub(r"(?s)## PAY-122 Support agent.*?---\n", "", text), encoding="utf-8")
        run("--changed", ws=self.ws)
        st = self.state()
        s = [x for x in st["stories"] if x["id"] == "PAY-122"][0]
        self.assertEqual((s["verdict"], s["reason"]), ("extra", "It is no longer in the tracker."))
        self.assertEqual(st["questions"], [])
        self.assertTrue(st["ready"])


class Lessons(Base):
    def test_a_persons_answer_is_a_lesson_candidate(self):
        self.research()
        run("--answer", "Q1", "--text", "No, only before it is sent", ws=self.ws)
        files = list(self.ws.glob("lessons/inbox/*.json"))
        self.assertEqual(len(files), 1)
        self.assertRegex(files[0].name, r"^\d{8}-\d{6}-001-1\.json$")
        data = json.loads(files[0].read_text(encoding="utf-8"))
        self.assertEqual((data["version"], data["signal"], data["state"], data["feature"]),
                         (1, "answered_question", "candidate", self.feature.name))
        self.assertEqual(data["id"], files[0].stem)
        self.assertEqual(data["source"]["kind"], "question")
        self.assertEqual(data["source"]["ref"], "%s:Q1" % self.feature.name)
        self.assertEqual(data["proposal"]["lands_in"], "notes/learned.md")
        self.assertEqual(data["proposal"]["repo"], "payments-api")
        self.assertIn("No, only before it is sent", data["proposal"]["text"])

    def test_no_lessons_when_learning_is_off_or_it_was_assumed(self):
        self.config(lessons="off")
        self.research()
        run("--answer", "Q1", "--text", "No, only before it is sent", ws=self.ws)
        self.assertEqual(list(self.ws.glob("lessons/inbox/*.json")), [])
        self.config(lessons="ask")
        run("--answer", "Q1", "--assume", "--text", "No.", ws=self.ws)
        self.assertEqual(list(self.ws.glob("lessons/inbox/*.json")), [])


class Intake(Base):
    def test_an_idea_on_a_v2_feature_is_open_and_logged(self):
        import triage_cli
        triage_cli.start_idea(self.feature, "Let support add a note to any order.", "Order notes")
        st = self.state()
        self.assertEqual((st["mode"], st["idea"]["title"]), ("open", "Order notes"))
        self.assertTrue(any(e["kind"] == "intake" for e in events.read(self.feature)))
        self.assertEqual(triage_cli.idea_of(self.feature)["text"], "Let support add a note to any order.")

    def test_a_changed_idea_goes_into_requirement_md(self):
        # trial 1, issue 19: the change of an idea was kept as a question, and requirement.md kept the old text
        run("--idea", "Let support add a note to any order.", "--title", "Order notes", "--name", "order-notes",
            ws=self.ws)
        idea = features.resolve(self.ws, "2")
        text = run("--changed", "2", "--text", "None should also give an empty string.", ws=self.ws)
        req = idea.layout.requirement.read_text(encoding="utf-8")
        self.assertIn("Let support add a note to any order.", req)
        self.assertIn("None should also give an empty string.", req)
        self.assertIn("IDEA-2", text)
        st = json.loads(idea.layout.triage_json.read_text())
        self.assertEqual(st["idea"]["changes"][0]["text"], "None should also give an empty string.")
        self.assertTrue(any("The idea changed" in e["text"] for e in events.read(idea)))
        # trial 2, row 12: a story change is a change asked at the scope gate in the numbers
        from chopchoplib import lessons
        self.assertEqual(lessons.numbers(self.ws, idea)["gate_changes"]["scope"], 1)
        # a tracker feature: the change belongs in the tracker
        self.assertIn("from a tracker", run("--changed", "1", "--text", "x y", ws=self.ws, code=2))

    def test_v2_only_commands_are_refused_on_a_v1_feature(self):
        v1 = self.ws / "002-PAY-200-old"
        (v1 / "requirements").mkdir(parents=True)
        shutil.copy(str(self.fl.requirement), str(v1 / "requirements" / "requirement.md"))
        text = run("--feedback", "x", "002", ws=self.ws, code=2)
        self.assertIn("new (v2) features", text)


if __name__ == "__main__":
    unittest.main()
