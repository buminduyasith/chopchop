import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))

import chopchop_lessons  # noqa: E402
from chopchoplib import config as configlib  # noqa: E402
from chopchoplib import events, lessons, layout  # noqa: E402

CONFIG = """project:
  name: payments
  base_branch: dev
repos:
  payments-api:
    path: ../payments-api
learning:
  lessons: %s
"""

FEATURE = "001-PAY-120-refund-reason"


class Base(unittest.TestCase):
    mode = "ask"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "payments-api").mkdir()
        self.ws = self.root / "_chopchop"
        self.ws.mkdir()
        self.set_mode(self.mode)
        self.feature = self.make_feature(FEATURE)
        self.w = layout.workspace(self.ws)

    def tearDown(self):
        self.tmp.cleanup()

    def set_mode(self, mode):
        (self.ws / "chopchop.yaml").write_text(CONFIG % mode)

    def cfg(self):
        return configlib.load(self.ws, strict=False)

    def make_feature(self, name, v1=False):
        if v1:
            d = self.ws / name
            (d / "requirements").mkdir(parents=True)
            (d / "requirements" / "requirement.md").write_text("---\ntitle: x\n---\n# x\n")
        else:
            d = self.ws / "features" / name
            d.mkdir(parents=True)
            (d / "requirement.md").write_text("---\ntitle: x\n---\n# x\n")
        return d

    def candidate(self, signal="review_fix", lands_in=lessons.RULES, feature=None, **prop):
        p = {"lands_in": lands_in, "repo": "payments-api"}
        if lands_in == lessons.RULES:
            p.update({"for": "src/**/refund/**", "rule": "A refund reason is checked for empty text."})
        else:
            p.update({"text": "Refunds are stored in cents."})
        p.update(prop)
        return lessons.write_candidate(self.ws, feature or self.feature, signal,
                                       {"kind": "comment", "ref": "payments-api#212:r2001", "url": "https://x/1",
                                        "text": "Reason can be empty."}, p)

    def cli(self, *argv, code=0):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            got = chopchop_lessons.main(list(argv) + ["--workspace", str(self.ws)])
        self.assertEqual(got, code, "exit %s\nstdout:\n%s\nstderr:\n%s" % (got, out.getvalue(), err.getvalue()))
        return out.getvalue() + err.getvalue()

    def retro(self, proposals, dropped=None, feature="1", code=0):
        path = self.root / "proposals.json"
        path.write_text(json.dumps({"version": 1, "proposals": proposals, "dropped": dropped or []}))
        return self.cli("--retro", feature, "--write", str(path), code=code)

    def propose(self, item, **over):
        p = dict(item["proposal"], candidates=[item["id"]], evidence=["payments-api/src/refund/RefundService.java:42"],
                 why="A lead asked for it.")
        p.update(over)
        return p

    def lesson_events(self, folder=None):
        return [e for e in events.read(folder or self.feature) if e["kind"] == "lesson"]


# --------------------------------------------------------------------------- candidates


