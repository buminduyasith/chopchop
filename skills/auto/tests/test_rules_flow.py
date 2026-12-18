"""Review rules in the auto loop, on a v2 feature with the new config shape: the builder's brief,
the review pack, a must rule that becomes a fix, a should rule that becomes a note, the review
report, and extra reviewers picked by `for` and by `repos`."""

import json
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from test_auto import Base  # noqa: E402
from chopchoplib import events, features, layout, rules  # noqa: E402


class RulesFlowTest(Base):
    def setUp(self):
        super().setUp()
        (self.ws / "chopchop.yaml").write_text(
            "project:\n  name: refunds\n  base_branch: dev\n  knowledge: [../docs/architecture.md]\n"
            "repos:\n" + "".join("  %s:\n    path: %s\n" % (n, p) for n, p in self.repos.items()) +
            "review:\n  policy: [../docs/pr-review.md]\n  reviewers:\n"
            "    security:\n      policy: ../docs/security.md\n      for: [\"**/api/**\"]\n      agent: {model: opus}\n"
            "    ui:\n      policy: ../docs/ui.md\n      repos: [web]\n")
        rdir = self.ws / "rules"
        rdir.mkdir()
        (rdir / "all.yaml").write_text(
            "rules:\n  - for: \"**/*.java\"\n    rule: Money is always in cents.\n"
            "  - for: \"src/api/**\"\n    rule: Endpoints log the request id.\n    level: should\n"
            "skip:\n  - \"**/generated/**\"\nbase:\n  off: [B18]\n")
        (rdir / "app.yaml").write_text("rules:\n  - for: \"src/contract/**\"\n    rule: Contracts are immutable.\n")
        (rdir / "learned.yaml").write_text("rules:\n  - repo: web\n    for: \"**/*\"\n    rule: Only for web.\n    from: PR 1\n")
        # make the feature v2: under features/, the design on top
        old = self.feature.path
        new = self.ws / "features" / old.name
        new.parent.mkdir()
        old.rename(new)
        (new / "design" / "design.md").rename(new / "design.md")
        for f in (new / "design").iterdir():
            (new / "work").mkdir(exist_ok=True)
            f.rename(new / "work" / f.name)
        (new / "design").rmdir()
        self.feature = features.resolve(self.ws, "1")
        self.work = self.feature.path / "work"
        self.fl = layout.feature(self.feature.path)

    def test_brief_pack_sort_and_report(self):
        self.assertTrue(self.fl.is_v2)
        self.auto("--start", "--only", "T01,T02")
        self.auto("--next")
        brief = (self.work / "auto" / "T01" / "brief.md").read_text()
        self.assertIn("## Review rules for your files", brief)
        # the files do not exist yet: the touch glob stands in for them
        self.assertIn("- **all:R1** (must, `**/*.java`): Money is always in cents. Files: `src/contract/**`.", brief)
        self.assertIn("- **app:R1** (must, `src/contract/**`): Contracts are immutable.", brief)
        self.assertNotIn("all:R2", brief)       # src/api is not this task's
        self.assertNotIn("Only for web", brief)  # a learned rule for another repo
        self.assertIn("--rules <file>", brief)
        self.assertIn("B2 empty, zero, huge and missing values are handled", brief)
        self.assertNotIn("B18 nothing clearly wasteful", brief)  # switched off
        self.assertIn("- `%s`" % (self.ws.resolve().parent / "docs" / "pr-review.md"), brief)
        self.assertIn("## Knowledge", brief)
        self.assertIn("- `%s`" % (self.ws.resolve().parent / "docs" / "architecture.md"), brief)

        self.build("T01", "app", {"src/contract/Money.java": "class Money { long cents; }\n"})
        out = self.auto("--review", "T01")
        self.assertIn("Rules:    2 team rules (all:R1, app:R1), 17 base checks on", out)
        self.assertNotIn("Extra:", out)  # no api file, not the web repo
        pack = (self.work / "auto" / "T01" / "review-1" / "pack.md").read_text()
        self.assertIn("## Review rules", pack)
        self.assertIn("- **all:R1** (must, `**/*.java`): Money is always in cents. Files: `src/contract/Money.java`.", pack)
        self.assertIn("Switched off in rules/all.yaml: B18. Do not raise them.", pack)
        self.assertIn("## Policy documents", pack)
        self.assertIn("## Knowledge", pack)
        out = self.review("T01", [
            {"file": "src/contract/Money.java", "line": 1, "kind": "approach", "severity": "medium", "group": "park",
             "rule": "all:R1", "what": "Money uses a double"},
            {"file": "src/contract/Money.java", "kind": "bug", "rule": "B18", "what": "A loop"}])
        self.assertIn("Sorted:   1 fix, 0 park, 0 stop", out)  # a broken must rule is a fix, B18 is off
        fix = (self.work / "auto" / "T01" / "fix-1.md").read_text()
        self.assertIn("[team-rule, medium, all:R1] src/contract/Money.java:1. Money uses a double.", fix)
        report = json.loads(self.fl.review_report("T01").read_text())
        self.assertEqual(report["verdict"], "fixed")
        self.assertEqual([(r["id"], r["result"]) for r in report["rules"]], [("all:R1", "broken"), ("app:R1", "pass")])
        self.build("T01", "app", {"src/contract/Money.java": "final class Money { long cents; }\n"})
        self.auto("--review", "T01")
        self.assertIn("Next:     --test T01", self.review("T01", []))
        report = json.loads(self.fl.review_report("T01").read_text())
        self.assertEqual((report["rounds"], report["findings"][0]["state"]), (2, "fixed"))
        self.stage_test("T01")
        self.auto("--commit", "T01")

        # T02 touches src/api/**: the should rule and the security reviewer join in
        self.auto("--next")
        self.build("T02", "app", {"src/api/Refund.java": "class Refund {}\n", "src/generated/Api.java": "class Api {}\n"})
        out = self.auto("--review", "T02")
        self.assertIn("all:R2", out)
        self.assertIn("Extra:    security reviewer (model: opus): ", out)
        self.assertIn("When all are back: --sort T02", out)
        extra = self.work / "auto" / "T02" / "review-1-security"
        epack = (extra / "pack.md").read_text()
        self.assertIn("## You are the security reviewer", epack)
        self.assertIn(str(self.ws.resolve().parent / "docs" / "security.md"), epack)
        pack = (self.work / "auto" / "T02" / "review-1" / "pack.md").read_text()
        self.assertIn("Never reviewed (`skip`): `src/generated/Api.java`.", pack)
        self.assertIn("review-1-security/findings.json. The reviewer writes them there.", self.review("T02", [], code=2))  # the security findings are not there yet
        (extra / "findings.json").write_text(json.dumps({"findings": [
            {"file": "src/api/Refund.java", "kind": "security", "severity": "high", "group": "fix", "rule": "B7",
             "what": "Nobody checks who may refund"}]}))
        out = self.review("T02", [{"file": "src/api/Refund.java", "kind": "bug", "rule": "all:R2",
                                   "what": "No request id in the log"}])
        self.assertIn("Sorted:   1 fix, 0 park, 0 stop, 1 note", out)
        report = json.loads(self.fl.review_report("T02").read_text())
        self.assertEqual(report["notes"], ["all:R2 (should): No request id in the log. Left as a note."])
        self.assertEqual({b["id"]: b["result"] for b in report["base"]}["B7"], "broken")
        self.assertEqual([f["reviewer"] for f in report["findings"]], ["security", "base"])
        self.assertEqual(rules.pr_notes([self.fl.review_report("T02")]),
                         ["T02: all:R2 (should): No request id in the log. Left as a note."])
        # round 2: only the reviewer that asked for a fix comes back
        self.build("T02", "app", {"src/api/Refund.java": "class Refund { void check() {} }\n"})
        out = self.auto("--review", "T02")
        self.assertIn("Extra:    security reviewer", out)
        self.assertEqual(self.state()["tasks"]["T02"]["notes"], ["all:R2 (should): No request id in the log"])
        self.assertIn("rule", [e["kind"] for e in events.read(self.feature)])

    def test_extra_reviewer_by_repo(self):
        self.auto("--start", "--only", "T03")
        self.auto("--next")
        brief = (self.work / "auto" / "T03" / "brief.md").read_text()
        self.assertIn("Only for web", brief)  # the learned rule for web
        self.build("T03", "web", {"src/ui/Button.tsx": "export const B = 1\n"})
        out = self.auto("--review", "T03")
        self.assertIn("Extra:    ui reviewer (model: sonnet): ", out)
        self.assertNotIn("security", out)

    def test_a_broken_rule_file_does_not_stop_the_review(self):
        (self.ws / "rules" / "app.yaml").write_text("rules:\n  - for: \"**/*\"\n    rule: x\n    level: sometimes\n")
        self.auto("--start", "--only", "T01")
        self.auto("--next")
        self.build("T01", "app", {"src/contract/Money.java": "class Money {}\n"})
        out = self.auto("--review", "T01")
        self.assertIn("Problem:  rules/app.yaml line 4: rule 1: level is 'sometimes'.", out)
        self.assertIn("Rules:    1 team rule (all:R1)", out)


if __name__ == "__main__":
    unittest.main()
