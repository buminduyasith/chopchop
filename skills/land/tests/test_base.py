"""Land step 4: the base moved and conflicts, and someone else pushed to the PR branch."""

import unittest

from helpers import BASE, HEAD, Base, check, git


class BaseMovedTest(Base):
    def other_clone(self, name="other"):
        path = self.root / name
        git(self.root, "clone", "-q", str(self.root / "app.git"), str(path))
        git(path, "config", "user.name", "lee")
        git(path, "config", "user.email", "lee@acme.test")
        return path

    def test_a_conflict_with_the_base_is_merged_fixed_and_pushed(self):
        other = self.other_clone()
        git(other, "checkout", "-q", BASE)
        (other / "src" / "refund.py").write_text("def refund(amount):\n    return amount\n")
        git(other, "commit", "-q", "-am", "refund takes an amount")
        git(other, "push", "-q", "origin", BASE)
        before = git(self.root / "app.git", "rev-parse", HEAD)
        self.set_pr(draft=False, checks=[check("build")], mergeable="CONFLICTING", merge_state="DIRTY")
        out = self.run_land("--start", "1")
        self.assertIn("conflicts with dev", out)
        self.assertTrue(self.pr()["behind_base"])
        self.assertIn("Next:     --merge-base app", out)
        out = self.run_land("--merge-base", "app")
        self.assertIn("Conflict: src/refund.py", out)
        self.assertIn("--merge-done app", out)
        self.assertTrue(self.pr()["merging"])
        self.assertEqual(self.land()["next"]["cmd"], "--merge-done app")
        # marks still in the file: refused
        self.run_land("--merge-done", "app", code=2)
        # the builder keeps both sides
        (self.repo / "src" / "refund.py").write_text("def refund(amount, reason):\n    return amount, reason\n")
        out = self.run_land("--merge-done", "app")
        self.assertIn("Pushed.", out)
        after = git(self.root / "app.git", "rev-parse", HEAD)
        parents = git(self.root / "app.git", "rev-list", "--parents", "-n", "1", after).split()[1:]
        self.assertIn(before, parents)  # a merge on top of the old head: never forced
        self.assertFalse(self.pr()["merging"])
        self.set_pr(draft=False, checks=[check("build", run=300)])
        self.run_land("--refresh")
        self.assertFalse(self.pr()["behind_base"])

    def test_a_clean_base_merge_when_the_branch_must_be_up_to_date(self):
        other = self.other_clone()
        git(other, "checkout", "-q", BASE)
        (other / "README.md").write_text("app, newer\n")
        git(other, "commit", "-q", "-am", "readme")
        git(other, "push", "-q", "origin", BASE)
        self.set_pr(draft=False, checks=[check("build")], merge_state="BEHIND")
        out = self.run_land("--start", "1")
        self.assertIn("Next:     --merge-base app", out)
        out = self.run_land("--merge-base", "app")
        self.assertIn("Merged:", out)
        self.assertEqual(git(self.root / "app.git", "show", "%s:README.md" % HEAD), "app, newer")

    def test_someone_else_pushed_and_it_is_pulled_in_first(self):
        other = self.other_clone()
        git(other, "checkout", "-q", HEAD)
        (other / "docs.md").write_text("notes\n")
        git(other, "add", ".")
        git(other, "commit", "-q", "-m", "docs from lee")
        git(other, "push", "-q", "origin", HEAD)
        self.set_pr(draft=False, checks=[check("build")])
        out = self.run_land("--start", "1")
        self.assertIn("commit(s) from someone else", out)
        self.assertIn("lee: docs from lee", self.pr()["foreign"][0])
        self.assertIn("Next:     --sync app", out)
        # a push now would be refused, and chopchop never forces it
        (self.repo / "src" / "x.py").write_text("x = 1\n")
        out = self.run_land("--sync", "app", code=2)
        self.assertIn("changes nobody committed", out)
        (self.repo / "src" / "x.py").unlink()
        out = self.run_land("--sync", "app")
        self.assertIn("Pulled:", out)
        self.assertTrue((self.repo / "docs.md").is_file())
        self.assertEqual(self.pr()["foreign"], [])

    def test_a_refused_push_says_sync_first(self):
        self.set_pr(checks=[check("build", "FAILURE", run=101)])
        self.run_land("--start", "1")
        self.run_land("--fix-check", "app#12", "build")
        other = self.other_clone()
        git(other, "checkout", "-q", HEAD)
        (other / "docs.md").write_text("notes\n")
        git(other, "add", ".")
        git(other, "commit", "-q", "-m", "docs from lee")
        git(other, "push", "-q", "origin", HEAD)
        (self.repo / "src" / "refund.py").write_text("def refund(reason):\n    assert reason\n    return reason\n")
        import json
        with open(self.pr()["checks"][0]["answer"], "w") as fh:
            json.dump({"cause": "Empty reason.", "kind": "code"}, fh)
        out = self.run_land("--check-done", "app#12", "build", code=2)
        self.assertIn("--sync app", out)
        self.assertIn("never force-pushes", out)


if __name__ == "__main__":
    unittest.main()
