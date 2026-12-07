"""Git and PR helpers: the feature branch, pushes, the repo's commit style, PRs with gh.

Safety rules: creates a branch only when it is new, and pushes only that one branch. Never
checks out, never merges, never force-pushes, never pushes to the base branch or a protected
branch. Never merges or closes a PR. Never asks for or prints a token.
"""

import re
import shutil
import subprocess
from pathlib import Path

PROTECTED = {"main", "master", "dev", "develop", "development", "release", "staging", "production"}


# A GitHub token, or the login part of a URL like https://x-access-token:ghs_xxx@github.com.
SECRET = re.compile(r"\b(gh[pousr]_[A-Za-z0-9_]{8,}|github_pat_[A-Za-z0-9_]{8,})|(?<=://)[^/@\s:]+:[^/@\s]+(?=@)")


class GitError(Exception):
    pass


def scrub(text):
    """The text with every token hidden. Errors from git and gh are scrubbed before anyone sees them."""
    return SECRET.sub("[hidden]", str(text or ""))


def git(path, *args, timeout=120):
    try:
        out = subprocess.run(["git"] + list(args), cwd=str(path), capture_output=True, text=True,
                             timeout=timeout)
    except (OSError, subprocess.SubprocessError) as e:
        raise GitError("git %s failed: %s" % (" ".join(args), e))
    return out.returncode, (out.stdout or "").strip(), scrub((out.stderr or "").strip())


def is_repo(path):
    return Path(path).is_dir() and git(path, "rev-parse", "--is-inside-work-tree")[0] == 0


def has_remote(path, remote="origin"):
    return git(path, "remote", "get-url", remote)[0] == 0


def local_branch_exists(path, name):
    return git(path, "rev-parse", "--verify", "--quiet", "refs/heads/" + name)[0] == 0


def remote_branch_exists(path, name, remote="origin"):
    code, out, _ = git(path, "ls-remote", "--heads", remote, "refs/heads/" + name)
    return code == 0 and bool(out)


def safe_name(name, base):
    if name == base or (name or "").lower() in PROTECTED:
        return "Branch name '%s' is a protected branch. chopchop never writes to it." % name
    if not name or "/" not in name:
        return "Branch name '%s' must have a prefix like feature/." % name
    if git(".", "check-ref-format", "refs/heads/" + name)[0] != 0:
        return "'%s' is not a valid branch name." % name
    return None


def create_branch(path, name, base, push=True, remote="origin", start=None):
    """Returns {"status": created | exists | failed, "message": ...}.

    start: cut from this branch instead of base (a stacked feature). base is still the safety check."""
    problem = safe_name(name, base)
    if problem:
        return {"status": "failed", "message": problem}
    if not is_repo(path):
        return {"status": "failed", "message": "%s is not a git repo" % path}

    online = has_remote(path, remote)
    if online:
        code, _, err = git(path, "fetch", remote, base)
        if code != 0:
            return {"status": "failed", "message": "could not fetch %s from %s: %s" % (base, remote, err)}
        if remote_branch_exists(path, name, remote):
            return {"status": "exists", "message": "already on %s, left as is" % remote}
    if local_branch_exists(path, name):
        return {"status": "exists", "message": "already exists locally, left as is (not pushed)"}

    if start and online and remote_branch_exists(path, start, remote):
        git(path, "fetch", remote, start)
        begin = "%s/%s" % (remote, start)
    elif start:
        begin = start  # a build branch that was never pushed: the local one
    else:
        begin = "%s/%s" % (remote, base) if online else base
    if git(path, "rev-parse", "--verify", "--quiet", begin + "^{commit}")[0] != 0:
        return {"status": "failed", "message": "base branch %s not found" % begin}
    code, _, err = git(path, "branch", "--no-track", name, begin)
    if code != 0:
        return {"status": "failed", "message": "git branch failed: %s" % err}

    if not online:
        return {"status": "created", "message": "created from %s (no remote, not pushed)" % begin}
    if not push:
        return {"status": "created", "message": "created from %s (not pushed: --no-push)" % begin}
    code, _, err = git(path, "push", "--set-upstream", remote, "refs/heads/%s:refs/heads/%s" % (name, name))
    if code != 0:
        return {"status": "failed", "message": "created locally but push failed: %s" % err}
    return {"status": "created", "message": "created from %s and pushed to %s" % (begin, remote)}


