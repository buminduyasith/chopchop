"""rules.py: the base review, the team's rule files, the matcher, the report and the lesson candidates."""

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))

from chopchoplib import config as configlib  # noqa: E402
from chopchoplib import review, rules  # noqa: E402

EXAMPLE = HERE.parents[2] / "docs" / "factory" / "examples" / "platform" / "_chopchop.example"


class GlobTest(unittest.TestCase):
    def test_each_glob_form(self):
        yes = [("**/*.java", "A.java"), ("**/*.java", "src/a/b/A.java"), ("src/*.py", "src/a.py"),
               ("src/**", "src/a/b/c.txt"), ("src/**/x.py", "src/x.py"), ("src/**/x.py", "src/a/b/x.py"),
               ("src/?.py", "src/a.py"), ("src/*.{js,ts}", "src/a.ts"), ("src/{api,web}/**", "src/web/a.js"),
               ("*.java", "deep/in/A.java"), ("**/migrations/**", "migrations/V1.sql"), ("./src/*.py", "src/a.py"),
               ("**/*", "any/thing.txt"), ("**/*mapper*.xml", "res/userMapper.xml")]
        no = [("src/*.py", "src/a/b.py"), ("src/?.py", "src/ab.py"), ("src/*.{js,ts}", "src/a.py"),
              ("src/{api,web}/**", "src/db/a.js"), ("**/*.java", "A.javax"), ("src/**", "lib/src/a")]
        for pattern, path in yes:
            self.assertTrue(rules.glob_match(pattern, path), "%s should match %s" % (pattern, path))
        for pattern, path in no:
            self.assertFalse(rules.glob_match(pattern, path), "%s should not match %s" % (pattern, path))
        self.assertTrue(rules.glob_match(["*.md", "**/*.py"], "a/b.py"))


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.ws = self.root / "_chopchop"
        self.ws.mkdir()
        self.repo = self.root / "payments-api"
        self.repo.mkdir()
        (self.ws / "chopchop.yaml").write_text("project: {name: pay, base_branch: dev}\n"
                                              "repos:\n  payments-api:\n    path: ../payments-api\n"
                                              "  payments-web:\n    path: ../payments-web\n")
        (self.ws / "rules").mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name, text):
        p = self.ws / "rules" / name
        p.write_text(text)
        return p


class NeverTest(Base):
    def test_never_names_reach_the_brief_and_flag_a_line(self):
        from chopchoplib import config
        self.write("all.yaml", "rules:\n  - for: \"src/cli.py\"\n    rule: Use BadParameter.\n"
                               "    never: [ClickException]\n")
        m = rules.match(self.ws, "payments-api", ["src/cli.py"], self.repo)
        self.assertIn("  Never use: `ClickException`", rules.brief_lines(m))
        hits = rules.never_problems(self.ws, "payments-api", ["src/cli.py"],
                                    "ok\nraise click.ClickException('x')\nMyClickExceptionish", self.repo)
        self.assertEqual(hits, [("all:R1", "ClickException", 2)])
        self.assertEqual(rules.never_problems(self.ws, "payments-api", ["src/other.py"], "ClickException", self.repo), [])
        path, n = rules.writer_brief(self.ws, config.load(self.ws), self.root / "w.md")
        self.assertEqual(n, 2)                     # the rule shows for both repos
        self.assertIn("Policy documents", Path(path).read_text())
        self.write("all.yaml", "rules:\n  - for: \"**\"\n    rule: x.\n    never: 3\n")
        with self.assertRaises(rules.RulesError):
            rules.load(self.ws, "payments-api", self.repo)


