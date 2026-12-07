"""The example workspace in docs/factory/examples/ must load with the real code, so the examples
the README points to can never go out of date without a test failing."""

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
PLUGIN = HERE.parents[2]
sys.path.insert(0, str(PLUGIN / "skills" / "tasks" / "scripts"))

from chopchoplib import config, features, rules, stage  # noqa: E402

EXAMPLE = PLUGIN / "docs" / "factory" / "examples" / "platform" / "_chopchop.example"
EVALS = PLUGIN / "evals"
GRADER_TYPES = {"file_exists", "regex", "llm", "tool_used"}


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


def yaml_string(raw):
    """A one-line YAML scalar: 'single' ('' is a quote), "double" (JSON-like escapes), or plain."""
    raw = raw.strip()
    if raw.startswith("'"):
        return raw[1:-1].replace("''", "'")
    if raw.startswith('"'):
        return json.loads(raw)
    return raw


class EvalSuites(unittest.TestCase):
    """Every eval suite has the same shape, and the factory scaffolds build what their graders expect.
    The suites themselves run with `claude plugin eval` (real agents); this only checks the files."""

    def test_every_suite_has_the_same_shape(self):
        suites = sorted(p for p in EVALS.iterdir() if (p / "case.yaml").is_file())
        self.assertTrue({"factory-triage-first", "factory-scope-approve", "factory-land-reply"} <= {p.name for p in suites})
        for suite in suites:
            case = (suite / "case.yaml").read_text(encoding="utf-8")
            self.assertIn('schema_version: "1.1"', case, suite.name)
            self.assertRegex(case, r"(?m)^name: %s$" % re.escape(suite.name))
            self.assertRegex(case, r"(?m)^  scaffold_script: scaffold.sh$")
            self.assertTrue(os.access(str(suite / "scaffold.sh"), os.X_OK), suite.name)
            prompt = (suite / "prompt.md").read_text(encoding="utf-8")
            self.assertRegex(prompt, r"\A---\nmax_turns: \d+\ntimeout_seconds: \d+\nruns: 1\nallowed_tools: \[", suite.name)
            graders = sorted((suite / "graders").glob("*.md"))
            self.assertTrue(graders, suite.name)
            for g in graders:
                head = g.read_text(encoding="utf-8").split("---")[1]
                kind = re.search(r"(?m)^type: (\w+)$", head).group(1)
                self.assertIn(kind, GRADER_TYPES, g)
                if kind == "regex":
                    re.compile(yaml_string(re.search(r"(?m)^pattern: (.*)$", head).group(1)))
            for f in [suite / "case.yaml", suite / "prompt.md", suite / "scaffold.sh"] + graders:
                self.assertIsNone(re.search("[\u2013\u2014]", f.read_text(encoding="utf-8")), f)

    def stage_at(self, at):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        for script, args in (("setup.py", ["--to", str(root)]), ("factory_stage.py", ["--at", at, "--root", str(root)])):
            out = subprocess.run([sys.executable, str(EVALS / "sample-project" / script)] + args, capture_output=True,
                                 text=True, cwd=str(root))
            self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        ws = root / "_chopchop"
        self.assertEqual(config.load(ws).shape, "new")
        return ws

    def test_the_factory_scaffolds(self):
        ws = self.stage_at("new")
        self.assertEqual(features.all_features(ws), [])
        ws = self.stage_at("scope-gate")
        st = stage.read(features.resolve(ws, "1"))
        self.assertEqual((st["layout"], st["stage"], st["gate"], st["waiting_on"]), (2, "triage", "scope", "you"))
        self.assertTrue((ws / "features" / "001-PAY-120-refunds-for-card-payments" / "scope.md").is_file())
        ws = self.stage_at("land")
        f = features.resolve(ws, "1")
        st = stage.read(f)
        self.assertEqual((st["stage"], st["waiting_on"]), ("land", "chopchop"))
        land = json.loads(f.layout.land_json.read_text(encoding="utf-8"))
        self.assertEqual([c["state"] for c in land["comments"]], ["new"] * 5)
        self.assertEqual(config.load(ws).land()["replies"], "ask")


if __name__ == "__main__":
    unittest.main()
