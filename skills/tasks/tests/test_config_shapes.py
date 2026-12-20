"""config.load(): the normalized chopchop.yaml. The old config shape is an error."""

import shutil
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))

from chopchoplib import config  # noqa: E402
from chopchoplib.config import ConfigError  # noqa: E402

EXAMPLE = HERE.parents[2] / "docs" / "factory" / "examples" / "platform" / "_chopchop.example" / "chopchop.yaml"

OLD = """team: shop
base_branch: develop
repos:
  api:
    path: api
    style: docs/code-style.md
  web: web
guidelines: team-rules.md
agents:
  max: 2
  model: opus
  effort: medium
  roles:
    explorer: {model: haiku}
auto:
  rounds: 3
  pr: ready
  pause: wave
  reviewer_model: sonnet
comments:
  ignore: [dependabot]
branches:
  feature: "feat/{key}"
dashboard:
  port: 8123
  open: false
something_old: 1
"""


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        self.ws = self.root / "_chopchop"
        self.ws.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, text):
        (self.ws / "chopchop.yaml").write_text(text)

    def fails(self, text):
        self.write(text)
        with self.assertRaises(ConfigError) as cm:
            config.load(self.ws)
        return str(cm.exception)


class RelativeWorkspaceTest(Base):
    def test_a_relative_workspace_gives_absolute_paths(self):
        import os
        self.write("project:\n  name: shop\n  base_branch: dev\n  knowledge: [../docs]\nrepos:\n  api:\n"
                   "    path: ../api\n    knowledge: [README.md]\nreview:\n  policy: [../docs/review.md]\n")
        here = os.getcwd()
        os.chdir(str(self.root))
        try:
            for given in ("_chopchop", "./_chopchop", Path("_chopchop")):
                c = config.load(given)
                self.assertTrue(c.workspace.is_absolute(), given)
                self.assertEqual(c.workspace, self.ws)
                self.assertEqual(c.repo("api").path, self.root / "api")
                for p in c.knowledge("api") + c.review_policy():
                    self.assertTrue(Path(p).is_absolute(), p)
        finally:
            os.chdir(here)


class NewShapeTest(Base):
    def setUp(self):
        super().setUp()
        shutil.copy(str(EXAMPLE), str(self.ws / "chopchop.yaml"))
        self.c = config.load(self.ws)

    def test_project(self):
        c = self.c
        self.assertEqual(c.project_name(), "payments")
        self.assertEqual(c.base_branch(), "dev")
        self.assertEqual(c.tracker(), "jira")
        self.assertFalse(c.update_tracker())
        self.assertEqual(c.errors, [])

    def test_repos_paths_are_relative_to_the_config(self):
        repos = self.c.repos()
        self.assertEqual(list(repos), ["payments-api", "payments-web", "payments-worker"])
        api = repos["payments-api"]
        self.assertEqual(api.path, self.root / "payments-api")
        self.assertEqual(api.checks, {"test": "./gradlew test", "lint": "./gradlew spotlessCheck"})
        self.assertIn(str(self.root / "payments-api" / "docs" / "api-conventions.md"), api.knowledge)
        self.assertTrue(self.c.repos_listed())
        with self.assertRaises(ConfigError):
            self.c.repo("nope")

    def test_knowledge(self):
        project = self.c.knowledge()
        self.assertEqual(project[0], str(self.root / "docs" / "architecture.md"))
        both = self.c.knowledge("payments-web")
        self.assertEqual(both[:3], project)
        self.assertIn(str(self.root / "payments-web" / "docs" / "ui-guidelines.md"), both)

    def test_knowledge_discovery_when_nothing_is_listed(self):
        (self.root / "docs").mkdir()
        repo = self.root / "payments-worker"
        (repo / "docs").mkdir(parents=True)
        (repo / "README.md").write_text("# w\n")
        self.write("project: {base_branch: main}\nrepos:\n  payments-worker:\n    path: ../payments-worker\n")
        c = config.load(self.ws)
        self.assertEqual(c.knowledge(), [str(self.root / "docs")])
        self.assertEqual(c.knowledge("payments-worker"),
                         [str(self.root / "docs"), str(repo / "docs"), str(repo / "README.md")])

    def test_gates(self):
        c = self.c
        self.assertEqual(c.gates(), {"scope": "you", "design": "lead", "spec": "you"})
        self.assertEqual(c.gate("design", size="small"), "you")
        self.assertEqual(c.gate("design", size="large"), "lead")
        self.assertEqual(c.gates("dark"), {"scope": "none", "design": "agent", "spec": "agent"})
        self.assertEqual(c.questions(), "ask")
        self.assertEqual(c.questions("dark"), "decide")
        self.assertEqual(len(c.stop_when("dark")), 3)
        for gate in ("build", "brief"):
            with self.assertRaises(ConfigError):
                c.gate(gate)
        with self.assertRaises(ConfigError):
            c.gate("spec", line="night")

    def test_review(self):
        self.assertEqual(self.c.review_policy(), [str(self.root / "docs" / "policies" / "pr-review.md")])
        sec, ui = self.c.reviewers()
        self.assertEqual(sec["name"], "security")
        self.assertEqual(sec["for"], ["**/auth/**", "**/*payment*"])
        self.assertEqual(sec["agent"], {"model": "opus", "effort": "high"})
        self.assertEqual(ui["repos"], ["payments-web"])
        self.assertEqual(ui["policy"], str(self.root / "payments-web" / "docs" / "frontend-review.md"))

    def test_proof_land_learning(self):
        self.assertEqual(self.c.proof(), {"tests": "first", "spec_match": True, "model_check": "auto"})
        land = self.c.land()
        self.assertEqual(land["pr_into"], "dev")  # base means project.base_branch
        self.assertEqual(land["open_as"], "draft")
        self.assertEqual(land["replies"], "all")
        self.assertEqual(self.c.lessons(), "ask")

    def test_agents(self):
        c = self.c
        self.assertEqual(c.agent("developer"), {"model": "sonnet", "effort": "high"})
        self.assertEqual(c.agent("developer", "payments-web"), {"model": "sonnet", "effort": "medium"})
        self.assertEqual(c.agent("analyst"), {"model": "sonnet", "effort": "medium"})
        self.assertEqual(c.agent("architect"), {"model": "opus", "effort": "high"})
        self.assertEqual(c.agent("groomer"), c.agent("analyst"))  # agent file names map to roles
        self.assertEqual(c.agent("builder", "payments-web"), {"model": "sonnet", "effort": "medium"})

    def test_limits(self):
        self.assertEqual(self.c.limits(), {"fix_rounds": 2, "check_tries": 3, "push_back": 1,
                                           "helpers_at_once": 3, "run_hours": 6})
        with self.assertRaises(ConfigError):
            self.c.limit("speed")

    def test_as_dict(self):
        d = self.c.as_dict()
        self.assertNotIn("shape", d)
        self.assertEqual(d["land"]["pr_into"], "dev")
        self.assertEqual(d["errors"], [])


