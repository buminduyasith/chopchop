"""The spec script on a v2 feature: spec.md on top, spec.json and the rest under work/.

The sample project is built as v1, then moved to v2 with migrate, and the main flows run again."""

import json
import re
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import test_spec as v1  # noqa: E402  (puts the spec and tasks scripts on the path)
import chopchop_spec  # noqa: E402
from chopchoplib import events, features, migrate  # noqa: E402


class V2Base(v1.Base):
    def setUp(self):
        super().setUp()
        migrate.workspace_v1_to_v2(self.ws)
        self.feature = features.resolve(self.ws, "")
        self.folder = self.feature.path
        self.paths = chopchop_spec.Paths(self.feature)

    def write(self, spec=None, prose=True):
        self.spec_cmd("--scaffold")
        self.paths.flow.parent.mkdir(parents=True, exist_ok=True)
        self.paths.flow.write_text(v1.FLOW.read_text())
        self.paths.json.write_text(json.dumps(spec or self.spec, indent=2))
        if prose:
            text = self.paths.md.read_text()
            for n, line in v1.PROSE.items():
                m = re.search(r"(?m)^## %d\. [^\n]*\n\n<!--.*?-->\n" % n, text, re.S)
                text = text[:m.end()] + "\n**In short:** %s\n" % line + text[m.end():]
            self.paths.md.write_text(text)


class V2SpecTest(V2Base):
    def test_paths_are_v2(self):
        self.assertTrue(self.feature.layout.is_v2)
        self.assertEqual(self.paths.md, self.folder / "spec.md")
        self.assertEqual(self.paths.json, self.folder / "work" / "spec.json")
        self.assertEqual(self.paths.flow, self.folder / "work" / "design" / "flow.json")
        self.assertEqual(self.paths.design, self.folder / "design.md")
        self.assertEqual(self.paths.proof, self.folder / "work" / "proof.json")

    def test_prepare_names_the_v2_files_and_notes(self):
        d = json.loads(self.spec_cmd("--prepare", "--json"))
        self.assertEqual(d["files"]["md"], str(self.folder / "spec.md"))
        self.assertEqual(d["files"]["json"], str(self.folder / "work" / "spec.json"))
        self.assertIn("payments-api", d["repos"])
        # repo notes live in notes/ in a v2 workspace
        self.assertEqual(Path(d["profiles"]["payments-api"]["file"]).parent.name, "notes")
        self.assertEqual(set(d["styles"]), set(d["knowledge"]))
        self.assertIn("Spec:     not started", self.spec_cmd("--prepare"))

    def test_scaffold_build_approve_sign(self):
        out = self.spec_cmd("--scaffold")
        self.assertIn("Spec:     %s" % (self.folder / "spec.md"), out)
        self.assertIn("Data:     %s" % (self.folder / "work" / "spec.json"), out)
        self.assertFalse((self.folder / "spec").exists())  # no v1 folder in a v2 feature
        self.write()
        out = self.spec_cmd("--build")
        self.assertIn("Result:   ready", out)
        self.assertIn("5 packages in 3 repos", out)
        self.assertTrue((self.folder / "work" / "spec-build.json").is_file())
        self.assertIn('status: "ready"', self.paths.md.read_text())
        out = self.spec_cmd("--approve", "Asha")
        self.assertIn("Approved: by Asha", out)
        self.assertEqual(features.read_front_matter(self.paths.md)["approved_by"], "Asha")
        self.spec_cmd("--sign", "M2", "--by", "Asha")
        signed = json.loads((self.folder / "work" / "proof.json").read_text())
        self.assertEqual(signed["signed"]["M2"]["by"], "Asha")
        self.assertIn("signed by Asha", self.paths.md.read_text())
        self.assertIn("Approved: by Asha", self.spec_cmd("--status"))
        self.assertIn("approve", [e["kind"] for e in events.read(self.feature)])
        self.assertFalse((self.folder / "spec").exists())

    def test_a_spec_line_that_breaks_a_never_rule_is_flagged(self):
        # trial 2, row 7: the spec pinned ClickException while a must rule said BadParameter
        rules = Path(self.ws) / "rules"
        rules.mkdir(exist_ok=True)
        (rules / "all.yaml").write_text("rules:\n  - for: \"**/*\"\n    rule: A bad value raises BadParameter.\n"
                                        "    level: must\n    never: [ClickException]\n")
        out = self.spec_cmd("--prepare")
        self.assertIn("Team:", out)
        brief = (self.folder / "work" / "rules-for-writers.md").read_text()
        self.assertIn("all:R1", brief)
        self.assertIn("Never use: `ClickException`", brief)
        self.spec_cmd("--scaffold")
        self.write()
        self.paths.md.write_text(self.paths.md.read_text() + "\nAn unknown name raises ClickException.\n")
        out = self.spec_cmd("--build", code=1)
        self.assertIn("uses `ClickException`, which team rule all:R1 says never to use", out)

    def test_messages_name_the_v2_files(self):
        self.assertIn("No work/spec.json yet.", self.spec_cmd("--build", code=2))
        self.assertIn("No spec.md yet.", self.spec_cmd("--open", code=2))


class V2SmallWorkTest(V2Base):
    def test_small_work_gets_the_short_spec(self):
        fl = self.feature.layout
        fl.triage_json.parent.mkdir(parents=True, exist_ok=True)
        fl.triage_json.write_text(json.dumps({"version": 1, "size": "small", "ready": True}))
        d = json.loads(self.spec_cmd("--prepare", "--json"))
        self.assertEqual(d["size"], "small")
        self.assertIn("under about 200 lines", d["short_form"])
        self.assertIn("Size:     small. Write a short spec", self.spec_cmd("--prepare"))

    def test_no_triage_size_means_the_full_spec(self):
        d = json.loads(self.spec_cmd("--prepare", "--json"))
        self.assertIsNone(d["short_form"])


if __name__ == "__main__":
    unittest.main()
