"""The auto script on a v2 feature (documents on top, machine files in work/), from the sample project."""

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

import chopchop_auto  # noqa: E402  (puts the code and tasks scripts on the path)
import chopchop_tasks  # noqa: E402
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


class V2AutoTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        out = subprocess.run([sys.executable, str(SETUP), "--to", str(Path(self.tmp.name) / "s"), "--json"],
                             capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.ws = Path(json.loads(out.stdout)["workspace"])
        migrate.workspace_v1_to_v2(self.ws)
        self.feature = features.all_features(self.ws)[0]
        self.fl = self.feature.layout
        self.fl.work.mkdir(parents=True, exist_ok=True)
        self.fl.spec_json.write_text(json.dumps(SPEC))
        (self.fl.work / "spec-build.json").write_text(json.dumps({"ready": True}))
        run(chopchop_tasks.main, self.ws, "--from-spec", "1")

    def tearDown(self):
        self.tmp.cleanup()

    def test_plan_on_a_v2_feature(self):
        plan = json.loads(run(chopchop_auto.main, self.ws, "--plan", "1", "--json", code=1))
        self.assertEqual(plan["queue"], ["T01"])
        self.assertEqual(plan["base_branch"], "main")
        self.assertIn("The feature branch is not created yet. Run /chopchop:tasks --branch, then --create.",
                      plan["blockers"])
        self.assertEqual((plan["settings"]["rounds"], plan["settings"]["pr"]), (2, "draft"))
        self.assertEqual(Path(plan["repos"]["payments-api"]["path"]).name, "payments-api")

    def test_status_reads_work_auto_json(self):
        state = {"feature": self.feature.name, "started": "2026-12-03T10:00:00", "current": None,
                 "options": {"rounds": 2, "pr": "draft"},
                 "repos": {"payments-api": {"build_branch": "build/PAY-120", "path": "x"}},
                 "queue": ["T01"], "tasks": {"T01": {"repo": "payments-api", "state": "queued", "round": 0,
                                                     "title": "Refund API"}}}
        self.fl.auto.write_text(json.dumps(state))
        out = run(chopchop_auto.main, self.ws, "--status")
        self.assertIn("Run:      %s" % self.feature.name, out)
        self.assertIn("Next:     --next", out)
        run_ = chopchop_auto.open_run(self.ws, chopchop_auto.build_parser().parse_args(["--status"]))
        self.assertEqual(run_.file, self.feature.path / "work" / "auto.json")
        self.assertIsNone(chopchop_auto.read_verify(self.feature, "T01"))
        verify = self.fl.verify_dir
        verify.mkdir(parents=True)
        (verify / "T01.json").write_text(json.dumps({"task": "T01", "ok": True}))
        self.assertTrue(chopchop_auto.read_verify(self.feature, "T01")["ok"])

    def test_settings_from_the_config(self):
        cfg = configlib.load(self.ws)
        s = chopchop_auto.settings(cfg)
        self.assertEqual(s, chopchop_auto.settings(cfg.raw))
        self.assertEqual(s, {"rounds": 2, "pr": "draft", "reviewer_model": None, "pause": None})


if __name__ == "__main__":
    unittest.main()
