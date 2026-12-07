"""Land step 2: CI checks. Draft to ready, a failing check fixed and pushed, the tries limit, a flaky check."""

import json
import os
import unittest

from helpers import HEAD, Base, check, git


class ChecksTest(Base):
    def answer(self, cause, kind="code", subject="fix: refuse an empty reason"):
        c = self.pr()["checks"][0]
        with open(c["answer"], "w") as fh:
            json.dump({"cause": cause, "kind": kind, "subject": subject}, fh)

    def remote_head(self):
        return git(self.root / "app.git", "rev-parse", "--short", HEAD)

    def test_draft_becomes_ready_when_every_check_passes(self):
        self.set_pr(draft=True, checks=[check("build"), check("lint", run=200)])
        out = self.run_land("--start", "1")
        self.assertIn("Next:     --ready app#12", out)
        out = self.run_land("--ready", "app#12")
        self.assertIn("marked ready", out)
        self.assertIn(["pr", "ready", "https://github.com/acme/app/pull/12"], self.calls())
        self.assertEqual(self.pr()["state"], "open")
        self.assertFalse(self.load_world()["prs"]["acme/app#12"]["view"]["isDraft"])

    def test_a_red_run_counts_when_a_green_run_has_the_same_name(self):
        # the workflow runs on push (green) and on pull_request (red): the PR must read red, in either order
        for order in ((check("changelog", run=300), check("changelog", "FAILURE", run=301)),
                      (check("changelog", "FAILURE", run=301), check("changelog", run=300))):
            land_json = self.fpath / "work" / "land.json"
            if land_json.exists():
                land_json.unlink()
            self.world["logs"]["301"] = "src/humanize/ changed but CHANGES.md has no new entry."
            self.set_pr(draft=True, checks=list(order) + [check("test", run=302)])
            out = self.run_land("--start", "1")
            c = {x["name"]: x for x in self.pr()["checks"]}["changelog"]
            self.assertEqual(c["state"], "fail")
            self.assertEqual(c["fails"], 1)  # counted for the numbers (issue 15)
            self.assertIn("/runs/301/", c["url"])
            self.assertIn("--fix-check app#12 changelog", out)
            self.assertNotIn("--ready", out)
            self.run_land("--ready", "app#12", code=2)
            self.run_land("--fix-check", "app#12", "changelog")
            self.assertIn(["run", "view", "301", "--log-failed", "--job", "1", "--repo", "acme/app"], self.calls())

    def test_the_proof_part_is_written_again_after_a_fix(self):
        # trial 1 round 2, issue 26: "Not proved" still listed what land had fixed
        from chopchoplib import proof
        data = {"state": "done", "tests": {"new": 1, "total": 3, "failed": 0}, "tests_ran": True,
                "rules": {"checked": 4, "broken": 0}, "spec_match": None,
                "not_proved": ["CHANGES.md has no entry with the PR number yet."]}
        data["pr_section"] = proof.section(data)
        proof.save(self.fpath, data)
        self.world["prs"]["acme/app#12"]["body"] = "Refund.\n\n" + data["pr_section"] + "\n### Review ideas\n\n- none\n"
        self.world["logs"]["101"] = "src changed but CHANGES.md has no new entry."
        self.set_pr(checks=[check("changelog", "FAILURE", run=101)])
        self.run_land("--start", "1")
        self.run_land("--fix-check", "app#12", "changelog")
        (self.repo / "CHANGES.md").write_text("- Refund reason (#12).\n")
        self.answer("CHANGES.md had no line with the PR number.", subject="docs: add the changelog line")
        self.run_land("--check-done", "app#12", "changelog")
        sha = self.remote_head()
        body = self.load_world()["prs"]["acme/app#12"]["body"]
        self.assertIn("- Not proved when the PR opened:", body)
        self.assertIn("- Fixed while landing:\n  - %s on app#12: check changelog: CHANGES.md had no line" % sha, body)
        self.assertEqual(body.count("### Proof"), 1)
        self.assertIn("### Review ideas", body)              # the rest of the text stays
        self.assertEqual(proof.load(self.fpath)["landed"][0]["commit"], sha)

    def test_no_ready_until_the_checks_of_the_new_head_are_in(self):
        # trial 2, row 3: "Ready to merge" was said before the checks of the pushed commit were fetched
        self.set_pr(draft=False, checks=[check("docstrings", run=101), check("test", run=102)],
                    decision="APPROVED", merge_state="clean")
        self.run_land("--start", "1")
        self.assertEqual(self.land()["state"], "ready")
        # a review fix is pushed: the green checks were the old head's
        self.run_land("--fix-request", "app#12", "--text", "Use BadParameter.")
        self.run_land("--fix-group", "G1")
        (self.repo / "src" / "refund.py").write_text('def refund(reason):\n    return reason or None\n')
        out = self.run_land("--commit-group", "G1", "--message", "fix: use BadParameter")
        self.assertNotIn("Ready to merge", out)
        land = self.land()
        self.assertNotEqual(land["state"], "ready")
        self.assertIn("not in yet", land["text"])
        # gh still shows the old head's checks: the head did not change on GitHub yet, so not ready either
        self.run_land("--refresh", "1")
        self.assertNotEqual(self.land()["state"], "ready")
        # the new head is in, every check of it completed and green: now it is ready
        world = self.load_world()
        world["prs"]["acme/app#12"]["view"]["headRefOid"] = git(self.repo, "rev-parse", "HEAD")
        world["prs"]["acme/app#12"]["view"]["statusCheckRollup"] = [check("docstrings", "FAILURE", run=103),
                                                                    check("test", run=104)]
        self.world = world
        self.save_world()
        self.run_land("--refresh", "1")
        self.assertNotEqual(self.land()["state"], "ready")          # the new head's check is red
        world["prs"]["acme/app#12"]["view"]["statusCheckRollup"] = [check("docstrings", run=105), check("test", run=104)]
        self.world = world
        self.save_world()
        self.run_land("--refresh", "1")
        self.assertEqual(self.land()["state"], "ready")

    def test_a_running_run_waits_even_when_another_run_passed(self):
        self.set_pr(draft=True, checks=[check("test", run=400), check("test", run=401, status="IN_PROGRESS")])
        self.run_land("--start", "1")
        self.assertEqual(self.pr()["checks"][0]["state"], "running")

    def test_ready_refuses_a_red_draft(self):
        self.set_pr(draft=True, checks=[check("build", "FAILURE")])
        self.run_land("--start", "1")
        out = self.run_land("--ready", "app#12", code=2)
        self.assertIn("not green", out)

    def test_a_failing_check_is_fixed_and_pushed(self):
        self.world["logs"]["101"] = "FAIL test_refuses_empty_reason\nAssertionError: '' was taken"
        self.set_pr(checks=[check("build", "FAILURE", run=101)])
        self.run_land("--start", "1")
        out = self.run_land("--fix-check", "app#12", "build")
        c = self.pr()["checks"][0]
        self.assertEqual(c["tries"], 1)
        with open(c["brief"]) as fh:
            brief = fh.read()
        self.assertIn("The cause first", brief)
        self.assertIn("test_refuses_empty_reason", brief)
        # trial 1, issue 21: work that needs the PR (a changelog line with its number) gets the number
        self.assertIn("This PR is #12 (https://github.com/acme/app/pull/12)", brief)
        self.assertIn(["run", "view", "101", "--log-failed", "--job", "1", "--repo", "acme/app"], self.calls())
        self.assertIn("--check-done app#12 build", out)
        # the builder fixed the code and wrote its answer
        (self.repo / "src" / "refund.py").write_text("def refund(reason):\n    assert reason\n    return reason\n")
        self.answer("The refund took an empty reason.")
        out = self.run_land("--check-done", "app#12", "build")
        c = self.pr()["checks"][0]
        self.assertEqual(c["state"], "running")
        self.assertEqual(c["cause"], "The refund took an empty reason.")
        self.assertEqual(c["commit"], self.remote_head())
        self.assertIn("fix: refuse an empty reason", git(self.repo, "log", "-1", "--format=%s"))
        self.assertIn("Pushed:", out)
        kinds = [e["kind"] for e in self.events()]
        self.assertIn("commit", kinds)
        self.assertIn("push", kinds)
        # the new run passes: it is a plain pass, not flaky
        self.set_pr(checks=[check("build", run=102)])
        self.run_land("--refresh")
        self.assertEqual(self.pr()["checks"][0]["state"], "pass")

    def test_local_checks_must_pass_before_a_push(self):
        self.set_pr(checks=[check("build", "FAILURE", run=101)])
        self.run_land("--start", "1")
        self.run_land("--fix-check", "app#12", "build")
        (self.repo / "src" / "refund.py").write_text("def refund(reason):\n    return reason or None\n")
        self.answer("A null reason.")
        before = self.remote_head()
        os.environ["LAND_FAIL"] = "1"
        out = self.run_land("--check-done", "app#12", "build", code=2)
        self.assertIn("Local check test", out)
        self.assertEqual(self.remote_head(), before)

    def test_the_tries_limit_stops_and_tells_the_user(self):
        self.set_pr(checks=[check("build", "FAILURE", run=101)])
        self.run_land("--start", "1")
        for n in range(3):
            self.run_land("--fix-check", "app#12", "build")
            (self.repo / "src" / "refund.py").write_text("def refund(reason):\n    return reason  # try %d\n" % n)
            self.answer("A missing import.", subject="fix: try %d" % n)
            self.run_land("--check-done", "app#12", "build")
            self.set_pr(checks=[check("build", "FAILURE", run=110 + n)])
            self.run_land("--refresh")
        land = self.land()
        self.assertEqual((land["state"], land["waiting_on"]), ("stopped", "you"))
        self.assertIn("failed after 3 tries", land["text"])
        self.assertIn("A missing import.", land["text"])
        out = self.run_land("--fix-check", "app#12", "build")
        self.assertIn("Stopped:", out)
        self.assertTrue(self.pr()["checks"][0]["stopped"])

    def test_a_flaky_check_runs_one_more_time_and_is_noted(self):
        self.set_pr(checks=[check("build", "FAILURE", run=101)])
        self.run_land("--start", "1")
        self.run_land("--fix-check", "app#12", "build")
        self.answer("The runner lost its network.", kind="flaky")
        out = self.run_land("--check-done", "app#12", "build")
        self.assertIn("runs one more time", out)
        self.assertIn(["run", "rerun", "101", "--failed", "--repo", "acme/app"], self.calls())
        self.set_pr(checks=[check("build", run=101, job=2)])
        self.run_land("--refresh")
        self.assertEqual(self.pr()["checks"][0]["state"], "flaky")
        body = self.load_world()["prs"]["acme/app#12"]["body"]
        self.assertIn("Refund.", body)
        self.assertIn("`build` failed once with no code cause and passed when run again.", body)

    def test_a_second_failure_with_no_code_cause_stops(self):
        self.set_pr(checks=[check("build", "FAILURE", run=101)])
        self.run_land("--start", "1")
        self.run_land("--fix-check", "app#12", "build")
        self.answer("Timeout.", kind="infra")
        self.run_land("--check-done", "app#12", "build")
        self.set_pr(checks=[check("build", "FAILURE", run=101, job=3)])
        self.run_land("--refresh")
        self.run_land("--fix-check", "app#12", "build")
        self.answer("Timeout again.", kind="infra")
        out = self.run_land("--check-done", "app#12", "build")
        self.assertIn("Stopped:", out)
        self.assertEqual(self.land()["state"], "stopped")

    def test_fix_checks_off_leaves_it_to_the_user(self):
        cfg = (self.ws / "chopchop.yaml").read_text() + "land:\n  fix_checks: false\n"
        (self.ws / "chopchop.yaml").write_text(cfg)
        self.set_pr(checks=[check("build", "FAILURE", run=101)])
        self.run_land("--start", "1")
        self.assertEqual(self.land()["waiting_on"], "you")
        self.assertIn("fix_checks is off", self.land()["text"])


if __name__ == "__main__":
    unittest.main()