class MatchTest(Base):
    def test_the_example_files(self):
        for f in (EXAMPLE / "rules").glob("*.yaml"):
            shutil.copy(str(f), str(self.ws / "rules" / f.name))
        m = rules.match(self.ws, "payments-api", ["./src/refund/RefundService.java", "src/generated/Api.java",
                                                  "src/api/controller/RefundController.java", "db/migrations/V12.sql"])
        ids = [r["id"] for r in m["rules"]]
        self.assertEqual(ids, ["all:R1", "all:R2", "payments-api:R1", "payments-api:R2", "learned:R1"])
        by = {r["id"]: r for r in m["rules"]}
        self.assertEqual(by["all:R1"]["files"], ["src/refund/RefundService.java", "src/api/controller/RefundController.java",
                                                 "db/migrations/V12.sql"])
        self.assertEqual(by["all:R2"]["level"], "should")
        self.assertEqual(by["all:R2"]["files"], ["db/migrations/V12.sql"])
        self.assertEqual(by["payments-api:R2"]["files"], [])  # listed, matched nothing
        self.assertEqual(by["learned:R1"]["from"], "PR 212, a lead's comment, 2026-12-10")
        self.assertEqual(by["learned:R1"]["files"], ["src/api/controller/RefundController.java"])
        self.assertEqual(m["skipped"], ["src/generated/Api.java"])  # skip: never reviewed
        self.assertTrue(all(b["on"] for b in m["base"]))
        self.assertEqual(len(m["base"]), 18)
        self.assertEqual(set(by["all:R1"]), {"id", "source", "for", "rule", "level", "from", "never", "files"})

    def test_learned_rules_for_another_repo_are_left_out(self):
        self.write("learned.yaml", "rules:\n  - repo: payments-web\n    for: \"**/*.tsx\"\n    rule: Buttons have a label.\n"
                                   "  - for: \"**/*\"\n    rule: Logs name the request id.\n    from: PR 9\n")
        api = rules.match(self.ws, "payments-api", ["a.tsx"])
        self.assertEqual([r["id"] for r in api["rules"]], ["learned:R2"])
        web = rules.match(self.ws, "payments-web", ["a.tsx"])
        self.assertEqual([r["id"] for r in web["rules"]], ["learned:R1", "learned:R2"])

    def test_stable_ids_and_levels(self):
        self.write("payments-api.yaml", "rules:\n  - for: \"**/*.java\"\n    rule: One.\n"
                                        "  - id: R7\n    for: \"**/*.java\"\n    rule: Seven.\n    level: should\n"
                                        "  - for: [\"**/*.sql\", \"**/*.xml\"]\n    rule: Three.\n    level: MUST\n")
        m = rules.match(self.ws, "payments-api", ["a.java", "b.sql"])
        self.assertEqual([(r["id"], r["level"], r["files"]) for r in m["rules"]], [
            ("payments-api:R1", "must", ["a.java"]), ("payments-api:R7", "should", ["a.java"]),
            ("payments-api:R3", "must", ["b.sql"])])

    def test_the_repo_carries_its_own_rules(self):
        (self.repo / ".chopchop").mkdir()
        (self.repo / ".chopchop" / "rules.yaml").write_text("rules:\n  - for: \"**/*.go\"\n    rule: Wrap errors.\n")
        m = rules.match(self.ws, "payments-api", ["cmd/main.go"])
        self.assertEqual([(r["id"], r["source"]) for r in m["rules"]],
                         [("payments-api.local:R1", "payments-api/.chopchop/rules.yaml")])

    def test_base_off_with_the_yaml_gotcha(self):
        self.write("all.yaml", "base:\n  off: [B18, b4]\n")  # PyYAML reads the key off as False
        m = rules.match(self.ws, "payments-api", ["a.py"])
        self.assertEqual([b["id"] for b in m["base"] if not b["on"]], ["B4", "B18"])
        self.assertNotIn("B18", rules.base_on(m))
        self.assertIn("Switched off in rules/all.yaml: B4, B18.", "\n".join(rules.base_lines(m)))
        # the built-in parser (no PyYAML) does the same
        data = configlib.mini_yaml("base:\n  off: [B18]\n")
        self.assertEqual(rules._off_list(data["base"]), (["B18"], False))
        self.assertEqual(rules._off_list({"off": ["B2"]}), (["B2"], False))

    def test_a_broken_file_names_the_file_the_line_and_the_fix(self):
        self.write("all.yaml", "rules:\n  - for: \"**/*\"\n    rule: Fine.\n  - for: \"**/*.py\"\n    rule: Odd.\n"
                               "    level: maybe\n  - for: \"**/*\"\n    rulee: typo\n    rule: x\nbase:\n  off: [B99]\n")
        with self.assertRaises(rules.RulesError) as e:
            rules.load(self.ws, "payments-api")
        text = str(e.exception)
        self.assertIn("rules/all.yaml line 6: rule 2: level is 'maybe'. Use must (blocks the commit) or should", text)
        self.assertIn("rules/all.yaml line 8: rule 3 has an unknown key 'rulee'.", text)
        self.assertIn("rules/all.yaml line 11: 'B99' is not a base check. Use B1 to B18.", text)
        self.write("payments-api.yaml", "rules:\n  - for: **/*.java\n    rule: x\n")  # a glob not in quotes
        with self.assertRaises(rules.RulesError) as e:
            rules.load(self.ws, "payments-api")
        self.assertIn("rules/payments-api.yaml", str(e.exception))
        self.assertIn("Put globs in quotes", str(e.exception))
        # not strict: the broken files are left out and named, the review goes on with the base checks
        rs = rules.load(self.ws, "payments-api", strict=False)
        self.assertEqual(rs.rules, [])
        self.assertEqual(len(rs.problems), 2)
        ctx = rules.context(self.ws, "payments-api", ["a.py"])
        self.assertEqual(len(ctx["match"]["base"]), 18)
        self.assertTrue(any("level is 'maybe'" in p for p in ctx["problems"]))

    def test_duplicate_ids_and_base_in_the_wrong_file(self):
        self.write("payments-api.yaml", "rules:\n  - id: R2\n    for: \"**/*\"\n    rule: a\n  - for: \"**/*\"\n    rule: b\n"
                                        "base:\n  off: [B1]\n")
        with self.assertRaises(rules.RulesError) as e:
            rules.load(self.ws, "payments-api")
        self.assertIn("rule 2 has the id R2, like rule 1", str(e.exception))
        self.assertIn("`base:` goes in rules/all.yaml only", str(e.exception))

    def test_no_rule_files_is_fine(self):
        shutil.rmtree(str(self.ws / "rules"))
        m = rules.match(self.ws, "payments-api", ["a.py"])
        self.assertEqual(m["rules"], [])
        self.assertEqual(rules.brief_lines(m), ["- No team rule matches these files."])

    def test_brief_lines_show_only_rules_with_files(self):
        self.write("all.yaml", "rules:\n  - for: \"**/*.py\"\n    rule: Type hints on new functions\n"
                               "  - for: \"**/*.java\"\n    rule: Never shown here.\nskip:\n  - \"gen/**\"\n")
        lines = "\n".join(rules.brief_lines(rules.match(self.ws, "payments-api", ["a.py", "gen/b.py"])))
        self.assertIn("- **all:R1** (must, `**/*.py`): Type hints on new functions. Files: `a.py`.", lines)
        self.assertNotIn("all:R2", lines)
        self.assertIn("Never reviewed (`skip`): `gen/b.py`.", lines)


