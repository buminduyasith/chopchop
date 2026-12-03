"""init and the v2 workspace: --check, --move-to-v2, and a rerun that keeps the new-shape settings."""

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

import chopchop_init  # noqa: E402
from chopchoplib import config as configlib  # noqa: E402
from chopchoplib import features, layout, stage  # noqa: E402
from chopchoplib.config import parse_yaml  # noqa: E402

SETUP = PLUGIN / "evals" / "sample-project" / "setup.py"


def cli(*argv, code=0):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        got = chopchop_init.main(list(argv))
    text = out.getvalue() + err.getvalue()
    assert got == code, "exit %s, wanted %s:\n%s" % (got, code, text)
    return text


class SampleBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        out = subprocess.run([sys.executable, str(SETUP), "--to", str(Path(self.tmp.name) / "s"), "--json"],
                             capture_output=True, text=True)
        assert out.returncode == 0, out.stderr
        self.ws = Path(json.loads(out.stdout)["workspace"])
        self.root = self.ws.parent

    def tearDown(self):
        self.tmp.cleanup()


class MoveTest(SampleBase):
    def test_move_a_v1_workspace(self):
        old = features.all_features(self.ws)[0]
        self.assertEqual(old.layout.version, layout.V1)
        (self.ws / "system").mkdir()
        (self.ws / "system" / "system-map.json").write_text("{}")
        (self.ws / "repos").mkdir()
        (self.ws / "repos" / "payments-api.md").write_text("# api\n")
        (self.ws / "guidelines.md").write_text("# Rules\n\n<!--\n- an example only\n-->\n\n- No raw SQL.\n")
        brief = old.path / "requirements" / "brief.md"
        brief.write_text(features.render_front_matter({"status": "approved", "approved_by": "Asha"}) + "# Brief\n")

        out = cli("--move-to-v2", "--workspace", str(self.ws))
        self.assertIn("Backup:", out)
        self.assertIn("Moved:     1 feature(s)", out)

        new = features.all_features(self.ws)[0]
        self.assertEqual(new.path, self.ws / "features" / old.name)
        self.assertEqual(new.layout.version, layout.V2)
        self.assertTrue((new.path / "requirement.md").is_file())
        self.assertTrue((new.path / "scope.md").is_file())
        self.assertFalse((self.ws / old.name).exists())
        self.assertTrue((self.ws / "notes" / "system-map.json").is_file())
        self.assertTrue((self.ws / "notes" / "payments-api.md").is_file())
        self.assertFalse((self.ws / "guidelines.md").exists())
        rules = parse_yaml((self.ws / "rules" / "all.yaml").read_text())["rules"]
        self.assertEqual(rules, [{"for": "**/*", "rule": "No raw SQL.", "level": "should"}])

        backup = next((self.ws / ".backup").iterdir())
        for name in (old.name, "system", "repos", "guidelines.md", "chopchop.yaml"):
            self.assertTrue((backup / name).exists(), name)
        self.assertTrue((backup / old.name / "requirements" / "brief.md").is_file())

        cfg = configlib.load(self.ws)
        self.assertEqual(cfg.shape, "new")
        self.assertEqual(cfg.base_branch(), "main")
        self.assertEqual(sorted(cfg.repos()), sorted(json.loads((self.ws / "sample.json").read_text())["commits"]))
        self.assertEqual(cfg.branches()["feature"], "feature/{key}-{slug}")
        self.assertIn("team: payments", (self.ws / "chopchop.yaml.bak").read_text())

        st = stage.read(new)
        self.assertEqual(st["layout"], 2)
        self.assertEqual(st["stage"], "design")  # the approved brief became an approved scope

        again = cli("--move-to-v2", "--workspace", str(self.ws))
        self.assertIn("nothing. The workspace is already v2", again)

    def test_check_lists_problems_with_lines(self):
        out = cli("--check", "--workspace", str(self.ws))
        self.assertIn("(old shape)", out)
        self.assertIn("Old:       v1 folders here", out)
        (self.ws / "chopchop.yaml").write_text("project:\n  base_branch: main\nrepos:\n  api: ../api\n"
                                               "land:\n  replies: loud\n")
        out = cli("--check", "--workspace", str(self.ws), code=1)
        self.assertIn("chopchop.yaml line 6: land.replies is 'loud'. Use one of: all, fixed, ask.", out)


class RerunNewShapeTest(unittest.TestCase):
    def test_rerun_keeps_new_sections(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            repo = root / "api"
            repo.mkdir()
            subprocess.run(["git", "init", "-q", str(repo)], check=True)
            ws = root / "_chopchop"
            ws.mkdir()
            (ws / "chopchop.yaml").write_text(
                "project:\n  name: pay\n  base_branch: main\n  tracker: jira\n  knowledge: [../docs/a.md]\n"
                "repos:\n  api:\n    path: ../api\n    checks: {test: make test}\n"
                "lines:\n  factory:\n    gates: {scope: you, design: you, spec: you}\n"
                "land:\n  replies: ask\nlimits:\n  fix_rounds: 3\n")
            answers = root / "a.json"
            answers.write_text(json.dumps({"workspace": str(ws), "base_branch": "dev",
                                           "repos": [{"name": "api", "path": str(repo)}]}))
            cli("--write", str(answers))
            cfg = configlib.load(ws)
            self.assertEqual(cfg.base_branch(), "dev")
            self.assertEqual(cfg.project_name(), "pay")
            self.assertEqual(cfg.tracker(), "jira")
            self.assertEqual(cfg.knowledge(), [str(root / "docs" / "a.md")])
            self.assertEqual(cfg.repo("api").checks, {"test": "make test"})
            self.assertEqual(cfg.gate("design"), "you")
            self.assertEqual(cfg.land()["replies"], "ask")
            self.assertEqual(cfg.limit("fix_rounds"), 3)

    def test_old_helper_roles_become_new_roles(self):
        agents, mx = chopchop_init.agents_block({"max": 5, "model": "inherit", "effort": "high",
                                                 "roles": {"explorer": {"model": "haiku"}, "verifier": {"effort": "low"}}})
        self.assertEqual(agents, {"default": {"effort": "high"}, "analyst": {"model": "haiku"},
                                  "reviewer": {"effort": "low"}})
        self.assertEqual(mx, 5)


if __name__ == "__main__":
    unittest.main()
