"""Safety rules the scripts enforce, not only the skill text.

Never merge or close a PR, never force-push, never push the base branch, never read or print a
token. Replies are posted only as land.replies allows, and a decline on a security, money or data
comment is never posted by itself (the land tests run those flows; here the rule is checked where it
lives)."""

import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILLS = HERE.parents[1]
sys.path.insert(0, str(SKILLS / "tasks" / "scripts"))
sys.path.insert(0, str(SKILLS / "land" / "scripts"))

from chopchoplib import gitops  # noqa: E402


def scripts():
    for p in sorted(SKILLS.glob("*/scripts/**/*.py")):
        if "/tests/" not in str(p):
            yield p, p.read_text(encoding="utf-8")


def git(path, *args):
    out = subprocess.run(["git"] + list(args), cwd=str(path), capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    return out.stdout.strip()


class NoDangerousCallTest(unittest.TestCase):
    def test_no_script_merges_or_closes_a_pr(self):
        bad = re.compile(r'"pr",\s*"(merge|close|reopen)"|gh pr (merge|close|reopen)|"mergePullRequest"|"closePullRequest"')
        hits = ["%s: %s" % (p.relative_to(SKILLS), m.group(0)) for p, t in scripts() for m in bad.finditer(t)]
        self.assertEqual(hits, [])

    def test_no_script_force_pushes_or_resets(self):
        bad = re.compile(r'"push"[^\n]*"(--force|-f|--force-with-lease)"|"reset",\s*"--hard"|"--force-with-lease"')
        hits = ["%s: %s" % (p.relative_to(SKILLS), m.group(0)) for p, t in scripts() for m in bad.finditer(t)]
        self.assertEqual(hits, [])

    def test_no_script_reads_a_token(self):
        bad = re.compile(r"GH_TOKEN|GITHUB_TOKEN|GH_ENTERPRISE_TOKEN|auth\", \"token|\"auth\", \"token\"")
        hits = ["%s" % p.relative_to(SKILLS) for p, t in scripts() if bad.search(t)]
        self.assertEqual(hits, [])


class PushTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name).resolve()
        git(root, "init", "--bare", "-q", "-b", "release/2", str(root / "r.git"))
        self.repo = root / "r"
        self.repo.mkdir()
        git(self.repo, "init", "-q", "-b", "release/2")
        git(self.repo, "config", "user.name", "a")
        git(self.repo, "config", "user.email", "a@a.test")
        (self.repo / "a.txt").write_text("a\n")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-q", "-m", "start")
        git(self.repo, "remote", "add", "origin", str(root / "r.git"))
        git(self.repo, "branch", "feature/X-1-a")

    def tearDown(self):
        self.tmp.cleanup()

    def test_the_base_branch_is_never_pushed_even_with_a_slash(self):
        ok, msg = gitops.push(self.repo, "release/2", base="release/2")
        self.assertFalse(ok)
        self.assertIn("base branch", msg)
        for name in ("main", "dev", "master"):
            self.assertFalse(gitops.push(self.repo, name)[0], name)
        self.assertTrue(gitops.push(self.repo, "feature/X-1-a", base="release/2")[0])


class LandRulesTest(unittest.TestCase):
    def test_reply_rules_live_in_the_script(self):
        from landlib import replies
        self.assertEqual(replies.risk_of("This leaks the card token in the log."), "security")
        self.assertIsNotNone(replies.risk_of("The refund amount can go negative."))
        self.assertIsNotNone(replies.risk_of("This migration drops the old column."))
        text = (SKILLS / "land" / "scripts" / "landlib" / "replies.py").read_text(encoding="utf-8")
        self.assertIn("decline", text)

    def test_tokens_are_scrubbed_from_gh_output(self):
        from landlib import gh
        out = gh.scrub("error: ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 is bad")
        self.assertNotIn("ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789", out)


if __name__ == "__main__":
    unittest.main()
