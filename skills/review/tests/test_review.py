"""The review script in a plain git repo, with no chopchop workspace, and the sort rules."""

import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))

import chopchop_review  # noqa: E402  (puts the tasks scripts on the path)
from chopchoplib import plain, review  # noqa: E402


def git(path, *args):
    out = subprocess.run(["git"] + list(args), cwd=str(path), capture_output=True, text=True)
    if out.returncode != 0:
        raise AssertionError("git %s failed: %s" % (" ".join(args), out.stderr))
    return out.stdout


def run(*argv, code=0):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        got = chopchop_review.main(list(argv))
    text = out.getvalue() + err.getvalue()
    assert got == code, "exit %s, wanted %s:\n%s" % (got, code, text)
    return text


class PlainRepoTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name) / "shop"
        self.repo.mkdir()
        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "config", "user.name", "dev")
        git(self.repo, "config", "user.email", "dev@acme.test")
        (self.repo / ".gitignore").write_text("build/\n")
        (self.repo / "CLAUDE.md").write_text("Use tabs.\n")
        (self.repo / "app.py").write_text("def total(xs):\n    return sum(xs)\n")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-q", "-m", "start")

    def tearDown(self):
        self.tmp.cleanup()

    def test_pending_changes_then_sort_then_round_two(self):
        self.assertIn("Nothing to review", run("--pack", "--repo", str(self.repo), code=1))
        (self.repo / "app.py").write_text("def total(xs):\n    return sum(xs) + 1\n")
        (self.repo / "new dir").mkdir()
        (self.repo / "new dir" / "tax.py").write_text("RATE = 0.2\n")
        (self.repo / "build").mkdir()
        (self.repo / "build" / "out.txt").write_text("ignored\n")
        out = run("--pack", "--repo", str(self.repo))
        self.assertIn("(2 files,", out)
        folder = self.repo / ".git" / "chopchop-review" / "r1"
        diff = (folder / "diff.patch").read_text()
        self.assertIn("+    return sum(xs) + 1", diff)
        self.assertIn("+RATE = 0.2", diff)            # a new file is in the review
        self.assertNotIn("ignored", diff)
        pack = (folder / "pack.md").read_text()
        self.assertIn("pending changes (not committed)", pack)
        self.assertIn("CLAUDE.md", pack)
        self.assertIn("- new    `new dir/tax.py`", pack)
        self.assertNotIn("chopchop-review", git(self.repo, "status", "--porcelain"))  # kept inside .git
        self.assertEqual(plain.summary_points(pack)[:2], [
            "What: one code change to review: 2 files in shop, pending changes (not committed).", "Round: 1"])
        # where each added line sits in the new file, for a fix list that names file:line
        self.assertEqual(review.added_places(diff), [("app.py", 2, "    return sum(xs) + 1"), ("new dir/tax.py", 1, "RATE = 0.2")])

        (folder / "findings.json").write_text(json.dumps({"findings": [
            {"file": "app.py", "line": 2, "kind": "bug", "severity": "high", "what": "Adds 1 to every total",
             "fix": "Return sum(xs)."},
            {"file": "app.py", "kind": "library", "severity": "low", "group": "fix", "what": "Use numpy"},
            {"file": "new dir/tax.py", "kind": "approach", "severity": "high", "group": "stop",
             "what": "Tax must come from the tax service"},
            {"kind": "bug"}]}))
        out = run("--sort", str(folder / "findings.json"), code=1)
        self.assertIn("Fix:      1  (bug 1)", out)
        self.assertIn("Park:     1  (library 1)", out)
        self.assertIn("Stop:     1  (approach 1)", out)
        self.assertIn("finding 4 has no 'what'", out)
        self.assertTrue((folder / "sorted.json").is_file())

        run("--pack", "--repo", str(self.repo))
        pack2 = (self.repo / ".git" / "chopchop-review" / "r2" / "pack.md").read_text()
        self.assertIn("round 2", pack2)
        self.assertIn("- [library, low] app.py. Use numpy.", pack2)
        self.assertIn("- [bug, high] app.py:2. Adds 1 to every total. Fix: Return sum(xs).", pack2)

    def test_branch_against_its_base(self):
        git(self.repo, "checkout", "-q", "-b", "feature/tax")
        (self.repo / "tax.py").write_text("RATE = 0.2\n")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-q", "-m", "tax")
        out = run("--pack", "--branch", "main", "--repo", str(self.repo))
        self.assertIn("(1 files,", out)
        pack = (self.repo / ".git" / "chopchop-review" / "r1" / "pack.md").read_text()
        self.assertIn("this branch against main", pack)
        self.assertIn("- new    `tax.py`", pack)

    def test_needs_one_action(self):
        self.assertIn("Use --pack or --sort", run(code=2))


