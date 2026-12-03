"""The diagram check on a feature, in a v2 workspace: the two pictures live in work/design/."""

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

import chopchop_diagram  # noqa: E402  (puts the tasks scripts on the path)
from chopchoplib import features, migrate  # noqa: E402

SETUP = PLUGIN / "evals" / "sample-project" / "setup.py"

ARCH = {"title": "Refunds", "nodes": [
    {"id": "customer", "name": "Customer", "kind": "person", "row": 0, "col": 0},
    {"id": "api", "name": "Refund API", "kind": "api", "repo": "payments-api", "status": "new", "row": 0, "col": 1},
    {"id": "db", "name": "refunds table", "kind": "table", "repo": "payments-api", "status": "new", "row": 1, "col": 1}],
    "links": [{"from": "customer", "to": "api", "label": "POST refunds"},
              {"from": "api", "to": "db", "label": "saves pending", "kind": "data"}]}
FLOW = {"title": "Ask", "participants": ["customer", "api", "db"], "messages": [
    {"n": 1, "from": "customer", "to": "api", "kind": "person", "say": "asks for refund", "line": "The customer asks.",
     "stories": ["PAY-121"], "failure": {"twice": "One refund per order.", "caller": "Owner only."}},
    {"n": 2, "from": "api", "to": "db", "kind": "db", "say": "saves pending", "line": "It is saved.",
     "stories": ["PAY-122"], "failure": {"fails": "500, nothing saved.", "twice": "One open refund."}},
    {"n": 3, "from": "api", "to": "customer", "kind": "reply", "say": "201 pending", "line": "Pending."}]}


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = chopchop_diagram.main(list(argv))
    return code, out.getvalue() + err.getvalue()


class DiagramV2Test(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        out = subprocess.run([sys.executable, str(SETUP), "--to", str(Path(self.tmp.name) / "s"), "--json"],
                             capture_output=True, text=True)
        assert out.returncode == 0, out.stderr
        self.ws = json.loads(out.stdout)["workspace"]
        migrate.workspace_v1_to_v2(self.ws)
        self.feature = features.resolve(self.ws, "")
        self.fl = self.feature.layout

    def tearDown(self):
        self.tmp.cleanup()

    def test_check_and_draw_on_a_v2_feature(self):
        self.assertTrue(self.fl.is_v2)
        code, out = run("--check", "--workspace", self.ws)
        self.assertEqual(code, 2, out)  # nothing drawn yet
        self.fl.design_dir.mkdir(parents=True, exist_ok=True)
        self.fl.architecture.write_text(json.dumps(ARCH))
        self.fl.flow.write_text(json.dumps(FLOW))
        code, out = run("--check", "--json", "--workspace", self.ws)
        self.assertEqual(code, 0, out)
        res = json.loads(out)
        self.assertEqual(res["architecture"]["path"], str(self.feature.path / "work" / "design" / "architecture.json"))
        self.assertEqual(res["flow"]["path"], str(self.feature.path / "work" / "design" / "flow.json"))
        code, out = run("--draw", "--workspace", self.ws)
        self.assertEqual(code, 0, out)
        self.assertTrue((self.feature.path / "work" / "diagrams.md").is_file())
        self.assertFalse((self.feature.path / "design").exists())

    def test_a_repo_not_in_the_config_is_named(self):
        arch = json.loads(json.dumps(ARCH))
        arch["nodes"][1]["repo"] = "nosuch-repo"
        self.fl.design_dir.mkdir(parents=True, exist_ok=True)
        self.fl.architecture.write_text(json.dumps(arch))
        self.fl.flow.write_text(json.dumps(FLOW))
        code, out = run("--check", "--workspace", self.ws)
        self.assertEqual(code, 0, out)  # a warning: the repos come from chopchop.yaml
        self.assertIn("repo nosuch-repo is not in chopchop.yaml", out)


if __name__ == "__main__":
    unittest.main()
