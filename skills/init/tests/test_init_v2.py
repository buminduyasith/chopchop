"""init and the workspace: --check, and a rerun that keeps the settings."""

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


class CheckTest(SampleBase):
    def test_check_lists_problems_with_lines(self):
        out = cli("--check", "--workspace", str(self.ws))
        self.assertIn("Problems:  none", out)
        (self.ws / "chopchop.yaml").write_text("project:\n  base_branch: main\nrepos:\n  api: ../api\n"
                                               "land:\n  replies: loud\n")
        out = cli("--check", "--workspace", str(self.ws), code=1)
        self.assertIn("chopchop.yaml line 6: land.replies is 'loud'. Use one of: all, fixed, ask.", out)
        (self.ws / "chopchop.yaml").write_text("team: payments\nbase_branch: main\nrepos:\n  api: api\n")
        out = cli("--check", "--workspace", str(self.ws), code=1)
        self.assertIn("team is a key of the old config. chopchop no longer reads the old config. Run the init skill", out)

    def test_move_to_v2_is_gone(self):
        with self.assertRaises(SystemExit):
            with contextlib.redirect_stderr(io.StringIO()):
                chopchop_init.main(["--move-to-v2", "--workspace", str(self.ws)])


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

    def test_helper_answers_become_agents_and_a_limit(self):
        agents, mx = chopchop_init.agents_block({"max": 5, "model": "inherit", "effort": "high"})
        self.assertEqual(agents, {"default": {"effort": "high"}})
        self.assertEqual(mx, 5)
        agents, mx = chopchop_init.agents_block({"default": {"model": "opus"}, "reviewer": {"effort": "low"}})
        self.assertEqual(agents, {"default": {"model": "opus"}, "reviewer": {"effort": "low"}})
        self.assertIsNone(mx)


if __name__ == "__main__":
    unittest.main()
