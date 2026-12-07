"""layout.py: every workspace and feature path, for the v1 and the v2 layout."""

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

    def v1(self, name="001-PAY-1-old"):
        f = self.ws / name
        (f / "requirements").mkdir(parents=True)
        (f / "requirements" / "requirement.md").write_text("---\nepic: \"PAY-1\"\n---\n# Old\n")
        return f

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

    def test_v1_fallbacks_only_when_v1_file_exists(self):
        w = layout.workspace(self.ws)
        (self.ws / "system").mkdir()
        (self.ws / "system" / "system-map.json").write_text("{}")
        (self.ws / "repos").mkdir()
        (self.ws / "repos" / "api.md").write_text("# api\n")
        self.assertEqual(w.system_map_json, self.ws / "system" / "system-map.json")
        self.assertEqual(w.system_map_md, self.ws / "system" / "system-map.md")
        self.assertEqual(w.repo_notes("api"), self.ws / "repos" / "api.md")
        self.assertEqual(w.repo_notes("web"), self.ws / "repos" / "web.md")  # a v1 workspace stays v1
        self.assertEqual(w.guidelines, self.ws / "guidelines.md")
        self.assertEqual(w.new_feature_dir("003-x"), self.ws / "003-x")
        # once the v2 file is there, it wins
        (self.ws / "notes").mkdir()
        (self.ws / "notes" / "system-map.json").write_text("{}")
        (self.ws / "notes" / "api.md").write_text("# api\n")
        self.assertEqual(w.system_map_json, self.ws / "notes" / "system-map.json")
        self.assertEqual(w.repo_notes("api"), self.ws / "notes" / "api.md")
        self.assertEqual(w.repo_notes("web"), self.ws / "notes" / "web.md")  # now a v2 workspace

    def test_version(self):
        w = layout.workspace(self.ws)
        self.assertEqual(w.version, layout.V1)
        (self.ws / "rules").mkdir()
        self.assertEqual(w.version, layout.V2)
        self.assertEqual(layout.workspace(self.ws / "missing").version, layout.V2)

    def test_feature_dirs_finds_both_layouts(self):
        old, new = self.v1(), self.v2()
        (self.ws / "notes").mkdir()
        (self.ws / "features" / "not-a-feature").mkdir()
        self.assertEqual(layout.workspace(self.ws).feature_dirs(), [old, new])
        found = features.all_features(self.ws)
        self.assertEqual([f.number for f in found], [1, 2])
        self.assertEqual([f.layout.version for f in found], [1, 2])
        self.assertEqual(found[1].file, new / "requirement.md")
        self.assertEqual(found[1].epic, "PAY-2")
        self.assertEqual(features.next_number(self.ws), 3)
        self.assertEqual(features.resolve(self.ws, "PAY-2").path, new)
        self.assertEqual(features.new_folder(self.ws, 3, "PAY-3", "Refund reason"),  # notes/ makes it v2
                         self.ws / "features" / "003-PAY-3-refund-reason")


class FeatureLayoutTest(Base):
    def test_v1_paths(self):
        f = layout.feature(self.v1())
        p = f.folder
        self.assertEqual(f.version, layout.V1)
        self.assertFalse(f.is_v2)
        self.assertEqual(f.requirement, p / "requirements" / "requirement.md")
        self.assertEqual(f.scope, p / "requirements" / "brief.md")
        self.assertEqual(f.triage_notes, p / "requirements" / "grooming.md")
        self.assertEqual(f.triage_dir, p / "work" / "groom")
        self.assertEqual(f.triage_json, p / "work" / "groom" / "groom.json")
        self.assertEqual(f.design, p / "design" / "design.md")
        self.assertEqual(f.options, p / "design" / "options.md")
        self.assertEqual(f.architecture, p / "design" / "architecture.json")
        self.assertEqual(f.flow, p / "design" / "flow.json")
        self.assertEqual(f.spec, p / "spec" / "spec.md")
        self.assertEqual(f.spec_json, p / "spec" / "spec.json")
        self.assertEqual(f.tasks_dir, p / "tasks")
        self.assertEqual(f.proof, p / "check.md")
        self.assertEqual(f.land, p / "comments.md")
        self.assertEqual(f.land_json, p / "work" / "land.json")
        self.assertEqual(f.events, p / "work" / "events.jsonl")
        self.assertEqual(f.gates, ("brief", "design", "spec"))
        self.assertEqual(f.gate_doc("brief"), f.scope)

    def test_v2_paths(self):
        f = layout.feature(self.v2())
        p = f.folder
        self.assertEqual(f.version, layout.V2)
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
        self.assertEqual(f.scope_gate, "scope")
        self.assertEqual(f.gate_doc("scope"), f.scope)
        self.assertEqual(f.gate_doc("spec"), f.spec)
        with self.assertRaises(ValueError):
            f.gate_doc("build")

    def test_detect(self):
        empty_new = self.ws / "features" / "005-x"
        empty_new.mkdir(parents=True)
        empty_old = self.ws / "006-y"
        empty_old.mkdir()
        self.assertEqual(layout.detect(empty_new), layout.V2)
        self.assertEqual(layout.detect(empty_old), layout.V1)
        # a v1 folder that only has design/ is still v1, wherever it is
        (empty_new / "design").mkdir()
        self.assertEqual(layout.detect(empty_new), layout.V1)
        # a folder right in _chopchop/ with v2 documents is v2
        (empty_old / "scope.md").write_text("# s\n")
        self.assertEqual(layout.detect(empty_old), layout.V2)
        # a v2 feature stays v2 when an old script makes a stray requirements/ folder in it
        v2 = self.v2("007-PAY-7-x")
        (v2 / "requirements").mkdir()
        self.assertEqual(layout.detect(v2), layout.V2)

    def test_documents_in_order_and_only_existing(self):
        f = layout.feature(self.v2())
        (f.folder / "spec.md").write_text("# spec\n")
        (f.folder / "scope.md").write_text("# scope\n")
        self.assertEqual(list(f.documents()), ["requirement", "scope", "spec"])
        self.assertEqual(f.as_dict()["version"], 2)

    def test_feature_object_and_layout_object_are_accepted(self):
        feat = features.Feature(self.v2())
        self.assertEqual(layout.feature(feat).folder, feat.path)
        self.assertIs(layout.feature(feat.layout), feat.layout)


if __name__ == "__main__":
    unittest.main()
