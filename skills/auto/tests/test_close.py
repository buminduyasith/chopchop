"""auto --close failed, --no-pause and the PR text lines about review and stacking."""

import json
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "scripts"))

from test_auto import Base, git, run  # noqa: E402
import chopchop_auto  # noqa: E402
import chopchop_tasks  # noqa: E402
from chopchoplib import events, features, reviewed  # noqa: E402

AGENT = "Design and spec reviewed by an agent, not a person."


def put_meta(path, agent=None, **meta):
    """Write a design or spec. agent: the name that reviewed these words (a fresh mark)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(features.render_front_matter(meta) + "# x\n")
    if agent:
        reviewed.mark(path, agent)
        if meta.get("approved_by"):
            m, body = features.parse_front_matter(path.read_text())
            m["approved_by"] = meta["approved_by"]
            path.write_text(features.render_front_matter(m) + body)


class CloseTest(Base):
    def test_close_failed_skips_open_tasks_and_finishes_the_run(self):
        self.auto("--start")
        self.auto("--next")
        self.auto("--stop", "T01", "--why", "the tests fail", code=1)
        self.assertEqual(self.state()["repos"]["app"]["paused"]["task"], "T01")
        out = self.auto("--close", "failed", "--why", "tests fail")
        self.assertIn("as failed: tests fail", out)
        self.assertIn("Skipped:  T01, T02, T03, T04", out)
        self.assertIn("Next:     nothing. The run is closed.", out)
        st = self.state()
        for tid in ("T01", "T02", "T03", "T04"):
            self.assertEqual(st["tasks"][tid]["state"], "skipped")
            self.assertEqual(st["tasks"][tid]["why"], "tests fail")
        self.assertTrue(st["finished"])
        self.assertEqual((st["closed"], st["why"], st["current"]), ("failed", "tests fail", None))
        self.assertTrue(all(r["paused"] is None for r in st["repos"].values()))
        self.assertIn("Run closed as failed: tests fail", [e["text"] for e in events.read(self.feature)])
        self.assertIn("Run:      4 tasks", self.auto("--start"))  # no --new needed

    def test_close_twice_and_without_a_reason(self):
        self.auto("--start")
        self.assertIn("--close needs --why", self.auto("--close", "failed", code=2))
        self.assertIn("Only --close failed is known", self.auto("--close", "done", "--why", "x", code=2))
        self.auto("--close", "failed", "--why", "first")
        out = self.auto("--close", "failed", "--why", "second")
        self.assertIn("Closed:   already, as failed", out)
        self.assertEqual(self.state()["why"], "first")

    def test_no_pause_ignores_the_config_pause(self):
        cfg = self.ws / "chopchop.yaml"
        cfg.write_text(cfg.read_text() + "auto:\n  pause: wave\n")
        self.assertIn("Pause:", self.auto("--plan"))
        self.assertNotIn("Pause:", self.auto("--plan", "--no-pause"))
        self.auto("--start", "--no-pause")
        o = self.state()["options"]
        self.assertFalse(o["wave"])
        self.assertFalse(o["step"])


class PrTextTest(Base):
    def setUp(self):
        super().setUp()
        self.auto("--start", "1")

    def text(self):
        run_ = chopchop_auto.open_run(self.ws, type("A", (), {"feature": "1"})())
        st = run_.state
        for tid in ("T01", "T02"):
            st["tasks"][tid].update(state="committed", commit="abc1234", note="")
        return chopchop_auto.pr_text(run_, "app", ["T01", "T02"])[1]

    def test_pr_text_says_reviewed_by_an_agent(self):
        design, spec = self.feature.path / "design" / "design.md", self.feature.path / "spec" / "spec.md"
        put_meta(design, "agent-1")
        put_meta(spec, "agent-1")
        body = self.text()
        self.assertIn("## Design and spec", body)
        self.assertIn("- " + AGENT, body)
        put_meta(design, "agent-1", approved_by="ann")
        put_meta(spec, "agent-1", approved_by="ann")
        self.assertNotIn(AGENT, self.text())
        self.assertNotIn("## Design and spec", self.text())

    def test_pr_text_needs_a_fresh_mark_on_both_files(self):
        design, spec = self.feature.path / "design" / "design.md", self.feature.path / "spec" / "spec.md"
        put_meta(design, "agent-1")
        put_meta(spec)  # only the design has reviewed_by
        self.assertNotIn(AGENT, self.text())
        put_meta(spec, "agent-1")
        self.assertIn(AGENT, self.text())
        spec.write_text(spec.read_text() + "\nA new rule.\n")  # edited after the mark: stale
        self.assertNotIn(AGENT, self.text())
        put_meta(spec, reviewed_by="  ", reviewed_hash="x")
        self.assertNotIn(AGENT, self.text())

    def put_notes(self, count):
        folder = self.feature.path / "work" / "list-review"
        folder.mkdir(parents=True, exist_ok=True)
        lines = ["# Open notes of the agent review", "", "## Low: did not block the build", ""]
        (folder / "open-notes.md").write_text("\n".join(lines + ["- [low] note %d" % i for i in range(1, count + 1)]) + "\n")

    def test_pr_text_lists_the_low_notes_from_the_feature_list(self):
        self.assertNotIn("Review notes from the feature list", self.text())
        self.put_notes(3)
        body = self.text()
        self.assertIn("## Review notes from the feature list", body)
        self.assertIn("- [low] note 1\n- [low] note 2\n- [low] note 3", body)
        self.assertNotIn("more in work/list-review", body)

    def test_pr_text_cuts_the_list_notes_at_15(self):
        self.put_notes(20)
        body = self.text()
        self.assertIn("- [low] note 15", body)
        self.assertNotIn("note 16", body)
        self.assertIn("- and 5 more in work/list-review/open-notes.md", body)

    def test_pr_text_puts_list_notes_before_the_leftover_items(self):
        self.put_notes(1)
        run_ = chopchop_auto.open_run(self.ws, type("A", (), {"feature": "1"})())
        run_.state["tasks"]["T01"].update(state="committed", commit="abc1234", note="", left=["leftover thing"])
        run_.state["tasks"]["T02"].update(state="committed", commit="abc1234", note="")
        body = chopchop_auto.pr_text(run_, "app", ["T01", "T02"])[1]
        self.assertLess(body.index("Review notes from the feature list"), body.index("Left for a person"))

    def test_pr_text_names_the_pr_to_merge_first(self):
        design = self.root / "design2.md"
        design.write_text("# Design\n")
        run(chopchop_tasks.main, self.ws, "--new", str(design), "--name", "earlier")
        earlier = features.resolve(self.ws, "2")
        (earlier.path / "work").mkdir(exist_ok=True)
        (earlier.path / "work" / "auto.json").write_text(json.dumps(
            {"repos": {"app": {"build_branch": "feature/001/build", "pr": "https://github.com/o/r/pull/7"}}}))
        plan = self.feature.path / "tasks" / "plan.md"
        meta = features.read_front_matter(plan)
        meta["stacked_on"] = {"app": "feature/001/build"}
        plan.write_text(features.render_front_matter(meta) + "# Plan\n")
        body = self.text()
        self.assertIn("- Merge after https://github.com/o/r/pull/7: this branch starts from feature/001/build, the earlier "
                      "feature's build branch. The earlier PR must merge first. This PR's diff is only this feature.", body)
        meta["stacked_on"] = {"app": "feature/009/build"}
        plan.write_text(features.render_front_matter(meta) + "# Plan\n")
        self.assertIn("Merge after the PR of feature/009/build:", self.text())


if __name__ == "__main__":
    unittest.main()
