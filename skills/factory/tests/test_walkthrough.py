"""One feature walked end to end through the factory, the way the main chat runs it.

The test plays the main chat: it runs the REAL scripts in the order skills/factory/SKILL.md (and
the helper skills it starts) says, and it writes the files an agent would write (the triage
reports, the scope, the design, the spec, the builder's changes, the review findings, the spec
checker's result, the triager's verdicts, the retro proposals) as small fakes.

The world: a project folder with two git repos (api and web), each with a bare remote, a v2
workspace made by init with the new config shape, and a fake gh on PATH. No network.

After every step it asks the factory where the feature stands (station, who it waits for, the
next skill) and checks the user's own checkouts never moved.
"""

import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
PLUGIN = HERE.parents[2]
SKILLS = PLUGIN / "skills"
sys.path.insert(0, str(SKILLS / "tasks" / "scripts"))

from chopchoplib import features, layout  # noqa: E402

BRANCH_RE = re.compile(r"^feature/IDEA-1-")
BASE = "dev"
LONG_DASH = "—"

FAKE_GH = r'''#!%s
"""A fake gh for the walkthrough. It keeps a small world in world.json and logs every call."""
import json, os, re, sys
home = os.environ["FAKE_GH"]
argv = sys.argv[1:]
with open(os.path.join(home, "calls.jsonl"), "a") as fh:
    fh.write(json.dumps({"cwd": os.getcwd(), "argv": argv}) + "\n")
path = os.path.join(home, "world.json")
world = json.load(open(path)) if os.path.exists(path) else {"prs": {}, "logs": {}}
def save():
    json.dump(world, open(path, "w"), indent=1)
def key_of(url):
    m = re.match(r"https://github.com/([^/]+/[^/]+)/pull/(\d+)", url)
    return "%%s#%%s" %% (m.group(1), m.group(2))
def opt(name):
    return argv[argv.index(name) + 1] if name in argv else None
if argv[:2] == ["auth", "status"]:
    sys.exit(0)
if argv[:1] == ["api"] and "user" in argv:
    print(world.get("me", "chopbot"))
    sys.exit(0)
if argv[:2] == ["pr", "create"]:
    repo = os.path.basename(os.getcwd())
    n = len(world["prs"]) + 1
    url = "https://github.com/acme/%%s/pull/%%d" %% (repo, n)
    world["prs"]["acme/%%s#%%d" %% (repo, n)] = {
        "body": open(opt("--body-file")).read(), "threads": [], "reviews": [], "comments": [],
        "view": {"number": n, "url": url, "state": "OPEN", "isDraft": "--draft" in argv, "title": opt("--title"),
                 "headRefName": opt("--head"), "headRefOid": "abc", "baseRefName": opt("--base"),
                 "mergeable": "MERGEABLE", "mergeStateStatus": "BLOCKED", "reviewDecision": "REVIEW_REQUIRED",
                 "statusCheckRollup": []}}
    save()
    print(url)
    sys.exit(0)
if argv[:2] == ["pr", "list"]:
    head = opt("--head")
    hits = [p["view"] for p in world["prs"].values() if p["view"]["headRefName"] == head
            and os.path.basename(os.getcwd()) in p["view"]["url"]]
    if "--jq" in argv:
        print(hits[0]["url"] if hits else "")
    else:
        print(json.dumps(hits))
    sys.exit(0)
if argv[:2] == ["pr", "view"]:
    pr = world["prs"][key_of(argv[2])]
    if opt("--json") == "body":
        print(json.dumps({"body": pr.get("body", "")}))
    else:
        print(json.dumps(pr["view"]))
    sys.exit(0)
if argv[:2] == ["pr", "ready"]:
    world["prs"][key_of(argv[2])]["view"]["isDraft"] = False
    save()
    sys.exit(0)
if argv[:1] == ["api"] and "PATCH" in argv:
    m = re.search(r"repos/([^/]+/[^/]+)/pulls/(\d+)", " ".join(argv))
    world["prs"]["%%s#%%s" %% (m.group(1), m.group(2))]["body"] = json.load(open(argv[argv.index("--input") + 1]))["body"]
    save()
    sys.exit(0)
if argv[:2] == ["pr", "edit"]:
    world["prs"][key_of(argv[2])]["body"] = open(opt("--body-file")).read()
    save()
    sys.exit(0)
if argv[:2] == ["run", "view"]:
    print(world.get("logs", {}).get(argv[2], "no log"))
    sys.exit(0)
if argv[:2] == ["run", "rerun"]:
    sys.exit(0)
if argv[:2] == ["api", "graphql"]:
    fields = {}
    for i, a in enumerate(argv):
        if a in ("-f", "-F") and i + 1 < len(argv):
            k, _, v = argv[i + 1].partition("=")
            fields[k] = v
    op = re.search(r"query (\w+)", fields["query"]).group(1)
    pr = world["prs"]["%%s/%%s#%%s" %% (fields["owner"], fields["name"], fields["number"])]
    page = {"hasNextPage": False, "endCursor": None}
    v = pr["view"]
    if op == "Threads":
        out = {"viewer": {"login": world.get("me", "chopbot")}, "repository": {"pullRequest": {
            "title": v.get("title"), "url": v["url"], "state": v["state"], "isDraft": v.get("isDraft"),
            "reviewDecision": v.get("reviewDecision"), "headRefName": v["headRefName"], "baseRefName": v["baseRefName"],
            "author": {"login": world.get("me", "chopbot"), "__typename": "User"},
            "reviewThreads": {"pageInfo": page, "nodes": pr.get("threads", [])}}}}
    elif op == "Reviews":
        out = {"repository": {"pullRequest": {"reviews": {"pageInfo": page, "nodes": pr.get("reviews", [])}}}}
    else:
        out = {"repository": {"pullRequest": {"comments": {"pageInfo": page, "nodes": pr.get("comments", [])}}}}
    print(json.dumps({"data": out}))
    sys.exit(0)
if argv[:1] == ["api"] and "POST" in argv:
    world.setdefault("posted", []).append(argv)
    save()
    print("https://github.com/posted/%%d" %% len(world["posted"]))
    sys.exit(0)
sys.stderr.write("fake gh does not know %%s\n" %% argv)
sys.exit(1)
'''


