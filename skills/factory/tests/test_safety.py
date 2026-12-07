"""Safety rules the scripts enforce, not only the skill text.

Never merge or close a PR, never force-push, never push the base branch, never read or print a
token. Replies are posted only as land.replies allows, and a decline on a security, money or data
comment is never posted by itself (the land tests run those flows; here the rule is checked where it
lives)."""

import importlib.util
import json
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


def land_helpers():
    """The land skill's own test helpers (fake gh, a repo with a bare remote, a v2 feature)."""
    spec = importlib.util.spec_from_file_location("land_test_helpers", SKILLS / "land" / "tests" / "helpers.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


LAND = land_helpers()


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


class RepoNamedTest(unittest.TestCase):
    """Every gh call that lists or opens a PR names the repo of the origin remote (trial 1, issue 9)."""

    def test_no_pr_list_or_create_without_repo(self):
        call = re.compile(r'"pr",\s*"(create|list)"[^\n]*')
        hits = ["%s: %s" % (p.relative_to(SKILLS), m.group(0)) for p, t in scripts() for m in call.finditer(t)
                if "--repo" not in m.group(0)]
        self.assertEqual(hits, [])

    def test_no_script_uses_gh_pr_edit(self):
        # trial 2, row 4: gh pr edit fails with "Projects (classic) is being deprecated"
        hits = ["%s" % p.relative_to(SKILLS) for p, t in scripts() if re.search(r'"pr",\s*"edit"', t)]
        self.assertEqual(hits, [])

    def test_the_slug_comes_from_origin_as_written(self):
        self.assertEqual(gitops.slug_of_url("git@github.com:acme/api.git"), "acme/api")
        self.assertEqual(gitops.slug_of_url("https://github.com/acme/api"), "acme/api")
        self.assertEqual(gitops.slug_of_url("https://ghe.corp.example/acme/api.git"), "ghe.corp.example/acme/api")
        self.assertIsNone(gitops.slug_of_url("/tmp/api.git"))
        with tempfile.TemporaryDirectory() as tmp:
            git(tmp, "init", "-q")
            self.assertIsNone(gitops.origin_slug(tmp))
            git(tmp, "remote", "add", "upstream", "https://github.com/public/api.git")
            git(tmp, "remote", "add", "origin", "https://github.com/acme/api.git")
            git(tmp, "config", "url./nowhere/api.git.insteadOf", "https://github.com/acme/api.git")
            self.assertEqual(gitops.origin_slug(tmp), "acme/api")

    def test_no_origin_slug_opens_no_pr(self):
        with tempfile.TemporaryDirectory() as tmp:
            git(tmp, "init", "-q")
            git(tmp, "remote", "add", "origin", "/tmp/somewhere.git")
            res = gitops.open_pr(tmp, "feature/X-1-a", "main", "t", Path(tmp) / "b.md")
            self.assertIn(res["status"], ("failed", "no_gh"))
            self.assertIsNone(res["url"])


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

    def test_push_refused_names_the_reason(self):
        self.assertIsNone(gitops.push_refused("feature/X-1-a", "dev"))
        self.assertIn("base branch", gitops.push_refused("Release/2", "release/2"))
        for name in ("", None, "main", "dev", "hotfix"):
            self.assertIsNotNone(gitops.push_refused(name, "release/2"), name)

    def test_land_never_pushes_its_base_branch(self):
        class Cfg:
            def land(self):
                return {"pr_into": "release/2"}

        class Ctx:
            cfg = Cfg()
            logged = []

            def log(self, *a, **k):
                self.logged.append(a)

        before = git(self.repo, "ls-remote", "--heads", "origin")
        for p in ({"branch": "release/2", "into": "release/2", "repo": "r", "id": "r#1"},
                  {"branch": "release/2", "into": None, "repo": "r", "id": "r#1"},
                  {"branch": "main", "into": "release/2", "repo": "r", "id": "r#1"}):
            with self.assertRaises(LAND.cl.UsageError) as e:
                LAND.cl.push(Ctx(), p, self.repo)
            self.assertIn("never", str(e.exception))
        self.assertEqual(Ctx.logged, [])
        self.assertEqual(git(self.repo, "ls-remote", "--heads", "origin"), before)


class LandRulesTest(unittest.TestCase):
    def test_reply_rules_live_in_the_script(self):
        from landlib import replies
        self.assertEqual(replies.risk_of("This leaks the card token in the log."), "security")
        self.assertIsNotNone(replies.risk_of("The refund amount can go negative."))
        self.assertIsNotNone(replies.risk_of("This migration drops the old column."))
        text = (SKILLS / "land" / "scripts" / "landlib" / "replies.py").read_text(encoding="utf-8")
        self.assertIn("decline", text)

    def test_git_and_gh_errors_never_show_a_token(self):
        self.assertEqual(gitops.scrub("fatal: https://x-access-token:ghs_abcdefghijkl@github.com/a/b.git"),
                         "fatal: https://[hidden]@github.com/a/b.git")
        self.assertNotIn("ghp_ABCDEFGHIJKL", gitops.scrub("bad token ghp_ABCDEFGHIJKL"))
        self.assertEqual(gitops.scrub("https://github.com/a/b/pull/1"), "https://github.com/a/b/pull/1")
        with tempfile.TemporaryDirectory() as tmp:
            git(tmp, "init", "-q")
            code, _, err = gitops.git(tmp, "rev-parse", "ghp_ABCDEFGHIJKLMNOP")  # git echoes the bad name
            self.assertNotEqual(code, 0)
            self.assertIn("[hidden]", err)
            self.assertNotIn("ghp_ABCDEFGHIJKLMNOP", err)

    def test_tokens_are_scrubbed_from_gh_output(self):
        from landlib import gh
        out = gh.scrub("error: ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 is bad")
        self.assertNotIn("ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789", out)


class PostGuardTest(LAND.Base):
    """Even when a decline on a security, money or data comment reached reply_ready (a hand-edited
    land.json, or a body that changed), --post with land.replies all does not post it."""

    def test_a_risky_decline_is_never_posted_by_itself(self):
        decline = "Not changing this. src/refund.py:2 already returns the reason as given, and spec.md R2 allows it."
        cfg = self.ws / "chopchop.yaml"
        plain_cfg = cfg.read_text()
        cfg.write_text(plain_cfg + "land:\n  replies: ask\n")   # held at triage, so it can reach reply_ready
        self.set_pr(draft=False, checks=[LAND.check("build")], threads=[LAND.inline(2001, "asha", "This name is odd.")])
        self.run_land("--start", "1")
        self.run_land("--pack")
        triage = self.root / "triage.json"
        triage.write_text(json.dumps({"mode": "land", "groups": [], "items": {"app#12:r2001": {
            "verdict": "decline", "why": "Read the code.", "reply": decline, "group": None, "risk": None,
            "changes_design": False, "follow_up": None,
            "facts": [{"kind": "code", "ref": "app/src/refund.py:2", "says": "It is returned as given."}]}}}))
        self.run_land("--triage", str(triage))
        land_json = self.fpath / "work" / "land.json"
        land = json.loads(land_json.read_text())
        c = land["comments"][0]
        self.assertEqual(c["state"], "reply_ready")
        c["body"] = "This writes the card token to the log."
        land_json.write_text(json.dumps(land))
        cfg.write_text(plain_cfg + "land:\n  replies: all\n")
        self.run_land("--post")
        self.assertEqual(self.posts(), [])
        c = self.land()["comments"][0]
        self.assertEqual((c["state"], c["suggested"]), ("to_you", "decline"))
        self.assertIn("never declines", c["why"])


class HiddenSkillTest(unittest.TestCase):
    """Trial 2, row 11: after a merge the user was told to run /chopchop:learn, a hidden skill."""

    def test_no_line_names_a_hidden_skill_to_type(self):
        hidden = sorted(p.parent.name for p in SKILLS.glob("*/SKILL.md")
                        if "user-invocable: false" in p.read_text(encoding="utf-8"))
        self.assertIn("learn", hidden)
        rx = re.compile(r"(?<!<!-- )/chopchop:(%s)\b" % "|".join(hidden))
        files = [p for p, _ in scripts()] + list(SKILLS.glob("*/SKILL.md")) + list((SKILLS.parent / "agents").glob("*.md"))
        files += list(SKILLS.glob("dashboard/assets/*.html"))
        hits = ["%s: %s" % (p.relative_to(SKILLS.parent), m.group(0)) for p in files
                for m in rx.finditer(p.read_text(encoding="utf-8"))]
        self.assertEqual(hits, [])


class SkillTextTest(unittest.TestCase):
    """The rules stay written where the agents read them."""

    def text(self, rel):
        return (SKILLS.parent / rel).read_text(encoding="utf-8").lower()

    def test_conductors_say_the_never_rules(self):
        for rel in ("skills/factory/SKILL.md", "skills/land/SKILL.md", "skills/comments/SKILL.md"):
            t = " ".join(self.text(rel).split())
            for words in ("force-push", "base branch", "token"):
                self.assertIn(words, t, "%s does not say never %s" % (rel, words))
            self.assertRegex(t, r"never (merge|open, merge)", rel)

    def test_the_chat_never_writes_code_or_changes_the_users_setup(self):
        # trial 1: the chat pushed a CHANGES fix by hand and ran gh repo set-default in the user's repo
        for rel in ("skills/factory/SKILL.md", "skills/land/SKILL.md"):
            t = " ".join(self.text(rel).split())
            self.assertIn("never write, commit or push", t, rel)
        t = " ".join(self.text("skills/factory/SKILL.md").split())
        self.assertIn("gh repo set-default", t)
        self.assertIn("only your last message", t)

    def test_builder_never_pushes_merges_or_reads_a_token(self):
        t = " ".join(self.text("agents/builder.md").split())
        never = t.split("## never", 1)[1]
        for words in ("push", "merge", "token", "gh"):
            self.assertIn(words, never)

    def test_document_reviewers_are_read_only(self):
        # trial 2, row 9: a spec reviewer copied the repo to a scratch folder and ran its tests
        t = " ".join(self.text("agents/reviewer.md").split())
        self.assertIn("never copy a repo", t)
        self.assertIn("never run a test suite", t)
        for rel in ("skills/spec/SKILL.md", "skills/design/SKILL.md"):
            self.assertIn("never copy a repo anywhere", " ".join(self.text(rel).split()), rel)

    def test_no_pronoun_is_guessed_from_a_name(self):
        # trial 2, row 12: lessons/log.md said "himself" about the user
        for rel in ("agents/retro.md", "skills/lessons/SKILL.md"):
            self.assertIn("never guess a person's pronoun from a name", " ".join(self.text(rel).split()), rel)

    def test_triager_posts_nothing(self):
        t = " ".join(self.text("agents/triager.md").split())
        self.assertIn("never post anything", t)


if __name__ == "__main__":
    unittest.main()