class SortRulesTest(unittest.TestCase):
    RULES = {"touches": ["src/refunds/**"], "banned_paths": ["src/legacy/**"], "banned_names": ["ProblemDetail"]}

    def test_the_guard(self):
        found = [
            {"file": "src/refunds/A.java", "kind": "bug", "what": "a"},                         # fix
            {"file": "src/orders/B.java", "kind": "naming", "what": "b"},                       # outside: park
            {"file": "src/legacy/C.java", "kind": "bug", "what": "c"},                          # do not change: park
            {"file": "src/orders/D.java", "kind": "scope", "what": "d"},                        # in the change: fix
            {"file": "src/refunds/A.java", "kind": "contract", "what": "e"},                    # direction: park
            {"file": "src/refunds/A.java", "kind": "security", "severity": "high", "group": "stop", "what": "f"},
            {"file": "src/refunds/A.java", "kind": "rule", "severity": "high", "group": "stop", "what": "g"},
        ]
        out = review.sort(found, self.RULES, changed=["src/orders/D.java"])
        self.assertEqual([i["what"] for i in out["fix"]], ["a", "d"])
        self.assertEqual([(i["what"], i["reason"]) for i in out["park"]], [
            ("b", "src/orders/B.java is outside the task's files"),
            ("c", "the task says do not change src/legacy/C.java"),
            ("e", "a different direction from the spec")])
        self.assertEqual([i["what"] for i in out["stop"]], ["f", "g"])

    def test_tool_leftovers_are_never_pending_work(self):
        # trial 1, issue 12: tox-uv leaves a .venv file in the worktree
        with tempfile.TemporaryDirectory() as tmp:
            git(tmp, "init", "-q")
            for rel in (".venv", "src/__pycache__/a.cpython-312.pyc", ".pytest_cache/v/x", "src/a.py",
                        "pkg.egg-info/PKG-INFO", "node_modules/x/index.js"):
                (Path(tmp) / rel).parent.mkdir(parents=True, exist_ok=True)
                (Path(tmp) / rel).write_text("x\n")
            self.assertEqual([x["path"] for x in review.pending(tmp)], ["src/a.py"])
            git(tmp, "add", "-f", ".venv")  # once git tracks it, a change to it is real work
            self.assertIn(".venv", [x["path"] for x in review.pending(tmp)])

    def test_banned_names_and_outside_files(self):
        diff = "+++ b/x\n+return ProblemDetail.of(422);\n-ProblemDetailOld\n+ProblemDetails x;\n"
        self.assertEqual(review.banned_uses(diff, self.RULES), ["ProblemDetail"])
        self.assertEqual(review.banned_uses("+ProblemDetails x;\n", self.RULES), [])
        self.assertEqual(review.outside(["src/refunds/A.java", "src/x.java", "ok.md"], self.RULES, ["ok.md"]),
                         ["src/x.java"])

    def test_banned_places_name_the_file_and_line_and_skip_keys_and_comments(self):
        diff = ("diff --git a/test/orderService.test.js b/test/orderService.test.js\n"
                "--- a/test/orderService.test.js\n+++ b/test/orderService.test.js\n"
                "@@ -33,3 +33,7 @@ describe('refund', () => {\n"
                "   it('decides', () => {\n"
                "-    const rows = [];\n"
                "+    // refundStatus is the old flat field\n"
                "+    for (const { refundStatus } of rows) {\n"
                "+      expect(details).toEqual({ refundStatus: 'requested' });\n"
                "+      check(refundStatus);\n"
                "+    }\n"
                "   });\n"
                "\\ No newline at end of file\n"
                "diff --git a/src/new.js b/src/new.js\n--- /dev/null\n+++ b/src/new.js\n@@ -0,0 +1,2 @@\n"
                "+/* canRefund lived in\n+   orderHelpers once */\n")
        rules = dict(self.RULES, banned_names=["refundStatus", "canRefund", "orderHelpers"])
        places = review.banned_places(diff, rules)
        self.assertEqual([(p["name"], p["file"], p["line"]) for p in places], [
            ("refundStatus", "test/orderService.test.js", 35),   # the loop variable
            ("refundStatus", "test/orderService.test.js", 37)])  # the call: not the comment, not the object key
        self.assertEqual(places[0]["text"], "for (const { refundStatus } of rows) {")
        self.assertEqual(review.banned_uses(diff, rules), ["refundStatus"])  # the block comment in new.js counts for nothing
        self.assertEqual(review.banned_places(diff, dict(rules, banned_names=[])), [])

    def test_the_pack_does_not_call_a_guess_accepted(self):
        info = {"repo": "shop", "repo_path": "/r", "mode": "pending", "base": None, "round": 1, "task": None,
                "files": [{"path": "a.py", "change": "change"}], "diff": "/r/d", "diff_lines": 3, "findings": "/r/f",
                "risks": ["Design risk: two refunds race"], "assumptions": ["Refunds are in EUR only."],
                "decided": ["It stopped on: a name. A person decided: go on."]}
        pack = review.render_pack(info)
        self.assertIn("## Risks the design already lists, do not raise\n", pack)
        self.assertIn("## Spec assumptions, do not raise as new\n", pack)
        self.assertIn("## Decided by a person, do not raise again\n", pack)
        self.assertNotIn("accepted by the lead", pack)
        plain_pack = review.render_pack(dict(info, risks=[], assumptions=[], decided=[]))
        self.assertNotIn("do not raise", plain_pack)