class PlannedFilesTest(Base):
    def test_a_touch_glob_shows_the_rules_for_files_not_written_yet(self):
        self.write("all.yaml", "rules:\n  - for: \"**/*.java\"\n    rule: Java rule.\n"
                               "  - for: \"**/*.py\"\n    rule: Python rule.\n  - for: \"src/api/**\"\n    rule: Api rule.\n")
        ctx = rules.context(self.ws, "payments-api", [], touches=["src/api/*.java", "docs/notes.md"])
        hit = {r["id"]: r["files"] for r in rules.matched(ctx["match"])}
        self.assertEqual(hit, {"all:R1": ["src/api/*.java"], "all:R3": ["src/api/*.java"]})
        self.assertEqual(rules.probes(["src/contract/**"], ["**/*.java"]),
                         {"src/contract/x": "src/contract/**", "src/contract/x.java": "src/contract/**"})


class ReviewersTest(Base):
    REVIEWERS = [{"name": "security", "policy": "/p/sec.md", "for": ["**/auth/**", "**/*payment*"], "repos": [],
                  "agent": {"model": "opus", "effort": None}},
                 {"name": "ui", "policy": "/p/ui.md", "for": [], "repos": ["payments-web"], "agent": {}}]

    def test_picked_by_for_and_by_repos(self):
        got = rules.reviewers_for(self.REVIEWERS, "payments-api", ["src/auth/Login.java", "src/a.java"])
        self.assertEqual([(r["name"], r["files"]) for r in got], [("security", ["src/auth/Login.java"])])
        self.assertEqual(rules.reviewers_for(self.REVIEWERS, "payments-api", ["src/a.java"]), [])
        got = rules.reviewers_for(self.REVIEWERS, "payments-web", ["src/Button.tsx"])
        self.assertEqual([r["name"] for r in got], ["ui"])

    def test_from_the_config(self):
        (self.ws / "chopchop.yaml").write_text(
            "project: {name: pay, base_branch: dev}\nrepos:\n  payments-api:\n    path: ../payments-api\n"
            "review:\n  policy: [../docs/pr-review.md]\n  reviewers:\n    security:\n      policy: ../docs/sec.md\n"
            "      for: [\"**/auth/**\"]\n      agent: {model: opus}\n")
        ctx = rules.context(self.ws, "payments-api", ["src/auth/A.java"])
        self.assertEqual([r["name"] for r in ctx["reviewers"]], ["security"])
        self.assertEqual(ctx["reviewers"][0]["agent"]["model"], "opus")
        self.assertEqual(ctx["policy"], [str(self.root / "docs" / "pr-review.md")])
        self.assertEqual(ctx["lessons"], "ask")


