"""The agent-reviewed mark: it moves a feature past the design and spec gates, and it is never an approval."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

from chopchoplib import designdoc, events, features, reviewed, stage  # noqa: E402

AGENT = "chopchop:reviewer"
DESIGN_BODY = "# Refunds\n\n## 1. Summary and the ask\n\nA refund can be partial.\n\n## 3. Why\n\nCustomers ask for it.\n"
SPEC_BODY = ("# Refunds spec\n\n## 4. Rules\n\n<!-- chopchop:rules -->\nR1 one\n<!-- /chopchop:rules -->\n\n"
             "Plain words here.\n")


class StageBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "001-refunds"
        for d in ("requirements", "design", "spec"):
            (self.path / d).mkdir(parents=True)
        self.brief = self.path / "requirements" / "brief.md"
        self.design = self.path / "design" / "design.md"
        self.spec = self.path / "spec" / "spec.md"
        self.facts = self.path / "spec" / "spec.json"
        self.brief.write_text(features.render_front_matter({"status": "approved", "approved_by": "Asha"}) + "# Brief\n")
        (self.path / "requirements" / "requirement.md").write_text("# Refunds\n")

    def tearDown(self):
        self.tmp.cleanup()

    def put(self, path, meta, body):
        path.write_text(features.render_front_matter(meta) + "\n" + body, encoding="utf-8")

    def write_design(self, **meta):
        self.put(self.design, dict({"status": "draft"}, **meta), DESIGN_BODY)

    def write_spec(self, status="ready", **meta):
        self.put(self.spec, dict({"status": status}, **meta), SPEC_BODY)
        self.facts.write_text(json.dumps({"status": status, "rules": [{"id": "R1"}]}), encoding="utf-8")

    def read(self):
        return stage.read(features.Feature(self.path))

    def marked(self):
        """A design and a ready spec, both marked by the agent."""
        self.write_design()
        self.write_spec()
        reviewed.mark(self.design, AGENT)
        reviewed.mark(self.spec, AGENT)


class StageTest(StageBase):
    def test_reviewed_design_and_spec_move_past_the_gates(self):
        self.marked()
        st = self.read()
        self.assertEqual(st["stage"], "tasks")
        self.assertEqual(st["waiting_on"], "chopchop")
        self.assertEqual(st["status"]["design"], "agent-reviewed")
        self.assertEqual(st["status"]["spec"], "ready")
        self.assertTrue(st["status"]["design_reviewed"] and st["status"]["spec_reviewed"])
        self.assertEqual(st["status"]["reviewed_by"], AGENT)

    def test_reviewed_is_never_an_approval(self):
        self.assertFalse(stage.approved({"reviewed_by": AGENT}))
        self.marked()
        st = self.read()
        self.assertFalse(st["status"]["design_ok"])
        self.assertFalse(st["status"]["spec_ok"])
        self.assertTrue(st["status"]["design_reviewed"])
        meta = features.read_front_matter(self.design)
        self.assertFalse(meta.get("approved_by"))

    def test_a_draft_spec_with_a_mark_still_waits(self):
        self.write_design()
        self.write_spec(status="draft")
        reviewed.mark(self.design, AGENT)
        reviewed.mark(self.spec, AGENT)
        st = self.read()
        self.assertEqual(st["stage"], "spec")
        self.assertEqual(st["waiting_on"], "chopchop")
        self.assertIn("finish", st["waiting"])

    def test_marking_twice_changes_nothing(self):
        self.write_spec()
        self.assertTrue(reviewed.mark(self.spec, AGENT))
        before = self.spec.read_bytes()
        self.assertFalse(reviewed.mark(self.spec, AGENT))
        self.assertEqual(self.spec.read_bytes(), before)

    def test_mark_keeps_the_spec_status_and_needs_a_name(self):
        self.write_design()
        self.write_spec(status="ready")
        reviewed.mark(self.spec, AGENT)
        reviewed.mark(self.design, AGENT)
        self.assertEqual(features.read_front_matter(self.spec)["status"], "ready")
        dmeta = features.read_front_matter(self.design)
        self.assertEqual(dmeta["status"], "agent-reviewed")
        self.assertEqual(dmeta["reviewed_by"], AGENT)
        self.assertTrue(dmeta["reviewed_on"])
        self.assertFalse(dmeta.get("approved_by"))
        self.assertNotIn("approved_by", features.read_front_matter(self.spec))
        with self.assertRaises(ValueError):
            reviewed.mark(self.design, "")
        with self.assertRaises(ValueError):
            reviewed.mark(self.design, "  ")

    def test_list_is_an_event_kind_and_the_status_text_says_agent(self):
        self.assertIn("list", events.KINDS)
        self.assertIn("review", events.KINDS)
        self.assertEqual(designdoc.STATUS_TEXT["agent-reviewed"], "Reviewed by an agent, not approved by a person.")
        self.assertIn("agent-reviewed", designdoc.STATUSES)

    def test_an_edit_after_the_mark_removes_the_pass(self):
        self.marked()
        self.assertEqual(self.read()["stage"], "tasks")
        # a change only inside a generated block keeps the pass
        self.spec.write_text(self.spec.read_text().replace("R1 one", "R1 one, rebuilt"), encoding="utf-8")
        self.assertEqual(self.read()["stage"], "tasks")
        # a change in spec.json removes the spec pass
        self.facts.write_text(json.dumps({"status": "ready", "rules": [{"id": "R1"}, {"id": "R2"}]}), encoding="utf-8")
        st = self.read()
        self.assertEqual((st["stage"], st["waiting_on"]), ("spec", "you"))
        self.assertFalse(st["status"]["spec_reviewed"])
        reviewed.mark(self.spec, AGENT)
        self.assertEqual(self.read()["stage"], "tasks")
        # one word in design.md section 3 removes the design pass
        self.design.write_text(self.design.read_text().replace("Customers ask", "Customers beg"), encoding="utf-8")
        st = self.read()
        self.assertEqual((st["stage"], st["waiting_on"]), ("design", "lead"))
        self.assertFalse(st["status"]["design_reviewed"])

    def test_an_empty_reviewed_by_is_no_mark(self):
        for empty in ("", "  "):
            self.write_design()
            self.write_spec()
            digest = reviewed.words_hash(self.design)
            self.put(self.design, {"status": "draft", "reviewed_by": empty, "reviewed_hash": digest}, DESIGN_BODY)
            meta = features.read_front_matter(self.design)
            self.assertFalse(stage.reviewed(meta))
            self.assertFalse(stage.reviewed(meta, self.design))
            st = self.read()
            self.assertEqual((st["stage"], st["waiting_on"]), ("design", "lead"))

    def test_one_gate_approved_and_one_reviewed_still_moves_on(self):
        self.write_design(status="approved", approved_by="Asha")
        self.write_spec()
        reviewed.mark(self.spec, AGENT)
        self.assertEqual(self.read()["stage"], "tasks")
        reviewed.mark(self.design, AGENT)
        meta = features.read_front_matter(self.design)
        self.assertEqual(meta["status"], "approved")
        self.assertEqual(meta["approved_by"], "Asha")
        self.assertEqual(self.read()["stage"], "tasks")

    def test_mark_keeps_a_request_for_changes(self):
        self.write_design(status="changes-needed")
        reviewed.mark(self.design, AGENT)
        self.assertEqual(features.read_front_matter(self.design)["status"], "changes-needed")
        self.write_spec()
        st = self.read()
        self.assertEqual((st["stage"], st["waiting_on"]), ("design", "chopchop"))


if __name__ == "__main__":
    unittest.main()
