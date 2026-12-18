"""The factory portal: both layouts, the line, the documents, scope, build reviews, land, proof,
lessons and the waiting list. The fixtures are in the shapes of docs/factory/CONTRACTS.md section 5."""

import json
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
PLUGIN = HERE.parents[2]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "scripts"))
sys.path.insert(0, str(PLUGIN / "skills" / "tasks" / "scripts"))

import chopchop_dashboard  # noqa: E402
import factory_fixture as fx  # noqa: E402
from chopchoplib import layout  # noqa: E402
from dashlib import data, factory  # noqa: E402

PAGE = HERE.parent / "assets" / "dashboard.html"
NODE = shutil.which("node")


def page():
    return PAGE.read_text(encoding="utf-8")


def body(text, name):
    """The source of one top-level function of the page."""
    m = re.search(r"^(?:async )?function %s\(" % re.escape(name), text, re.M)
    assert m, "function %s( is not in the page" % name
    end = re.compile(r"^(?:async )?function \w+\(|^const \w+ = |^// ", re.M).search(text, m.end())
    return text[m.start():end.start() if end else len(text)]


def const(text, name):
    m = re.search(r"^const %s = .*?;$" % re.escape(name), text, re.M | re.S)
    assert m, "const %s is not in the page" % name
    return m.group(0)


# A tiny stand-in for the browser's DOM, enough for el() and friends. txt(node) gives the text a person reads.
FAKE_DOM = r"""
function mk(t) {
  const n = { nodeType: 1, tag: t, childNodes: [], attrs: {}, dataset: {}, className: "", style: {},
              classList: { add: function (c) { n.className += " " + c; } },
              appendChild: function (k) { this.childNodes.push(k); return k; },
              append: function () { for (const k of arguments) { if (k == null) continue; this.appendChild(k.nodeType ? k : document.createTextNode(k)); } },
              setAttribute: function (k, v) { this.attrs[k] = v; }, addEventListener: function (ev, fn) { (this.on = this.on || {})[ev] = fn; } };
  return n;
}
const document = { createElement: mk, createElementNS: function (ns, t) { return mk(t); },
                   createTextNode: function (s) { return { nodeType: 3, text: String(s), childNodes: [] }; },
                   querySelectorAll: function () { return []; } };
setInterval = function () { return 0; };   // the page's clock ticks are not needed here
"""
FAKE_DOM += r"""
function txt(n) { return n.nodeType === 3 ? n.text : n.childNodes.map(txt).join(" ").replace(/\s+/g, " ").trim(); }
function find(n, pred) { if (pred(n)) return n; for (const k of n.childNodes || []) { const hit = find(k, pred); if (hit) return hit; } return null; }
"""
DOM_FUNCS = ["add", "el", "safeHref", "svg", "ico", "tag", "plural", "cardHead", "numBox", "emptyCard", "mark"]
DOM_CONSTS = ["NS", "ICON24", "MARKS"]


