"""listlib calls the real spec script with no mocks, so a wrong argument shows up here."""

import contextlib
import importlib.util
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
PLUGIN = HERE.parents[2]
sys.path.insert(0, str(HERE.parent / "scripts"))
sys.path.insert(0, str(PLUGIN / "skills" / "tasks" / "scripts"))

import chopchop_list  # noqa: E402
import listlib  # noqa: E402
from chopchoplib import features, lists, stage  # noqa: E402

SETUP = PLUGIN / "evals" / "sample-project" / "setup.py"


class RealSpecCall(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        out = subprocess.run([sys.executable, str(SETUP), "--to", str(Path(self.tmp.name) / "s"), "--json"],
                             capture_output=True, text=True)
        assert out.returncode == 0, out.stderr
        self.ws = Path(json.loads(out.stdout)["workspace"])
        self.feature = features.resolve(self.ws, "1")
        code, _, err = listlib.call(listlib.SPEC, "1", "--scaffold", ws=self.ws)
        assert code == 0, err

    def tearDown(self):
        self.tmp.cleanup()

    def test_feature_ref_is_the_number_for_a_feature(self):
        self.assertEqual(listlib.feature_ref(self.feature), "001")
        self.assertEqual(listlib.feature_ref(2), "2")

    def test_spec_ready_passes_the_feature_to_the_real_spec_script(self):
        self.assertFalse(listlib.spec_ready(self.ws, self.feature))   # a scaffolded spec is not ready: exit 1, no error

    def test_build_errors_come_from_the_real_spec_script(self):
        errors = listlib.build_errors(self.ws, self.feature)
        self.assertTrue(errors)
        self.assertTrue(all(x.startswith("- [high] ") for x in errors))
        self.assertFalse(any("object at" in x or "No feature matches" in x for x in errors))


    def test_a_spec_error_carries_the_stderr_line(self):
        for call in (listlib.spec_ready, listlib.build_errors):
            with self.assertRaises(listlib.UsageError) as got:
                call(self.ws, 999)                                # no such feature: the real script exits 2
            self.assertIn("chopchop_spec --build failed with exit 2: Error: No feature matches '999'", str(got.exception))

    def test_last_error_takes_the_error_line_else_the_last_line(self):
        self.assertEqual(listlib.last_error("Error: one\n  a list\n"), "Error: one")
        self.assertEqual(listlib.last_error("a\nb\n\n"), "b")
        self.assertEqual(listlib.last_error(""), "no output")

    def test_accept_asks_the_real_spec_script_before_it_marks(self):
        fl = lists.create(self.ws, "Add refunds for card payments please", "refunds")
        fl.state.update(status="running", approved_by="Asha", approved_on="2026-11-30", saved=1, first_feature=1,
                        items=[{"n": 1, "title": "Refunds", "slug": "refunds", "needs": [], "feature": 1, "step": "failed",
                                "tries": 0, "round": 3, "review_tries": 1, "result": None, "failed_at": "reviewing",
                                "reason": "1 high finding still open after 2 fix rounds"}])
        fl.save()
        design = self.feature.path / "design" / "design.md"
        if not design.is_file():
            design.parent.mkdir(parents=True, exist_ok=True)
            design.write_text(features.render_front_matter({"title": "d", "status": "draft"}) + "# Design\n")
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = chopchop_list.main(["--accept", "1", "--by", "Asha", "--workspace", str(self.ws)])
        self.assertEqual(code, 2, out.getvalue())
        self.assertIn("Item 1 (feature 001) cannot be built as it is. spec --build is not ready: ", err.getvalue())
        self.assertIn("has no rule", err.getvalue())                 # the real build error, not a guess
        self.assertNotIn("reviewed_by", features.read_front_matter(self.feature.path / "spec" / "spec.md"))
        self.assertEqual(lists.find(self.ws, 1).state["items"][0]["step"], "failed")


def spec_tests():
    """The spec skill's own test helpers: they write a spec that spec --build says is ready."""
    spec = importlib.util.spec_from_file_location("spec_test_helpers", str(PLUGIN / "skills" / "spec" / "tests" / "test_spec.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class RealSpecPass(spec_tests().Base):
    """A pass marks design.md, runs the real spec --build, then marks spec.md: design_status is never left at draft."""

    def setUp(self):
        super().setUp()
        self.ws = Path(self.ws)
        design = self.feature.path / "design" / "design.md"
        design.parent.mkdir(parents=True, exist_ok=True)
        design.write_text(features.render_front_matter({"title": "Refunds", "status": "draft", "size": "small"}) +
                          "# Refunds\n\n## Summary\n\nCustomers ask for refunds.\n", encoding="utf-8")
        self.write()
        self.assertEqual(listlib.spec_build(self.ws, self.feature)[0], 0)        # ready, by the real script
        self.assertEqual(self.spec_meta()["design_status"], "draft")

    def spec_meta(self):
        return features.read_front_matter(self.feature.path / "spec" / "spec.md")

    def make_list(self, **item):
        fl = lists.create(self.ws, "Add refunds for card payments please", "refunds")
        it = {"n": 1, "title": "Refunds", "slug": "refunds", "needs": [], "feature": self.feature.number,
              "step": "reviewing", "tries": 0, "round": 1, "review_tries": 1, "result": None}
        it.update(item)
        fl.state.update(status="running", approved_by="Asha", approved_on="2026-11-30", saved=1,
                        first_feature=self.feature.number, items=[it])
        fl.save()

    def run_list(self, *argv, stdin=""):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch("sys.stdin", io.StringIO(stdin)), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = chopchop_list.main(list(argv) + ["--workspace", str(self.ws)])
        self.assertEqual(code, 0, out.getvalue() + err.getvalue())
        return out.getvalue()

    def assert_marked(self, by):
        meta = self.spec_meta()
        self.assertEqual(meta["design_status"], "agent-reviewed")
        self.assertEqual(meta["status"], "ready")
        for doc in (self.feature.path / "design" / "design.md", self.feature.path / "spec" / "spec.md"):
            got = features.read_front_matter(doc)
            self.assertEqual(got["reviewed_by"], by)
            self.assertTrue(stage.reviewed(got, doc), doc)                    # the spec mark is on the built words
        self.assertEqual(lists.find(self.ws, 1).state["items"][0]["step"], "reviewed")

    def test_a_passed_review_leaves_no_stale_design_status(self):
        self.make_list()
        out = self.run_list("--reviewed", "1", "--by", "chopchop:reviewer", stdin="No findings.\n")
        self.assertIn("passed", out)
        self.assert_marked("chopchop:reviewer")

    def test_accept_leaves_no_stale_design_status(self):
        self.make_list(step="failed", round=3, failed_at="reviewing", reason="1 high finding still open after 2 fix rounds")
        self.run_list("--accept", "1", "--by", "Asha")
        self.assert_marked("accepted by Asha")


if __name__ == "__main__":
    unittest.main()