def push_refused(branch, base=None):
    """Why chopchop may not push this branch, or None. Every push in every script asks this first."""
    branch = str(branch or "").strip()
    if "/" not in branch or branch.lower() in PROTECTED:
        return "chopchop pushes only a branch with a prefix like feature/, never %s" % (branch or "no branch")
    if base and branch.lower() == str(base).strip().lower():
        return "%s is the base branch. chopchop never pushes the base branch" % branch
    return None


def push(path, branch, remote="origin", base=None):
    """Push one branch, never with force, never the base branch. Returns (ok, message)."""
    refused = push_refused(branch, base)
    if refused:
        return False, refused
    if not has_remote(path, remote):
        return False, "no %s remote" % remote
    code, out, err = git(path, "push", "-u", remote, "refs/heads/%s:refs/heads/%s" % (branch, branch))
    if code != 0:
        return False, "push failed: %s" % (((err or out).strip().splitlines() or ["no output"])[-1])
    return True, "pushed"


# --------------------------------------------------------------------------- commit style

CONVENTIONAL = re.compile(r"^[a-z]+(\([^)]*\))?!?: \S")
STYLE_MIN = 3  # fewer subjects than this: too few to tell a style


def recent_subjects(path, count=20):
    """The subjects of the last commits, merges left out."""
    code, out, _ = git(path, "log", "--no-merges", "-n", str(count), "--format=%s")
    return [l for l in out.splitlines() if l.strip()] if code == 0 else []


def commit_style(path):
    """How this repo writes commit subjects: {"conventional": True | False | None, "examples": [...]}.
    None means there are too few commits to tell."""
    subjects = recent_subjects(path)
    if len(subjects) < STYLE_MIN:
        return {"conventional": None, "examples": subjects[:5]}
    hits = sum(1 for s in subjects if CONVENTIONAL.match(s))
    return {"conventional": hits * 2 >= len(subjects), "examples": subjects[:5]}


def fit_subject(subject, style, kind="feat"):
    """Make a subject fit the repo's style: add `feat: ` in a conventional repo, drop the
    `type(scope): ` part in a repo that does not use it. Unknown style: as it is."""
    subject = (subject or "").strip()
    conventional = (style or {}).get("conventional")
    if conventional is True and not CONVENTIONAL.match(subject):
        if subject[:1].isupper() and subject[1:2].islower():
            subject = subject[:1].lower() + subject[1:]
        return "%s: %s" % (kind, subject)
    if conventional is False and CONVENTIONAL.match(subject):
        rest = subject.split(": ", 1)[1].strip()
        return rest[:1].upper() + rest[1:]
    return subject


# --------------------------------------------------------------------------- pull requests

PR_TEMPLATES = (".github/pull_request_template.md", "pull_request_template.md", "docs/pull_request_template.md",
                ".gitlab/merge_request_templates/default.md", ".azuredevops/pull_request_template.md")


def pr_template(path):
    """The repo's PR template file, or None. Names are matched in any case. A folder of templates
    (.github/PULL_REQUEST_TEMPLATE/) gives its first file."""
    root = Path(path)
    for rel in PR_TEMPLATES:
        folder = root / Path(rel).parent
        if not folder.is_dir():
            continue
        for f in sorted(folder.iterdir()):
            if f.is_file() and f.name.lower() == Path(rel).name:
                return f
    folder = root / ".github"
    if folder.is_dir():
        for sub in sorted(folder.iterdir()):
            if sub.is_dir() and sub.name.lower() == "pull_request_template":
                found = sorted(f for f in sub.iterdir() if f.is_file() and f.suffix.lower() == ".md")
                if found:
                    return found[0]
    return None


def gh_ready():
    """None when the gh command is there, else one plain line that says why not."""
    return None if shutil.which("gh") else "the gh command is not installed"


