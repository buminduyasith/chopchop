"""The proof (check --proof): spec match, one extra build round, tests and rules numbers, proof.md."""

import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))

import chopchop_check  # noqa: E402
from chopchoplib import events, layout, proof  # noqa: E402

CONFIG = """project:
  name: shop
  base_branch: main
repos:
  api:
    path: ../api
    checks:
      test: {test}
"""
TEST_CMD = "python3 -m unittest discover -s tests"

SPEC = {"version": 1, "title": "Refund reason",
        "rules": [{"id": "R-1", "text": "A refund needs a reason.", "stories": ["PAY-2"]}],
        "packages": [{"id": "P1", "repo": "api", "title": "Reason", "rules": ["R-1"],
                      "files": [{"path": "src/refund.py", "change": "new", "what": "the refund with a reason"}],
                      "tests": [{"name": "refuses_empty_reason", "level": "unit", "file": "tests/test_refund.py",
                                 "proves": "an empty reason is refused", "rules": ["R-1"]}]}]}
IDS = ["R-1", "file:api/src/refund.py", "test:api/refuses_empty_reason"]


def git(path, *args):
    out = subprocess.run(["git"] + list(args), cwd=str(path), capture_output=True, text=True)
    if out.returncode:
        raise AssertionError("git %s: %s" % (" ".join(args), out.stderr))
    return out.stdout.strip()


class Base(unittest.TestCase):
    config = CONFIG.format(test=TEST_CMD)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.ws = self.root / "_chopchop"
        self.ws.mkdir()
        (self.ws / "chopchop.yaml").write_text(self.config)
        self.repo = self.root / "api"
        self.make_repo()
        self.feature = self.ws / "features" / "001-PAY-2-refund-reason"
        (self.feature / "work").mkdir(parents=True)
        (self.feature / "requirement.md").write_text("---\nepic: \"PAY-2\"\ntitle: \"Refund reason\"\n---\n# Refund reason\n")
        (self.feature / "spec.md").write_text("# Spec\n")
        (self.feature / "work" / "spec.json").write_text(json.dumps(SPEC))
        self.fl = layout.feature(self.feature)

    def tearDown(self):
        self.tmp.cleanup()

    def make_repo(self):
        r = self.repo
        (r / "tests").mkdir(parents=True)
        git(r, "init", "-q", "-b", "main")
        git(r, "config", "user.email", "t@example.com")
        git(r, "config", "user.name", "Tester")
        (r / "tests" / "__init__.py").write_text("")
        (r / "tests" / "test_old.py").write_text(
            "import unittest\n\n\nclass Old(unittest.TestCase):\n    def test_old(self):\n        self.assertTrue(True)\n")
        git(r, "add", "-A")
        git(r, "commit", "-q", "-m", "feat: start")
        git(r, "checkout", "-q", "-b", "feature/PAY-2-refund-reason")
        (r / "src").mkdir()
        (r / "src" / "refund.py").write_text("def refund(reason):\n    if not reason:\n        raise ValueError('reason')\n")
        (r / "tests" / "test_refund.py").write_text(
            "import unittest\n\n\nclass Refund(unittest.TestCase):\n"
            "    def test_refuses_empty_reason(self):\n        self.assertTrue(True)\n\n"
            "    def test_takes_a_reason(self):\n        self.assertTrue(True)\n")
        git(r, "add", "-A")
        git(r, "commit", "-q", "-m", "feat: refund reason")

    def cli(self, *argv, code=0):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            got = chopchop_check.main(list(argv) + ["--workspace", str(self.ws)])
        self.assertEqual(got, code, "exit %s\nstdout:\n%s\nstderr:\n%s" % (got, out.getvalue(), err.getvalue()))
        return out.getvalue() + err.getvalue()

    def results(self, **results):
        """Write the spec-checker's results. Default: built."""
        items = []
        for i in IDS:
            r = results.get(i, "built")
            items.append({"id": i, "result": r, "where": "api/src/refund.py:1" if r != "missing" else None,
                          "note": None if r == "built" else "The reason is not checked in the API."})
        path = self.root / ("results-%d.json" % len(list(self.root.glob("results-*.json"))))
        path.write_text(json.dumps({"items": items}))
        return str(path)

    def data(self):
        return json.loads(self.fl.proof_data.read_text())