SCOPE = """# Scope · Refund reason

## Summary

- Support can give a refund with a reason.
- Support sees the reason on the order page.

## What you get

Support can say why a refund was given.

## What you see

The order page shows the reason under the refund.

## How to use it

1. Open the order.
2. Give the refund and type the reason.
3. See the reason on the order page.

## In scope

- IDEA-1 Support gives a refund with a reason and sees it on the order page.
- GAP-1 The refund keeps its reason.

## Out of scope

None.

## Rules

- A reason has 3 to 200 letters (IDEA-1). For example: a reason of 2 letters is refused.

## What we assumed

<!-- chopchop:assumed -->
<!-- /chopchop:assumed -->

## Story by story

<!-- chopchop:verdicts -->
<!-- /chopchop:verdicts -->

## Decisions

<!-- chopchop:answers -->
<!-- /chopchop:answers -->
"""


DESIGN = """# Design · Refund reason

## 1. Summary and the ask

Support gives a refund with a reason, and the order page shows the reason.

**The ask:** approve a reason field on the refund, shown on the order page.
**Size:** 2 repos, 2 tasks in 2 waves.

## 2. High-level design

<!-- chopchop:architecture -->
<!-- /chopchop:architecture -->

## 3. Why

- The refund has no reason today. `api/src/refund.py:1@{api}`

## 4. Scope

In scope: IDEA-1, GAP-1.

Out of scope: None.

## 5. Main flow and errors

Support gives the refund with a reason, and the page shows it.

<!-- chopchop:flow -->
<!-- /chopchop:flow -->

## 6. Data changes

None.

## 7. Contract changes

| Function | Change |
| --- | --- |
| refund(order, reason) | New reason |

## 8. Key decisions

<!-- chopchop:decisions -->
<!-- /chopchop:decisions -->

## 9. Impact and rollout

- api first, then web.

## 10. Risks

None.

## 11. How we prove it

| Level | Count |
| --- | --- |
| Unit | 2 |

## 12. Questions, assumptions, approval

None.

<!-- chopchop:approval -->
<!-- /chopchop:approval -->
"""

ARCH = {"version": 2, "title": "Refund reason",
        "nodes": [{"id": "support", "name": "Support", "kind": "person", "row": 0, "col": 0},
                  {"id": "page", "name": "Order page", "kind": "ui", "repo": "web", "status": "changed", "row": 0, "col": 1},
                  {"id": "api", "name": "Refund API", "kind": "api", "repo": "api", "status": "changed", "row": 0, "col": 2}],
        "links": [{"from": "support", "to": "page", "label": "gives a refund"},
                  {"from": "page", "to": "api", "label": "refund with reason"}]}

FLOW = {"version": 2, "title": "Refund with a reason", "participants": ["support", "page", "api"],
        "messages": [
            {"n": 1, "from": "support", "to": "page", "kind": "person", "say": "types a reason",
             "line": "Support types the reason on the order page.", "stories": ["IDEA-1"],
             "failure": {"twice": "The button turns off after one click.", "caller": "Only support sees it."}},
            {"n": 2, "from": "page", "to": "api", "kind": "call", "say": "refund(order, reason)",
             "line": "The page calls the refund with the reason.", "stories": ["GAP-1"],
             "failure": {"fails": "The page says try again.", "slow": "5 s timeout.", "twice": "One refund per order.",
                         "caller": "Only support may call it."}}]}


def spec_json(api_sha, web_sha):
    return {
        "version": 1, "title": "Refund reason",
        "rules": [{"id": "R-1", "text": "A refund reason has 3 to 200 letters.", "stories": ["IDEA-1"],
                   "met": "A reason of 2 letters is refused.",
                   "examples": [{"given": "the reason 'ok'", "when": "support gives the refund",
                                 "then": "it is refused"},
                                {"given": "the reason 'late box'", "when": "support gives the refund",
                                 "then": "the refund keeps the reason"}]},
                  {"id": "R-2", "text": "The order page shows the reason.", "stories": ["GAP-1"],
                   "met": "The page shows 'late box'.",
                   "examples": [{"given": "a refund with the reason 'late box'", "when": "support opens the order",
                                 "then": "the page shows 'late box'"}]}],
        "out_of_scope": [],
        "repos": {"api": {"language": "python", "folders": [{"path": "src/", "like": "src/refund.py", "why": "one file"}],
                          "naming": [], "test_example": "test_refund_returns_the_order", "style": ["Plain functions."],
                          "forbid": [], "do_not": []},
                  "web": {"language": "python", "folders": [{"path": "src/", "like": "src/page.py", "why": "one file"}],
                          "naming": [], "test_example": "test_page_says_order", "style": ["Plain functions."],
                          "forbid": [], "do_not": []}},
        "contracts": [{"id": "C-1", "name": "refund(order, reason)", "kind": "api", "repo": "api", "lang": "python",
                       "example": "refund(1, 'late box') -> {'order': 1, 'reason': 'late box'}"}],
        "packages": [
            {"id": "P1", "repo": "api", "title": "Refund reason", "wave": 0, "size": "S",
             "goal": "A refund keeps a reason of 3 to 200 letters.", "rules": ["R-1"], "depends_on": [],
             "files": [{"path": "src/refund.py", "change": "change", "what": "the reason and its check"},
                       {"path": "tests/test_refund.py", "change": "change", "what": "the reason tests"}],
             "uses": [], "gives": ["C-1"], "makes": ["refund"],
             "copy": [{"cite": "api/src/refund.py:1-2@%s" % api_sha, "why": "The function to change.",
                       "change": "Add the reason."}],
             "reuse": [], "sketch": [{"file": "src/refund.py", "code": "def refund(order, reason):\n    ..."}],
             "run": {"command": "python3 -m unittest discover -s tests"},
             "tests": [{"name": "test_refund_keeps_the_reason", "level": "unit", "file": "tests/test_refund.py",
                        "proves": "the reason 'late box' is kept", "rules": ["R-1"],
                        "failures": ["2.fails", "2.slow", "2.twice", "2.caller"]},
                       {"name": "test_short_reason_is_refused", "level": "unit", "file": "tests/test_refund.py",
                        "proves": "the reason 'ok' is refused", "rules": ["R-1"]}]},
            {"id": "P2", "repo": "web", "title": "Show the reason", "wave": 1, "size": "S",
             "goal": "The order page shows the refund reason.", "rules": ["R-2"], "depends_on": ["P1"],
             "files": [{"path": "src/page.py", "change": "change", "what": "the reason line"},
                       {"path": "tests/test_page.py", "change": "change", "what": "the reason test"}],
             "uses": ["C-1"], "gives": [], "makes": ["page"],
             "copy": [{"cite": "web/src/page.py:1-2@%s" % web_sha, "why": "The page to change.",
                       "change": "Show the reason."}],
             "reuse": [], "sketch": [{"file": "src/page.py", "code": "def page(reason=None):\n    ..."}],
             "run": {"command": "python3 -m unittest discover -s tests"},
             "tests": [{"name": "test_page_shows_the_reason", "level": "unit", "file": "tests/test_page.py",
                        "proves": "the page shows 'late box'", "rules": ["R-2"], "failures": ["1.twice", "1.caller"]}]}],
        "journeys": [], "checks": [], "questions": [], "assumptions": []}