def gh(path, *args, timeout=120):
    """Run gh in a repo folder. Returns (code, stdout, stderr). Never prints or asks for a token."""
    try:
        out = subprocess.run(["gh"] + list(args), cwd=str(path), capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as e:
        return 1, "", "gh could not run: %s" % e
    return out.returncode, scrub((out.stdout or "").strip()), scrub((out.stderr or "").strip())


def _url(text):
    found = re.findall(r"https?://\S+", text or "")
    return found[-1] if found else None


REMOTE_URL = re.compile(r"^(?:[a-z+]+://)?(?:[^@/]+@)?([^/:]+)[:/]+(?:\d+/)?([^/]+)/([^/]+?)(?:\.git)?/?$", re.I)


def slug_of_url(url):
    """owner/name (github.com) or host/owner/name (another host) from a remote URL, or None."""
    m = REMOTE_URL.match(str(url or "").strip())
    if not m or "." not in m.group(1) and m.group(1) != "localhost":
        return None
    host, owner, name = m.group(1).lower(), m.group(2), m.group(3)
    return "%s/%s" % (owner, name) if host in ("github.com", "www.github.com") else "%s/%s/%s" % (host, owner, name)


def origin_slug(path, remote="origin"):
    """The repo every gh call about a PR names with --repo: the one the origin remote points to.

    Reads the URL as written (not after url.insteadOf), so a clone with an upstream remote, or a gh
    default set to another repo, never sends a PR to the wrong place. None when origin is not a
    hosted repo: then chopchop does not call gh for PRs at all."""
    code, out, _ = git(path, "config", "--get", "remote.%s.url" % remote)
    return slug_of_url(out) if code == 0 else None


def find_pr(path, head, base, slug=None):
    """The URL of the open PR from head into base, or None."""
    slug = slug or origin_slug(path)
    if not slug:
        return None
    code, out, _ = gh(path, "pr", "list", "--repo", slug, "--head", head, "--base", base, "--state", "open",
                      "--json", "url", "--jq", ".[0].url")
    return _url(out) if code == 0 else None


def open_pr(path, head, base, title, body_file, draft=True):
    """Open one PR from head into base with gh, or find the one that is open. Safe to call twice.

    Returns {"status": opened | exists | failed | no_gh, "url", "message"}."""
    if not base or base == head:
        return {"status": "failed", "url": None, "message": "no branch to open the PR into"}
    why = gh_ready()
    if why:
        return {"status": "no_gh", "url": None, "message": why}
    slug = origin_slug(path)
    if not slug:
        return {"status": "failed", "url": None,
                "message": "the origin remote is not a GitHub repo, so chopchop does not know where to open it"}
    url = find_pr(path, head, base, slug)
    if url:
        return {"status": "exists", "url": url, "message": "already open"}
    args = ["pr", "create", "--repo", slug, "--head", head, "--base", base, "--title", title,
            "--body-file", str(body_file)]
    if draft:
        args.append("--draft")
    code, out, err = gh(path, *args)
    url = _url(out)
    if code != 0 or not url:
        lines = [l for l in (err or out).splitlines() if l.strip()]
        return {"status": "failed", "url": None,
                "message": "gh pr create failed: %s" % (lines[-1] if lines else "exit %d" % code)}
    return {"status": "opened", "url": url, "message": "opened as a draft" if draft else "opened"}


PR_URL = re.compile(r"^https?://([^/]+)/([^/]+)/([^/]+)/pull/(\d+)")


def pr_patch_args(url, body_file):
    """gh api arguments that write a PR text through the REST API, from a file. `gh pr edit` fails on
    some repos ("Projects (classic) is being deprecated"), so chopchop never uses it (trial 2, row 4).
    None when the URL is not a PR link."""
    m = PR_URL.match(str(url or ""))
    if not m:
        return None
    import json as _json
    payload = Path(str(body_file) + ".json")
    payload.write_text(_json.dumps({"body": Path(body_file).read_text(encoding="utf-8")}), encoding="utf-8")
    host = m.group(1).lower()
    return (["api"] + ([] if host in ("github.com", "www.github.com") else ["--hostname", host]) +
            ["-X", "PATCH", "repos/%s/%s/pulls/%s" % (m.group(2), m.group(3), m.group(4)),
             "--input", str(payload), "--jq", ".html_url"])


def edit_pr_body(path, url, body_file):
    """Write a new PR text. Returns (ok, message)."""
    args = pr_patch_args(url, body_file)
    if args is None:
        return False, "%s is not a pull request link" % url
    code, out, err = gh(path, *args)
    return code == 0, ("updated" if code == 0 else "gh api PATCH failed: %s" % (err or out))