class CleanMatch(Base):
    def test_clean_match_writes_proof(self):
        out = self.cli("1", "--proof")
        self.assertIn("spec match round 1, 3 items", out)
        self.assertIn("chopchop:spec-checker", out)
        pack = proof.run_dir(self.feature) / "match-1"
        self.assertTrue((pack / "pack.md").is_file())
        self.assertEqual([i["id"] for i in json.loads((pack / "items.json").read_text())], IDS)
        self.assertIn("src/refund.py", (pack / "diff-api.patch").read_text())
        self.assertEqual(self.data()["state"], "running")
        self.assertIsNone(proof.pr_section(self.feature))

        out = self.cli("1", "--proof", "--match", self.results())
        self.assertIn("Proof:", out)
        d = self.data()
        self.assertEqual(d["state"], "done")
        self.assertEqual(d["version"], 1)
        self.assertEqual(d["tests"]["new"], 2)
        self.assertEqual(d["tests"]["total"], 3)
        self.assertEqual(d["tests"]["passed"], 3)
        self.assertEqual(d["tests"]["failed"], 0)
        self.assertEqual(d["tests"]["repos"]["api"], {"new": 2, "total": 3, "passed": 3, "failed": 0})
        self.assertEqual(d["spec_match"]["built"], 3)
        self.assertEqual(d["spec_match"]["missing"], 0)
        self.assertEqual(d["spec_match"]["rounds"], 1)
        self.assertEqual(d["not_proved"], [])
        self.assertIn("### Proof", d["pr_section"])
        md = (self.feature / "proof.md").read_text()
        self.assertTrue(md.startswith("# Proof"))
        self.assertIn("## Summary", md)
        self.assertNotIn("—", md)
        self.assertIn("Nothing. Every item was proved.", md)
        kinds = [e["kind"] for e in events.read(self.feature)]
        self.assertIn("proof", kinds)

    def test_while_waiting_it_says_where_it_stands(self):
        self.cli("1", "--proof")
        out = self.cli("1", "--proof")
        self.assertIn("waiting for the spec match, round 1", out)

    def test_bad_results_are_refused(self):
        self.cli("1", "--proof")
        bad = self.root / "bad.json"
        bad.write_text(json.dumps({"items": [{"id": "R-1", "result": "built"},
                                             {"id": "R-9", "result": "built", "where": "api/x"},
                                             {"id": "file:api/src/refund.py", "result": "maybe"}]}))
        out = self.cli("1", "--proof", "--match", str(bad), code=2)
        self.assertIn("R-1: a built item needs 'where'", out)
        self.assertIn("'R-9' is not an item of the pack", out)
        self.assertIn("result must be one of", out)
        self.assertIn("test:api/refuses_empty_reason has no result", out)
        self.assertEqual(self.data()["state"], "running")

    def test_failing_tests_are_counted_and_not_proved(self):
        (self.repo / "tests" / "test_refund.py").write_text(
            "import unittest\n\n\nclass Refund(unittest.TestCase):\n"
            "    def test_refuses_empty_reason(self):\n        self.assertTrue(False)\n\n"
            "    def test_takes_a_reason(self):\n        self.assertTrue(True)\n")
        git(self.repo, "commit", "-qam", "feat: break a test")
        self.cli("1", "--proof")
        self.cli("1", "--proof", "--match", self.results())
        d = self.data()
        self.assertEqual(d["tests"]["failed"], 1)
        self.assertEqual(d["tests"]["passed"], 2)
        self.assertTrue(any("The tests of api fail" in x for x in d["not_proved"]))
        self.assertIn("1 fail", d["pr_section"])


