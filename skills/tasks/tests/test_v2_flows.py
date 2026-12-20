"""The tasks script on a feature (documents on top, machine files in work/), from the sample project."""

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

import chopchop_tasks  # noqa: E402
from chopchoplib import config as configlib  # noqa: E402
from chopchoplib import events, features  # noqa: E402

SETUP = PLUGIN / "evals" / "sample-project" / "setup.py"

SPEC = {"title": "Refunds", "packages": [
    {"id": "P1", "title": "Refund API", "repo": "payments-api", "wave": 1, "size": "M", "goal": "Save a refund.",
     "files": [{"path": "src/refunds/RefundService.java", "change": "new", "what": "the service"},
               {"path": "src/refunds/RefundController.java", "change": "new", "what": "the endpoint"}],
     "tests": [{"name": "saves_refund", "level": "unit"}]}]}


def sample_v2(tmp):
    """Build the sample project. Returns (root, ws, feature)."""
    out = subprocess.run([sys.executable, str(SETUP), "--to", str(Path(tmp) / "s"), "--json"],
                         capture_output=True, text=True)
    if out.returncode != 0:
        raise AssertionError(out.stderr)
    info = json.loads(out.stdout)
    ws = Path(info["workspace"])
    return Path(info["root"]), ws, features.all_features(ws)[0]


class V2TasksTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root, self.ws, self.feature = sample_v2(self.tmp.name)
        self.fl = self.feature.layout

    def tearDown(self):
        self.tmp.cleanup()

    def cli(self, *argv, code=0):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            got = chopchop_tasks.main(list(argv) + ["--workspace", str(self.ws)])
        self.assertEqual(got, code, "exit %s\nstdout:\n%s\nstderr:\n%s" % (got, out.getvalue(), err.getvalue()))
        return out.getvalue() + err.getvalue()

    def write_spec(self, ready=True):
        self.fl.work.mkdir(parents=True, exist_ok=True)
        self.fl.spec_json.write_text(json.dumps(SPEC))
        (self.fl.work / "spec-build.json").write_text(json.dumps({"ready": ready}))

    def test_the_sample_feature_is_in_features(self):
        self.assertEqual(self.fl.folder.parent.name, "features")
        self.assertEqual(self.feature.path.parent, self.ws / "features")
        self.assertTrue((self.feature.path / "requirement.md").is_file())

    def test_from_spec_reads_work_spec_json(self):
        self.assertIn("No work/spec.json in %s" % self.feature.name, self.cli("--from-spec", "1", code=2))
        self.write_spec(ready=False)
        self.assertIn("The spec is not ready", self.cli("--from-spec", "1", code=2))
        self.write_spec()
        out = self.cli("--from-spec", "1")
        self.assertIn("Cut:      1 tasks from _chopchop/features/%s/work/spec.json" % self.feature.name, out)
        task = self.fl.tasks_dir / "T01-refund-api.md"
        self.assertTrue(task.is_file())
        self.assertFalse((self.feature.path / "spec").exists())
        self.assertEqual([e["kind"] for e in events.read(self.feature)], ["tasks"])
        self.assertTrue(self.fl.events.is_file())

    def test_status_and_set_on_a_v2_feature(self):
        self.write_spec()
        self.cli("--from-spec", "1")
        out = self.cli("--status", "1")
        self.assertIn("1 tasks · 0 done", out)
        self.assertIn("features/%s/tasks/status.md" % self.feature.name, out)
        self.cli("--set", "T01", "done", "--feature", "1")
        self.assertIn("1 tasks · 1 done", self.cli("--status", "1"))
        plan = (self.fl.tasks_dir / "plan.md").read_text()
        self.assertIn("**Base branch:** `main`", plan)

    def test_auto_run_shows_in_status_md(self):
        self.write_spec()
        self.cli("--from-spec", "1")
        self.fl.auto.write_text(json.dumps({"repos": {"payments-api": {"build_branch": "build/x"}},
                                            "tasks": {"T01": {"repo": "payments-api", "state": "building"}}}))
        self.cli("--status", "1")
        self.assertEqual(chopchop_tasks.auto_view(self.feature)["T01"]["branch"], "build/x")

    def test_new_design_files_go_in_work_design(self):
        design = self.root / "notes.md"
        design.write_text("# Notes\n")
        out = self.cli("--new", str(design), "--feature", "1")
        self.assertIn("Design:   work/design/notes.md (added)", out)
        self.assertTrue((self.fl.design_dir / "notes.md").is_file())
        self.assertEqual(self.fl.design_dir, self.feature.path / "work" / "design")
        self.assertTrue(self.fl.sources.is_file())
        self.assertFalse((self.feature.path / "design").exists())
        self.assertEqual(self.fl.folder.parent.name, "features")
        self.assertIn("(../work/design/notes.md)", (self.fl.tasks_dir / "plan.md").read_text())

    def test_a_design_md_handed_in_is_the_feature_design_on_top(self):
        design = self.root / "design.md"
        design.write_text("# Design\n")
        out = self.cli("--new", str(design), "--feature", "1")
        self.assertIn("Design:   design.md (added)", out)
        self.assertEqual(self.fl.design.read_text(), "# Design\n")
        self.assertFalse((self.fl.design_dir / "design.md").exists())
        self.assertIn("(../design.md)", (self.fl.tasks_dir / "plan.md").read_text())
        self.assertEqual(self.fl.folder.parent.name, "features")

    def test_new_feature_in_a_v2_workspace(self):
        design = self.root / "d.md"
        design.write_text("# D\n")
        out = self.cli("--new", str(design), "--name", "Payouts")
        self.assertIn("002-payouts (new)", out)
        f = features.resolve(self.ws, "2")
        self.assertEqual(f.path, self.ws / "features" / "002-payouts")
        self.assertTrue((f.layout.design_dir / "d.md").is_file())

    def test_repos_of_takes_a_config_or_the_raw_map(self):
        cfg = configlib.load(self.ws)
        from_config = chopchop_tasks.repos_of(cfg, self.ws)
        from_raw = chopchop_tasks.repos_of(configlib.load_config(self.ws), self.ws)
        self.assertEqual(from_config, from_raw)
        self.assertEqual(from_config[0]["payments-api"], "payments-api")
        self.assertTrue(from_config[1])
        self.assertEqual(chopchop_tasks.repo_dir(self.ws, from_config[0]["web-app"]).resolve(),
                         (self.root / "web-app").resolve())
        self.assertEqual(chopchop_tasks.base_of(cfg, self.ws), "main")
        self.assertEqual(chopchop_tasks.patterns_of(cfg.raw, self.ws)["feature"], "feature/{key}-{slug}")


if __name__ == "__main__":
    unittest.main()