class DefaultsTest(Base):
    def test_only_project_and_repos(self):
        self.write("project:\n  base_branch: main\nrepos:\n  api: ../api\n")
        c = config.load(self.ws)
        self.assertEqual(c.project_name(), self.root.name)
        self.assertIsNone(c.tracker())
        self.assertEqual(c.repo("api").path, self.root / "api")
        self.assertEqual(c.gates(), {"scope": "you", "design": "lead", "spec": "you"})
        self.assertTrue(c.small_work_skips_lead())
        self.assertEqual(c.questions(), "ask")
        self.assertEqual(c.review_policy(), [])
        self.assertEqual(c.reviewers(), [])
        self.assertEqual(c.proof(), {"tests": "first", "spec_match": True, "model_check": "auto"})
        self.assertEqual(c.land(), {"pr_into": "main", "open_as": "draft", "fix_checks": True, "fix_reviews": True,
                                    "replies": "all", "ignore": [], "keep": []})
        self.assertEqual(c.lessons(), "ask")
        self.assertEqual(c.agent("reviewer"), {"model": "sonnet", "effort": "high"})
        self.assertEqual(c.limit("fix_rounds"), 2)
        self.assertEqual(c.limit("helpers_at_once"), 3)
        self.assertEqual(c.limit("run_hours"), 6)
        self.assertIsNone(c.branches())
        self.assertEqual(c.dashboard(), {"auto": True, "open": True, "port": None})

    def test_bare_off_reads_as_off(self):
        self.write("project: {base_branch: main}\nrepos: {api: ../api}\nlearning:\n  lessons: off\n"
                   "proof:\n  model_check: off\n")
        c = config.load(self.ws)
        self.assertEqual(c.lessons(), "off")
        self.assertEqual(c.proof()["model_check"], "off")

    def test_pr_into_a_named_branch(self):
        self.write("project: {base_branch: main}\nrepos: {api: ../api}\nland: {pr_into: release}\n")
        self.assertEqual(config.load(self.ws).land()["pr_into"], "release")


