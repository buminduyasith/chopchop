"""The factory script on a v2 feature: the line, gate owners from chopchop.yaml, agent gates, drop,
and the hooks where the proof, land and lessons stations plug in."""

import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
PLUGIN = HERE.parents[2]
sys.path.insert(0, str(HERE.parent / "scripts"))
sys.path.insert(0, str(PLUGIN / "skills" / "tasks" / "scripts"))

import chopchop_factory  # noqa: E402
from chopchoplib import events, features, migrate, stage  # noqa: E402

SETUP = PLUGIN / "evals" / "sample-project" / "setup.py"
DESIGN = "# Refunds\n\n## 1. Summary and the ask\n\nA refund can be partial.\n"
SPEC = "# Refunds spec\n\n## 4. Rules\n\n<!-- chopchop:rules -->\nR1 one\n<!-- /chopchop:rules -->\n"


def run(*argv, code=0, ws=None):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        got = chopchop_factory.main(list(argv) + ["--workspace", str(ws)])
    text = out.getvalue() + err.getvalue()
    assert got == code, "exit %s, wanted %s:\n%s" % (got, code, text)
    return text


class Base(unittest.TestCase):
    """The sample project, moved to v2. Config lines are added per test."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        out = subprocess.run([sys.executable, str(SETUP), "--to", str(Path(self.tmp.name) / "s"), "--json"],
                             capture_output=True, text=True)
        assert out.returncode == 0, out.stderr
        self.ws = Path(json.loads(out.stdout)["workspace"])
        migrate.workspace_v1_to_v2(self.ws)
        repos = json.loads((self.ws / "sample.json").read_text())["commits"]
        self.cfg_text = "project:\n  name: payments\n  base_branch: main\nrepos:\n" + "".join(
            "  %s:\n    path: ../%s\n" % (n, n) for n in repos)
        (self.ws / "chopchop.yaml").write_text(self.cfg_text)
        self.feature = features.resolve(self.ws, "")
        self.fl = self.feature.layout
        self.saved = dict(stage.STATION_FILES)

    def tearDown(self):
        stage.STATION_FILES.clear()
        stage.STATION_FILES.update(self.saved)
        self.tmp.cleanup()

    def config(self, extra):
        (self.ws / "chopchop.yaml").write_text(self.cfg_text + "\n" + extra)

    def where(self, text=""):
        return json.loads(run("--where", text, "--json", "--no-dashboard", ws=self.ws))

    def put(self, path, meta, body):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(features.render_front_matter(meta) + "\n" + body, encoding="utf-8")

    def triage(self, **data):
        base = {"version": 1, "size": "medium", "has_states": False, "ready": True, "stories": [], "questions": [],
                "open": {"clash": 0, "unclear": 0, "dev": 0, "ba": 0}}
        base.update(data)
        self.fl.triage_json.parent.mkdir(parents=True, exist_ok=True)
        self.fl.triage_json.write_text(json.dumps(base))

    def scope(self, approved=True):
        meta = {"status": "approved", "approved_by": "Asha"} if approved else {"status": "draft"}
        self.put(self.fl.scope, meta, "# Scope\n\n## Summary\n\n- Refunds.\n")

    def design(self, **meta):
        self.put(self.fl.design, dict({"status": "draft"}, **meta), DESIGN)

    def spec(self, status="ready", **meta):
        self.put(self.fl.spec, dict({"status": status}, **meta), SPEC)
        self.fl.spec_json.write_text(json.dumps({"status": status, "rules": [{"id": "R1"}]}))

    def tasks(self, status="done"):
        self.fl.tasks_dir.mkdir(parents=True, exist_ok=True)
        self.put(self.fl.tasks_dir / "T01-refund-api.md",
                 {"id": "T01", "title": "Refund API", "repo": "payments-api", "status": status}, "# T01\n")

    def built(self, status="in-review"):
        """Everything up to a finished build: the tasks are built, their PRs not merged yet."""
        self.triage()
        self.scope()
        self.design(status="approved", approved_by="Lee")
        self.spec(approved_by="Asha")
        self.tasks(status)

    def stations(self, *names):
        """Turn stations on, as if their stream had installed them."""
        on = Path(self.tmp.name) / "on"
        on.write_text("x")
        for name in stage.STATION_FILES:
            stage.STATION_FILES[name] = on if name in names else Path(self.tmp.name) / "off"


class LineTest(Base):
    def test_v2_line_starts_at_triage(self):
        d = self.where()
        self.assertEqual(d["layout"], 2)
        self.assertEqual(d["stages"], ["intake", "triage", "design", "spec", "build", "proof", "land", "done"])
        self.assertEqual((d["stage"], d["waiting_on"]), ("triage", "chopchop"))
        self.assertEqual(d["next"]["skill"], "groom")

    def test_triage_questions_then_scope_gate(self):
        self.triage(ready=False, open={"clash": 0, "unclear": 1, "dev": 1, "ba": 0})
        d = self.where()
        self.assertEqual((d["stage"], d["waiting_on"]), ("triage", "you"))
        self.triage(ready=False, open={"clash": 1, "unclear": 0, "dev": 0, "ba": 0})
        self.assertIn("clash or are unclear", self.where()["waiting"])
        self.triage()
        self.assertIn("write the scope", self.where()["waiting"])
        self.scope(approved=False)
        d = self.where()
        self.assertEqual((d["stage"], d["gate"], d["waiting_on"]), ("triage", "scope", "you"))
        out = run("--where", "", "--no-dashboard", ws=self.ws)
        self.assertIn("Gate:     you must approve the scope. When they say yes: --approve 1 scope", out)
        self.assertIn("scope.md", out)

    def test_the_lead_approves_the_design(self):
        self.triage()
        self.scope()
        self.design()
        d = self.where()
        self.assertEqual((d["stage"], d["gate"], d["waiting_on"]), ("design", "design", "lead"))
        self.assertIn("Gate:     the lead must", run("--where", "", "--no-dashboard", ws=self.ws))

    def test_small_work_skips_the_lead(self):
        self.triage(size="small")
        self.scope()
        self.design()
        d = self.where()
        self.assertEqual((d["size"], d["waiting_on"], d["gates"]["design"]), ("small", "you", "you"))

    def test_build_then_done_when_no_station_is_installed(self):
        self.stations()
        self.built("todo")
        self.assertEqual(self.where()["stage"], "build")
        self.tasks(status="done")
        d = self.where()
        self.assertEqual(d["stage"], "done")
        self.assertEqual([s["state"] for s in d["steps"] if s["id"] == "proof"], ["skipped"])


class GateOwnerTest(Base):
    def test_agent_gate_waits_on_an_agent_and_a_mark_passes_it(self):
        self.config("lines:\n  factory:\n    gates: {design: agent}\n")
        self.triage()
        self.scope()
        self.design()
        d = self.where()
        self.assertEqual((d["stage"], d["waiting_on"], d["agent_gate"]), ("design", "agent", "design"))
        out = run("--where", "", "--no-dashboard", ws=self.ws)
        self.assertIn("Agent:    start chopchop:reviewer", out)
        self.assertIn("--reviewed 1 design --by chopchop:reviewer", out)
        run("--reviewed", "1", "design", "--by", "chopchop:reviewer", ws=self.ws)
        self.assertEqual(self.where()["stage"], "spec")
        self.assertIn("Which agent", run("--reviewed", "1", "design", ws=self.ws, code=2))

    def test_none_gate_passes_when_the_document_is_there(self):
        self.config("lines:\n  factory:\n    gates: {scope: none}\n")
        self.triage()
        self.scope(approved=False)
        self.assertEqual(self.where()["stage"], "design")

    def test_a_broken_config_stops_with_its_line(self):
        self.config("land:\n  replies: loud\n")
        out = run("--where", "", "--no-dashboard", ws=self.ws, code=2)
        self.assertIn("land.replies is 'loud'", out)
        self.assertIn("line", out)


class DropTest(Base):
    def test_drop_keeps_branches_and_says_so(self):
        self.assertIn("Say why", run("--drop", "1", ws=self.ws, code=2))
        out = run("--drop", "1", "--why", "The team chose another way.", "--by", "Asha", ws=self.ws)
        self.assertIn("Nothing was closed", out)
        d = self.where()
        self.assertEqual(d["stage"], "dropped")
        self.assertEqual(d["dropped"]["by"], "Asha")
        self.assertIn("Next:     nothing. This feature was dropped.", run("--where", "", "--no-dashboard", ws=self.ws))

    def test_a_dropped_feature_shows_only_the_stations_it_reached(self):
        self.triage()
        self.scope()
        self.design(status="approved", approved_by="Lee")
        run("--drop", "1", "--why", "Not now.", ws=self.ws)
        d = self.where()
        self.assertEqual((d["stage"], d["reached"], d["waiting_on"]), ("dropped", "spec", None))
        states = {x["id"]: x["state"] for x in d["steps"]}
        self.assertEqual([states[k] for k in ("intake", "triage", "design")], ["done"] * 3)
        self.assertEqual({states[k] for k in ("spec", "build", "land", "done")}, {"skipped"})

    def test_built_tasks_are_counted_once(self):
        self.built(status="in-review")
        self.fl.auto.write_text(json.dumps({"tasks": {"T01": {"state": "committed", "repo": "payments-api"}},
                                            "repos": {}, "queue": ["T01"]}))
        t = self.where()["tasks"]
        self.assertEqual((t["total"], t["built"], t["committed"], t["in-review"]), (1, 1, 1, 1))


class StationHookTest(Base):
    def test_proof_station(self):
        self.stations("proof")
        self.built()
        d = self.where()
        self.assertEqual((d["stage"], d["next"]["skill"], d["next"]["args"]), ("proof", "check", "1 --proof"))
        self.fl.proof_data.write_text(json.dumps({"version": 1, "state": "back", "spec_match": {"missing": 1}}))
        self.assertIn("went back to the build", self.where()["waiting"])
        self.fl.proof_data.write_text(json.dumps({"version": 1, "state": "done", "spec_match": {"built": 3}}))
        d = self.where()  # no land station yet: today's PR steps, under the land name
        self.assertEqual((d["stage"], d["next"]["skill"]), ("land", "comments"))

    def test_proof_is_skipped_when_spec_match_is_off(self):
        self.stations("proof")
        self.config("proof:\n  spec_match: false\n")
        self.built()
        self.assertEqual(self.where()["stage"], "land")

    def test_land_station(self):
        self.stations("land")
        self.built()
        d = self.where()
        self.assertEqual((d["stage"], d["next"]["skill"]), ("land", "land"))
        self.fl.land_json.write_text(json.dumps({"version": 1, "state": "to_you", "waiting_on": "you",
                                                 "text": "1 comment needs your call.", "prs": [], "comments": []}))
        d = self.where()
        self.assertEqual((d["stage"], d["waiting_on"], d["waiting"]), ("land", "you", "1 comment needs your call."))
        self.fl.land_json.write_text(json.dumps({"version": 1, "state": "merged", "prs": [{"state": "merged"}]}))
        self.assertEqual(self.where()["stage"], "done")

    def test_lessons_wait_for_a_yes(self):
        self.stations("lessons")
        self.built("done")
        inbox = self.ws / "lessons" / "inbox"
        (inbox / "20261203-120500-001-1.json").write_text(json.dumps(
            {"version": 1, "feature": self.feature.name, "state": "proposed"}))
        d = self.where()
        self.assertEqual((d["stage"], d["waiting_on"], d["next"]["skill"]), ("done", "you", "lessons"))
        self.config("learning:\n  lessons: auto\n")
        self.assertIsNone(self.where()["waiting_on"])

    def test_list_shows_v1_and_v2(self):
        (self.ws / "002-OLD-1-old").mkdir()
        (self.ws / "002-OLD-1-old" / "requirements").mkdir()
        (self.ws / "002-OLD-1-old" / "requirements" / "requirement.md").write_text("# Old\n")
        d = json.loads(run("--list", "--json", ws=self.ws))
        self.assertEqual([(r["number"], r["layout"]) for r in d["features"]], [(1, 2), (2, 1)])
        self.assertEqual(d["features"][1]["stage"], "groom")


class GateLessonTest(Base):
    def inbox(self):
        return sorted((self.ws / "lessons" / "inbox").glob("*.json"))

    def test_feedback_writes_one_candidate_per_note(self):
        self.triage()
        self.scope(approved=False)
        out = run("--feedback", "1", "scope", "--note", "Refunds over 30 days are out.", "--note", "Name the email.",
                  "--by", "Asha", ws=self.ws)
        self.assertIn("Noted:    2 change(s) asked at the scope gate", out)
        self.assertIn("Next:     the groom skill with `1`", out)
        files = self.inbox()
        self.assertEqual(len(files), 2)
        data = json.loads(files[0].read_text())
        self.assertEqual((data["signal"], data["state"], data["feature"]), ("gate_change", "candidate", self.feature.name))
        self.assertEqual(data["proposal"]["lands_in"], "notes/learned.md")
        self.assertEqual(data["source"]["text"], "Refunds over 30 days are out.")
        self.assertTrue(data["id"].endswith("-001-1") and files[0].name == data["id"] + ".json")
        texts = [e["text"] for e in events.read(self.fl)]
        self.assertTrue(any(t.startswith("Change asked at the scope gate") for t in texts), texts)

    def test_no_candidate_when_lessons_are_off(self):
        self.config("learning:\n  lessons: off\n")
        self.design()
        run("--feedback", "1", "design", "--note", "Use the queue.", ws=self.ws)
        self.assertEqual(self.inbox(), [])

    def test_approve_with_changes_uses_the_same_helper(self):
        self.design()
        written = chopchop_factory.gate_lessons(self.ws, self.feature, "design", ["Draw the retry.", " "], "Lee")
        self.assertEqual(len(written), 1)
        self.assertEqual(json.loads(Path(written[0]).read_text())["source"]["ref"], "design design.md")

    def test_feedback_needs_notes(self):
        self.assertIn("Give the notes", run("--feedback", "1", "spec", ws=self.ws, code=2))


class IntentTest(Base):
    """What a person types that is not a feature, a key or an idea never starts a new idea."""

    def test_words_people_say(self):
        self.scope(approved=False)
        self.triage()
        cases = {"approve": ("approve", None), "approve Asha": ("approve", "Asha"),
                 "Approved by Lee Chan": ("approve", "Lee Chan"), "looks good": ("approve", None),
                 "the story changed": ("changed", None), "the stories were updated": ("changed", None),
                 "where are we": ("status", None), "what is next?": ("status", None),
                 "drop it": ("drop", None), "stop": ("stop", None)}
        for text, (intent, by) in cases.items():
            d = self.where(text)
            self.assertEqual((d["kind"], d["intent"], d["by"]), (intent, intent, by), text)
            if intent == "status":  # every feature, also the done ones
                self.assertEqual([r["number"] for r in d["features"]], [1], text)
            else:
                self.assertEqual(d["number"], 1, text)  # the only feature
        out = run("--where", "approve Asha", "--no-dashboard", ws=self.ws)
        self.assertIn("Kind:     approve", out)
        self.assertIn("By:       Asha", out)
        self.assertIn("Gate:     you must approve the scope", out)

    def test_the_change_after_a_colon_and_a_name_in_brackets(self):
        # trial 1 round 2, issue 25: both were read as a new idea
        self.scope(approved=False)
        self.triage()
        d = self.where("the story changed: only mainland Chinese, leave zh_HK as it is")
        self.assertEqual((d["kind"], d["number"], d["change"]),
                         ("changed", 1, "only mainland Chinese, leave zh_HK as it is"))
        d = self.where("the story changed: 10**400 should still raise")  # a number in the change is not a feature
        self.assertEqual((d["kind"], d["number"]), ("changed", 1))
        out = run("--where", "the idea changed - None gives an empty string", "--no-dashboard", ws=self.ws)
        self.assertIn("Change:   None gives an empty string", out)
        d = self.where("approved by Trial Lead (delegated)")
        self.assertEqual((d["kind"], d["by"]), ("approve", "Trial Lead (delegated)"))
        self.assertEqual(self.where("approved by asha")["by"], "asha")

    def test_words_that_start_with_two_dashes_stay_in_the_change(self):
        # trial 2, row 10: "--max-rows" and "--setting" were dropped from the change text
        self.scope(approved=False)
        self.triage()
        d = self.where("the story changed: refuse 0, like --max-rows and --setting do --auto")
        self.assertEqual(d["change"], "refuse 0, like --max-rows and --setting do")

    def test_ideas_that_start_like_an_intent_are_ideas(self):
        for text in ("Approve refunds automatically under 10 dollars", "Status page for orders",
                     "Drop support for old browsers", "Notify the customer when the ticket was updated by support"):
            self.assertEqual(self.where(text)["kind"], "idea", text)

    def test_a_key_a_link_an_idea_and_nothing(self):
        epic = self.feature.meta.get("epic")
        self.assertEqual(self.where("PAY-999")["kind"], "epic")
        link = self.where("https://acme.atlassian.net/browse/PAY-998")
        self.assertEqual(link["kind"], "epic")
        self.assertEqual(self.where("let support give a refund with a reason")["kind"], "idea")
        self.assertEqual(self.where("")["kind"], "feature")          # nothing, one feature: carry on with it
        if epic:
            self.assertEqual(self.where(str(epic))["kind"], "feature")
        out = run("--where", "PAY-999", "--no-dashboard", ws=self.ws)
        self.assertIn("Kind:     new epic", out)
        empty = Path(self.tmp.name) / "empty" / "_chopchop"
        (empty / "features").mkdir(parents=True)
        (empty / "chopchop.yaml").write_text(self.cfg_text.replace("../", "../../s/"))
        self.assertIn("Kind:     empty", run("--where", "", "--no-dashboard", ws=empty))
        none = Path(self.tmp.name) / "none" / "_chopchop"
        self.assertIn("Kind:     setup", run("--where", "PAY-1", "--no-dashboard", ws=none))

    def test_nothing_typed_carries_on_with_the_only_open_feature(self):
        # trial 1, issue 18: one feature done, one open, and it still asked "which one?"
        second = features.new_folder(self.ws, 2, "IDEA-2", "Second")
        second.mkdir(parents=True)
        (second / "requirement.md").write_text(features.render_front_matter({"epic": "IDEA-2", "title": "Second"})
                                               + "# IDEA-2 Second\n\nAn idea.\n")
        self.assertEqual(self.where("")["kind"], "list")          # both still open
        run("--drop", "1", "--why", "Not now.", ws=self.ws)
        d = self.where("")
        self.assertEqual((d["kind"], d["number"]), ("feature", 2))

    def test_a_v2_workspace_gets_its_missing_folders(self):
        # trial 2, row 12: no lessons/ folder after the first run
        import shutil
        shutil.rmtree(str(self.ws / "lessons"), ignore_errors=True)
        self.where("")
        self.assertTrue((self.ws / "lessons" / "inbox").is_dir())

    def test_a_number_picks_the_feature(self):
        d = self.where("drop 1")
        self.assertEqual((d["kind"], d["number"]), ("drop", 1))


if __name__ == "__main__":
    unittest.main()
