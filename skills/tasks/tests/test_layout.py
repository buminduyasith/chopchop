"""layout.py: every workspace and feature path."""

import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))

from chopchoplib import features, layout  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ws = Path(self.tmp.name) / "_chopchop"
        self.ws.mkdir()
        (self.ws / "chopchop.yaml").write_text("project: {base_branch: main}\nrepos: {api: ../api}\n")

    def tearDown(self):
        self.tmp.cleanup()

    def v2(self, name="002-PAY-2-new"):
        f = self.ws / "features" / name
        f.mkdir(parents=True)
        (f / "requirement.md").write_text("---\nepic: \"PAY-2\"\n---\n# New\n")
        return f


class WorkspaceTest(Base):
    def test_v2_paths(self):
        (self.ws / "rules").mkdir()
        w = layout.workspace(self.ws)
        self.assertEqual(w.config, self.ws / "chopchop.yaml")
        self.assertEqual(w.rules_all, self.ws / "rules" / "all.yaml")
        self.assertEqual(w.rules_for("api"), self.ws / "rules" / "api.yaml")
        self.assertEqual(w.rules_learned, self.ws / "rules" / "learned.yaml")
        self.assertEqual(w.system_map_json, self.ws / "notes" / "system-map.json")
        self.assertEqual(w.system_map_md, self.ws / "notes" / "system-map.md")
        self.assertEqual(w.repo_notes("api"), self.ws / "notes" / "api.md")
        self.assertEqual(w.learned_notes, self.ws / "notes" / "learned.md")
        self.assertEqual(w.lessons_inbox, self.ws / "lessons" / "inbox")
        self.assertEqual(w.lessons_log, self.ws / "lessons" / "log.md")
        self.assertEqual(w.worktree("003-x", "api"), self.ws / ".worktrees" / "003-x" / "api")
        self.assertEqual(w.new_feature_dir("003-x"), self.ws / "features" / "003-x")

    def test_feature_dirs_are_in_features(self):
        new = self.v2()
        (self.ws / "001-PAY-1-old").mkdir()               # a folder right in _chopchop/ is not a feature
        (self.ws / "features" / "not-a-feature").mkdir()
        self.assertEqual(layout.workspace(self.ws).feature_dirs(), [new])
        found = features.all_features(self.ws)
        self.assertEqual([f.number for f in found], [2])
        self.assertEqual(found[0].file, new / "requirement.md")
        self.assertEqual(found[0].epic, "PAY-2")
        self.assertEqual(features.next_number(self.ws), 3)
        self.assertEqual(features.resolve(self.ws, "PAY-2").path, new)
        self.assertEqual(features.new_folder(self.ws, 3, "PAY-3", "Refund reason"),
                         self.ws / "features" / "003-PAY-3-refund-reason")
        self.assertEqual(layout.workspace(self.ws / "missing").feature_dirs(), [])


class FeatureLayoutTest(Base):
    def test_paths(self):
        f = layout.feature(self.v2())
        p = f.folder
        self.assertEqual(f.requirement, p / "requirement.md")
        self.assertEqual(f.scope, p / "scope.md")
        self.assertEqual(f.triage_notes, p / "work" / "triage.md")
        self.assertEqual(f.triage_json, p / "work" / "triage" / "triage.json")
        self.assertEqual(f.design, p / "design.md")
        self.assertEqual(f.options, p / "work" / "design" / "options.md")
        self.assertEqual(f.architecture, p / "work" / "design" / "architecture.json")
        self.assertEqual(f.spec, p / "spec.md")
        self.assertEqual(f.spec_json, p / "work" / "spec.json")
        self.assertEqual(f.signoffs, p / "work" / "proof.json")
        self.assertEqual(f.proof, p / "proof.md")
        self.assertEqual(f.proof_data, p / "work" / "proof-data.json")
        self.assertEqual(f.land, p / "land.md")
        self.assertEqual(f.land_json, p / "work" / "land.json")
        self.assertEqual(f.numbers, p / "work" / "numbers.json")
        self.assertEqual(f.review_report("t03"), p / "work" / "reviews" / "T03.json")
        self.assertEqual(f.gates, ("scope", "design", "spec"))
        self.assertEqual(f.workspace, self.ws)
        self.assertEqual(f.gate_doc("scope"), f.scope)
        self.assertEqual(f.gate_doc("spec"), f.spec)
        for gate in ("build", "brief"):
            with self.assertRaises(ValueError):
                f.gate_doc(gate)

    def test_documents_in_order_and_only_existing(self):
        f = layout.feature(self.v2())
        (f.folder / "spec.md").write_text("# spec\n")
        (f.folder / "scope.md").write_text("# scope\n")
        self.assertEqual(list(f.documents()), ["requirement", "scope", "spec"])
        self.assertNotIn("version", f.as_dict())

    def test_feature_object_and_layout_object_are_accepted(self):
        feat = features.Feature(self.v2())
        self.assertEqual(layout.feature(feat).folder, feat.path)
        self.assertIs(layout.feature(feat.layout), feat.layout)


if __name__ == "__main__":
    unittest.main()