class SortAndReportTest(Base):
    def setUp(self):
        super().setUp()
        self.write("all.yaml", "rules:\n  - for: \"**/*\"\n    rule: No secrets.\n"
                               "  - for: \"**/migrations/**\"\n    rule: A migration can run twice.\n    level: should\n"
                               "base:\n  off: [B18]\n")
        self.m = rules.match(self.ws, "payments-api", ["src/A.java", "db/migrations/V1.sql"])
        self.task = {"touches": ["src/**", "db/**"], "banned_paths": [], "banned_names": []}

    def test_must_is_a_fix_should_is_a_note(self):
        out = review.sort([
            {"file": "src/A.java", "line": 3, "kind": "approach", "group": "park", "rule": "all:R1", "what": "A key in code"},
            {"file": "db/migrations/V1.sql", "kind": "bug", "group": "fix", "rule": "all:R2", "what": "Runs twice badly"},
            {"file": "src/A.java", "kind": "bug", "rule": "b2", "what": "Zero is not checked"},
            {"file": "src/A.java", "kind": "bug", "rule": "B18", "what": "A query in a loop"},
            {"file": "src/A.java", "kind": "bug", "rule": "team:R9", "what": "Made up rule"},
        ], self.task, ["src/A.java", "db/migrations/V1.sql"], self.m)
        self.assertEqual([(i["what"], i["rule"], i["kind"]) for i in out["fix"]], [
            ("A key in code", "all:R1", "team-rule"), ("Zero is not checked", "B2", "bug"), ("Made up rule", None, "bug")])
        self.assertEqual([(i["what"], i["rule"]) for i in out["note"]], [("Runs twice badly", "all:R2")])
        self.assertEqual(out["park"], [])
        self.assertTrue(any("B18" in p and "switched off" in p for p in out["problems"]))
        self.assertTrue(any("team:R9" in p for p in out["problems"]))
        self.assertIn("[team-rule, medium, all:R1] src/A.java:3. A key in code.", review.one_line(out["fix"][0]))
        self.assertIn("Note:     1", "\n".join(review.sort_lines(out)))

    def test_a_must_rule_outside_the_task_is_still_parked(self):
        out = review.sort([{"file": "lib/B.java", "kind": "bug", "rule": "all:R1", "what": "A key"}],
                          dict(self.task, touches=["src/**"]), ["src/A.java"], self.m)
        self.assertEqual([i["reason"] for i in out["park"]], ["lib/B.java is outside the task's files"])

    def test_the_report_shape(self):
        r1 = review.sort([{"file": "src/A.java", "line": 4, "kind": "bug", "severity": "high", "rule": "all:R1", "what": "A key"},
                          {"file": "db/migrations/V1.sql", "kind": "bug", "rule": "all:R2", "what": "Runs twice badly"},
                          {"file": "src/A.java", "kind": "approach", "what": "Use a vault", "reviewer": "security"}],
                         self.task, [], self.m)
        r2 = review.sort([], self.task, [], self.m)
        rep = review.build_report("t03", "payments-api", [r1, r2], self.m)
        self.assertEqual(set(rep), {"version", "task", "repo", "rounds", "updated", "verdict", "rules", "base",
                                    "reviewers", "findings", "notes"})
        self.assertEqual((rep["task"], rep["rounds"], rep["verdict"]), ("T03", 2, "fixed"))
        self.assertEqual([(r["id"], r["level"], r["result"]) for r in rep["rules"]],
                         [("all:R1", "must", "broken"), ("all:R2", "should", "note")])
        self.assertEqual(rep["rules"][0]["files"], ["src/A.java", "db/migrations/V1.sql"])
        base = {b["id"]: b["result"] for b in rep["base"]}
        self.assertEqual((base["B2"], base["B18"]), ("pass", "off"))
        f1 = rep["findings"][0]
        self.assertEqual({k: f1[k] for k in ("id", "rule", "reviewer", "group", "severity", "file", "line", "state")},
                         {"id": "F1", "rule": "all:R1", "reviewer": "base", "group": "fix", "severity": "high",
                          "file": "src/A.java", "line": 4, "state": "fixed"})
        self.assertEqual([f["state"] for f in rep["findings"]], ["fixed", "parked", "note"])
        self.assertEqual(rep["rules"][0]["findings"], ["F1"])
        self.assertEqual(rep["notes"], ["all:R2 (should): Runs twice badly. Left as a note."])
        self.assertEqual(rep["reviewers"], [{"name": "base", "rounds": 2}, {"name": "security", "rounds": 1}])
        clean = review.build_report("T04", "payments-api", [r2], self.m)
        self.assertEqual(clean["verdict"], "clean")
        self.assertEqual(rules.pr_notes([rep, clean]), ["T03: all:R2 (should): Runs twice badly. Left as a note."])