class ExtraRound(Base):
    def builder(self, report=None):
        """What the builder agent does: change code in the repo and write its report."""
        (self.repo / "src" / "reason.py").write_text("def check(reason):\n    return bool(reason)\n")
        st = proof.load_state(self.feature)
        Path(st["fix"]["api"]["report"]).write_text(json.dumps(report or {
            "task": "proof", "ok": True, "blocked": None, "files": ["src/reason.py"], "tests": [],
            "notes": "reason check", "commit": "feat: check the refund reason"}))

    def test_missing_item_is_built_in_the_one_extra_round(self):
        self.cli("1", "--proof")
        out = self.cli("1", "--proof", "--match", self.results(**{"R-1": "missing"}))
        self.assertIn("went back to the build", out)
        self.assertIn("chopchop:builder", out)
        self.assertEqual(self.data()["state"], "back")
        st = proof.load_state(self.feature)
        brief = Path(st["fix"]["api"]["brief"]).read_text()
        self.assertIn("R-1", brief)
        self.assertIn("The reason is not checked in the API.", brief)
        self.assertIn(TEST_CMD, brief)
        before = git(self.repo, "rev-list", "--count", "HEAD")

        self.builder()
        out = self.cli("1", "--proof", "--built")
        self.assertIn("Commit:   api", out)
        self.assertEqual(int(git(self.repo, "rev-list", "--count", "HEAD")), int(before) + 1)
        self.assertEqual(git(self.repo, "log", "-1", "--format=%s"), "feat: check the refund reason")
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")
        self.assertTrue((proof.run_dir(self.feature) / "match-2" / "pack.md").is_file())

        self.cli("1", "--proof", "--match", self.results())
        d = self.data()
        self.assertEqual(d["state"], "done")
        self.assertEqual(d["spec_match"]["rounds"], 2)
        self.assertEqual(d["spec_match"]["built"], 3)
        self.assertEqual(d["not_proved"], [])
        self.assertTrue(d["fixes"][0]["ok"])
        self.assertIn("after one extra build round", d["pr_section"])

    def test_leftover_after_the_round_lands_in_not_proved(self):
        self.cli("1", "--proof")
        self.cli("1", "--proof", "--match", self.results(**{"R-1": "missing", "test:api/refuses_empty_reason": "partly"}))
        self.builder()
        self.cli("1", "--proof", "--built")
        # Still missing after the one round: no second round, it is listed.
        out = self.cli("1", "--proof", "--match", self.results(**{"R-1": "missing"}))
        self.assertIn("Not proved: R-1 (rule) is not built", out)
        d = self.data()
        self.assertEqual(d["state"], "done")
        self.assertEqual(d["spec_match"]["missing"], 1)
        self.assertEqual(len(d["not_proved"]), 1)
        self.assertIn("R-1 (rule) is not built: The reason is not checked in the API.", d["not_proved"][0])
        self.assertIn("Not proved:", d["pr_section"])
        md = (self.feature / "proof.md").read_text()
        self.assertIn("## Not proved", md)
        self.assertIn("R-1 (rule) is not built", md)

    def test_failing_check_in_the_round_commits_nothing(self):
        self.cli("1", "--proof")
        self.cli("1", "--proof", "--match", self.results(**{"R-1": "missing"}))
        (self.repo / "tests" / "test_bad.py").write_text(
            "import unittest\n\n\nclass Bad(unittest.TestCase):\n    def test_bad(self):\n        self.fail('no')\n")
        self.builder()
        before = git(self.repo, "rev-list", "--count", "HEAD")
        out = self.cli("1", "--proof", "--built")
        self.assertIn("Not built: api: the test check fails", out)
        self.assertEqual(git(self.repo, "rev-list", "--count", "HEAD"), before)
        self.cli("1", "--proof", "--match", self.results(**{"R-1": "missing"}))
        d = self.data()
        self.assertTrue(any("did not land" in x for x in d["not_proved"]))

    def test_blocked_builder_commits_nothing(self):
        self.cli("1", "--proof")
        self.cli("1", "--proof", "--match", self.results(**{"R-1": "missing"}))
        st = proof.load_state(self.feature)
        Path(st["fix"]["api"]["report"]).write_text(json.dumps({"ok": False, "blocked": "the API has no reason field"}))
        out = self.cli("1", "--proof", "--built")
        self.assertIn("the builder could not build it: the API has no reason field", out)


