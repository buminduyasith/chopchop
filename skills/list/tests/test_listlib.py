"""listlib calls the real spec script with no mocks, so a wrong argument shows up here."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
PLUGIN = HERE.parents[2]
sys.path.insert(0, str(HERE.parent / "scripts"))
sys.path.insert(0, str(PLUGIN / "skills" / "tasks" / "scripts"))

import listlib  # noqa: E402
from chopchoplib import features  # noqa: E402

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
        self.assertTrue(all(x.startswith("- [fix] ") for x in errors))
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

if __name__ == "__main__":
    unittest.main()