class CandidateTest(Base):
    def test_candidate_written(self):
        item = self.candidate()
        self.assertRegex(item["id"], r"^\d{8}-\d{6}-001-1$")
        path = self.w.lessons_inbox / ("%s.json" % item["id"])
        data = json.loads(path.read_text())
        self.assertEqual(data["state"], "candidate")
        self.assertEqual(data["feature"], FEATURE)
        self.assertEqual(data["signal"], "review_fix")
        self.assertEqual(data["source"]["ref"], "payments-api#212:r2001")
        self.assertEqual(data["proposal"]["lands_in"], "rules/learned.yaml")
        for key in ("version", "created", "why", "decided_by", "decided"):
            self.assertIn(key, data)
        self.assertTrue(self.lesson_events())

    def test_second_candidate_same_second_gets_next_number(self):
        a = lessons.write_candidate(self.ws, self.feature, "review_fix", {"kind": "comment"},
                                    {"lands_in": lessons.LEARNED, "text": "x"}, when="2026-12-03T12:05:00")
        b = lessons.write_candidate(self.ws, self.feature, "review_fix", {"kind": "comment"},
                                    {"lands_in": lessons.LEARNED, "text": "y"}, when="2026-12-03T12:05:00")
        self.assertEqual(a["id"], "20261203-120500-001-1")
        self.assertEqual(b["id"], "20261203-120500-001-2")

    def test_skipped_when_off(self):
        self.set_mode("off")
        self.assertIsNone(self.candidate())
        self.assertFalse(self.w.lessons_inbox.exists())

    def test_cfg_passed_in_wins(self):
        self.set_mode("ask")

        class Off:
            def lessons(self):
                return "off"
        self.assertIsNone(lessons.write_candidate(self.ws, self.feature, "review_fix", {"kind": "c"},
                                                  {"lands_in": lessons.LEARNED, "text": "x"}, cfg=Off()))

    def test_no_config_means_ask(self):
        (self.ws / "chopchop.yaml").unlink()
        self.assertEqual(lessons.mode(self.ws), "ask")
        self.assertIsNotNone(self.candidate())

    def test_bad_candidate_refused(self):
        with self.assertRaises(lessons.LessonError):
            lessons.write_candidate(self.ws, self.feature, "vibes", {"kind": "comment"}, {"lands_in": lessons.RULES})
        with self.assertRaises(lessons.LessonError):
            lessons.write_candidate(self.ws, self.feature, "review_fix", {"kind": "comment"}, {"lands_in": "README.md"})

    def test_feature_by_name_and_v1(self):
        v1 = self.make_feature("002-PAY-130-old", v1=True)
        item = lessons.write_candidate(self.ws, "002-PAY-130-old", "answered_question", {"kind": "question", "ref": "Q1"},
                                       {"lands_in": lessons.LEARNED, "text": "Support reads refunds."})
        self.assertEqual(item["feature"], "002-PAY-130-old")
        self.assertIn("-002-", item["id"])
        self.assertTrue(self.lesson_events(v1))

    def test_add_from_cli(self):
        path = self.root / "c.json"
        path.write_text(json.dumps({"feature": "1", "signal": "gate_change", "source": {"kind": "gate", "ref": "design"},
                                    "proposal": {"lands_in": lessons.LEARNED, "text": "Designs name the table."}}))
        out = self.cli("--add", str(path))
        self.assertIn("Candidate:", out)
        self.assertEqual(len(lessons.read_inbox(self.ws, feature=FEATURE)), 1)


# --------------------------------------------------------------------------- retro