class Rules(Base):
    def reports(self):
        self.fl.reviews_dir.mkdir(parents=True, exist_ok=True)
        (self.fl.review_report("T01")).write_text(json.dumps({
            "version": 1, "task": "T01", "repo": "api", "verdict": "fixed",
            "rules": [{"id": "all:R1", "level": "must", "files": ["src/refund.py"], "result": "pass", "findings": []},
                      {"id": "api:R1", "level": "must", "files": ["src/refund.py"], "result": "broken", "findings": ["F2"]},
                      {"id": "all:R2", "level": "should", "files": ["src/refund.py"], "result": "note", "findings": []}],
            "base": [{"id": "B2", "result": "pass", "findings": []}, {"id": "B18", "result": "off", "findings": []}],
            "findings": [{"id": "F2", "rule": "api:R1", "group": "fix", "state": "fixed"}],
            "notes": ["all:R2 (should): the migration cannot run twice."]}))
        (self.fl.review_report("T02")).write_text(json.dumps({
            "version": 1, "task": "T02", "repo": "api", "verdict": "stopped",
            "rules": [{"id": "api:R1", "level": "must", "files": ["src/reason.py"], "result": "broken", "findings": ["F1"]}],
            "base": [{"id": "B1", "result": "pass", "findings": []}],
            "findings": [{"id": "F1", "rule": "api:R1", "group": "fix", "state": "open",
                          "text": "reason is not checked for null."}], "notes": []}))
        # trial 1, issue 11: a base check whose only finding was parked as an idea is not broken
        (self.fl.review_report("T03")).write_text(json.dumps({
            "version": 1, "task": "T03", "repo": "api", "verdict": "clean", "rules": [],
            "base": [{"id": "B2", "result": "broken", "findings": ["F9"]}],
            "findings": [{"id": "F9", "rule": "B2", "group": "park", "state": "parked", "text": "an upper limit"}],
            "notes": []}))

    def test_numbers_from_review_reports(self):
        self.reports()
        n = proof.rules_numbers(proof.review_reports(self.feature))
        self.assertEqual(n["checked"], 7)
        self.assertEqual(n["broken"], 1)
        self.assertEqual(n["broken_lines"], ["T02 api:R1: reason is not checked for null."])
        self.assertEqual(n["fixed"], 1)
        self.assertEqual(n["notes"], 1)
        self.assertEqual(n["note_lines"], ["T01: all:R2 (should): the migration cannot run twice."])

    def test_rules_in_proof_data_and_md(self):
        self.reports()
        self.cli("1", "--proof")
        self.cli("1", "--proof", "--match", self.results())
        d = self.data()
        self.assertEqual(d["rules"]["checked"], 7)
        self.assertEqual(d["rules"]["broken"], 1)
        self.assertEqual(d["rules"]["notes"], 1)
        self.assertIn("Still broken after review: T02 api:R1: reason is not checked for null.", d["not_proved"])
        self.assertIn("Rules: 7 checked, 1 broken (T02 api:R1: reason is not checked for null.), 1 fixed in review, "
                      "1 note.", d["pr_section"])
        self.assertIn("the migration cannot run twice", (self.feature / "proof.md").read_text())
        # item (g): the broken rule is named in proof.md and the PR text, never a bare "1 broken"
        md = (self.feature / "proof.md").read_text()
        self.assertIn("T02 api:R1: reason is not checked for null.", md)
        self.assertNotRegex(md + d["pr_section"], r"1 broken(?! \()")


class Skip(Base):
    config = CONFIG.format(test=TEST_CMD) + "proof:\n  spec_match: false\n"

    def test_spec_match_off_still_counts_tests_and_rules(self):
        out = self.cli("1", "--proof")
        self.assertNotIn("spec-checker", out)
        d = self.data()
        self.assertEqual(d["state"], "done")
        self.assertIsNone(d["spec_match"])
        self.assertEqual(d["tests"]["new"], 2)
        self.assertEqual(d["tests"]["total"], 3)
        self.assertIn("checked", d["rules"])
        self.assertIn("Spec match: switched off", d["pr_section"])
        self.assertIn("proof.spec_match: false", (self.feature / "proof.md").read_text())

    def test_no_run_does_not_run_the_suite(self):
        self.cli("1", "--proof", "--no-run")
        d = self.data()
        self.assertIsNone(d["tests"]["total"])
        self.assertEqual(d["tests"]["new"], 2)
        self.assertIn("The test suites were not run for this proof.", d["not_proved"])


class NoSpec(Base):
    def test_no_spec_json_is_not_proved(self):
        self.fl.spec_json.unlink()
        self.cli("1", "--proof")
        d = self.data()
        self.assertEqual(d["state"], "done")
        self.assertIn("There is no spec.json, so nothing was matched against the spec.", d["not_proved"])


class Worktree(Base):
    def test_uses_the_feature_worktree(self):
        git(self.repo, "checkout", "-q", "main")
        tree = layout.workspace(self.ws).worktree(self.feature.name, "api")
        tree.parent.mkdir(parents=True)
        git(self.repo, "worktree", "add", "-q", str(tree), "feature/PAY-2-refund-reason")
        self.cli("1", "--proof")
        pack = (proof.run_dir(self.feature) / "match-1" / "pack.md").read_text()
        self.assertIn(str(tree), pack)
        self.cli("1", "--proof", "--match", self.results())
        self.assertEqual(self.data()["tests"]["new"], 2)


