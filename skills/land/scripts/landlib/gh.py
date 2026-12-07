"""What land asks gh about a pull request: its state, its checks, a failing log. And the few things it may do.

It may: mark a draft ready, run a failed check again, change the PR text, post a reply.
It never merges, closes or force-pushes, and it never sees a token: gh keeps the login.
"""

import json
import re
import shutil
import subprocess

TIMEOUT = 120
SECRET = re.compile(r"\b(gh[pousr]_[A-Za-z0-9_]{8,}|github_pat_[A-Za-z0-9_]{8,})")
VIEW_FIELDS = ("number,url,state,isDraft,title,headRefName,headRefOid,baseRefName,mergeable,mergeStateStatus,"
               "reviewDecision,statusCheckRollup")
LIST_FIELDS = "number,url,state,isDraft,headRefName,baseRefName"
PASS = {"SUCCESS", "NEUTRAL", "SKIPPED"}
FAIL = {"FAILURE", "TIMED_OUT", "CANCELLED", "ACTION_REQUIRED", "STARTUP_FAILURE", "STALE", "ERROR"}


class GhError(Exception):
    """gh could not do it."""


def scrub(text):
    return SECRET.sub("[hidden]", str(text or ""))


def ready():
    """None when gh can be used, else one plain line that says why not."""
    if not shutil.which("gh"):
        return "The gh command is not installed"
    try:
        out = subprocess.run(["gh", "auth", "status"], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return "The gh command does not answer"
    return None if out.returncode == 0 else "gh is not logged in"


def run(args, cwd=None):
    try:
        out = subprocess.run(["gh"] + list(args), capture_output=True, text=True, timeout=TIMEOUT,
                             cwd=str(cwd) if cwd else None)
    except subprocess.TimeoutExpired:
        raise GhError("gh did not answer in %d seconds." % TIMEOUT)
    except OSError as e:
        raise GhError("gh could not start: %s" % e)
    if out.returncode != 0:
        lines = [l for l in scrub(out.stderr or out.stdout).strip().splitlines() if l.strip()]
        raise GhError("gh failed: %s" % (lines[-1] if lines else "exit %d" % out.returncode))
    return out.stdout


def run_json(args, cwd=None):
    try:
        return json.loads(run(args, cwd) or "null")
    except ValueError:
        raise GhError("gh answered with something that is not JSON.")


def whoami():
    try:
        return run(["api", "user", "--jq", ".login"]).strip() or None
    except GhError:
        return None


def pr_view(url):
    return run_json(["pr", "view", url, "--json", VIEW_FIELDS]) or {}


def pr_list(branch, slug, cwd=None):
    """PRs whose head is this branch, open or not, in the repo slug names (never gh's default repo)."""
    if not slug:
        return []
    return run_json(["pr", "list", "--repo", slug, "--head", branch, "--state", "all", "--json", LIST_FIELDS],
                    cwd) or []


def pr_ready(url):
    run(["pr", "ready", url])


def pr_body(url):
    return (run_json(["pr", "view", url, "--json", "body"]) or {}).get("body") or ""


def pr_edit_body(url, body_file):
    """Write the PR text with gh api PATCH (never `gh pr edit`: it fails on the Projects (classic) error)."""
    from chopchoplib import gitops
    args = gitops.pr_patch_args(url, body_file)
    if args is None:
        raise GhError("%s is not a pull request link." % url)
    run(args)


def run_ids(details_url):
    """(run id, job id) from an Actions link, or (None, None) when the check is not an Actions run."""
    m = re.search(r"/actions/runs/(\d+)(?:/job/(\d+))?", str(details_url or ""))
    return (m.group(1), m.group(2)) if m else (None, None)


def failed_log(slug, details_url):
    """The log of the failed steps of an Actions run, or None when gh cannot give one."""
    run_id, job = run_ids(details_url)
    if not run_id:
        return None
    args = ["run", "view", run_id, "--log-failed"] + (["--job", job] if job else []) + (["--repo", slug] if slug else [])
    return scrub(run(args))


def rerun(slug, details_url):
    """Run the failed jobs of an Actions run one more time. False when it is not an Actions run."""
    run_id, _ = run_ids(details_url)
    if not run_id:
        return False
    run(["run", "rerun", run_id, "--failed"] + (["--repo", slug] if slug else []))
    return True


def check_state(item):
    """pass, fail or running for one entry of statusCheckRollup (a CheckRun or a StatusContext)."""
    if item.get("__typename") == "StatusContext" or "context" in item:
        s = str(item.get("state") or "").upper()
        return "pass" if s in PASS else "fail" if s in FAIL else "running"
    if str(item.get("status") or "").upper() != "COMPLETED":
        return "running"
    c = str(item.get("conclusion") or "").upper()
    return "pass" if c in PASS else "fail" if c in FAIL else "running"


RANK = {"fail": 2, "running": 1, "pass": 0}


def checks(view):
    """[{"name", "state", "url", "runs"}] from a pr view: every check of the PR's head commit.

    The same name can come more than once: a workflow that runs on push and on pull_request, two
    workflows with a job of the same name, required or not. GitHub keeps only the newest attempt of
    each run in the list, so two entries with one name are two different runs. A fail on any of them
    is a fail (its link is the one kept, for the log), then running, then pass."""
    out = {}
    for item in view.get("statusCheckRollup") or []:
        if not isinstance(item, dict):
            continue
        name = item.get("name") or item.get("context")
        if not name:
            continue
        row = {"name": name, "state": check_state(item), "url": item.get("detailsUrl") or item.get("targetUrl")}
        have = out.get(name)
        if have is None:
            out[name] = dict(row, runs=1)
            continue
        have["runs"] += 1
        if RANK[row["state"]] > RANK[have["state"]]:
            have.update(state=row["state"], url=row["url"])
    return list(out.values())


def review_state(view):
    d = str(view.get("reviewDecision") or "").upper()
    return {"APPROVED": "approved", "CHANGES_REQUESTED": "changes-requested", "REVIEW_REQUIRED": "required"}.get(d, "none")


def pr_state(view):
    s = str(view.get("state") or "OPEN").upper()
    if s == "MERGED":
        return "merged"
    if s == "CLOSED":
        return "closed"
    return "draft" if view.get("isDraft") else "open"
