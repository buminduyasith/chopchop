"""The code script on a v2 feature (documents on top, machine files in work/), from the sample project."""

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

import chopchop_code  # noqa: E402  (puts tasks' scripts on the path too)
import chopchop_tasks  # noqa: E402
from codelib import profile  # noqa: E402
from chopchoplib import config as configlib  # noqa: E402
from chopchoplib import features, migrate  # noqa: E402

SETUP = PLUGIN / "evals" / "sample-project" / "setup.py"

SPEC = {"title": "Refunds", "packages": [
    {"id": "P1", "title": "Refund API", "repo": "payments-api", "wave": 1, "size": "M", "goal": "Save a refund.",
     "files": [{"path": "src/refunds/RefundService.java", "change": "new", "what": "the service"},
               {"path": "src/refunds/RefundController.java", "change": "new", "what": "the endpoint"}],
     "tests": [{"name": "saves_refund", "level": "unit"}]}]}


def run(main, ws, *argv, code=0):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        got = main(list(argv) + ["--workspace", str(ws)])
    assert got == code, "exit %s, wanted %s\n%s%s" % (got, code, out.getvalue(), err.getvalue())
    return out.getvalue() + err.getvalue()


class V2CodeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        out = subprocess.run([sys.executable, str(SETUP), "--to", str(Path(self.tmp.name) / "s"), "--json"],
                             capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        info = json.loads(out.stdout)
        self.root, self.ws = Path(info["root"]), Path(info["workspace"])
        migrate.workspace_v1_to_v2(self.ws)
        self.feature = features.all_features(self.ws)[0]
        self.fl = self.feature.layout
        self.fl.work.mkdir(parents=True, exist_ok=True)
        self.fl.spec_json.write_text(json.dumps(SPEC))
        (self.fl.work / "spec-build.json").write_text(json.dumps({"ready": True}))
        self.fl.design.write_text("# Design\n")
        run(chopchop_tasks.main, self.ws, "--from-spec", "1")

    def tearDown(self):
        self.tmp.cleanup()

    def test_context_on_a_v2_feature(self):
        ctx = json.loads(run(chopchop_code.main, self.ws, "T01", "--preview", "--json"))
        self.assertEqual(ctx["layout"], 2)
        self.assertEqual(ctx["requirement"], str(self.feature.path / "requirement.md"))
        self.assertEqual(ctx["design"], str(self.feature.path / "design.md"))
        self.assertEqual(ctx["design_dir"], str(self.feature.path / "work" / "design"))
        self.assertEqual(ctx["changelog"], str(self.fl.tasks_dir / "changelog.md"))
        self.assertEqual(ctx["base_branch"], "main")
        self.assertEqual(ctx["task_branch"], "feature/PAY-120/T01-refund-api")
        self.assertEqual(Path(ctx["repo_path"]).resolve(), (self.root / "payments-api").resolve())
        self.assertEqual(ctx["style"], [])
        self.assertIn("The feature branch is not created yet. Run the tasks skill --branch first.", ctx["blockers"])
        out = run(chopchop_code.main, self.ws, "T01", "--preview")
        self.assertIn("Design:   _chopchop/features/%s/design.md" % self.feature.name, out)

    def test_context_takes_the_raw_map_too(self):
        task = chopchop_code.reload(self.feature, "T01")
        a = chopchop_code.context(self.ws, configlib.load(self.ws), self.feature, task)
        b = chopchop_code.context(self.ws, configlib.load_config(self.ws), self.feature, task)
        self.assertEqual(a, b)

    def test_verify_writes_to_work_verify(self):
        p = profile.path_for(self.ws, "payments-api")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(features.render_front_matter({"repo": "payments-api", "confirmed": True, "test": "true"}) + "# x\n")
        self.assertIn("all passed", run(chopchop_code.main, self.ws, "T01", "--verify"))
        record = json.loads((self.feature.path / "work" / "verify" / "T01.json").read_text())
        self.assertTrue(record["ok"])

    def test_log_and_done_on_a_v2_feature(self):
        run(chopchop_code.main, self.ws, "T01", "--log", "--change", "amounts are cents")
        self.assertIn("amounts are cents", (self.fl.tasks_dir / "changelog.md").read_text())
        run(chopchop_code.main, self.ws, "--done", "T01")
        self.assertEqual(features.read_front_matter(self.fl.tasks_dir / "T01-refund-api.md")["status"], "done")


if __name__ == "__main__":
    unittest.main()