class DesignCheckV2(Base):
    def test_design_check_of_a_v2_feature_goes_to_work(self):
        (self.feature / "design.md").write_text("# Design\n\n## 1. Rules\n\nA reason is needed.\n")
        out = json.loads(self.cli("1", "--prepare", "--json"))
        self.assertEqual([Path(d["file"]).name for d in out["design"]], ["design.md", "spec.md"])
        self.assertTrue(out["report"].endswith("001-PAY-2-refund-reason/work/check.md"))
        path = self.root / "findings.json"
        path.write_text(json.dumps({"requirements": [{"id": "R1", "text": "A reason", "source": "requirement.md:1"}],
                                    "coverage": [{"req": "R1", "status": "covered", "design": "design.md 1"}],
                                    "findings": []}))
        self.cli("--write", str(path), "1")
        self.assertTrue((self.feature / "work" / "check.md").is_file())
        self.assertFalse((self.feature / "proof.md").exists())


class V1(unittest.TestCase):
    def test_v1_proof_keeps_check_md(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp) / "_chopchop"
            f = ws / "001-PAY-1-old"
            (f / "requirements").mkdir(parents=True)
            (f / "requirements" / "requirement.md").write_text("---\nepic: \"PAY-1\"\n---\n# Old\n")
            (f / "check.md").write_text("# Check\n")
            (ws / "chopchop.yaml").write_text("team: t\nbase_branch: dev\nrepos: []\n")
            self.assertEqual(proof.human_path(f), f / "work" / "proof.md")
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = chopchop_check.main(["1", "--proof", "--no-run", "--workspace", str(ws)])
            self.assertEqual(code, 0, err.getvalue())
            self.assertEqual((f / "check.md").read_text(), "# Check\n")
            self.assertTrue((f / "work" / "proof.md").is_file())
            self.assertEqual(json.loads((f / "work" / "proof-data.json").read_text())["state"], "done")


class Library(unittest.TestCase):
    def test_parse_tests(self):
        self.assertEqual(proof.parse_tests("Ran 12 tests in 0.1s\n\nOK"), {"total": 12, "passed": 12, "failed": 0})
        self.assertEqual(proof.parse_tests("Ran 4 tests\nFAILED (failures=1, errors=1)"),
                         {"total": 4, "passed": 2, "failed": 2})
        self.assertEqual(proof.parse_tests("===== 3 passed, 1 failed in 0.2s ====="), {"total": 4, "passed": 3, "failed": 1})
        self.assertEqual(proof.parse_tests("Tests:       1 failed, 9 passed, 10 total"),
                         {"total": 10, "passed": 9, "failed": 1})
        self.assertEqual(proof.parse_tests("Tests run: 5, Failures: 0, Errors: 0, Skipped: 0\n"
                                           "Tests run: 20, Failures: 1, Errors: 0, Skipped: 0"),
                         {"total": 20, "passed": 19, "failed": 1})
        self.assertEqual(proof.parse_tests("test result: ok. 7 passed; 0 failed; 0 ignored"),
                         {"total": 7, "passed": 7, "failed": 0})
        self.assertIsNone(proof.parse_tests("BUILD SUCCESSFUL"))

    def test_new_tests_counts_only_test_files(self):
        diff = ("+++ b/src/a.py\n+def test_not_a_test():\n"
                "+++ b/tests/test_a.py\n+    def test_one(self):\n+    x = 1\n"
                "+++ b/web/a.test.ts\n+  it('works', () => {})\n+test(\"two\", () => {})\n"
                "+++ b/src/test/java/AThing.java\n+    @Test\n")
        self.assertEqual(proof.new_tests(diff), 4)

    def test_spec_items(self):
        items = proof.spec_items(dict(SPEC, contracts=[{"id": "C-1", "name": "POST /refunds", "kind": "api", "repo": "api"}],
                                      journeys=[{"id": "J1", "title": "Refund with a reason", "repo": "web"}]))
        self.assertEqual([i["id"] for i in items], ["R-1", "C-1", "file:api/src/refund.py",
                                                    "test:api/refuses_empty_reason", "J1"])
        self.assertEqual(items[0]["repos"], ["api"])
        self.assertEqual({i["kind"] for i in items}, set(proof.KINDS))

    def test_pr_section_from_data(self):
        text = proof.section({"tests": {"new": 12, "total": 340, "passed": 340, "failed": 0},
                              "rules": {"checked": 14, "broken": 0, "notes": 1},
                              "spec_match": {"built": 9, "partly": 1, "missing": 0, "rounds": 1},
                              "not_proved": ["The refund email was not sent in a test."]})
        self.assertIn("- Tests: 12 new, 340 in all, all pass.", text)
        self.assertIn("- Rules: 14 checked, none broken, 1 note.", text)
        self.assertIn("- Spec match: 9 built, 1 partly, 0 missing.", text)
        self.assertIn("  - The refund email was not sent in a test.", text)
        self.assertNotIn("—", text)


if __name__ == "__main__":
    unittest.main()
