"""The example workspace in docs/factory/examples/ must load with the real code, so the examples
the README points to can never go out of date without a test failing."""

import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
PLUGIN = HERE.parents[2]
sys.path.insert(0, str(PLUGIN / "skills" / "tasks" / "scripts"))

from chopchoplib import config, rules  # noqa: E402

EXAMPLE = PLUGIN / "docs" / "factory" / "examples" / "platform" / "_chopchop.example"


class ExampleConfig(unittest.TestCase):
    def setUp(self):
        self.cfg = config.load(EXAMPLE)

    def test_it_loads_with_no_problem(self):
        self.assertEqual(self.cfg.shape, "new")
        self.assertEqual((self.cfg.errors, self.cfg.warnings), ([], []))
        self.assertEqual(self.cfg.project_name(), "payments")
        self.assertEqual(self.cfg.base_branch(), "dev")
        self.assertEqual(list(self.cfg.repos()), ["payments-api", "payments-web", "payments-worker"])

    def test_every_part_has_its_value(self):
        cfg = self.cfg
        self.assertEqual(cfg.gates(), {"scope": "you", "design": "lead", "spec": "you"})
        self.assertEqual(cfg.gates("dark"), {"scope": "none", "design": "agent", "spec": "agent"})
        self.assertEqual(cfg.questions("dark"), "decide")
        self.assertEqual(len(cfg.stop_when("dark")), 3)
        self.assertEqual([r["name"] for r in cfg.reviewers()], ["security", "ui"])
        self.assertEqual(cfg.land()["pr_into"], "dev")
        self.assertEqual(cfg.lessons(), "ask")
        self.assertEqual(cfg.proof()["model_check"], "auto")
        self.assertEqual(cfg.agent("analyst"), {"model": "sonnet", "effort": "medium"})
        self.assertEqual(cfg.agent("architect")["model"], "opus")
        self.assertEqual(cfg.agent("developer", "payments-web")["effort"], "medium")
        self.assertEqual(cfg.limits(), {"fix_rounds": 2, "check_tries": 3, "push_back": 1, "helpers_at_once": 3,
                                        "run_hours": 6})
        self.assertEqual(cfg.repo("payments-api").checks["test"], "./gradlew test")

    def test_paths_are_relative_to_the_file(self):
        platform = EXAMPLE.parent.resolve()
        self.assertEqual(Path(self.cfg.repo("payments-api").path).resolve(), platform / "payments-api")
        knowledge = [Path(p).resolve() for p in self.cfg.knowledge("payments-api")]
        self.assertIn(platform / "docs" / "architecture.md", knowledge)
        self.assertIn(platform / "payments-api" / "docs" / "code-style.md", knowledge)


class ExampleRules(unittest.TestCase):
    def test_every_rules_file_loads(self):
        for repo in ("payments-api", "payments-web"):
            rules.load(EXAMPLE, repo)   # raises RulesError with the file and line when an example breaks

    def test_the_rules_match_files_with_stable_ids(self):
        files = ["src/refund/controller/RefundController.java", "src/generated/Api.java",
                 "db/migrations/V12__reason.sql", "src/main/resources/UserMapper.xml"]
        m = rules.match(EXAMPLE, "payments-api", files)
        got = {r["id"]: r["files"] for r in m["rules"]}
        self.assertEqual(sorted(got), ["all:R1", "all:R2", "learned:R1", "payments-api:R1", "payments-api:R2"])
        self.assertEqual(got["all:R2"], ["db/migrations/V12__reason.sql"])
        self.assertEqual(got["payments-api:R2"], ["src/main/resources/UserMapper.xml"])
        self.assertEqual(got["learned:R1"], ["src/refund/controller/RefundController.java"])
        self.assertEqual(m["skipped"], ["src/generated/Api.java"])
        self.assertTrue(all(b["on"] for b in m["base"]))
        self.assertEqual(len(rules.base()), 18)

    def test_learned_rules_are_for_their_own_repo_only(self):
        m = rules.match(EXAMPLE, "payments-web", ["src/refund/controller/RefundController.java"])
        self.assertNotIn("learned:R1", [r["id"] for r in m["rules"]])


if __name__ == "__main__":
    unittest.main()