def run_page(names, consts, code):
    """Run some page functions in node and return what the code prints as JSON."""
    text = page()
    src = FAKE_DOM + "\n".join(const(text, c) for c in consts) + "\n" + "\n".join(body(text, n) for n in names) + "\n" + code
    out = subprocess.run([NODE, "-e", src], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


class Base(unittest.TestCase):
    full = True
    mode = "ask"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ws = fx.build(self.tmp.name, self.mode, self.full)

    def tearDown(self):
        self.tmp.cleanup()

    def row(self, home, n):
        return next(r for r in home["features"] if r["number"] == n)


# --------------------------------------------------------------------------- 1. both layouts and the line


class Layouts(Base):
    def test_home_lists_v1_and_v2_features(self):
        home = data.home(self.ws)
        self.assertEqual([r["number"] for r in home["features"]], [1, 2, 3])
        v1, v2 = self.row(home, 1), self.row(home, 2)
        self.assertEqual((v1["layout"], v1["factory"]), (1, False))
        self.assertEqual((v2["layout"], v2["factory"]), (2, True))
        self.assertEqual(v2["folder"], fx.V2)

    def test_every_feature_has_six_stations(self):
        for r in data.home(self.ws)["features"]:
            self.assertEqual([s["id"] for s in r["line"]["stations"]],
                             ["intake", "triage", "design", "spec", "build", "land"], r["folder"])

    def test_v1_line_waits_on_you_at_triage(self):
        line = self.row(data.home(self.ws), 1)["line"]
        states = {s["id"]: s["state"] for s in line["stations"]}
        self.assertEqual(states["intake"], "done")
        self.assertEqual(states["triage"], "waiting")
        self.assertEqual((line["at"], line["waiting_on"]), ("triage", "you"))
        gates = {s["id"]: s["gate"] for s in line["stations"] if s["gate"]}
        self.assertEqual(gates, {"triage": "you", "design": "lead", "spec": "you"})

    def test_v1_feature_keeps_its_old_keys_and_gates(self):
        f = data.feature(self.ws, 1)
        self.assertEqual([d["key"] for d in f["docs"]][:3], ["requirement", "brief", "grooming"])
        self.assertEqual([g["id"] for g in f["gates"]], ["brief", "design", "spec"])
        self.assertEqual(f["paths"]["scope"], "requirements/brief.md")
        for key in ("scope", "land", "proof", "numbers"):
            self.assertIsNone(f[key], key)
        self.assertEqual(f["reviews"], {})

    def test_v2_gates_come_from_the_config_and_the_size(self):
        f = data.feature(self.ws, 2)
        self.assertEqual([g["id"] for g in f["gates"]], ["scope", "design", "spec"])
        who = {g["id"]: g["gate_who"] for g in f["gates"]}
        self.assertEqual(who["design"], "you")     # small work skips the lead
        self.assertEqual(f["gates"][0]["state"], "approved")
        self.assertEqual(f["gates"][0]["path"], "scope.md")

    def test_v2_system_map_lives_in_notes(self):
        fx.write(self.ws / "notes" / "system-map.md", "# Map\n")
        fx.write(self.ws / "notes" / "system-map.json", "{}")
        self.assertEqual(data.system(self.ws)["path"], "notes/system-map.md")


class Line(unittest.TestCase):
    def fl(self, tmp, v2=True):
        folder = Path(tmp) / ("features" if v2 else "") / "001-X-1-a"
        folder.mkdir(parents=True)
        (folder / ("requirement.md" if v2 else "x")).write_text("x", encoding="utf-8")
        return layout.feature(folder)

    def test_v2_stage_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            fl = self.fl(tmp)
            cases = {"intake": "intake", "triage": "triage", "design": "design", "spec": "spec", "build": "build",
                     "proof": "build", "land": "land"}
            for stage, station in cases.items():
                line = factory.line({"stage": stage, "waiting_on": "chopchop", "steps": []}, fl)
                self.assertEqual(line["at"], station, stage)
                self.assertTrue(line["factory"])
            done = factory.line({"stage": "done", "waiting_on": None, "steps": []}, fl)
            self.assertIsNone(done["at"])
            self.assertTrue(all(s["state"] == "done" for s in done["stations"]))

    def test_proof_is_the_last_part_of_build(self):
        with tempfile.TemporaryDirectory() as tmp:
            fl = self.fl(tmp)
            line = factory.line({"stage": "proof", "waiting_on": "chopchop", "steps": []}, fl)
            build = next(s for s in line["stations"] if s["id"] == "build")
            self.assertEqual([(p["id"], p["state"]) for p in build["parts"]],
                             [("tasks", "done"), ("code", "done"), ("proof", "now")])
            self.assertEqual(line["part"], "proof")
            line = factory.line({"stage": "build", "waiting_on": "you", "steps": []}, fl, proof={"state": "done"})
            build = next(s for s in line["stations"] if s["id"] == "build")
            self.assertEqual(build["state"], "waiting")
            self.assertEqual(build["parts"][2]["state"], "done")

    def test_v1_stage_values_map_to_stations(self):
        with tempfile.TemporaryDirectory() as tmp:
            fl = self.fl(tmp, v2=False)
            for stage, station in {"brief": "triage", "tasks": "build", "prs": "land"}.items():
                line = factory.line({"stage": stage, "waiting_on": "you", "steps": []}, fl)
                self.assertEqual(line["at"], station)
                self.assertFalse(line["factory"])
            line = factory.line({"stage": "groom", "waiting_on": "chopchop", "steps": []}, fl)
            self.assertEqual(line["at"], "intake")     # nothing written yet

    def test_a_legacy_feature_skips_intake_and_triage(self):
        with tempfile.TemporaryDirectory() as tmp:
            steps = [{"id": "groom", "state": "skipped"}, {"id": "brief", "state": "skipped"}]
            line = factory.line({"stage": "spec", "waiting_on": "you", "steps": steps}, self.fl(tmp, v2=False))
            self.assertEqual([s["state"] for s in line["stations"]][:4], ["skipped", "skipped", "done", "waiting"])

    def test_a_broken_row_has_no_stations(self):
        with tempfile.TemporaryDirectory() as tmp:
            line = factory.line({"stage": None, "error": "x"}, self.fl(tmp))
            self.assertEqual(line["stations"], [])


@unittest.skipUnless(NODE, "needs node to run the page functions")
class LinePage(unittest.TestCase):
    def test_doc_paths_per_layout(self):
        got = run_page(["dp", "docId"], ["DOC_PATH", "DOC_KEYS"],
                       'const v2 = {paths: {scope: "scope.md", design: "design.md", spec: "spec.md"}};'
                       'console.log(JSON.stringify([dp(v2, "brief"), dp(v2, "scope"), dp(v2, "design"), dp({}, "brief"),'
                       ' dp(null, "spec"), docId(v2, "scope.md"), docId({}, "design/design.md")]));')
        self.assertEqual(got, ["scope.md", "scope.md", "design.md", "requirements/brief.md", "spec/spec.md", "brief", "design"])

    def test_line_falls_back_to_the_old_steps(self):
        got = run_page(["lineOf", "stationOf"], [],
                       'const a = {line: {stations: [{id: "intake"}], at: "intake"}, stage: "groom", steps: [{id: "groom"}]};'
                       'const b = {line: {stations: []}, stage: "prs", steps: [{id: "groom"}]};'
                       'console.log(JSON.stringify([lineOf(a)[0].id, lineOf(b)[0].id, stationOf(a), stationOf({stage: "done"})]));')
        self.assertEqual(got, ["intake", "groom", "intake", "done"])

    def test_tab_words_per_layout(self):
        got = run_page(["tabLabel"], [],
                       'console.log(JSON.stringify([tabLabel({layout: 2, factory: true}, "brief", "Brief"),'
                       ' tabLabel({layout: 1}, "brief", "Brief"), tabLabel({factory: true}, "tasks", "Tasks"),'
                       ' tabLabel({}, "review", "Review"), tabLabel({land: {}}, "review", "Review")]));')
        self.assertEqual(got, ["Scope", "Brief", "Build", "Review", "Land"])

    def test_factory_mark_and_six_station_bars(self):
        text = page()
        self.assertIn('"Factory"', body(text, "factoryMark"))
        self.assertIn("factoryMark(f)", body(text, "featureCard"))
        self.assertIn("factoryMark(f)", body(text, "titleBlock"))
        self.assertIn("lineOf(f)", body(text, "progressCard"))
        self.assertIn("--n:", body(text, "progressCard"))


# --------------------------------------------------------------------------- 2. documents and the scope


class Documents(Base):
    def test_v2_documents_in_line_order(self):
        f = data.feature(self.ws, 2)
        self.assertEqual([d["key"] for d in f["docs"]], ["requirement", "scope", "design", "spec", "proof", "land"])
        self.assertEqual([d["station"] for d in f["docs"]], ["intake", "triage", "design", "spec", "build", "land"])
        self.assertEqual(f["docs"][1]["label"], "Scope")
        self.assertEqual(f["paths"]["design"], "design.md")

    def test_v2_documents_open_by_their_path(self):
        out = data.doc(self.ws, 2, "scope.md")
        self.assertEqual(out["title"], "Refund reason scope")
        out = data.doc(self.ws, 2, "work/land.json")
        self.assertEqual(out["kind"], "json")

    def test_scope_verdicts_and_questions(self):
        sc = data.feature(self.ws, 2)["scope"]
        self.assertEqual(sc["counts"], {"fits": 1, "gap": 1, "extra": 1, "clash": 0, "unclear": 1})
        self.assertEqual((sc["size"], sc["ready"], sc["open_questions"]), ("small", False, 1))
        self.assertEqual([q["id"] for q in sc["questions"]], ["Q1", "Q2"])     # the open one first
        extra = next(s for s in sc["stories"] if s["verdict"] == "extra")
        self.assertEqual(extra["reason"], "The export job already has the column.")
        self.assertTrue(next(s for s in sc["stories"] if s["id"] == "GAP-1")["added"])

    def test_old_grooming_shape_and_broken_file_give_no_scope(self):
        fl = layout.feature(self.ws / fx.V1)
        fx.write(fl.triage_json, {"open_dev": 1})
        self.assertIsNone(factory.scope_view(fl))
        fl2 = layout.feature(self.ws / "features" / fx.V2)
        fl2.triage_json.write_text('{"stories": [', encoding="utf-8")
        self.assertIsNone(factory.scope_view(fl2))


@unittest.skipUnless(NODE, "needs node to run the page functions")
class ScopePage(unittest.TestCase):
    def test_scope_view_shows_each_verdict_and_open_questions_first(self):
        sc = factory.scope_view(layout.feature(self._fixture()))
        got = run_page(DOM_FUNCS + ["scopeView"], DOM_CONSTS + ["STORY_VERDICT", "QUESTION_STATE"],
                       "const out = txt(scopeView({scope: %s}));"
                       "console.log(JSON.stringify(out));" % json.dumps(sc))
        for word in ("Fits", "Added", "Cut", "Unclear", "Who may read the refund reason?", "Blocks the scope",
                     "Answer: 200", "Not ready yet"):
            self.assertIn(word, got)
        self.assertLess(got.index("Who may read"), got.index("Max length?"))

    def test_scope_view_without_triage_says_what_will_show(self):
        got = run_page(DOM_FUNCS + ["scopeView"], DOM_CONSTS + ["STORY_VERDICT", "QUESTION_STATE"],
                       "console.log(JSON.stringify(txt(scopeView({scope: null}))));")
        self.assertIn("Triage has not run yet", got)

    def _fixture(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        return fx.build(self.tmp.name) / "features" / fx.V2


# --------------------------------------------------------------------------- 3. land, 4. proof and the review report


class Stations(Base):
    def test_land_view(self):
        land = data.feature(self.ws, 2)["land"]
        self.assertEqual(land["counts"]["to_you"], 1)
        self.assertEqual(land["counts"]["failing"], 1)
        self.assertTrue(land["comments"][0]["to_you"])                 # the comment for you comes first
        self.assertEqual(land["comments"][0]["id"], "payments-api#212:r2002")
        self.assertEqual(land["comments"][1]["reply"][:9], "Fixed in ")
        checks = land["prs"][0]["checks"]
        self.assertEqual(checks[0]["cause"], "A test needs a reason.")
        self.assertIsNone(checks[1]["url"])                             # javascript: is never a link
        self.assertTrue(land["watch"]["on"])

    def test_proof_view(self):
        proof = data.feature(self.ws, 2)["proof"]
        self.assertEqual((proof["tests"]["new"], proof["tests"]["total"], proof["rules"]["checked"]), (12, 340, 14))
        self.assertEqual([i["result"] for i in proof["spec_match"]["items"]], ["partly", "built"])   # the worst first
        self.assertEqual(proof["not_proved"], ["The refund email was not sent in a test."])

    def test_review_report_per_task(self):
        rep = data.feature(self.ws, 2)["reviews"]["T01"]
        self.assertEqual(rep["counts"], {"checked": 4, "broken": 1, "notes": 1, "off": 1, "open": 0})
        self.assertEqual(rep["findings"][0]["rule"], "payments-api:R1")
        self.assertEqual(rep["notes"], ["all:R2 (should): the migration cannot run twice. Left as a note."])

    def test_numbers(self):
        n = data.feature(self.ws, 2)["numbers"]
        self.assertEqual((n["hours_to_ready"], n["comments_per_pr"], n["fix_rounds_per_task"], n["gate_changes"]), (6.5, 4.0, 1.4, 1))


class MissingFiles(Base):
    full = False

    def test_no_station_file_is_no_data_never_an_error(self):
        f = data.feature(self.ws, 2)
        for key in ("scope", "land", "proof", "numbers"):
            self.assertIsNone(f[key], key)
        self.assertEqual(f["reviews"], {})
        self.assertEqual(f["lessons"], [])
        self.assertEqual(data.lessons(self.ws)["proposals"], [])
        self.assertIsNone(data.lessons(self.ws)["log"])

    def test_half_written_files_are_no_data(self):
        fl = layout.feature(self.ws / "features" / fx.V2)
        for path in (fl.land_json, fl.proof_data, fl.numbers, fl.review_report("T01")):
            fx.write(path, '{"prs": [')
        f = data.feature(self.ws, 2)
        self.assertEqual((f["land"], f["proof"], f["numbers"], f["reviews"]), (None, None, None, {}))

    def test_odd_shapes_do_not_break(self):
        fl = layout.feature(self.ws / "features" / fx.V2)
        fx.write(fl.land_json, {"prs": "x", "comments": [1, None, {"verdict": "to_you"}], "watch": []})
        land = factory.land_view(fl)
        self.assertEqual((land["counts"]["prs"], land["counts"]["to_you"]), (0, 1))
        fx.write(fl.proof_data, {"tests": [], "spec_match": {"items": "x"}})
        self.assertEqual(factory.proof_view(fl)["spec_match"]["items"], [])


LAND_FUNCS = DOM_FUNCS + ["ext", "icon", "commandBar", "copyButton", "when", "parseTs", "ago", "landComment", "landView", "landTab"]
LAND_CONSTS = DOM_CONSTS + ["ICONS", "PR_REVIEW", "LAND_VERDICT", "LAND_STATE", "CHECK_STATE", "LAND_PR", "LAND_WHO"]
PROOF_FUNCS = DOM_FUNCS + ["when", "parseTs", "ago", "proofTab", "reviewReport", "reviewWords"]
PROOF_CONSTS = DOM_CONSTS + ["REVIEW_VERDICT", "RULE_RESULT"]


@unittest.skipUnless(NODE, "needs node to run the page functions")
class StationPages(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.feature = data.feature(fx.build(tmp.name), 2)

    def test_land_puts_the_comment_for_you_first_with_facts_and_reply(self):
        got = run_page(LAND_FUNCS, LAND_CONSTS,
                       "const f = %s; const b = mk('div'); landTab(b, f); console.log(JSON.stringify(txt(b)));"
                       % json.dumps(self.feature))
        self.assertIn("One comment needs your call", got)
        self.assertIn("Suggested reply: Not in this PR.", got)
        self.assertIn("Q1 is still open.", got)
        self.assertIn("/chopchop:factory 2", got)
        self.assertIn("A test needs a reason.", got)
        self.assertLess(got.index("Should finance see"), got.index("Reason can be empty."))

    def test_the_overview_pr_card_reads_land(self):
        # trial 1, issue 14: the card said "feature -> feature" and "No review comments yet" while land had 5
        f = dict(self.feature)
        f["run"] = {"feature_branch": "feature/IDEA-1-x", "repos": {"payments-api": {
            "build_branch": "feature/IDEA-1-x", "pr": "https://github.com/acme/payments-api/pull/1"}}}
        f["links"], f["counts"] = [], {"comments": {}}
        f["land"] = dict(f["land"], prs=[dict(f["land"]["prs"][0], branch="feature/IDEA-1-x", into="main", state="merged")])
        got = run_page(LAND_FUNCS + ["prTags", "landPrSection", "prSection"], [c for c in LAND_CONSTS] + [c for c in ("PR_STATE", "PR_REVIEW") if c not in LAND_CONSTS],
                       "function fhash(n) { return '#/f/' + n; } const s = prSection(%s);"
                       "console.log(JSON.stringify(txt(s)));" % json.dumps(f))
        self.assertIn("feature/IDEA-1-x → into main", got)
        self.assertIn("Merged", got)
        self.assertNotIn("No review comments yet", got)
        self.assertRegex(got, r"\d+ review comments?")

    def test_land_without_data_says_what_will_show(self):
        got = run_page(LAND_FUNCS, LAND_CONSTS,
                       "const b = mk('div'); landTab(b, {number: 2, factory: true, land: null, comments: {threads: []}});"
                       "console.log(JSON.stringify(txt(b)));")
        self.assertIn("Land starts once the build is proved", got)

    def test_proof_and_review_report(self):
        got = run_page(PROOF_FUNCS, PROOF_CONSTS,
                       "const f = %s; const b = mk('div'); proofTab(b, f);"
                       "const r = reviewReport(f.reviews.T01);"
                       "const e = mk('div'); proofTab(e, {proof: null});"
                       "console.log(JSON.stringify([txt(b), txt(r), txt(e)]));" % json.dumps(self.feature))
        proof, rep, empty = got
        for word in ("12 new tests", "340 tests in all", "14 rules checked", "Partly", "The email step has no test.",
                     "The refund email was not sent in a test."):
            self.assertIn(word, proof)
        for word in ("payments-api:R1", "Broke", "Note", "Off", "reason is not checked for null.", "Notes for the PR",
                     "4 rules checked, 1 broke, 1 note"):
            self.assertIn(word, rep)
        self.assertIn("The proof runs once every task is built", empty)


# --------------------------------------------------------------------------- 5. lessons with yes and no


FAKE_SCRIPT = r'''
import json, os, sys
out = os.environ["FAKE_OUT"]
with open(out, "w") as fh:
    json.dump({"argv": sys.argv[1:], "home": os.environ.get("CHOPCHOP_HOME"), "cwd": os.getcwd()}, fh)
if os.environ.get("FAKE_FAIL"):
    sys.stderr.write("No lesson with that id.\n")
    sys.exit(2)
print("Lesson taken. Written to rules/learned.yaml.")
'''


class Lessons(Base):
    def fake(self, fail=False):
        script = Path(self.tmp.name) / "fake_lessons.py"
        script.write_text(FAKE_SCRIPT, encoding="utf-8")
        out = Path(self.tmp.name) / "fake_out.json"
        env = {"FAKE_OUT": str(out)}
        if fail:
            env["FAKE_FAIL"] = "1"
        return script, out, mock.patch.dict("os.environ", env)

    def test_lessons_page_data(self):
        d = data.lessons(self.ws)
        self.assertEqual(d["mode"], "ask")
        self.assertEqual([x["id"] for x in d["proposals"]], [fx.LESSON])
        self.assertEqual(len(d["candidates"]), 1)
        self.assertIn("taken: a rule", d["log"]["raw"])
        self.assertEqual([(r["number"], r["hours_to_ready"]) for r in d["trend"]], [(2, 6.5)])
        p = d["proposals"][0]
        self.assertEqual(p["proposal"]["lands_in"], "rules/learned.yaml")
        self.assertIn("--take %s" % fx.LESSON, p["commands"]["take"])
        self.assertIn("--drop %s --why" % fx.LESSON, p["commands"]["drop"])

    def test_take_and_drop_call_the_lessons_script(self):
        script, out, env = self.fake()
        with env:
            done = factory.decide(self.ws, fx.LESSON, "take", script=script)
            self.assertTrue(done["ok"])
            self.assertIn("Lesson taken", done["said"])
            seen = json.loads(out.read_text())
            ws = str(self.ws.resolve())
            self.assertEqual(seen["argv"][:4], ["--take", fx.LESSON, "--workspace", ws])
            self.assertEqual(seen["argv"][4], "--by")
            self.assertTrue(seen["argv"][5])
            self.assertEqual(Path(seen["home"]), self.ws.resolve())
            factory.decide(self.ws, fx.LESSON, "drop", "Too  broad,\n the rule.", script=script, by="Asha")
            self.assertEqual(json.loads(out.read_text())["argv"],
                             ["--drop", fx.LESSON, "--workspace", ws, "--by", "Asha", "--why", "Too broad, the rule."])

    def test_without_the_script_it_gives_the_command(self):
        with mock.patch.object(factory, "lessons_script", return_value=None):
            with self.assertRaises(factory.LessonError) as e:
                factory.decide(self.ws, fx.LESSON, "take")
            d = data.lessons(self.ws)
        self.assertEqual(e.exception.status, 409)
        self.assertIn("--take %s" % fx.LESSON, e.exception.command)
        self.assertFalse(d["script"])
        self.assertIn("Run the command in Claude Code", d["how"])

    def test_refusals(self):
        script, out, env = self.fake()
        for lid, action, why in (("../x", "take", None), (fx.LESSON, "eat", None), (fx.LESSON, "drop", "  ")):
            with self.assertRaises(factory.LessonError) as e:
                factory.decide(self.ws, lid, action, why, script=script)
            self.assertEqual(e.exception.status, 400)
        self.assertFalse(out.exists())

    def test_a_script_that_says_no(self):
        script, out, env = self.fake(fail=True)
        with env, self.assertRaises(factory.LessonError) as e:
            factory.decide(self.ws, fx.LESSON, "take", script=script)
        self.assertEqual(e.exception.status, 409)
        self.assertIn("No lesson with that id", str(e.exception))


class LessonsAuto(Base):
    mode = "auto"

    def test_auto_mode_shows_no_proposals_to_decide(self):
        self.assertEqual(data.lessons(self.ws)["proposals"], [])
        self.assertFalse([w for w in data.home(self.ws)["waiting"] if w["kind"] == "lesson"])


class LessonsHttp(Base):
    def setUp(self):
        Base.setUp(self)
        self.server = chopchop_dashboard.open_server(self.ws, 0)
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.close()
        Base.tearDown(self)

    def call(self, path, payload=None, origin=None):
        req = urllib.request.Request(self.server.url + path, method="POST" if payload is not None else "GET",
                                     data=json.dumps(payload).encode() if payload is not None else None,
                                     headers={"Content-Type": "application/json", **({"Origin": origin} if origin else {})})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            with e:
                return e.code, json.loads(e.read().decode())

    def test_get_and_post(self):
        status, body = self.call("/api/lessons")
        self.assertEqual((status, body["proposals"][0]["id"]), (200, fx.LESSON))
        self.assertEqual(self.call("/api/lessons/" + fx.LESSON)[0], 405)
        with mock.patch.object(factory, "lessons_script", return_value=None):
            status, body = self.call("/api/lessons/" + fx.LESSON, {"action": "take"})
        self.assertEqual(status, 409)
        self.assertIn("--take " + fx.LESSON, body["error"])
        script = Path(self.tmp.name) / "fake_lessons.py"
        script.write_text(FAKE_SCRIPT, encoding="utf-8")
        with mock.patch.object(factory, "lessons_script", return_value=script), \
                mock.patch.dict("os.environ", {"FAKE_OUT": str(Path(self.tmp.name) / "o.json")}):
            self.assertEqual(self.call("/api/lessons/" + fx.LESSON, {"action": "take"}, origin="http://evil.example")[0], 403)
            status, body = self.call("/api/lessons/" + fx.LESSON, {"action": "take"}, origin=self.server.url)
        self.assertEqual((status, body["ok"]), (200, True))
        self.assertEqual(self.call("/api/lessons/" + fx.LESSON, {"action": "drop", "why": ""})[0], 400)


LESSON_FUNCS = DOM_FUNCS + ["ext", "icon", "commandBar", "copyButton", "lessonCard", "decideLesson"]
LESSON_CONSTS = DOM_CONSTS + ["ICONS", "LESSON_SIGNAL", "LANDS_IN"]


class LessonsLog(Base):
    def test_the_log_is_shown_as_a_page_not_raw_markdown(self):
        # trial 2, row 12: the Lessons page showed `# Lessons log` and backticks as raw text
        log = layout.workspace(self.ws).lessons_log
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text("# Lessons log\n\n- Took `L-1`: <b>a rule</b>.\n")
        d = data.lessons(self.ws)
        self.assertIn("<h1", d["log"]["html"])
        self.assertIn("<code>L-1</code>", d["log"]["html"])
        self.assertNotIn("<b>", d["log"]["html"])            # file text stays escaped
        view = body(page(), "viewLessons")
        self.assertIn('docBody("lessons|log", d.log)', view)


@unittest.skipUnless(NODE, "needs node to run the page functions")
class LessonsPage(unittest.TestCase):
    def setUp(self):
        self.row = factory.lesson_row(fx.lesson(), fx.LESSON)

    def test_without_the_script_the_card_shows_the_commands(self):
        got = run_page(LESSON_FUNCS, LESSON_CONSTS,
                       "const S = {lessonMsg: {}, lessonBusy: {}, lessonWhy: {}};"
                       "console.log(JSON.stringify(txt(lessonCard(%s, false))));" % json.dumps(self.row))
        self.assertIn("--take " + fx.LESSON, got)
        self.assertIn("Run one of these in Claude Code", got)
        self.assertNotIn("Yes, keep it", got)

    def test_with_the_script_yes_and_no_post_to_the_dashboard(self):
        got = run_page(LESSON_FUNCS, LESSON_CONSTS,
                       "const S = {lessonMsg: {}, lessonBusy: {}, lessonWhy: {}}; const posts = [];"
                       "function redraw() {} function loadHome() {} async function loadLessons() {}"
                       "async function apiPost(path, body) { posts.push([path, body]); return {ok: true, said: 'done'}; }"
                       "(async function () {"
                       "  const card = txt(lessonCard(%s, true));"
                       "  await decideLesson('%s', 'drop');"
                       "  const noWhy = S.lessonMsg['%s'].error;"
                       "  S.lessonWhy['%s'] = 'Too broad';"
                       "  await decideLesson('%s', 'drop');"
                       "  await decideLesson('%s', 'take');"
                       "  console.log(JSON.stringify([card, noWhy, posts, S.lessonMsg['%s']]));"
                       "})();" % ((json.dumps(self.row),) + (fx.LESSON,) * 6))
        card, no_why, posts, msg = got
        self.assertIn("Yes, keep it", card)
        self.assertIn("No, drop it", card)
        self.assertIn("A refund reason is checked for empty text.", card)
        self.assertIn("Say why", no_why)
        self.assertEqual(posts, [["/api/lessons/" + fx.LESSON, {"action": "drop", "why": "Too broad"}],
                                 ["/api/lessons/" + fx.LESSON, {"action": "take", "why": ""}]])
        self.assertIn("Taken", msg["ok"])


# --------------------------------------------------------------------------- 6. the waiting list


class Waiting(Base):
    def test_one_list_across_features(self):
        waits = data.home(self.ws)["waiting"]
        kinds = [(w["kind"], w.get("number")) for w in waits]
        self.assertEqual(kinds, [("gate", 1), ("comment", 2), ("lesson", 2)])
        gate, comment, les = waits
        self.assertEqual((gate["who"], gate["at"], gate["link"]), ("you", "triage", "doc/brief"))
        self.assertEqual(gate["say"], "approve the brief")
        self.assertIn("Read the brief", gate["do"])
        self.assertEqual(comment["say"], "/chopchop:factory 2")
        self.assertEqual(comment["reply"], "Not in this PR. The scope says support only.")
        self.assertEqual((les["id"], les["link"]), (fx.LESSON, "lessons"))
        self.assertEqual(data.home(self.ws)["lessons"], {"mode": "ask", "open": 1})

    def test_gates_tasks_and_turns_from_rows(self):
        rows = [
            {"number": 4, "folder": "004-a", "title": "A", "stage": "design", "waiting_on": "lead", "layout": 2,
             "waiting": "The lead reads the design.", "next": {"say": "approve the design"}, "line": {"factory": True, "at": "design"}},
            {"number": 5, "folder": "005-b", "title": "B", "stage": "build", "waiting_on": "you", "layout": 2,
             "waiting": "T02 stopped.", "auto": {"stopped": ["T02"]}, "line": {"factory": True, "at": "build"}},
            {"number": 6, "folder": "006-c", "title": "C", "stage": "prs", "waiting_on": "you", "layout": 1,
             "waiting": "2 review comment(s) need your call.", "line": {"factory": False, "at": "land"}},
            {"number": 7, "folder": "007-d", "title": "D", "stage": "done", "waiting_on": None, "line": {}},
            {"number": 8, "folder": "008-e", "error": "broken"},
            {"number": 9, "folder": "009-f", "title": "F", "stage": "triage", "waiting_on": "ba", "layout": 2,
             "waiting": "1 question waits for the BA.", "line": {"factory": True, "at": "triage"}},
        ]
        waits = factory.waiting(self.ws, rows, factory.load_cfg(self.ws), lands={4: None, 5: None, 6: None, 9: None})
        got = [(w["kind"], w["number"], w["who"]) for w in waits if w["kind"] != "lesson"]
        self.assertEqual(got, [("gate", 4, "lead"), ("gate", 9, "ba"), ("task", 5, "you"), ("turn", 6, "you")])
        lead = waits[0]
        self.assertIn("Send the design to your lead", lead["do"])
        self.assertEqual(waits[2]["say"], "/chopchop:factory 5")
        self.assertEqual(waits[3]["say"], "/chopchop:factory 6")

    def test_home_stays_fast_with_many_features(self):
        import time
        for n in range(10, 70):
            folder = self.ws / "features" / ("%03d-PAY-%d-thing" % (n, n))
            fx.write(folder / "requirement.md", "---\nepic: PAY-%d\ntitle: Thing\n---\n\n# Thing\n" % n)
            fx.write(folder / "work" / "land.json", fx.LAND)
            fx.write(folder / "work" / "numbers.json", fx.NUMBERS)
        began = time.time()
        home = data.home(self.ws)
        took = time.time() - began
        self.assertEqual(len(home["features"]), 63)
        self.assertEqual(sum(1 for w in home["waiting"] if w["kind"] == "comment"), 61)
        self.assertLess(took, 8.0)


@unittest.skipUnless(NODE, "needs node to run the page functions")
class WaitingPage(unittest.TestCase):
    def test_waiting_list_says_what_to_do(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        waits = data.home(fx.build(tmp.name))["waiting"]
        got = run_page(DOM_FUNCS + ["ext", "icon", "commandBar", "copyButton", "waitHref", "waitList"],
                       DOM_CONSTS + ["ICONS", "WAIT_KIND", "WHO"],
                       "function fhash(n) { return '#/f/' + n; } function pad3(n) { return String(n).padStart(3, '0'); }"
                       "const b = waitList(%s); const e = waitList([]);"
                       "const hrefs = []; (function walk(n) { if (n.attrs && n.attrs.href) hrefs.push(n.attrs.href); (n.childNodes || []).forEach(walk); })(b);"
                       "console.log(JSON.stringify([txt(b), txt(e), hrefs]));" % json.dumps(waits))
        text, empty, hrefs = got
        for word in ("Waiting for a person: 3", "Approval", "Review comment", "Lesson", "approve the brief",
                     "/chopchop:factory 2", "Suggested reply: Not in this PR."):
            self.assertIn(word, text)
        self.assertIn("Nothing waits for a person", empty)
        self.assertEqual(hrefs, ["#/f/1/doc/brief", "#/f/2/review", "#/lessons"])

    def test_home_shows_the_waiting_list(self):
        self.assertIn("waitList(d.waiting", body(page(), "viewHome"))
        self.assertIn('id="nav-lessons"', page())


if __name__ == "__main__":
    unittest.main()