SPEC_PROSE = {1: "Support gives a refund with a reason.", 2: "The words this spec uses.",
              3: "The reason moves into the refund.", 5: "The refund function is the closest code.",
              8: "Each message of the main flow, and its code.", 10: "No data change.",
              12: "Only support gives refunds.", 13: "What every task agrees on.", 19: "Ship api first, then web."}


API_V1 = """def refund(order, reason):
    if len(reason) < 3 or len(reason) > 200:
        raise ValueError("A reason has 3 to 200 letters.")
    return {"order": order, "reason": reason}
"""
API_V2 = """def refund(order, reason):
    \"\"\"Give a refund for the order, with a reason of 3 to 200 letters.\"\"\"
    if len(reason) < 3 or len(reason) > 200:
        raise ValueError("A reason has 3 to 200 letters.")
    return {"order": order, "reason": reason}
"""
API_TEST = """import unittest
import sys
sys.path.insert(0, 'src')
import refund


class T(unittest.TestCase):
    def test_refund_keeps_the_reason(self):
        self.assertEqual(refund.refund(1, 'late box'), {'order': 1, 'reason': 'late box'})
"""
API_TEST_MORE = API_TEST + """
    def test_short_reason_is_refused(self):
        with self.assertRaises(ValueError):
            refund.refund(1, 'ok')
"""
WEB = """def page(reason=None):
    \"\"\"The order page, with the refund reason when there is one.\"\"\"
    return 'order' if not reason else 'order. Refund reason: %s' % reason
"""
WEB_TEST = """import unittest
import sys
sys.path.insert(0, 'src')
import page


class T(unittest.TestCase):
    def test_page_says_order(self):
        self.assertEqual(page.page(), 'order')

    def test_page_shows_the_reason(self):
        self.assertIn('late box', page.page('late box'))
"""


FIX = "Fixed in {commit}. refund() now refuses an empty reason (test `test_short_reason_is_refused`)."
PART = "Fixed in part. The empty check is in {commit}, and the 200 letter limit on the page is a follow-up (spec.md R-1)."
DECLINE = "Not changing this. api/src/refund.py:1 names it refund like the rest of the module, and spec.md C-1 uses it."
ANSWER = "The reason is kept as typed, see api/src/refund.py:5."


def check_run(name, conclusion="SUCCESS", run=100):
    return {"__typename": "CheckRun", "name": name, "status": "COMPLETED", "conclusion": conclusion,
            "detailsUrl": "https://github.com/acme/api/actions/runs/%d/job/1" % run}


def thread(n, login, body, path="src/refund.py", line=2):
    at = "2026-12-03T09:00:00Z"
    return {"id": "NODE%d" % n, "isResolved": False, "isOutdated": False, "path": path, "line": line,
            "originalLine": line, "comments": {"pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": [
                {"databaseId": n, "author": {"login": login, "__typename": "User"}, "body": body, "createdAt": at,
                 "updatedAt": at, "url": "https://github.com/acme/api/pull/1#discussion_r%d" % n,
                 "diffHunk": "@@ -1,3 +1,4 @@"}]}}


def verdict(v, reply=None, group=None, **extra):
    out = {"verdict": v, "why": "Read the code and the spec.",
           "facts": [{"kind": "code", "ref": "api/src/refund.py:2", "says": "The reason length is checked."}],
           "reply": reply, "group": group, "risk": None, "changes_design": False, "follow_up": None}
    out.update(extra)
    return out


def git(path, *args):
    out = subprocess.run(["git"] + list(args), cwd=str(path), capture_output=True, text=True)
    if out.returncode != 0:
        raise AssertionError("git %s in %s failed: %s" % (" ".join(args), path, out.stderr))
    return out.stdout.strip()


def script(skill):
    return SKILLS / skill / "scripts" / ("chopchop_%s.py" % skill)