class OldConfigTest(Base):
    def test_the_old_config_is_an_error_that_says_to_run_init(self):
        msg = self.fails(OLD)
        for key in ("team", "base_branch", "guidelines", "auto", "comments"):
            self.assertIn("%s is a key of the old config. chopchop no longer reads the old config. Run "
                          "the init skill (say: set up chopchop) to write a new chopchop.yaml" % key, msg)
        self.assertIn("project is missing", msg)
        self.assertIn("repos.api.style is from the old config", msg)
        for key in ("max", "model", "effort", "roles"):
            self.assertIn("agents.%s is from the old config. chopchop no longer reads the old config" % key, msg)
        self.assertIn("something_old is not a known key", msg)

    def test_old_branch_patterns_are_an_error(self):
        msg = self.fails("project: {base_branch: main}\nrepos: {api: ../api}\n"
                         "branches:\n  feature: \"feat/{key}\"\n  task: \"feat/{key}/{task}\"\n  build: b\n")
        self.assertIn("line 5: branches.task is from the old git model", msg)
        self.assertIn("line 6: branches.build is from the old git model", msg)
        self.write("project: {base_branch: main}\nrepos: {api: ../api}\nbranches: {feature: \"feat/{key}\"}\n")
        self.assertEqual(config.load(self.ws).branches(), {"feature": "feat/{key}"})

    def test_load_config_returns_the_raw_map(self):
        self.write(OLD)
        raw = config.load_config(self.ws)
        self.assertEqual(raw["base_branch"], "develop")
        self.assertEqual(raw["_path"], str(self.ws / "chopchop.yaml"))


class ValidationTest(Base):
    def test_wrong_value_names_the_line_and_the_fix(self):
        msg = self.fails("project:\n  base_branch: main\nrepos:\n  api: ../api\nlines:\n  factory:\n"
                         "    gates: { scope: boss }\n")
        self.assertIn("chopchop.yaml line 7: lines.factory.gates.scope is 'boss'. Use one of: you, lead, agent, none.",
                      msg)

    def test_unknown_key(self):
        msg = self.fails("project:\n  base_branch: main\n  colour: red\nrepos:\n  api: ../api\n")
        self.assertIn("line 3: project.colour is not a known key. Keys under project:", msg)

    def test_old_key_in_new_shape(self):
        msg = self.fails("project: {base_branch: main}\nrepos: {api: ../api}\nteam: shop\n")
        self.assertIn("line 3: team is a key of the old config. chopchop no longer reads the old config. Run "
                      "the init skill (say: set up chopchop) to write a new chopchop.yaml (it uses project.name).", msg)

    def test_missing_parts(self):
        msg = self.fails("project:\n  name: x\nlimits:\n  fix_rounds: 9\n")
        self.assertIn("project.base_branch is missing", msg)
        self.assertIn("repos is missing", msg)
        self.assertIn("line 4: limits.fix_rounds is 9. Use a whole number from 1 to 3.", msg)
        self.assertIn("has 3 problems", msg)

    def test_repo_and_reviewer_problems(self):
        msg = self.fails("project: {base_branch: main}\nrepos:\n  api:\n    path: ../api\n    style: x.md\n"
                         "    agents:\n      boss: {model: opus}\nreview:\n  reviewers:\n    sec:\n"
                         "      for: [\"**/auth/**\"]\n      repos: [web]\nagents:\n  developer: {model: gpt-9}\n")
        self.assertIn("line 5: repos.api.style is from the old config", msg)
        self.assertIn("line 7: repos.api.agents.boss is not a known key", msg)
        self.assertIn("line 10: review.reviewers.sec needs a policy", msg)
        self.assertIn("line 12: review.reviewers.sec.repos names the repo 'web'", msg)
        self.assertIn("line 14: agents.developer.model is 'gpt-9'. Use one of: inherit, sonnet", msg)

    def test_list_items_get_their_line(self):
        msg = self.fails("project: {base_branch: main}\nrepos: {api: ../api}\nreview:\n  policy:\n"
                         "    - docs/a.md\n    - {bad: 1}\n")
        self.assertIn("line 6: review.policy[1] must be a path", msg)

    def test_not_strict_keeps_defaults_and_lists_problems(self):
        self.write("project: {base_branch: main}\nrepos: {api: ../api}\nland: {replies: loud}\n")
        c = config.load(self.ws, strict=False)
        self.assertEqual(c.land()["replies"], "all")
        self.assertEqual(c.problems()[0]["line"], 3)
        self.assertEqual(c.problems()[0]["key"], "land.replies")

    def test_no_file(self):
        with self.assertRaises(ConfigError):
            config.load(self.ws / "missing")


class KeyLinesTest(unittest.TestCase):
    def test_paths(self):
        lines = config.key_lines("a:\n  b: 1\n  c: {d: 2, e: [x, y]}\nlist:\n  - name: one\n    path: p\n"
                                 "  - two\nrules:\n- for: x\n  rule: y\n# a comment\nz: 3\n")
        self.assertEqual(lines["a.b"], 2)
        self.assertEqual(lines["a.c.d"], 3)
        self.assertEqual(lines["a.c.e[1]"], 3)
        self.assertEqual(lines["list[0].name"], 5)
        self.assertEqual(lines["list[0].path"], 6)
        self.assertEqual(lines["list[1]"], 7)
        self.assertEqual(lines["rules[0].rule"], 10)
        self.assertEqual(lines["z"], 12)


if __name__ == "__main__":
    unittest.main()