class WorkspaceRulesTest(unittest.TestCase):
    """A review outside a feature still gets the team's rules, the policy and the extra reviewers."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        self.repo = self.root / "shop"
        self.repo.mkdir()
        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "config", "user.name", "dev")
        git(self.repo, "config", "user.email", "dev@acme.test")
        (self.repo / "app.py").write_text("def total(xs):\n    return sum(xs)\n")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-q", "-m", "start")
        self.ws = self.root / "_chopchop"
        (self.ws / "rules").mkdir(parents=True)
        (self.ws / "chopchop.yaml").write_text(
            "project: {name: shop, base_branch: main}\nrepos:\n  shop:\n    path: %s\n"
            "review:\n  policy: [../docs/review.md]\n  reviewers:\n    money:\n      policy: ../docs/money.md\n"
            "      for: [\"**/pay/**\"]\n" % self.repo)
        (self.ws / "rules" / "all.yaml").write_text(
            "rules:\n  - for: \"**/*.py\"\n    rule: Type hints on new functions.\n"
            "  - for: \"**/pay/**\"\n    rule: Amounts are in cents.\n    level: should\n")

    def tearDown(self):
        self.tmp.cleanup()

    def test_pack_sort_and_rules(self):
        (self.repo / "pay").mkdir()
        (self.repo / "pay" / "fee.py").write_text("FEE = 0.5\n")
        out = run("--pack", "--repo", str(self.repo), "--workspace", str(self.ws))
        self.assertIn("Rules:    2 team rules match (all:R1, all:R2), 18 base checks on", out)
        self.assertIn("Extra:    money reviewer", out)
        folder = self.repo / ".git" / "chopchop-review" / "r1"
        pack = (folder / "pack.md").read_text()
        self.assertIn("- **all:R1** (must, `**/*.py`): Type hints on new functions. Files: `pay/fee.py`.", pack)
        self.assertIn("- `%s`" % (self.root / "docs" / "review.md"), pack)
        self.assertIn("**B5** No secrets in code or logs.", pack)
        extra = self.repo / ".git" / "chopchop-review" / "r1-money"
        self.assertIn("## You are the money reviewer", (extra / "pack.md").read_text())
        (folder / "findings.json").write_text(json.dumps({"findings": [
            {"file": "pay/fee.py", "line": 1, "kind": "style", "rule": "all:R1", "what": "No type hint"}]}))
        (extra / "findings.json").write_text(json.dumps({"findings": [
            {"file": "pay/fee.py", "line": 1, "kind": "bug", "rule": "all:R2", "what": "A fee in euros"}]}))
        out = run("--sort", str(folder / "findings.json"))
        self.assertIn("Fix:      1  (style 1)", out)
        self.assertIn("Note:     1  (bug 1)", out)
        self.assertIn("money-F1", out)
        out = run("--rules", "pay/x.py", "README.md", "--repo", str(self.repo), "--workspace", str(self.ws))
        self.assertIn("**all:R2** (should, `**/pay/**`): Amounts are in cents. Files: `pay/x.py`.", out)

    def test_old_guidelines_still_reach_the_pack(self):
        (self.ws / "chopchop.yaml").write_text("team: t\nbase_branch: main\nrepos:\n  shop:\n    path: shop\n")
        (self.ws / "guidelines.md").write_text("# Rules\n\n- Money is always in cents.\n")
        (self.repo / "app.py").write_text("def total(xs):\n    return sum(xs) + 0\n")
        run("--pack", "--repo", str(self.repo), "--workspace", str(self.ws))
        pack = (self.repo / ".git" / "chopchop-review" / "r1" / "pack.md").read_text()
        self.assertIn("Team guidelines for every repo", pack)
        self.assertIn("- **all:R1** (must, `**/*.py`)", pack)  # the rules folder is read for an old config too


if __name__ == "__main__":
    unittest.main()
