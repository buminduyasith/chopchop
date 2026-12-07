"""Learn in a v2 workspace: the map and the explorers' work folder live in notes/."""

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

import chopchop_learn  # noqa: E402
from chopchoplib import migrate  # noqa: E402

SETUP = PLUGIN / "evals" / "sample-project" / "setup.py"


def learn(ws, *argv, code=0):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        got = chopchop_learn.main(list(argv) + ["--workspace", str(ws)])
    assert got == code, "exit %s, wanted %s\n%s%s" % (got, code, out.getvalue(), err.getvalue())
    return out.getvalue() + err.getvalue()


class V2LearnTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        out = subprocess.run([sys.executable, str(SETUP), "--to", str(Path(self.tmp.name) / "s"), "--json"],
                             capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.ws = Path(json.loads(out.stdout)["workspace"])
        migrate.workspace_v1_to_v2(self.ws)

    def tearDown(self):
        self.tmp.cleanup()

    def test_map_goes_to_notes(self):
        prep = json.loads(learn(self.ws, "--prepare", "--json"))
        self.assertEqual(prep["map"], str(self.ws / "notes" / "system-map.json"))
        self.assertEqual(prep["work"], str(self.ws / "notes" / "work"))
        self.assertEqual(len(prep["repos"]), 4)
        self.assertEqual(prep["repos"][0]["update_file"], str(self.ws / "notes" / "work" / "payments-api.json"))
        update = {"repos": {"payments-api": {"kind": "service", "summary": "Payments.", "layers": ["service"]}},
                  "nodes": [{"id": "payments-api:api", "name": "Payments API", "kind": "api", "repo": "payments-api"}],
                  "links": []}
        f = Path(self.tmp.name) / "u.json"
        f.write_text(json.dumps(update))
        self.assertIn("1 repos, 1 parts, 0 links", learn(self.ws, "--write", str(f)))
        self.assertTrue((self.ws / "notes" / "system-map.json").is_file())
        self.assertTrue((self.ws / "notes" / "system-map.md").is_file())
        self.assertFalse((self.ws / "system").exists())
        status = json.loads(learn(self.ws, "--status", "--json"))
        self.assertTrue(status["map_exists"])
        self.assertEqual(status["repos"][0]["mode"], "fresh")


if __name__ == "__main__":
    unittest.main()
