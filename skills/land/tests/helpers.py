"""Test helpers for the land skill: a fake gh on PATH, a git repo with a bare remote, a v2 feature. No network."""

import contextlib
import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))

import chopchop_land as cl  # noqa: E402  (puts the tasks and comments scripts on the path)
from chopchoplib import features  # noqa: E402

SLUG, URL = "acme/app", "https://github.com/acme/app/pull/12"
HEAD, BASE = "feature/PAY-120-refund-reason", "dev"
FEATURE = "001-PAY-120-refund-reason"

FAKE_GH = r'''#!%s
import json, os, re, sys
home = os.environ["FAKE_GH"]
argv = sys.argv[1:]
with open(os.path.join(home, "calls.jsonl"), "a") as fh:
    fh.write(json.dumps(argv) + "\n")
path = os.path.join(home, "world.json")
world = json.load(open(path))
def save():
    json.dump(world, open(path, "w"))
def key_of(url):
    m = re.match(r"https://github.com/([^/]+/[^/]+)/pull/(\d+)", url)
    return "%%s#%%s" %% (m.group(1), m.group(2))
if os.path.exists(os.path.join(home, "fail")):
    sys.stderr.write("HTTP 502: Bad Gateway\n")
    sys.exit(1)
if argv[:2] == ["auth", "status"]:
    sys.exit(0)
if argv[:1] == ["api"] and "user" in argv:
    print(world.get("me", "bumindu"))
    sys.exit(0)
if argv[:2] == ["pr", "view"]:
    pr = world["prs"][key_of(argv[2])]
    if argv[argv.index("--json") + 1] == "body":
        print(json.dumps({"body": pr.get("body", "")}))
    else:
        print(json.dumps(pr["view"]))
    sys.exit(0)
if argv[:2] == ["pr", "list"]:
    print(json.dumps(world.get("lists", {}).get(argv[argv.index("--head") + 1], [])))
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
    world["prs"][key_of(argv[2])]["body"] = open(argv[argv.index("--body-file") + 1]).read()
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
        out = {"viewer": {"login": world.get("me", "bumindu")}, "repository": {"pullRequest": {
            "title": v.get("title", "Refund reason"), "url": v["url"], "state": v["state"], "isDraft": v.get("isDraft"),
            "reviewDecision": v.get("reviewDecision"), "headRefName": v["headRefName"], "baseRefName": v["baseRefName"],
            "author": {"login": world.get("me", "bumindu"), "__typename": "User"},
            "reviewThreads": {"pageInfo": page, "nodes": pr.get("threads", [])}}}}
    elif op == "Reviews":
        out = {"repository": {"pullRequest": {"reviews": {"pageInfo": page, "nodes": pr.get("reviews", [])}}}}
    else:
        out = {"repository": {"pullRequest": {"comments": {"pageInfo": page, "nodes": pr.get("comments", [])}}}}
    print(json.dumps({"data": out}))
    sys.exit(0)
if argv[:1] == ["api"] and "POST" in argv:
    # a reply in a thread gets the id the test helper inline() gives the first reply (n * 10)
    m = re.search(r"/comments/(\d+)/replies", " ".join(argv))
    n = len(open(os.path.join(home, "calls.jsonl")).readlines())
    print("https://github.com/acme/app/pull/12#discussion_r%%d" %% (int(m.group(1)) * 10) if m else
          "https://github.com/acme/app/pull/12#issuecomment-%%d" %% (900000 + n))
    sys.exit(0)
sys.stderr.write("fake gh does not know %%s\n" %% argv)
sys.exit(1)
'''


def git(path, *args):
    out = subprocess.run(["git"] + list(args), cwd=str(path), capture_output=True, text=True)
    if out.returncode != 0:
        raise AssertionError("git %s failed: %s" % (" ".join(args), out.stderr))
    return out.stdout.strip()


def who(login, bot=False):
    return {"login": login, "__typename": "Bot" if bot else "User"}


def inline(n, login, body, path="src/refund.py", line=3, replies=(), resolved=False, at="2026-12-03T09:00:00Z"):
    comments = [{"databaseId": n, "author": who(login), "body": body, "createdAt": at, "updatedAt": at,
                 "url": "%s#discussion_r%d" % (URL, n), "diffHunk": "@@ -1,3 +1,4 @@\n+def refund(reason):"}]
    for i, (author, text) in enumerate(replies):
        comments.append({"databaseId": n * 10 + i, "author": who(author), "body": text, "createdAt": at, "updatedAt": at,
                         "url": "%s#discussion_r%d" % (URL, n * 10 + i), "diffHunk": ""})
    return {"id": "NODE%d" % n, "isResolved": resolved, "isOutdated": False, "path": path, "line": line,
            "originalLine": line, "comments": {"pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": comments}}


def check(name, conclusion="SUCCESS", run=100, job=1, status="COMPLETED"):
    return {"__typename": "CheckRun", "name": name, "status": status, "conclusion": conclusion if status == "COMPLETED"
            else None, "detailsUrl": "https://github.com/%s/actions/runs/%d/job/%d" % (SLUG, run, job)}


REFUND = "def refund(reason):\n    return reason\n"