class RetroTest(Base):
    def test_pack_lists_candidates_with_sources(self):
        a = self.candidate()
        b = self.candidate(signal="decline_accepted", lands_in=lessons.LEARNED)
        out = self.cli("--retro", "1")
        self.assertIn("Pack:", out)
        pack = (layout.feature(self.feature).work / "retro" / "pack.md").read_text()
        for item in (a, b):
            self.assertIn(item["id"], pack)
        self.assertIn("payments-api#212:r2001", pack)
        self.assertIn("Reason can be empty.", pack)
        self.assertIn("proposals.json", pack)
        self.assertIn("payments-api", pack)  # the repos
        self.assertIn("--retro 1 --write", out)

    def test_pack_with_no_candidates(self):
        self.assertIn("no lesson candidates", self.cli("--retro", "1"))

    def test_proposals_marked_and_duplicates_dropped(self):
        a, b, c = self.candidate(), self.candidate(), self.candidate(lands_in=lessons.LEARNED)
        out = self.retro([self.propose(a, candidates=[a["id"], b["id"]])],
                         dropped=[{"candidate": c["id"], "why": "Already in notes."}])
        self.assertIn("1 proposal(s), 2 dropped", out)
        self.assertEqual(lessons.find(self.ws, a["id"])["state"], "proposed")
        self.assertEqual(lessons.find(self.ws, a["id"])["merged"], [b["id"]])
        self.assertEqual(lessons.find(self.ws, b["id"])["state"], "dropped")
        self.assertIn(a["id"], lessons.find(self.ws, b["id"])["why"])
        self.assertEqual(lessons.find(self.ws, c["id"])["why"], "Already in notes.")
        self.assertEqual([i["id"] for i in lessons.open_proposals(self.ws, FEATURE)], [a["id"]])
        self.assertIn("ask yes or no", out)

    def test_a_merged_lesson_names_every_source(self):
        # trial 1, issue 17: a note made from the CI fix said only "gate change, gate scope scope.md"
        a = self.candidate(lands_in=lessons.LEARNED, signal="gate_change")
        b = lessons.write_candidate(self.ws, self.feature, "ci_after_local",
                                    {"kind": "check", "ref": "humanize#1:changelog", "url": None, "text": "No (#N)."},
                                    {"lands_in": lessons.LEARNED, "repo": "payments-api", "text": "x"})
        self.retro([self.propose(a, candidates=[a["id"], b["id"]], text="The CHANGES line ends with (#N).",
                                 lands_in=lessons.LEARNED, rule=None, **{"for": None})])
        self.cli("--take", a["id"], "--by", "Asha")
        text = layout.workspace(self.ws).learned_notes.read_text()
        self.assertIn("also check humanize#1:changelog", text)

    def test_bad_shape_refused_and_nothing_changes(self):
        a, b = self.candidate(), self.candidate()
        cases = [
            [self.propose(a, rule="Write better code.", candidates=[a["id"], b["id"]])],  # vague
            [self.propose(a, candidates=[a["id"], b["id"]], **{"for": ""})],  # no files
            [self.propose(a, candidates=[a["id"], b["id"]], rule="Check the reason. Check the amount.")],  # two rules
            [self.propose(a, candidates=[a["id"], b["id"]], evidence=[])],  # not checked against the code
            [self.propose(a, candidates=[a["id"], b["id"]], lands_in="docs/team.md")],  # wrong place
            [self.propose(a, candidates=[a["id"], b["id"]], lands_in="notes/system-map.md", text="x")],  # not a repo
            [self.propose(a)],  # b is missing
            [self.propose(a, candidates=[a["id"], b["id"], "20990101-000000-001-9"])],  # unknown id
            [self.propose(a, candidates=[a["id"], b["id"]]), self.propose(a)],  # a used twice
            [self.propose(a, candidates=[a["id"], b["id"]], lands_in=lessons.LEARNED, rule=None, text="")],  # no text
        ]
        for proposals in cases:
            out = self.retro(proposals, code=2)
            self.assertIn("refused", out)
        self.assertEqual({i["state"] for i in lessons.read_inbox(self.ws)}, {"candidate"})

    def test_off_mode_does_nothing(self):
        self.candidate()
        self.set_mode("off")
        self.assertIn("Lessons are off", self.cli("--retro", "1"))


# --------------------------------------------------------------------------- deciding