class Walk(unittest.TestCase):
    """The world, and the moves of the main chat."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve() / "platform"
        self.root.mkdir()
        self.ws = self.root / "_chopchop"
        self.repos = {"api": self.make_repo("api", {
            "src/refund.py": "def refund(order):\n    return order\n",
            "tests/test_refund.py": "import unittest\nimport sys\nsys.path.insert(0, 'src')\nimport refund\n\n\n"
                                    "class T(unittest.TestCase):\n    def test_refund_returns_the_order(self):\n"
                                    "        self.assertEqual(refund.refund(1), 1)\n"}),
            "web": self.make_repo("web", {
                "src/page.py": "def page():\n    return 'order'\n",
                "tests/test_page.py": "import unittest\nimport sys\nsys.path.insert(0, 'src')\nimport page\n\n\n"
                                      "class T(unittest.TestCase):\n    def test_page_says_order(self):\n"
                                      "        self.assertEqual(page.page(), 'order')\n"})}
        self.gh_home = Path(self.tmp.name).resolve() / "gh"
        self.gh_home.mkdir()
        bin_dir = Path(self.tmp.name).resolve() / "bin"
        bin_dir.mkdir()
        exe = bin_dir / "gh"
        exe.write_text(FAKE_GH % sys.executable)
        exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
        gitconfig = Path(self.tmp.name).resolve() / "gitconfig"
        gitconfig.write_text("[user]\n\tname = dev-a\n\temail = a@acme.test\n")
        self.env = dict(os.environ, PATH="%s%s%s" % (bin_dir, os.pathsep, os.environ.get("PATH", "")),
                        FAKE_GH=str(self.gh_home), GIT_CONFIG_GLOBAL=str(gitconfig), GIT_CONFIG_NOSYSTEM="1")
        self.env.pop("CHOPCHOP_HOME", None)
        # the user's own checkouts: a dirty file in api, another branch in web
        (self.repos["api"] / "NOTES.txt").write_text("mine, not committed\n")
        git(self.repos["web"], "checkout", "-q", "-b", "my-work")
        self.before = self.checkouts()

    def tearDown(self):
        self.tmp.cleanup()

    def make_repo(self, name, files):
        remote, repo = self.root.parent / ("%s.git" % name), self.root / name
        git(self.root.parent, "init", "--bare", "-q", "-b", BASE, str(remote))
        repo.mkdir()
        git(repo, "init", "-q", "-b", BASE)
        git(repo, "config", "user.name", "dev-a")
        git(repo, "config", "user.email", "a@acme.test")
        for rel, text in dict({"README.md": "# %s\n" % name}, **files).items():
            (repo / rel).parent.mkdir(parents=True, exist_ok=True)
            (repo / rel).write_text(text)
        git(repo, "add", ".")
        git(repo, "commit", "-q", "-m", "chore: start")
        for subject in ("feat: add the order page", "fix: null order", "chore: bump deps"):
            (repo / "CHANGES.txt").write_text(subject + "\n")
            git(repo, "add", ".")
            git(repo, "commit", "-q", "-m", subject)
        url = "https://github.com/acme/%s.git" % name   # what gh is told with --repo
        git(repo, "remote", "add", "origin", url)
        git(repo, "config", "url.%s.insteadOf" % remote, url)  # git reaches the bare remote
        git(repo, "remote", "add", "upstream", "https://github.com/public/%s.git" % name)
        git(repo, "push", "-q", "origin", BASE)
        return repo

    def checkouts(self):
        return {n: (git(p, "branch", "--show-current"), git(p, "rev-parse", "HEAD"), git(p, "status", "--porcelain"))
                for n, p in self.repos.items()}

    # ----- running things as the main chat does

    def run_script(self, skill, *argv, code=0, name=None):
        path = SKILLS / skill / "scripts" / (name or "chopchop_%s.py" % skill)
        out = subprocess.run([sys.executable, str(path)] + [str(a) for a in argv], cwd=str(self.root),
                             capture_output=True, text=True, env=self.env, timeout=300)
        text = out.stdout + out.stderr
        if code is not None:
            self.assertEqual(out.returncode, code, "%s %s: exit %s, wanted %s\n%s" % (
                path.name, " ".join(str(a) for a in argv), out.returncode, code, text))
        self.assertNotIn(LONG_DASH, text, "a long dash in the output of %s" % path.name)
        return text

    def factory(self, *argv, code=0):
        return self.run_script("factory", *argv, code=code)

    def where(self, ref="1"):
        return json.loads(self.factory("--where", ref, "--json", "--no-dashboard"))

    def at(self, stage, who, skill=None, args=None, ref="1"):
        """The factory says the feature is at this station, waiting on who, and names this next skill."""
        st = self.where(ref)
        got = (st.get("stage"), st.get("waiting_on"), (st.get("next") or {}).get("skill"))
        self.assertEqual(got, (stage, who, skill), "where: %s" % json.dumps(
            {k: st.get(k) for k in ("stage", "waiting_on", "waiting", "next", "gate")}))
        if args is not None:
            self.assertEqual(st["next"]["args"], args)
        self.assertEqual(self.checkouts(), self.before, "the user's own checkout moved")
        return st

    def write_json(self, name, data):
        p = Path(self.tmp.name) / name
        p.write_text(json.dumps(data, indent=2), encoding="utf-8")
        return str(p)

    def feature(self):
        return features.resolve(self.ws, "1")

    def fl(self):
        return layout.feature(self.feature())


class WalkthroughTest(Walk):
    def test_an_idea_walks_to_merged_prs_and_a_lesson(self):
        self.step_setup()
        self.step_intake()
        self.step_triage()
        self.step_scope()
        self.step_design()
        self.step_spec()
        self.step_tasks()
        self.step_build()
        self.step_proof()
        self.step_land()
        self.step_lessons()
        self.step_second_feature()

    # ----- 0. no workspace: the factory says init, init writes the new shape

    def step_setup(self):
        out = self.factory("--where", "let support give a refund with a reason", "--no-dashboard")
        self.assertIn("Kind:     setup", out)
        answers = {"workspace": str(self.ws), "project": "shop", "base_branch": BASE, "tracker": "none",
                   "repos": [{"name": n, "path": str(p), "knowledge": []} for n, p in self.repos.items()]}
        self.run_script("init", "--write", self.write_json("answers.json", answers))
        text = (self.ws / "chopchop.yaml").read_text()
        self.assertIn("project:", text)
        self.assertIn("path: ../api", text)  # relative to the config file
        for d in ("features", "rules", "notes", "lessons/inbox"):
            self.assertTrue((self.ws / d).is_dir(), d)
        # the team's settings: rules, an extra reviewer, checks per repo
        (self.ws / "rules" / "all.yaml").write_text(
            "rules:\n  - for: \"src/**\"\n    rule: Every function has a docstring.\n    level: must\n"
            "  - for: \"**/*.py\"\n    rule: Keep lines under 100 letters.\n    level: should\n")
        (self.root / "docs").mkdir()
        (self.root / "docs" / "security.md").write_text("# Security\n\nNever log a refund reason.\n")
        text = text.replace("  api:\n    path: ../api\n", "  api:\n    path: ../api\n    checks:\n"
                            "      test: python3 -m unittest discover -s tests\n")
        text = text.replace("  web:\n    path: ../web\n", "  web:\n    path: ../web\n    checks:\n"
                            "      test: python3 -m unittest discover -s tests\n")
        text += ("review:\n  reviewers:\n    security:\n      policy: ../docs/security.md\n"
                 "      for: [\"src/**\"]\n      repos: [api]\n")
        (self.ws / "chopchop.yaml").write_text(text)
        self.run_script("init", "--check")
        # the system map a learn run leaves
        smap = layout.workspace(self.ws).system_map_md
        smap.parent.mkdir(parents=True, exist_ok=True)
        smap.write_text("# System map\n\n- api: refunds. web: the order page.\n")

    # ----- 1. intake: an idea makes a v2 feature

    def step_intake(self):
        idea = "Let support give a refund with a reason, and show the reason on the order page."
        out = self.factory("--where", idea, "--no-dashboard")
        self.assertIn("Kind:     new idea", out)
        self.assertIn("Next:     the groom skill", out)
        out = self.run_script("groom", "--idea", idea, "--title", "Refund reason", "--name", "refund-reason")
        self.assertIn("Next:     --prepare 1", out)
        fl = self.fl()
        self.assertEqual(fl.folder.parent.name, "features", fl.folder)
        self.assertEqual(fl.folder.parent, self.ws / "features")
        self.assertTrue(fl.requirement.is_file())
        self.assertFalse((fl.folder / "requirements").exists())
        self.at("triage", "chopchop", "groom")

    # ----- 2. triage: one unclear story, an answer, then ready, then the scope gate

    def step_triage(self):
        prep = json.loads(self.run_script("groom", "--prepare", "1", "--json"))
        reports = Path(prep["files"]["reports"])
        reports.mkdir(parents=True, exist_ok=True)
        ev_api, ev_web = "api/src/refund.py:1", "web/src/page.py:1"
        (reports / "api.json").write_text(json.dumps({
            "repo": "api", "size": "medium", "size_why": "Two repos and one data change.",
            "has_states": False, "has_states_why": "A refund reason does not move between states.",
            "stories": [{"id": "IDEA-1", "verdict": "unclear", "plain": "Who may read the reason is not said.",
                         "touches": [], "evidence": []},
                        {"id": "NEW-1", "verdict": "gap", "plain": "The refund needs a place to keep the reason.",
                         "evidence": [ev_api]}],
            "questions": [{"story": "IDEA-1", "text": "Who may read the refund reason?",
                           "why": "Support and the customer both see the order.", "ask": "dev",
                           "options": ["Support only", "Support and the customer"], "guess": "Support only"}],
            "summary": ["The refund can carry a reason."], "risks": []}))
        (reports / "web.json").write_text(json.dumps({
            "repo": "web", "size": "small", "size_why": "One line on the page.",
            "has_states": False, "has_states_why": "No states.",
            "stories": [{"id": "IDEA-1", "verdict": "fits", "plain": "The page can show one more line.",
                         "touches": ["web/src/page.py"], "evidence": [ev_web]}],
            "questions": [], "summary": ["The page shows text."], "risks": []}))
        out = self.run_script("groom", "--findings", str(reports), "1")
        self.assertIn("Next:", out)
        self.at("triage", "you", "groom")
        qs = json.loads(self.run_script("groom", "--questions", "dev", "--json", "1"))
        self.assertTrue(qs)
        self.run_script("groom", "--answers", self.write_json("answers1.json", [
            {"id": "Q1", "text": "Support only", "by": "dev"}]), "1")
        self.run_script("groom", "--round", "1")
        self.assertTrue(json.loads(self.fl().triage_json.read_text())["ready"])
        self.at("triage", "chopchop", "groom")

    # ----- 3. the scope: written by a groomer, approved by you

    def step_scope(self):
        out = self.run_script("groom", "--scope", "1", code=1)
        self.assertIn("started from the template", out)
        fl = self.fl()
        meta = features.read_front_matter(fl.scope)
        fl.scope.write_text(features.render_front_matter(meta) + SCOPE, encoding="utf-8")
        out = self.run_script("groom", "--scope", "1")
        self.assertIn("ready for approval", out)
        st = self.at("triage", "you", None)
        self.assertEqual((st["gate"], st["gates"]["scope"]), ("scope", "you"))
        out = self.factory("--where", "1", "--no-dashboard")
        self.assertIn("Gate:     you must approve the scope. When they say yes: --approve 1 scope", out)
        self.factory("--approve", "1", "scope", "--by", "Asha")
        self.assertEqual(features.read_front_matter(fl.scope)["approved_by"], "Asha")
        self.at("design", "chopchop", "design")

    # ----- 4. the design: written by the design skill's agents, approved by the lead

    def step_design(self):
        prep = json.loads(self.run_script("design", "--prepare", "1", "--json"))
        self.assertEqual(prep["files"]["design"], str(self.fl().design))
        out = self.run_script("design", "--scaffold", "--size", "medium", "1")
        fl = self.fl()
        self.assertTrue(fl.design.is_file(), out)
        fl.architecture.parent.mkdir(parents=True, exist_ok=True)
        fl.architecture.write_text(json.dumps(ARCH))
        fl.flow.write_text(json.dumps(FLOW))
        self.run_script("diagram", "--draw", "1")
        meta, _ = features.parse_front_matter(fl.design.read_text())
        sha = git(self.repos["api"], "rev-parse", "--short=7", "HEAD")
        fl.design.write_text(features.render_front_matter(meta) + DESIGN.replace("{api}", sha))
        out = self.run_script("design", "--build", "1")
        self.assertIn("Message:", out)
        st = self.at("design", "lead", None)
        self.assertEqual(st["gate"], "design")
        out = self.factory("--where", "1", "--no-dashboard")
        self.assertIn("Gate:     the lead must approve the design", out)
        self.factory("--approve", "1", "design", "--by", "Lee")
        self.assertEqual(features.read_front_matter(self.fl().design)["approved_by"], "Lee")
        self.at("spec", "chopchop", "spec")

    # ----- 5. the spec: written by the spec skill's agents, approved by you

    def step_spec(self):
        prep = json.loads(self.run_script("spec", "--prepare", "1", "--json"))
        self.assertEqual(prep["files"]["json"], str(self.fl().spec_json))
        self.run_script("spec", "--scaffold", "1")
        fl = self.fl()
        api_sha = git(self.repos["api"], "rev-parse", "--short=7", BASE)
        web_sha = git(self.repos["web"], "rev-parse", "--short=7", BASE)
        fl.spec_json.write_text(json.dumps(spec_json(api_sha, web_sha), indent=2))
        text = fl.spec.read_text()
        for n, line in SPEC_PROSE.items():
            m = re.search(r"(?m)^## %d\. [^\n]*\n\n<!--.*?-->\n" % n, text, re.S)
            text = text[:m.end()] + "\n**In short:** %s\n" % line + text[m.end():]
        fl.spec.write_text(text)
        out = self.run_script("spec", "--build", "1")
        self.assertIn("Result:   ready", out)
        st = self.at("spec", "you", None)
        self.assertEqual(st["gate"], "spec")
        self.factory("--approve", "1", "spec", "--by", "Asha")
        self.at("build", "chopchop", "tasks")

    # ----- 6. tasks, the feature branch and the worktrees

    def step_tasks(self):
        out = self.run_script("tasks", "--from-spec", "1")
        self.assertIn("Cut:      2 tasks", out)
        self.assertNotIn("Warning:  the spec is not approved", out)
        self.run_script("tasks", "--check", "1")
        out = self.run_script("tasks", "--branch", "1")
        self.assertIn("in a worktree", out)
        out = self.run_script("tasks", "--branch", "1", "--create")
        self.assertIn("Your own checkouts were not touched.", out)
        fl = self.fl()
        self.branch = features.read_front_matter(fl.tasks_dir / "plan.md")["feature_branch"]
        self.assertRegex(self.branch, BRANCH_RE)
        for name in self.repos:
            tree = layout.workspace(self.ws).worktree(self.feature(), name)
            self.assertEqual(git(tree, "branch", "--show-current"), self.branch)
        for t in sorted(fl.tasks_dir.glob("T0*.md")):
            text = t.read_text()
            self.assertNotIn("Cut your branch", text, t.name)
            self.assertIn(self.branch, text)
            self.assertIn(".worktrees", text)
        self.at("build", "chopchop", "auto", "1")

    # ----- 7. the build loop: builder, reviewers, sort, fix, commit, for each task

    def auto(self, *argv, code=0):
        return self.run_script("auto", *argv, code=code)

    def run_state(self):
        return json.loads(self.fl().auto.read_text())

    def builder(self, tid, repo, files, commit):
        """What a chopchop:builder does: change the files in the worktree, run the check, write its report."""
        where = Path(self.run_state()["repos"][repo]["path"])
        self.assertIn(".worktrees", str(where))
        for rel, text in files.items():
            (where / rel).write_text(text)
        report = self.fl().work / "auto" / tid / "report.json"
        report.write_text(json.dumps({"task": tid, "ok": True, "blocked": None, "files": list(files),
                                      "tests": ["test_refund_keeps_the_reason"], "notes": "Built.", "commit": commit}))
        self.run_script("code", tid, "--verify", "--code-only")

    def reviewers(self, tid, base, extra=None):
        """What the chopchop:code-reviewer agents do: write findings next to their pack."""
        folder = Path(self.run_state()["tasks"][tid]["pack"]).parent
        (folder / "findings.json").write_text(json.dumps({"findings": base}))
        if extra is not None:
            (folder.parent / (folder.name + "-security") / "findings.json").write_text(json.dumps({"findings": extra}))

    def step_build(self):
        out = self.auto("--plan", "1")
        self.assertIn("PRs:      one draft PR per repo, from %s into %s" % (self.branch, BASE), out)
        self.auto("--start", "1")
        self.at("build", "chopchop", "auto")

        # T01 in api: the must rule is broken, fixed in round 2, then a should note
        out = self.auto("--next")
        self.assertIn("Task:     T01", out)
        brief = (self.fl().work / "auto" / "T01" / "brief.md").read_text()
        self.assertIn("all:R1", brief)                    # the builder gets the rules before it writes
        self.assertIn("Commit style", brief)              # and how this repo writes commit subjects
        self.assertIn("feat: add the order page", brief)
        self.builder("T01", "api", {"src/refund.py": API_V1, "tests/test_refund.py": API_TEST}, "add the refund reason")
        out = self.auto("--review", "T01")
        self.assertIn("all:R1", out)
        self.assertIn("Extra:    security reviewer", out)
        self.reviewers("T01", [{"file": "src/refund.py", "line": 1, "kind": "style", "severity": "medium",
                                "group": "fix", "rule": "all:R1", "what": "refund has no docstring"}], extra=[])
        out = self.auto("--sort", "T01")
        self.assertIn("Sorted:   1 fix", out)
        self.assertIn("Fix:", out)
        self.builder("T01", "api", {"src/refund.py": API_V2}, "add the refund reason")
        self.auto("--review", "T01")
        self.reviewers("T01", [{"file": "src/refund.py", "line": 3, "kind": "style", "severity": "low",
                                "rule": "all:R2", "what": "The error line could be shorter"}])
        out = self.auto("--sort", "T01")
        self.assertIn("1 note", out)
        self.assertIn("Next:     --test T01", out)
        self.assertIn("Next:     --commit T01", self.auto("--test", "T01"))  # the tests run after the review
        out = self.auto("--commit", "T01")
        tree = layout.workspace(self.ws).worktree(self.feature(), "api")
        self.assertEqual(git(tree, "log", "-1", "--format=%s"), "feat: add the refund reason (T01)")
        report = json.loads(self.fl().review_report("T01").read_text())
        self.assertEqual({r["id"]: r["result"] for r in report["rules"]}, {"all:R1": "broken", "all:R2": "note"})
        self.assertEqual([r["name"] for r in report["reviewers"]], ["base", "security"])
        self.at("build", "chopchop", "auto")

        # T02 in web: clean
        out = self.auto("--next")
        self.assertIn("Task:     T02", out)
        self.builder("T02", "web", {"src/page.py": WEB, "tests/test_page.py": WEB_TEST}, "show the refund reason")
        out = self.auto("--review", "T02")
        self.assertNotIn("Extra:", out)                    # the security reviewer is for api only
        self.reviewers("T02", [])
        self.auto("--sort", "T02")
        self.auto("--test", "T02")
        self.auto("--commit", "T02")
        out = self.auto("--next")
        self.assertIn("The proof comes before the PRs", out)
        self.at("proof", "chopchop", "check", "1 --proof")

    # ----- 8. proof: the spec match finds one item missing, one extra build round builds it

    def checker(self, missing=()):
        """What the chopchop:spec-checker does: a result for every spec item."""
        from chopchoplib import proof
        items = proof.spec_items(json.loads(self.fl().spec_json.read_text()))
        out = []
        for it in items:
            gone = it["id"] in missing
            out.append({"id": it["id"], "result": "missing" if gone else "built",
                        "where": None if gone else "api/src/refund.py:1",
                        "note": "No test refuses a short reason." if gone else None})
        return self.write_json("results-%d.json" % len(list(Path(self.tmp.name).glob("results-*.json"))),
                               {"items": out})

    def step_proof(self):
        from chopchoplib import proof
        out = self.run_script("check", "1", "--proof", name="chopchop_check.py")
        self.assertIn("chopchop:spec-checker", out)
        missing = "test:api/test_short_reason_is_refused"
        out = self.run_script("check", "1", "--proof", "--match", self.checker([missing]), name="chopchop_check.py")
        self.assertIn("went back to the build", out)
        self.at("proof", "chopchop", "check", "1 --proof")
        st = proof.load_state(self.feature())
        tree = layout.workspace(self.ws).worktree(self.feature(), "api")
        self.assertEqual(Path(st["fix"]["api"]["where"]) if st["fix"]["api"].get("where") else tree, tree)
        (tree / "tests" / "test_refund.py").write_text(API_TEST_MORE)
        Path(st["fix"]["api"]["report"]).write_text(json.dumps({
            "task": "proof", "ok": True, "blocked": None, "files": ["tests/test_refund.py"],
            "tests": ["test_short_reason_is_refused"], "notes": "The missing test.", "commit": "test the short reason"}))
        out = self.run_script("check", "1", "--proof", "--built", name="chopchop_check.py")
        self.assertIn("Commit:   api", out)
        self.assertEqual(git(tree, "log", "-1", "--format=%s"), "test: test the short reason")
        self.run_script("check", "1", "--proof", "--match", self.checker(), name="chopchop_check.py")
        data = json.loads(self.fl().proof_data.read_text())
        self.assertEqual((data["state"], data["spec_match"]["rounds"], data["spec_match"]["missing"]), ("done", 2, 0))
        self.assertEqual(data["tests"]["failed"], 0)
        self.assertTrue(self.fl().proof.is_file())
        self.at("land", "chopchop", "land")

    # ----- 9. land: the PRs open as drafts, checks, review comments, the merge

    def land(self, *argv, code=0):
        return self.run_script("land", *argv, "--settle", "0", code=code)

    def world(self):
        return json.loads((self.gh_home / "world.json").read_text())

    def set_world(self, world):
        # what GitHub shows as each PR's head: the tip of its branch on the remote
        for key, pr in world["prs"].items():
            repo = key.split("/")[1].split("#")[0]
            bare = self.root.parent / ("%s.git" % repo)
            out = subprocess.run(["git", "rev-parse", pr["view"]["headRefName"]], cwd=str(bare),
                                 capture_output=True, text=True)
            if out.returncode == 0:
                pr["view"]["headRefOid"] = out.stdout.strip()
        (self.gh_home / "world.json").write_text(json.dumps(world))

    def land_json(self):
        return json.loads(self.fl().land_json.read_text())

    def step_land(self):
        out = self.land("--start", "1")
        self.assertIn("--finish --feature 1", out)          # no PR yet: the build loop opens them
        self.at("land", "chopchop", "land")
        out = self.auto("--finish", "--feature", "1")
        self.assertIn("Order:    merge api -> web", out)
        world = self.world()
        api, web = world["prs"]["acme/api#1"], world["prs"]["acme/web#2"]
        for pr in (api, web):
            self.assertTrue(pr["view"]["isDraft"])
            self.assertEqual((pr["view"]["baseRefName"], pr["view"]["headRefName"]), (BASE, self.branch))
        body = api["body"]
        self.assertIn("Proof", body)                         # proof.pr_section
        self.assertIn("all:R2", body)                         # the should note (rules.pr_notes)
        self.assertIn("https://github.com/acme/web/pull/2", body)   # links to the other PR
        self.assertIn("1. api", body)                         # and the merge order
        self.assertNotIn(LONG_DASH, body)
        for name in self.repos:                               # the feature branch is pushed, the base is not
            self.assertEqual(git(self.root.parent / ("%s.git" % name), "rev-parse", BASE),
                             git(self.repos[name], "rev-parse", BASE))

        # land: checks pass, the drafts become ready
        for key in ("acme/api#1", "acme/web#2"):
            world["prs"][key]["view"]["statusCheckRollup"] = [check_run("test")]
        self.set_world(world)
        out = self.land("--start", "1")
        self.assertIn("--ready", out)
        for pr in ("api#1", "web#2"):
            self.land("--ready", pr)
        self.assertFalse(self.world()["prs"]["acme/api#1"]["view"]["isDraft"])
        self.at("land", "reviewers", "land")

        # a failing check: a fix brief, the builder fixes, local checks, a push
        world = self.world()
        world["logs"]["201"] = "FAIL test_refund_keeps_the_reason\nAssertionError: a reason of spaces was taken"
        world["prs"]["acme/api#1"]["view"]["statusCheckRollup"] = [check_run("test", "FAILURE", run=201)]
        self.set_world(world)
        out = self.land("--refresh", "1")
        self.assertIn("--fix-check api#1 test", out)
        self.at("land", "chopchop", "land")
        out = self.land("--fix-check", "api#1", "test")
        c = self.land_json()["prs"][0]["checks"][0]
        self.assertIn("The cause first", Path(c["brief"]).read_text())
        tree = layout.workspace(self.ws).worktree(self.feature(), "api")
        (tree / "src" / "refund.py").write_text(API_V2.replace("if len(reason)", "reason = reason.strip()\n    if len(reason)"))
        Path(c["answer"]).write_text(json.dumps({"cause": "A reason of spaces was taken.", "kind": "code",
                                                 "subject": "refuse a reason of spaces"}))
        out = self.land("--check-done", "api#1", "test")
        self.assertIn("Pushed:", out)
        self.assertEqual(git(self.root.parent / "api.git", "rev-parse", "--short", self.branch),
                         git(tree, "rev-parse", "--short", "HEAD"))

        # review comments: fix, part, decline, answer, to_you
        world = self.world()
        world["prs"]["acme/api#1"]["view"]["statusCheckRollup"] = [check_run("test", run=202)]
        world["prs"]["acme/api#1"]["threads"] = [
            thread(3001, "asha", "The reason can be empty."),
            thread(3002, "lee", "Check the reason is not empty and not too long on the page too."),
            thread(3003, "kim", "This function name is odd.", line=1),
            thread(3004, "lee", "Why keep the reason as typed?", line=5),
            thread(3005, "asha", "Should refunds be a new service instead?", line=1)]
        self.set_world(world)
        out = self.land("--refresh", "1")
        self.assertIn("--pack", out)
        out = self.land("--pack", "1")
        self.assertIn("chopchop:triager", out)
        answer = self.write_json("triage-land.json", {"mode": "land", "items": {
            "api#1:r3001": verdict("fix", FIX, "G1", fix="Refuse an empty reason."),
            "api#1:r3002": verdict("part", PART, "G1", follow_up="Limit the reason to 200 letters on the page."),
            "api#1:r3003": verdict("decline", DECLINE),
            "api#1:r3004": verdict("answer", ANSWER),
            "api#1:r3005": verdict("to_you", "Not changing this. The design keeps refunds in api.",
                                   changes_design=True)},
            "groups": [{"id": "G1", "title": "Empty reason", "fix": "Refuse an empty reason.",
                        "files": ["api/src/refund.py"]}]})
        # land.replies: fixed. Fix and part replies go out by themselves, the decline and the answer wait for a yes
        cfg = self.ws / "chopchop.yaml"
        cfg.write_text(cfg.read_text() + "land:\n  replies: fixed\n")
        self.land("--triage", answer, "--feature", "1")
        self.assertEqual(self.world().get("posted", []), [])   # nothing of the decline and the answer
        out = self.land("--fix-group", "G1", "1")
        self.assertIn("--commit-group G1", out)
        (tree / "src" / "refund.py").write_text((tree / "src" / "refund.py").read_text().replace(
            "    reason = reason.strip()\n", "    reason = (reason or '').strip()\n"))
        self.land("--commit-group", "G1", "--message", "fix: refuse an empty reason", "--feature", "1")
        sha = git(tree, "rev-parse", "--short", "HEAD")
        out = self.land("--post", "--feature", "1")
        posted = self.world().get("posted", [])
        self.assertEqual(len(posted), 2, out)
        bodies = [" ".join(p) for p in posted]
        self.assertTrue(any("body=Fixed in %s." % sha in b for b in bodies), bodies)
        self.assertTrue(any("body=Fixed in part." in b for b in bodies), bodies)
        self.assertIn("Only after a yes: --post api#1:r3003,api#1:r3004 --yes", out)
        held = {c["id"]: c["state"] for c in self.land_json()["comments"]}
        self.assertEqual((held["api#1:r3003"], held["api#1:r3004"]), ("reply_ready", "reply_ready"))
        # the user said yes to both
        self.land("--post", "api#1:r3003,api#1:r3004", "--yes", "--feature", "1")
        posted = self.world().get("posted", [])
        self.assertEqual(len(posted), 4)                     # to_you posts nothing
        self.assertTrue(any("body=Not changing this." in " ".join(p) for p in posted))
        self.assertFalse(any("3005" in " ".join(p) for p in posted))
        self.assertEqual(next(c for c in self.land_json()["comments"] if c["id"] == "api#1:r3003")["pushed_back"], 1)
        st = self.at("land", "you", "land")
        self.assertIn("api#1:r3005", [c["id"] for c in self.land_json()["comments"] if c["state"] == "to_you"])
        # the user decides on the to_you comment with their own words
        self.land("--decide", "api#1:r3005", "reply", "--text", "Not now. A new service is a later step.", "--feature", "1")
        self.assertEqual(len(self.world()["posted"]), 5)
        self.assertIn("Limit the reason to 200 letters on the page.", self.world()["prs"]["acme/api#1"]["body"])

        # a person approves and merges both PRs; chopchop only watches
        world = self.world()
        for key in ("acme/api#1", "acme/web#2"):
            world["prs"][key]["view"].update(state="MERGED", reviewDecision="APPROVED",
                                              statusCheckRollup=[check_run("test", run=203)])
        self.set_world(world)
        out = self.land("--refresh", "1")
        self.assertEqual(self.land_json()["state"], "merged")
        calls = [json.loads(l)["argv"] for l in (self.gh_home / "calls.jsonl").read_text().splitlines()]
        self.assertFalse([c for c in calls if c[:2] in (["pr", "merge"], ["pr", "close"])])
        self.assertFalse((self.ws / ".worktrees" / self.feature().name).exists())   # worktrees removed
        for name, p in self.repos.items():
            self.assertTrue(git(p, "branch", "--list", self.branch))                # the branches stay
            self.assertEqual(git(self.root.parent / ("%s.git" % name), "rev-parse", BASE),
                             git(p, "rev-parse", BASE), "%s: the base branch was pushed" % name)
        inbox = layout.workspace(self.ws).lessons_inbox
        signals = sorted(json.loads(f.read_text())["signal"] for f in inbox.glob("*.json"))
        self.assertIn("review_fix", signals)
        self.assertIn("answered_question", signals)
        self.at("done", "chopchop", "lessons")

    # ----- 10. lessons: the retro sorts the candidates, one proposal taken, the rest dropped

    def step_lessons(self):
        inbox = layout.workspace(self.ws).lessons_inbox
        cands = [json.loads(f.read_text()) for f in sorted(inbox.glob("*.json"))]
        out = self.run_script("lessons", "--retro", "1", "--json")
        pack = json.loads(out)
        fix = next(c for c in cands if c["signal"] == "review_fix")
        others = [c for c in cands if c["id"] != fix["id"]]
        proposals = {"proposals": [{"candidates": [fix["id"]], "lands_in": "rules/learned.yaml", "repo": "api",
                                    "for": "src/**/*.py", "rule": "A refund reason is stripped and checked for empty text.",
                                    "text": None, "evidence": ["api/src/refund.py:3"],
                                    "why": "A reviewer found an empty reason let through."}],
                     "dropped": [{"candidate": c["id"], "why": "Not a lesson for the code."} for c in others]}
        path = pack.get("write") or pack.get("output") or self.write_json("proposals.json", {})
        Path(path).write_text(json.dumps(proposals))
        self.run_script("lessons", "--retro", "1", "--write", path)
        self.at("done", "you", "lessons")
        out = self.run_script("lessons", "--take", fix["id"], "--by", "Asha", "--why", "We keep missing it.")
        self.assertIn("learned.yaml", out)
        learned = layout.workspace(self.ws).rules_learned.read_text()
        self.assertIn("A refund reason is stripped", learned)
        self.assertIn("Asha", layout.workspace(self.ws).lessons_log.read_text())
        # the PRs merged after the system map was made: the learn skill refreshes it (trial 1, issue 16)
        self.at("done", "chopchop", "learn")
        smap = layout.workspace(self.ws).system_map_md
        smap.write_text(smap.read_text() + "- api: a refund keeps its reason.\n")   # what learn writes
        st = self.where()
        self.assertEqual((st["stage"], st["waiting_on"], st["next"]), ("done", None, None))
        self.assertEqual(self.checkouts(), self.before)

    # ----- 11. a second feature: its rules now include the learned one

    def step_second_feature(self):
        self.run_script("groom", "--idea", "Let support change a refund reason later.", "--title", "Change reason",
                        "--name", "change-reason")
        second = features.resolve(self.ws, "2")
        self.assertEqual(second.layout.folder.parent.name, "features")
        from chopchoplib import rules
        match = rules.match(self.ws, "api", ["src/refund.py"], repo_path=self.repos["api"])
        learned = [r for r in match["rules"] if r["source"].endswith("learned.yaml")]
        self.assertEqual([r["files"] for r in learned], [["src/refund.py"]])
        self.assertIn("learned:R", "\n".join(rules.brief_lines(match)))
        out = self.run_script("review", "--rules", "src/refund.py", "--repo", str(self.repos["api"]))
        self.assertIn("A refund reason is stripped", out)
        self.assertNotIn("A refund reason is stripped",
                         self.run_script("review", "--rules", "src/page.py", "--repo", str(self.repos["web"])))
        listed = self.factory("--list")
        self.assertIn("001", listed)
        self.assertIn("002", listed)
        self.assertEqual(self.checkouts(), self.before)
