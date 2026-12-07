"""The design script on a v2 feature: documents on top, machine files under work/.

The sample project is built as v1, then moved to v2 with migrate, and the main flows run again."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import test_design as v1  # noqa: E402  (puts the design and tasks scripts on the path)
import chopchop_design  # noqa: E402
from chopchoplib import events, features, migrate  # noqa: E402


class V2Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        info = v1.sample(self.tmp.name)
        self.ws = info["workspace"]
        self.first = info["commits"]["payments-api"]["first"]
        migrate.workspace_v1_to_v2(self.ws)
        self.feature = features.resolve(self.ws, "")
        self.folder = self.feature.path
        self.paths = chopchop_design.Paths(self.feature)

    def tearDown(self):
        self.tmp.cleanup()

    def design(self, *argv, code=0):
        return v1.run(chopchop_design.main, *argv, code=code, ws=self.ws)

    def write_inputs(self, opts=None, body=None):
        self.design("--scaffold", "--size", "medium")
        self.paths.options.write_text(json.dumps(opts or v1.options_json(self.first)))
        self.paths.arch.write_text(json.dumps(v1.architecture()))
        self.paths.flow.write_text(json.dumps(v1.flow()))
        meta, _ = chopchop_design.read_design(self.paths)
        chopchop_design.write_design(self.paths, meta, (body or v1.DESIGN_BODY).replace("{first}", self.first[:7]))


class V2PathsTest(V2Base):
    def test_the_feature_is_v2(self):
        self.assertEqual(self.folder.parent.name, "features")
        self.assertTrue(self.feature.layout.is_v2)
        self.assertEqual(self.paths.design, self.folder / "design.md")
        self.assertEqual(self.paths.arch, self.folder / "work" / "design" / "architecture.json")
        self.assertEqual(self.paths.options_md, self.folder / "work" / "design" / "options.md")
        self.assertEqual(self.paths.brief, self.folder / "scope.md")
        self.assertEqual(self.paths.grooming, self.folder / "work" / "triage.md")

    def test_prepare_reads_the_v2_files(self):
        d = json.loads(self.design("--prepare", "--json"))
        self.assertEqual(d["requirements"]["stories"], ["PAY-121", "PAY-122"])
        self.assertEqual(d["requirements"]["file"], str(self.folder / "requirement.md"))
        self.assertEqual(d["files"]["design"], str(self.folder / "design.md"))
        self.assertEqual(d["files"]["brief"], str(self.folder / "scope.md"))
        self.assertFalse(d["brief"]["exists"])
        (self.folder / "scope.md").write_text(features.render_front_matter(
            {"title": "Refunds", "status": "approved", "approved_by": "Dana", "approved_on": "2026-11-14"})
            + "# Scope\n\n## Summary\n\n- Refunds for card payments.\n")
        (self.folder / "work").mkdir(exist_ok=True)
        (self.folder / "work" / "triage.md").write_text("# Triage\n\n## Summary\n\n- 3 questions, all answered.\n")
        text = self.design("--prepare")
        self.assertIn("Brief:    %s (approved by Dana)." % (self.folder / "scope.md"), text)
        self.assertIn("Grooming: %s." % (self.folder / "work" / "triage.md"), text)
        self.assertIn("payments-api", d["repos"])


    def test_an_idea_with_a_scope_never_asks_for_stories(self):
        # trial 1, issue 6: design asked for rule ids, the conductor wrote them into requirement.md,
        # and the approved scope opened again
        req = self.folder / "requirement.md"
        req.write_text(features.render_front_matter({"epic": "IDEA-1", "title": "Refunds"}) +
                       "# IDEA-1 Refunds\n\nLet customers ask for a refund.\n")
        text = self.design("--prepare")
        self.assertIn("Write the rules you understood as stories", text)   # no scope yet: old way
        (self.folder / "scope.md").write_text(features.render_front_matter(
            {"title": "Refunds", "status": "approved", "approved_by": "Dana"}) + "# Scope\n\n## Summary\n\n- R.\n")
        text = self.design("--prepare")
        self.assertIn("The scope is the requirement. Do not write or ingest stories", text)
        self.assertNotIn("Write the rules you understood as stories", text)


class V2BuildTest(V2Base):
    def test_scaffold_build_pick_and_approve(self):
        out = self.design("--scaffold", "--size", "medium")
        self.assertIn(str(self.folder / "design.md"), out)
        self.assertTrue((self.folder / "design.md").is_file())
        self.assertFalse((self.folder / "design").exists())  # no v1 folder in a v2 feature
        self.write_inputs()
        out = self.design("--build", code=1)
        self.assertIn("Blocks:   choice 1 not picked yet", out)
        self.assertTrue((self.folder / "work" / "design" / "options.md").is_file())
        self.assertTrue((self.folder / "work" / "build.json").is_file())
        body = self.paths.design.read_text()
        self.assertIn("flowchart LR", body)
        self.assertIn("sequenceDiagram", body)
        body = body.replace("- Today refunds are done by hand. `payments-api/src/legacy/LegacyRefundNote.java:3@%s`\n"
                            % self.first[:7], "")
        self.paths.design.write_text(body)
        out = self.design("--pick", "1=A")
        self.assertIn("Result:   ready for review", out)
        self.assertIn("  Read: design.md in %s (about 10 minutes). The choices are in work/design/options.md."
                      % self.folder.name, out)
        out = self.design("--approve", "Asha", "--result", "approved")
        self.assertIn("File:     %s" % (self.folder / "design.md"), out)
        self.assertTrue((self.folder / "work" / "approved" / "design-v1.md").is_file())
        meta, _ = chopchop_design.read_design(self.paths)
        self.assertEqual(meta["status"], "approved")
        self.assertEqual(json.loads(self.design("--status", "--json"))["file"], str(self.folder / "design.md"))
        kinds = [e["kind"] for e in events.read(self.feature)]
        self.assertIn("approve", kinds)
        self.assertFalse((self.folder / "design").exists())

    def test_failures_and_broken_flow_name_the_v2_file(self):
        self.design("--scaffold")
        self.assertIn("No work/design/flow.json yet.", self.design("--failures", code=2))
        self.write_inputs()
        fl = v1.flow()
        fl["messages"][0]["to"] = "nowhere"
        self.paths.flow.write_text(json.dumps(fl))
        self.assertIn("work/design/flow.json has problems", self.design("--build", code=2))


class V2SmallWorkTest(V2Base):
    def triage(self, size):
        fl = self.feature.layout
        fl.triage_json.parent.mkdir(parents=True, exist_ok=True)
        fl.triage_json.write_text(json.dumps({"version": 1, "size": size, "ready": True}))

    def test_small_work_gets_the_short_form(self):
        self.triage("small")
        d = json.loads(self.design("--prepare", "--json"))
        self.assertEqual(d["triage_size"], "small")
        self.assertIn("under about 80 lines", d["short_form"])
        self.assertIn("Size:     small (from triage)", self.design("--prepare"))
        self.design("--scaffold")  # no --size: the triage size
        meta, _ = chopchop_design.read_design(self.paths)
        self.assertEqual(meta["size"], "small")

    def test_a_small_design_far_over_its_cap_goes_back_once(self):
        # trial 2, row 5: small work got a 265 line design (cap about 80)
        from chopchoplib import stage
        self.triage("small")
        long = "# Design\n\n" + "\n".join("- line %d of the design." % n for n in range(200))
        self.assertEqual(stage.size_hold(self.feature, "design", "# D\n\n- short.\n"), (None, None))
        err, warn = stage.size_hold(self.feature, "design", long)
        self.assertIn("too long for small work", err)
        self.assertIn("about 80 lines", err)
        self.assertIsNone(warn)
        err, warn = stage.size_hold(self.feature, "design", long)   # the second time: a warning, no loop
        self.assertIsNone(err)
        self.assertIn("Asked once already", warn)
        self.triage("large")
        self.assertEqual(stage.size_hold(self.feature, "design", long), (None, None))

    def test_a_long_small_design_does_not_pass_the_build(self):
        self.triage("small")
        self.write_inputs()
        self.paths.design.write_text(self.paths.design.read_text() + "\n".join("- more %d." % n for n in range(200)))
        d = json.loads(self.design("--build", "--json", code=1))
        self.assertTrue(any("too long for small work" in e for e in d["errors"]), d["errors"])

    def test_other_sizes_get_the_full_design(self):
        self.triage("large")
        d = json.loads(self.design("--prepare", "--json"))
        self.assertIsNone(d["short_form"])
        self.design("--scaffold")
        meta, _ = chopchop_design.read_design(self.paths)
        self.assertEqual(meta["size"], "large")


if __name__ == "__main__":
    unittest.main()