class DecideTest(Base):
    def proposed(self, lands_in=lessons.RULES, **over):
        item = self.candidate(lands_in=lands_in)
        self.retro([self.propose(item, **over)])
        return item["id"]

    def test_take_rule_writes_learned_yaml(self):
        lid = self.proposed()
        out = self.cli("--take", lid, "--by", "Asha", "--why", "We keep missing it.")
        self.assertIn("learned:R1", out)
        rules = lessons.learned_rules(self.ws)
        self.assertEqual(len(rules), 1)
        r = rules[0]
        self.assertEqual((r["id"], r["repo"], r["for"]), ("learned:R1", "payments-api", "src/**/refund/**"))
        self.assertEqual(r["rule"], "A refund reason is checked for empty text.")
        self.assertIn(FEATURE, r["from"])
        self.assertIn("payments-api#212:r2001", r["from"])
        item = lessons.find(self.ws, lid)
        self.assertEqual((item["state"], item["decided_by"]), ("taken", "Asha"))
        self.assertEqual(item["written"]["rule_id"], "learned:R1")
        # a second rule gets the next id, and the file stays readable YAML
        lid2 = self.proposed(rule="A refund amount is more than zero.")
        lessons.take(self.ws, lid2, by="Asha")
        self.assertEqual([r["id"] for r in lessons.learned_rules(self.ws)], ["learned:R1", "learned:R2"])

    def test_take_rule_into_existing_file_keeps_it(self):
        self.w.rules_dir.mkdir()
        self.w.rules_learned.write_text("# my comment\nrules:\n  - for: \"**/*.sql\"\n    rule: Migrations run twice.\n"
                                        "    from: me\n")
        lid = self.proposed()
        out = lessons.take(self.ws, lid)
        self.assertEqual(out["rule_id"], "learned:R2")
        text = self.w.rules_learned.read_text()
        self.assertTrue(text.startswith("# my comment"))
        self.assertEqual(len(lessons.learned_rules(self.ws)), 2)

    def test_take_learned_note(self):
        lid = self.proposed(lands_in=lessons.LEARNED, rule=None, text="Refunds are stored in cents.", repo=None)
        lessons.take(self.ws, lid, by="Asha")
        text = self.w.learned_notes.read_text()
        self.assertIn("# Learned", text)
        self.assertIn("- Refunds are stored in cents. (from: %s" % FEATURE, text)

    def test_take_repo_note(self):
        self.w.notes_dir.mkdir()
        self.w.repo_notes("payments-api").write_text("# payments-api\n\n## Tests\n\nRun gradle.\n")
        lid = self.proposed(lands_in="notes/payments-api.md", rule=None, text="Tests use the FakeClock.")
        lessons.take(self.ws, lid)
        text = self.w.repo_notes("payments-api").read_text()
        self.assertTrue(text.startswith("# payments-api\n\n## Tests"))
        self.assertIn("## Learned", text)
        self.assertIn("- Tests use the FakeClock.", text)
        # a second note goes in the same part
        lid2 = self.proposed(lands_in="notes/payments-api.md", rule=None, text="Ids are UUIDs.")
        lessons.take(self.ws, lid2)
        text = self.w.repo_notes("payments-api").read_text()
        self.assertEqual(text.count("## Learned"), 1)
        self.assertLess(text.index("FakeClock"), text.index("UUIDs"))

    def test_take_repo_note_v1_place(self):
        (self.ws / "repos").mkdir()
        (self.ws / "repos" / "payments-api.md").write_text("# old notes\n")
        lid = self.proposed(lands_in="notes/payments-api.md", rule=None, text="Ids are UUIDs.")
        out = lessons.take(self.ws, lid)
        self.assertTrue(out["written"].endswith("repos/payments-api.md"))
        self.assertIn("Ids are UUIDs.", (self.ws / "repos" / "payments-api.md").read_text())

    def test_take_config_and_team_docs_never_written(self):
        for where in ("config", "team_docs"):
            lid = self.proposed(lands_in=where, rule=None, text="Add `lint: npm run lint` to checks.")
            before = sorted(p.name for p in self.ws.rglob("*") if p.is_file() and "lessons" not in p.parts)
            out = self.cli("--take", lid)
            self.assertIn("not written", out)
            self.assertIn("never edits", out)
            after = sorted(p.name for p in self.ws.rglob("*") if p.is_file() and "lessons" not in p.parts)
            self.assertEqual(before, after)
            self.assertEqual(lessons.find(self.ws, lid)["state"], "taken")

    def test_drop_needs_why_and_is_logged(self):
        lid = self.proposed()
        self.cli("--drop", lid, code=2)
        self.cli("--drop", lid[-5:], "--why", "Too narrow.", "--by", "Asha")
        item = lessons.find(self.ws, lid)
        self.assertEqual((item["state"], item["why"]), ("dropped", "Too narrow."))
        self.assertFalse(self.w.rules_learned.exists())
        self.assertIn("Too narrow.", self.w.lessons_log.read_text())

    def test_drop_for_each_landing_place(self):
        for where in (lessons.RULES, lessons.LEARNED, "notes/payments-api.md", "config", "team_docs"):
            over = {} if where == lessons.RULES else {"rule": None, "text": "A fact."}
            lid = self.proposed(lands_in=where, **over)
            lessons.drop(self.ws, lid, "No.", by="Asha")
            self.assertEqual(lessons.find(self.ws, lid)["state"], "dropped")
        self.assertFalse(self.w.rules_learned.exists())
        self.assertFalse(self.w.learned_notes.exists())

    def test_take_only_proposed(self):
        lid = self.proposed()
        item = self.candidate()
        with self.assertRaises(lessons.LessonError):
            lessons.take(self.ws, item["id"])
        lessons.take(self.ws, lid)
        with self.assertRaises(lessons.LessonError):
            lessons.take(self.ws, lid)

    def test_log_newest_first(self):
        a = self.proposed()
        b = self.proposed(rule="A refund amount is more than zero.")
        lessons.take(self.ws, a, by="Asha", why="older-yes")
        lessons.drop(self.ws, b, "newer-no", by="Ben")
        text = self.w.lessons_log.read_text()
        self.assertTrue(text.startswith("# Lessons log"))
        self.assertLess(text.index("newer-no"), text.index("older-yes"))
        rows = lessons.read_log(self.ws)
        self.assertIn("dropped", rows[0])
        self.assertIn("taken", rows[1])
        self.assertIn("by Ben", rows[0])
        self.assertIn("learned:R1", rows[1])
        self.assertIn("Log:", self.cli("--log"))

    def test_show_lists_proposals(self):
        lid = self.proposed()
        out = self.cli("1")
        self.assertIn(lid, out)
        self.assertIn("1 proposal(s)", out)
        self.assertIn("--take ID", out)
        events_text = " ".join(e["text"] for e in self.lesson_events())
        self.assertIn("Retro", events_text)


