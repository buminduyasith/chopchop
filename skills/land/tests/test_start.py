"""Land step 1: find the PRs, write land.json and land.md, catch up after a gap, watch."""

import json
import unittest

from helpers import BASE, HEAD, URL, Base, check, cl, inline


class StartTest(Base):
    def test_start_reads_the_pr_from_auto_json(self):
        out = self.run_land("--start", "1")
        land = self.land()
        self.assertEqual(land["version"], 1)
        self.assertEqual([p["id"] for p in land["prs"]], ["app#12"])
        p = land["prs"][0]
        self.assertEqual((p["state"], p["branch"], p["into"], p["order"]), ("draft", HEAD, BASE, 1))
        self.assertIn("PRs:      app#12", out)
        self.assertIn("Next:", out)
        self.assertTrue((self.fpath / "land.md").is_file())
        self.assertIn("app#12", (self.fpath / "land.md").read_text())
        self.assertTrue(any(e["kind"] == "land" for e in self.events()))

    def test_start_finds_the_pr_by_branch_when_nothing_wrote_it_down(self):
        self.write_auto(None)
        self.world["lists"][HEAD] = [{"number": 12, "url": URL, "state": "OPEN", "isDraft": True,
                                      "headRefName": HEAD, "baseRefName": BASE}]
        self.save_world()
        self.run_land("--start", "1")
        self.assertEqual(self.pr()["url"], URL)
        self.assertTrue(any(c[:2] == ["pr", "list"] for c in self.calls()))

    def test_no_pr_yet_is_opening(self):
        self.write_auto(None)
        out = self.run_land("--start", "1")
        self.assertEqual(self.land()["state"], "opening")
        self.assertIn("No PR is open yet", out)

    def test_checks_running_waits(self):
        self.set_pr(checks=[check("build", status="IN_PROGRESS")])
        self.run_land("--start", "1")
        land = self.land()
        self.assertEqual((land["state"], land["waiting_on"]), ("waiting", "reviewers"))
        self.assertEqual(land["prs"][0]["checks"][0]["state"], "running")

    def test_catch_up_after_a_gap(self):
        self.set_pr(checks=[check("build", status="IN_PROGRESS")])
        self.run_land("--start", "1")
        # the chat was closed: a check finished and a reviewer wrote a comment
        self.set_pr(checks=[check("build")], threads=[inline(2001, "asha", "Reason can be empty.")])
        out = self.run_land("--start", "1")
        self.assertIn("Caught up since", out)
        self.assertIn("check build passed", out)
        self.assertIn("app#12:r2001: new comment from asha", out)
        self.assertEqual(self.land()["comments"][0]["state"], "new")

    def test_watch_quiet_then_merged(self):
        self.set_pr(checks=[check("build", status="IN_PROGRESS")])
        self.run_land("--start", "1")
        out = self.run_land("--watch", "1", "--every", "0.05", "--for", "0.1", code=3)
        self.assertIn("Quiet:", out)
        self.set_pr(state="MERGED", checks=[check("build")])
        out = self.run_land("--watch", "1", "--every", "0.05", "--for", "0.1", code=2)
        self.assertEqual(self.land()["state"], "merged")
        self.assertFalse(self.land()["watch"]["on"])

    def test_watch_returns_when_a_check_finishes(self):
        self.set_pr(checks=[check("build", status="IN_PROGRESS")])
        self.run_land("--start", "1")
        self.set_pr(checks=[check("build", "FAILURE", run=101)])
        out = self.run_land("--watch", "1", "--every", "0.05", "--for", "5", code=0)
        self.assertIn("check build failed", out)
        self.assertIn("Next:     --fix-check app#12 build", out)

    def test_watch_ends_at_once_when_only_people_can_move(self):
        # trial 1: a watch held the turn open for 30 minutes while it waited for reviewers
        self.set_pr(draft=False, checks=[check("build")], decision="REVIEW_REQUIRED", merge_state="blocked")
        self.run_land("--start", "1")
        out = self.run_land("--watch", "1", "--every", "5", "--for", "60", code=4)
        self.assertIn("Waiting:  on the reviewers.", out)
        self.assertIn("/chopchop:factory picks it up again", out)
        self.assertNotIn("Next:     --watch", out)
        # ready to merge: a person merges, chopchop does not wait for it
        self.set_pr(draft=False, checks=[check("build")], decision="APPROVED", merge_state="clean")
        self.run_land("--refresh", "1")
        out = self.run_land("--watch", "1", "--every", "5", "--for", "60", code=4)
        self.assertIn("Waiting:  on a person to merge.", out)

    def test_watch_holds_only_while_checks_run(self):
        self.set_pr(draft=False, checks=[check("build", status="IN_PROGRESS")])
        out = self.run_land("--start", "1")
        self.assertIn("Next:     --watch", out)
        self.assertIn("check build", out)
        out = self.run_land("--watch", "1", "--every", "0.05", "--for", "0.1", code=3)
        self.assertIn("check build still runs", out)
        self.assertIn("/chopchop:factory picks it up again", out)
        self.assertNotIn("1800", cl.__doc__ or "")

    def test_gh_failing_three_times_stops_watch(self):
        self.run_land("--start", "1")
        (self.gh_home / "fail").write_text("")
        self.run_land("--watch", "1", "--every", "0.05", "--for", "5", code=1)

    def test_status_says_the_next_move(self):
        self.run_land("--start", "1")
        out = self.run_land("--status")
        self.assertIn("State:", out)
        self.assertIn("Next:", out)
        data = json.loads(self.run_land("--status", "--json"))
        self.assertEqual(data["land"]["prs"][0]["id"], "app#12")



class FeatureRefTest(Base):
    """Every land command takes the feature like the other scripts: a number after it, or --feature."""

    def test_a_number_after_the_command_or_feature(self):
        self.set_pr(draft=False, checks=[check("build")], threads=[inline(2001, "asha", "Reason can be empty.")])
        self.run_land("--start", "1")
        self.assertIn("chopchop:triager", self.run_land("--pack", "1"))
        self.assertIn("chopchop:triager", self.run_land("--pack", "--feature", "1"))
        self.assertIn("Two features named", self.run_land("--pack", "1", "--feature", "2", code=2))
        self.assertIn("No feature", self.run_land("--pack", "9", code=2))

    def test_a_pr_id_names_its_feature(self):
        other = self.ws / "features" / "002-PAY-200-other"
        other.mkdir(parents=True)
        (other / "requirement.md").write_text("# Other\n")
        (other / "work").mkdir()
        (other / "work" / "land.json").write_text(json.dumps({"version": 1, "prs": [], "comments": []}))
        self.set_pr(draft=True, checks=[check("build")])
        self.run_land("--start", "1")
        self.run_land("--ready", "app#12")              # no feature given: the PR names it
        self.assertEqual(self.pr()["state"], "open")


if __name__ == "__main__":
    unittest.main()