class LessonTest(Base):
    def report(self, tid, broken):
        return {"version": 1, "task": tid, "repo": "payments-api", "rules": [],
                "base": [{"id": b, "result": "broken", "findings": ["F1"]} for b in broken]}

    def test_the_same_rule_in_three_tasks_is_a_candidate(self):
        feature = self.ws / "features" / "001-PAY-120-refund-reason"
        reviews = feature / "work" / "reviews"
        reviews.mkdir(parents=True)
        for tid, broken in (("T01", ["B2"]), ("T02", ["B2", "B5"]), ("T03", ["B2"])):
            (reviews / ("%s.json" % tid)).write_text(json.dumps(self.report(tid, broken)))
        self.assertEqual(rules.write_repeat_candidates(self.ws, feature, "off"), [])
        made = rules.write_repeat_candidates(self.ws, feature, "ask")
        self.assertEqual(len(made), 1)
        c = json.loads(made[0].read_text())
        self.assertEqual((c["signal"], c["feature"], c["state"]), ("repeat_finding", "001-PAY-120-refund-reason", "candidate"))
        self.assertEqual(c["proposal"]["lands_in"], "notes/payments-api.md")
        self.assertRegex(c["id"], r"^\d{8}-\d{6}-001-1$")
        self.assertEqual(made[0].parent, self.ws / "lessons" / "inbox")
        self.assertEqual(rules.write_repeat_candidates(self.ws, feature, "ask"), [])  # once per feature and id


if __name__ == "__main__":
    unittest.main()