class AutoTest(Base):
    mode = "auto"

    def test_retro_takes_at_once(self):
        a = self.candidate()
        b = self.candidate(lands_in="config", rule=None, text="Run lint locally before push.")
        out = self.retro([self.propose(a), self.propose(b, rule=None, evidence=[])])
        self.assertIn("Taken:    2 at once", out)
        self.assertIn("Suggest to the user", out)
        self.assertEqual(lessons.find(self.ws, a["id"])["state"], "taken")
        self.assertEqual(lessons.find(self.ws, a["id"])["decided_by"], "auto")
        self.assertEqual(len(lessons.learned_rules(self.ws)), 1)
        self.assertEqual(lessons.open_proposals(self.ws), [])
        self.assertIn("by auto", self.w.lessons_log.read_text())


# --------------------------------------------------------------------------- forgetting


def report(task, rules=(), findings=()):
    return {"version": 1, "task": task, "repo": "payments-api", "rounds": 1, "verdict": "clean",
            "rules": list(rules), "base": [], "findings": list(findings), "notes": []}


class StaleTest(Base):
    def setUp(self):
        super().setUp()
        self.w.rules_dir.mkdir()
        self.w.rules_learned.write_text(
            "rules:\n"
            "  - id: R1\n    for: \"src/**/refund/**\"\n    rule: Reasons are checked.\n    from: \"000-OLD, x\"\n"
            "  - id: R2\n    for: \"**/*.sql\"\n    rule: Migrations can run twice.\n    from: \"000-OLD, y\"\n")

    def add_features(self, n, start=2, matched=("learned:R1",), findings=()):
        for i in range(start, start + n):
            d = self.make_feature("%03d-PAY-%d-f" % (i, i))
            fl = layout.feature(d)
            fl.reviews_dir.mkdir(parents=True)
            rules = [{"id": rid, "level": "must", "files": ["src/a/refund/A.java"], "result": "pass", "findings": []}
                     for rid in matched]
            rules.append({"id": "learned:R2", "level": "must", "files": [], "result": "pass", "findings": []})
            (fl.reviews_dir / "T01.json").write_text(json.dumps(report("T01", rules, findings)))

    def test_no_match_in_ten_features(self):
        self.add_features(10)
        stale = lessons.stale_rules(self.ws)
        self.assertEqual([s["rule"]["id"] for s in stale], ["learned:R2"])
        out = self.cli("--stale")
        self.assertIn("1 learned rule(s) put up for removal", out)
        props = lessons.open_proposals(self.ws)
        self.assertEqual(len(props), 1)
        self.assertTrue(props[0]["proposal"]["remove"])
        self.assertEqual(props[0]["signal"], "stale_rule")
        # running it again does not add a second proposal
        self.assertIn("0 learned rule(s)", self.cli("--stale"))
        # yes removes the rule, R1 keeps its id
        lessons.take(self.ws, props[0]["id"], by="Asha")
        self.assertEqual([r["id"] for r in lessons.learned_rules(self.ws)], ["learned:R1"])
        self.assertIn("learned:R2", self.w.lessons_log.read_text())
        # a new rule never gets the removed id
        item = self.candidate()
        self.retro([self.propose(item)], feature="1")
        self.assertEqual(lessons.take(self.ws, item["id"])["rule_id"], "learned:R3")

    def test_fewer_than_ten_features_keeps_rules(self):
        self.add_features(9)
        self.assertEqual(lessons.stale_rules(self.ws), [])

    def test_young_rule_is_kept(self):
        self.add_features(10)
        text = self.w.rules_learned.read_text().replace("000-OLD, y", "005-PAY-5-f, y")
        self.w.rules_learned.write_text(text)
        self.assertEqual(lessons.stale_rules(self.ws), [])

    def test_declined_findings(self):
        parked = [{"id": "F%d" % n, "rule": "learned:R1", "group": "park", "state": "parked", "file": "a", "line": 1,
                   "text": "x"} for n in (1, 2)]
        self.add_features(2, findings=parked)
        stale = lessons.stale_rules(self.ws)
        self.assertEqual([s["rule"]["id"] for s in stale], ["learned:R1"])
        self.assertIn("declined", stale[0]["why"])

    def test_drop_keeps_rule(self):
        self.add_features(10)
        lessons.propose_stale(self.ws)
        lid = lessons.open_proposals(self.ws)[0]["id"]
        lessons.drop(self.ws, lid, "We still want it.")
        self.assertEqual(len(lessons.learned_rules(self.ws)), 2)

    def test_auto_removes_at_once(self):
        self.set_mode("auto")
        self.add_features(10)
        lessons.propose_stale(self.ws)
        self.assertEqual([r["id"] for r in lessons.learned_rules(self.ws)], ["learned:R1"])

    def test_off_does_nothing(self):
        self.set_mode("off")
        self.add_features(10)
        self.assertEqual(lessons.propose_stale(self.ws), [])


