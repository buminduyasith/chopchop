"""The groom script on the refunds sample: ideas and their rules. test_triage.py has triage and the scope."""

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
sys.path.insert(0, str(PLUGIN / "skills" / "tasks" / "scripts"))

import chopchop_groom  # noqa: E402
from chopchoplib import features  # noqa: E402
from chopchoplib.requirements import requirement_items  # noqa: E402

SETUP = PLUGIN / "evals" / "sample-project" / "setup.py"


def run(*argv, code=0, ws=None):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        got = chopchop_groom.main(list(argv) + ["--workspace", str(ws)])
    text = out.getvalue() + err.getvalue()
    assert got == code, "exit %s, wanted %s:\n%s" % (got, code, text)
    return text


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        out = subprocess.run([sys.executable, str(SETUP), "--to", str(Path(self.tmp.name) / "s"), "--json"],
                             capture_output=True, text=True)
        assert out.returncode == 0, out.stderr
        info = json.loads(out.stdout)
        self.ws = Path(info["workspace"])
        self.feature = features.resolve(self.ws, "")
        self.stories = [r["id"] for r in requirement_items(self.feature.file) if r["kind"] == "story"]
        assert self.stories, "the sample has stories"

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name, data):
        p = Path(self.tmp.name) / name
        p.write_text(json.dumps(data), encoding="utf-8")
        return str(p)


class Idea(Base):
    def test_idea_makes_an_open_feature_and_rules_become_stories(self):
        text = run("--idea", "Let support staff add a note to any order. Customers never see it.", "--name", "order-notes",
                   ws=self.ws)
        self.assertIn("new, from an idea", text)
        feature = features.resolve(self.ws, "order-notes")
        self.assertTrue(str(feature.epic).startswith("IDEA-"))
        requirement = feature.layout.requirement
        self.assertEqual(requirement, self.ws / "features" / feature.name / "requirement.md")
        self.assertIn("Customers never see it.", requirement.read_text(encoding="utf-8"))
        d = json.loads(run("--prepare", str(feature.number), "--json", ws=self.ws))
        self.assertEqual((d["mode"], d["requirement"]["stories"]), ("open", []))
        rules = [{"title": "Support can add a note to an order", "acceptance_criteria": ["A note is at most 500 characters."]},
                 {"id": "R2", "title": "Customers never see notes"}]
        run("--rules", self.write("r.json", rules), str(feature.number), ws=self.ws)
        ids = [r["id"] for r in requirement_items(requirement)]
        self.assertIn("R1", ids)
        self.assertIn("R1.AC1", ids)
        self.assertIn("R2", ids)
        self.assertIn("Customers never see it.", requirement.read_text(encoding="utf-8"))

    def test_rules_are_refused_for_tracker_stories(self):
        text = run("--rules", self.write("r.json", [{"title": "x y"}]), ws=self.ws, code=2)
        self.assertIn("only for ideas", text)

    def test_a_one_word_idea_is_refused(self):
        self.assertIn("few words", run("--idea", "refunds", ws=self.ws, code=2))


if __name__ == "__main__":
    unittest.main()