class Base(unittest.TestCase):
    """A workspace with one v2 feature, one repo (app) with a bare remote, and one open PR."""

    checks_cmd = 'test -z "$LAND_FAIL"'

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        self.ws = self.root / "_chopchop"
        self.ws.mkdir()
        self.repo = self.make_repo()
        (self.ws / "chopchop.yaml").write_text(
            "project:\n  name: pay\n  base_branch: dev\nrepos:\n  app:\n    path: ../app\n    checks:\n"
            "      test: '%s'\n%s" % (self.checks_cmd, self.extra_config()))
        self.fpath = self.ws / "features" / FEATURE
        (self.fpath / "tasks").mkdir(parents=True)
        (self.fpath / "requirement.md").write_text(features.render_front_matter(
            {"epic": "PAY-120", "title": "Refund reason"}) + "# Refund reason\n")
        (self.fpath / "spec.md").write_text("# Spec\n\nR2: a reason is 3 to 200 letters.\n")
        (self.fpath / "tasks" / "T01-reason.md").write_text(features.render_front_matter(
            {"id": "T01", "title": "Reason", "repo": "app", "status": "in-review", "touches": ["src/**"]}) + "# T01\n")
        (self.fpath / "work").mkdir()
        self.write_auto(URL)
        self.gh_home = self.root / "gh"
        self.gh_home.mkdir()
        self.world = {"me": "bumindu", "prs": {}, "lists": {}, "logs": {}}
        self.set_pr()
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        exe = bin_dir / "gh"
        exe.write_text(FAKE_GH % sys.executable)
        exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
        self.env = {k: os.environ.get(k) for k in ("PATH", "FAKE_GH", "CHOPCHOP_HOME", "LAND_FAIL")}
        os.environ["PATH"] = "%s%s%s" % (bin_dir, os.pathsep, os.environ.get("PATH", ""))
        os.environ["FAKE_GH"] = str(self.gh_home)
        os.environ.pop("CHOPCHOP_HOME", None)
        os.environ.pop("LAND_FAIL", None)
        self.cwd = os.getcwd()
        os.chdir(str(self.root))

    def tearDown(self):
        os.chdir(self.cwd)
        for k, v in self.env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self.tmp.cleanup()

    def extra_config(self):
        return ""

    def write_auto(self, url):
        (self.fpath / "work" / "auto.json").write_text(json.dumps({
            "feature": FEATURE, "feature_branch": HEAD,
            "repos": {"app": {"path": str(self.repo), "build_branch": HEAD, "pr": url}}, "tasks": {}}))

    def make_repo(self):
        remote, repo = self.root / "app.git", self.root / "app"
        git(self.root, "init", "--bare", "-q", "-b", "dev", str(remote))
        repo.mkdir()
        git(repo, "init", "-q", "-b", "dev")
        git(repo, "config", "user.name", "chop")
        git(repo, "config", "user.email", "chop@acme.test")
        (repo / "README.md").write_text("app\n")
        (repo / "src").mkdir()
        (repo / "src" / "refund.py").write_text("def refund():\n    return 0\n")
        git(repo, "add", ".")
        git(repo, "commit", "-q", "-m", "start")
        git(repo, "remote", "add", "origin", "https://github.com/%s.git" % SLUG)  # what gh is told with --repo
        git(repo, "config", "url.%s.insteadOf" % remote, "https://github.com/%s.git" % SLUG)  # git uses the bare one
        git(repo, "push", "-q", "origin", "dev")
        git(repo, "checkout", "-q", "-b", HEAD)
        (repo / "src" / "refund.py").write_text(REFUND)
        git(repo, "commit", "-q", "-am", "feat: refund reason")
        git(repo, "push", "-q", "-u", "origin", HEAD)
        return repo

    # ----- what gh says

    def set_pr(self, draft=True, checks=(), decision=None, state="OPEN", mergeable="MERGEABLE", merge_state=None,
               threads=None, reviews=None, comments=None):
        pr = self.world["prs"].get("%s#12" % SLUG, {"threads": [], "reviews": [], "comments": [], "body": "Refund."})
        pr["view"] = {"number": 12, "url": URL, "state": state, "isDraft": draft, "title": "Refund reason",
                      "headRefName": HEAD, "headRefOid": self.remote_head_sha(), "baseRefName": BASE, "mergeable": mergeable,
                      "mergeStateStatus": merge_state, "reviewDecision": decision, "statusCheckRollup": list(checks)}
        for key, value in (("threads", threads), ("reviews", reviews), ("comments", comments)):
            if value is not None:
                pr[key] = list(value)
        self.world["prs"]["%s#12" % SLUG] = pr
        self.save_world()

    def remote_head_sha(self):
        """What GitHub shows as the PR's head: the tip of the branch on the remote."""
        out = subprocess.run(["git", "rev-parse", HEAD], cwd=str(self.root / "app.git"), capture_output=True, text=True)
        return out.stdout.strip() or "abc"

    def save_world(self):
        (self.gh_home / "world.json").write_text(json.dumps(self.world))

    def load_world(self):
        self.world = json.loads((self.gh_home / "world.json").read_text())
        return self.world

    def calls(self):
        f = self.gh_home / "calls.jsonl"
        return [json.loads(l) for l in f.read_text().splitlines()] if f.is_file() else []

    def posts(self):
        return [c for c in self.calls() if c[:1] == ["api"] and "POST" in c]

    # ----- running the script

    def run_land(self, *argv, code=0):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            got = cl.main(list(argv) + ["--workspace", str(self.ws), "--settle", "0"])
        self.assertEqual(got, code, "exit %s, wanted %s\n%s\n%s" % (got, code, out.getvalue(), err.getvalue()))
        return out.getvalue() + err.getvalue()

    def land(self):
        return json.loads((self.fpath / "work" / "land.json").read_text())

    def pr(self):
        return self.land()["prs"][0]

    def events(self):
        f = self.fpath / "work" / "events.jsonl"
        return [json.loads(l) for l in f.read_text().splitlines()] if f.is_file() else []