# --------------------------------------------------------------------------- numbers


def write_events(folder, rows):
    work = Path(folder) / "work"
    work.mkdir(parents=True, exist_ok=True)
    with open(str(work / "events.jsonl"), "w") as fh:
        for r in rows:
            fh.write(json.dumps(r) + "\n")


class NumbersTest(Base):
    def full(self, folder):
        fl = layout.feature(folder)
        write_events(folder, [
            {"ts": "2026-12-03T09:00:00", "kind": "intake", "text": "Copied PAY-120."},
            {"ts": "2026-12-03T09:30:00", "kind": "design", "text": "Asha asked for changes to the design."},
            {"ts": "2026-12-03T10:00:00", "kind": "spec", "text": "Ben asked for changes to the spec.", "gate": "spec"},
            {"ts": "2026-12-03T10:10:00", "kind": "approve", "text": "Design approved, no changes needed."},
            {"ts": "2026-12-03T15:30:00", "kind": "land", "text": "Ready to merge.", "state": "ready"},
        ])
        fl.triage_json.parent.mkdir(parents=True, exist_ok=True)
        fl.triage_json.write_text(json.dumps({"version": 1, "questions": [{"id": "Q%d" % n} for n in range(4)]}))
        fl.reviews_dir.mkdir(parents=True, exist_ok=True)
        for tid, rounds in (("T01", 1), ("T02", 3)):
            (fl.reviews_dir / ("%s.json" % tid)).write_text(json.dumps(dict(report(tid), rounds=rounds)))
        fl.auto.write_text(json.dumps({"started": "2026-12-03T11:00:00",
                                       "tasks": {"T02": {"round": 1}, "T03": {"round": 2}, "T04": {"round": 0}}}))
        fl.land_json.write_text(json.dumps({
            "version": 1, "state": "ready", "updated": "2026-12-03T16:00:00",
            "prs": [{"id": "a#1", "checks": [{"name": "build", "state": "pass", "tries": 1},
                                             {"name": "lint", "state": "flaky", "tries": 0},
                                             {"name": "e2e", "state": "fail", "tries": 0}]},
                    {"id": "b#2", "checks": [{"name": "build", "state": "pass", "tries": 0}]}],
            "comments": [{"verdict": "fix"}, {"verdict": "part"}, {"verdict": "decline"}, {"verdict": "none"}]}))

    def test_full_sources(self):
        self.full(self.feature)
        out = self.cli("--numbers", "1")
        self.assertIn("Saved:", out)
        n = json.loads(layout.feature(self.feature).numbers.read_text())
        self.assertEqual(n["feature"], FEATURE)
        self.assertEqual((n["started"], n["ready"], n["hours_to_ready"]),
                         ("2026-12-03T09:00:00", "2026-12-03T15:30:00", 6.5))
        self.assertEqual(n["questions_asked"], 4)
        self.assertEqual(n["review_comments"], {"total": 4, "real": 2, "prs": 2, "per_pr": 2.0})
        # T01 0, T02 2 (report wins over auto.json), T03 1 (auto.json); T04 never reviewed
        self.assertEqual(n["fix_rounds"], {"tasks": 3, "total": 3, "per_task": 1.0})
        self.assertEqual(n["ci_failed_after_local"], 2)
        self.assertEqual(n["gate_changes"], {"scope": 0, "design": 1, "spec": 1})
        self.assertTrue(self.lesson_events())

    def test_trial_numbers_a_red_check_and_a_scope_note(self):
        # trial 1, issue 15: "CI failures after local checks passed: 0" and "Changes asked at gates: 0" were wrong
        write_events(self.feature, [
            {"ts": "2026-12-03T09:00:00", "kind": "intake", "text": "Copied IDEA-1."},
            {"ts": "2026-12-03T09:10:00", "kind": "scope", "text": "Change asked at the scope gate: leave out the README",
             "gate": "scope", "change": True, "note": "leave out the README"},
            {"ts": "2026-12-03T09:10:01", "kind": "scope", "text": "Notes on the scope (N1): leave out the README",
             "gate": "scope", "change": True, "note": "leave out the README"},
            {"ts": "2026-12-03T09:20:00", "kind": "scope", "text": "Change asked at the scope gate: keep the CHANGES line"}])
        fl = layout.feature(self.feature)
        fl.land_json.write_text(json.dumps({"state": "merged", "updated": "2026-12-03T12:00:00", "comments": [],
                                            "prs": [{"id": "h#1", "checks": [
                                                {"name": "changelog", "state": "pass", "tries": 0, "fails": 1},
                                                {"name": "test", "state": "pass", "tries": 0}]}]}))
        n = lessons.numbers(self.ws, self.feature)
        self.assertEqual(n["ci_failed_after_local"], 1)
        self.assertEqual(n["gate_changes"], {"scope": 2, "design": 0, "spec": 0})

    def test_missing_sources_give_null(self):
        n = lessons.numbers(self.ws, self.feature)
        for key in ("started", "ready", "hours_to_ready", "questions_asked", "review_comments", "fix_rounds",
                    "ci_failed_after_local", "gate_changes"):
            self.assertIsNone(n[key], key)
        self.assertEqual(n["version"], 1)

    def test_broken_files_give_null(self):
        fl = layout.feature(self.feature)
        fl.work.mkdir(parents=True)
        fl.land_json.write_text("{not json")
        fl.auto.write_text("[]")
        n = lessons.numbers(self.ws, self.feature)
        self.assertIsNone(n["review_comments"])
        self.assertIsNone(n["fix_rounds"])

    def test_ready_from_land_json_when_no_event(self):
        write_events(self.feature, [{"ts": "2026-12-03T09:00:00", "kind": "intake", "text": "x"}])
        fl = layout.feature(self.feature)
        fl.land_json.write_text(json.dumps({"state": "merged", "updated": "2026-12-03T12:00:00", "prs": [], "comments": []}))
        n = lessons.numbers(self.ws, self.feature)
        self.assertEqual(n["hours_to_ready"], 3.0)
        self.assertEqual(n["review_comments"], {"total": 0, "real": 0, "prs": 0, "per_pr": None})
        self.assertEqual(n["ci_failed_after_local"], 0)

    def test_v1_feature(self):
        old = self.make_feature("002-PAY-130-old", v1=True)
        fl = layout.feature(old)
        self.assertFalse(fl.is_v2)
        fl.triage_json.parent.mkdir(parents=True)
        fl.triage_json.write_text(json.dumps({"questions": [{"id": "Q1"}], "stories": []}))
        n = lessons.write_numbers(self.ws, old)
        self.assertEqual(n["questions_asked"], 1)
        self.assertTrue(fl.numbers.is_file())

    def test_trend(self):
        self.full(self.feature)
        lessons.write_numbers(self.ws, self.feature)
        other = self.make_feature("002-PAY-130-next")
        write_events(other, [{"ts": "2026-12-05T09:00:00", "kind": "intake", "text": "x"},
                             {"ts": "2026-12-05T11:00:00", "kind": "land", "text": "Ready.", "state": "ready"}])
        layout.feature(other).land_json.write_text(json.dumps({"state": "ready", "prs": [{"id": "a#3", "checks": []}],
                                                               "comments": [{"verdict": "fix"}]}))
        t = lessons.trend(self.ws)
        self.assertEqual([r["feature"] for r in t["features"]], [FEATURE, "002-PAY-130-next"])
        self.assertFalse(layout.feature(other).numbers.exists())  # computed, not written
        self.assertEqual(t["average"]["hours_to_ready"], 4.25)
        self.assertEqual(t["average"]["review_comments_per_pr"], 1.5)
        self.assertEqual(t["average"]["real_comment_share"], 0.75)
        self.assertEqual(t["average"]["fix_rounds_per_task"], 1.0)
        self.assertEqual(t["average"]["questions_asked"], 4.0)
        out = self.cli("--trend")
        self.assertIn("2 feature(s)", out)

    def test_trend_empty(self):
        import shutil
        shutil.rmtree(str(self.feature))
        t = lessons.trend(self.ws)
        self.assertEqual(t["features"], [])
        self.assertTrue(all(v is None for v in t["average"].values()))


class SkillFileTest(unittest.TestCase):
    def test_frontmatter(self):
        text = (HERE.parent / "SKILL.md").read_text()
        self.assertTrue(text.startswith("---\nname: lessons\n"))
        self.assertIn("user-invocable: false", text.split("---")[1])
        agent = (HERE.parents[2] / "agents" / "retro.md").read_text()
        self.assertTrue(agent.startswith("---\nname: retro\n"))
        for t in (text, agent):
            self.assertNotIn("\u2014", t)


if __name__ == "__main__":
    unittest.main()
