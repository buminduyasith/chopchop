"""The shared library on a feature: the review mark, events, helper settings."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))

from chopchoplib import config, events, features, helpers, layout, reviewed, stage, systemmap  # noqa: E402

SPEC_BODY = "# Refunds spec\n\n## 4. Rules\n\n<!-- chopchop:rules -->\nR1 one\n<!-- /chopchop:rules -->\n\nWords.\n"


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ws = Path(self.tmp.name) / "_chopchop"
        self.ws.mkdir()
        (self.ws / "chopchop.yaml").write_text("project: {name: shop, base_branch: main}\nrepos:\n  api: ../api\n")

    def tearDown(self):
        self.tmp.cleanup()

class FeatureTest(Base):
    def setUp(self):
        super().setUp()
        self.folder = self.ws / "features" / "002-PAY-2-reason"
        self.folder.mkdir(parents=True)
        (self.folder / "requirement.md").write_text("# Reason\n")
        self.fl = layout.feature(self.folder)

    def test_review_mark_on_a_spec_sees_spec_json_in_work(self):
        self.fl.spec.write_text(features.render_front_matter({"status": "ready"}) + SPEC_BODY)
        self.fl.work.mkdir()
        self.fl.spec_json.write_text(json.dumps({"rules": [{"id": "R1"}]}))
        self.assertTrue(reviewed.is_spec(self.fl.spec))
        self.assertTrue(reviewed.mark(self.fl.spec, "chopchop:reviewer"))
        meta = features.read_front_matter(self.fl.spec)
        self.assertTrue(stage.reviewed(meta, self.fl.spec))
        self.fl.spec_json.write_text(json.dumps({"rules": [{"id": "R1"}, {"id": "R2"}]}))
        self.assertFalse(stage.reviewed(meta, self.fl.spec))  # spec.json changed: the mark is stale

    def test_review_mark_on_a_design_sets_its_status(self):
        self.fl.design.write_text(features.render_front_matter({"status": "draft"}) + "# Design\n\nWords.\n")
        self.assertTrue(reviewed.is_design(self.fl.design))
        reviewed.mark(self.fl.design, "chopchop:reviewer")
        self.assertEqual(features.read_front_matter(self.fl.design)["status"], reviewed.DESIGN_STATUS)

    def test_events_land_in_work(self):
        events.log(features.Feature(self.folder), "intake", "Stories copied")
        self.assertEqual(events.read(self.folder)[0]["kind"], "intake")
        self.assertTrue(self.fl.events.is_file())

    def test_feature_of_and_workspace(self):
        self.assertEqual(layout.feature_of(self.fl.spec).folder, self.folder)
        self.assertEqual(self.fl.workspace, self.ws)
        self.assertIsNone(layout.feature_of(Path(self.tmp.name) / "x" / "y.md"))

    def test_system_map_goes_to_notes(self):
        self.assertEqual(systemmap.path_of(self.ws), self.ws / "notes" / "system-map.json")


class HelperSettingsTest(Base):
    def test_from_a_new_config(self):
        (self.ws / "chopchop.yaml").write_text("project: {base_branch: main}\nrepos: {api: ../api}\n"
                                               "agents:\n  architect: {model: opus}\nlimits: {helpers_at_once: 5}\n")
        s = helpers.settings(config.load(self.ws))
        self.assertEqual((s["set"], s["max"], s["model"], s["effort"]), (True, 5, "sonnet", "high"))
        self.assertEqual(s["roles"], {"architect": {"model": "opus"}})
        self.assertEqual(helpers.for_role(s, "architect"), {"model": "opus", "effort": "high"})

    def test_no_config_gives_the_defaults(self):
        s = helpers.settings(None)
        self.assertEqual((s["set"], s["max"], s["model"], s["effort"]), (False, 3, "inherit", "inherit"))
        with self.assertRaises(ValueError):
            helpers.check_values(99, "gpt", "high")


class NewShapeHelpersTest(unittest.TestCase):
    """Trial 1, issue 1: saving helper settings wrote an old agents: block that the new config refused."""

    def test_helper_settings_in_the_new_shape(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp) / "_chopchop"
            ws.mkdir()
            (Path(tmp) / "api").mkdir()
            cfg = ws / "chopchop.yaml"
            cfg.write_text("project:\n  name: shop\n  base_branch: main\nrepos:\n  api:\n    path: ../api\n"
                           "limits:\n  fix_rounds: 3\nagents:\n  reviewer: {model: opus}\n")
            helpers.write_block(str(cfg), 1, "sonnet", "high")
            text = cfg.read_text()
            self.assertNotIn("max:", text)
            self.assertFalse((ws / "chopchop.yaml.bak").exists())
            c = config.load(ws)  # strict: a wrong key raises
            self.assertEqual(c.limit("helpers_at_once"), 1)
            self.assertEqual(c.limit("fix_rounds"), 3)                 # other limits stay
            self.assertEqual(c.agent("developer"), {"model": "sonnet", "effort": "high"})
            self.assertEqual(c.agent("reviewer")["model"], "opus")     # other roles stay
            helpers.write_block(str(cfg), 2, "inherit", "inherit")  # twice: no duplicate keys
            c = config.load(ws)
            self.assertEqual(c.limit("helpers_at_once"), 2)
            self.assertEqual(cfg.read_text().count("helpers_at_once"), 1)
            cfg.write_text("project:\n  name: shop\n  base_branch: main\nrepos:\n  api:\n    path: ../api\nagents:\n  default: {model: opus}\n")
            helpers.write_block(str(cfg), 1, "inherit", "inherit")
            self.assertNotIn("agents:", cfg.read_text())
            config.load(ws)


class ReleaseNamesTest(unittest.TestCase):
    """Trial 1, issue 20: the scope and design named a `changelog: Changed` label and a version bump
    that the repo does not have."""

    def test_names_no_repo_has_are_warned(self):
        import subprocess
        from chopchoplib import plain
        text = ("Add the `changelog: Changed` label to the PR and bump to 4.13.0.\n"
                "Use the \"bug\" label. Python 3.12 is fine. <!-- version 9.9.9 in a hint -->\n")
        self.assertEqual(plain.release_names(text), ["changelog: Changed", "bug", "4.13.0"])
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["git", "init", "-q"], cwd=tmp, check=True)
            Path(tmp, ".github").mkdir()
            Path(tmp, ".github", "labels.yml").write_text("- name: bug\n")
            subprocess.run(["git", "add", "."], cwd=tmp, check=True)
            warned = plain.made_up_release_names(text, {"api": tmp})
            self.assertEqual(len(warned), 2)
            self.assertIn("`changelog: Changed`", warned[0])
            self.assertIn("`4.13.0`", warned[1])
        self.assertEqual(plain.made_up_release_names(text, {}), [])


if __name__ == "__main__":
    unittest.main()
