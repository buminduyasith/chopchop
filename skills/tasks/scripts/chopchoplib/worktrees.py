"""A git worktree per feature and repo, so the user's own checkout is never touched.

Where: _chopchop/.worktrees/<feature folder>/<repo> (layout.workspace(ws).worktree(feature, repo)).
The worktree is on the feature branch (feature/{key}-{slug}). Every task of the feature is
committed there, and the branch is pushed from there.

Safety rules:
- Never checks out, resets, stashes or cleans the user's checkout. `git worktree add` only adds.
- Never deletes a worktree with uncommitted or new files. Never deletes a branch.
- A folder in the way that git does not know is moved aside, never deleted (unless it is empty).
- Every call is safe to make twice: a worktree that is already right is left as it is.

The git model of a feature (model()):
- "worktree": the new model. No build branch, no task branches. The feature branch is built in
  the worktree and one PR per repo goes into the base branch.
- "build": the old model (v1 features, and runs that started with a build branch). The build
  branch is checked out in the user's checkout and the PR goes into the feature branch.
"""

import json
from datetime import datetime
from pathlib import Path

from . import events, gitops, layout

WORKTREE, BUILD = "worktree", "build"


def _ws(ws):
    return layout.workspace(ws)


def _name(feature):
    return getattr(feature, "name", None) or Path(str(feature)).name


def path(ws, feature, repo):
    """Where the worktree of this feature and repo lives (it may not exist)."""
    return _ws(ws).worktree(_name(feature), repo)


def _same(a, b):
    try:
        return Path(a).resolve() == Path(b).resolve()
    except OSError:
        return str(a) == str(b)


def listed(repo_path):
    """Every worktree git knows for a repo: [{"path", "branch", "head", "prunable", "locked", "main"}]."""
    code, out, _ = gitops.git(repo_path, "worktree", "list", "--porcelain")
    if code != 0:
        return []
    items, cur = [], None
    for line in out.splitlines() + [""]:
        if not line.strip():
            if cur:
                items.append(cur)
            cur = None
            continue
        key, _, value = line.partition(" ")
        if key == "worktree":
            cur = {"path": value, "branch": None, "head": None, "prunable": False, "locked": False,
                   "main": not items}
        elif cur is None:
            continue
        elif key == "branch":
            cur["branch"] = value[len("refs/heads/"):] if value.startswith("refs/heads/") else value
        elif key == "HEAD":
            cur["head"] = value
        elif key == "prunable":
            cur["prunable"] = True
        elif key == "locked":
            cur["locked"] = True
        elif key == "detached":
            cur["branch"] = None
    for item in items:
        if not item["prunable"] and not Path(item["path"]).exists():
            item["prunable"] = True  # older git does not say it
    return items


def _entry(repo_path, where):
    return next((w for w in listed(repo_path) if _same(w["path"], where)), None)


def checked_out_at(repo_path, branch):
    """The folder where this branch is checked out now (the user's checkout or a worktree), or None."""
    for w in listed(repo_path):
        if w["branch"] == branch and not w["prunable"]:
            return w["path"]
    return None


def _prune(repo_path):
    if any(w["prunable"] and not w["locked"] for w in listed(repo_path)):
        gitops.git(repo_path, "worktree", "prune")


def _pending(where):
    code, out, _ = gitops.git(where, "status", "--porcelain")
    return [l[3:] for l in out.splitlines() if l.strip()] if code == 0 else []


def find(ws, feature, repo, repo_path=None):
    """The worktree of a feature and repo, or None when there is none.

    {"repo", "path", "branch", "registered", "pending"}. registered is False for a folder git
    does not know (a stale one); repo_path is needed to tell."""
    where = path(ws, feature, repo)
    if not where.exists():
        return None
    info = {"repo": str(repo), "path": str(where), "branch": None, "registered": None, "pending": []}
    if repo_path is not None:
        entry = _entry(repo_path, where)
        info["registered"] = entry is not None
        if entry:
            info["branch"] = entry["branch"]
    if info["registered"] is not False and gitops.is_repo(where):
        info["branch"] = info["branch"] or gitops.git(where, "branch", "--show-current")[1] or None
        info["pending"] = _pending(where)
    return info


def list_all(ws, feature=None):
    """Every worktree folder under _chopchop/.worktrees/, or only those of one feature.
    [{"feature", "repo", "path", "branch", "pending"}]."""
    root = _ws(ws).worktrees_dir
    out = []
    if not root.is_dir():
        return out
    for fdir in sorted(p for p in root.iterdir() if p.is_dir()):
        if feature is not None and fdir.name != _name(feature):
            continue
        for rdir in sorted(p for p in fdir.iterdir() if p.is_dir()):
            ok = gitops.is_repo(rdir)
            out.append({"feature": fdir.name, "repo": rdir.name, "path": str(rdir),
                        "branch": (gitops.git(rdir, "branch", "--show-current")[1] or None) if ok else None,
                        "pending": _pending(rdir) if ok else [], "stale": not ok})
    return out


def work_path(ws, feature, repo, repo_path):
    """Where the code of this repo is worked on for the feature: its worktree when there is one,
    else the user's checkout (the old model)."""
    where = path(ws, feature, repo)
    return where if (where / ".git").exists() else Path(repo_path)


def _move_aside(where):
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    aside = where.with_name("%s.stale-%s" % (where.name, stamp))
    where.rename(aside)
    return aside


def make(ws, feature, repo, repo_path, branch, base, remote="origin", start=None, log=True):
    """Make (or find) the worktree of a feature and repo, on `branch`. Safe to call twice.

    The branch is used when it exists (locally, else from the remote). Else it is cut from the
    base branch: origin/<base> after a fetch when there is a remote, the local <base> when not.
    start: cut from this branch instead (a stacked feature); base stays the safety check.
    Returns {"status": created | exists | failed, "path", "branch", "message", "branch_made": bool}."""
    where = path(ws, feature, repo)
    res = {"status": "failed", "path": str(where), "branch": branch, "repo": str(repo), "branch_made": False}
    problem = gitops.safe_name(branch, base or "")
    if problem:
        return dict(res, message=problem)
    if not gitops.is_repo(repo_path):
        return dict(res, message="%s is not a git repo" % repo_path)

    _prune(repo_path)  # a worktree whose folder was deleted by hand still holds its branch
    entry = _entry(repo_path, where)
    if entry is not None:
        if entry["branch"] == branch:
            return dict(res, status="exists", message="worktree already there, on %s" % branch)
        return dict(res, message="the worktree at %s is on %s, not %s. chopchop leaves it alone. Check it, then "
                                 "remove it with git worktree remove." % (where, entry["branch"] or "a detached head", branch))
    elsewhere = checked_out_at(repo_path, branch)
    if elsewhere:
        return dict(res, message="%s is checked out in %s. chopchop never touches that checkout. Switch it to another "
                                 "branch, then run this again." % (branch, elsewhere))

    online = gitops.has_remote(repo_path, remote)
    if online:
        code, _, err = gitops.git(repo_path, "fetch", remote, base)
        if code != 0:
            return dict(res, message="could not fetch %s from %s: %s" % (base, remote, err))
        gitops.git(repo_path, "fetch", remote, branch)  # fine when it is not there
        if start:
            gitops.git(repo_path, "fetch", remote, start)
    moved = None
    if where.exists():
        if where.is_dir() and not any(where.iterdir()):
            where.rmdir()
        else:
            moved = _move_aside(where)
    where.parent.mkdir(parents=True, exist_ok=True)
    remote_ref = "refs/remotes/%s/%s" % (remote, branch)
    if gitops.local_branch_exists(repo_path, branch):
        cmd = ["worktree", "add", str(where), branch]
        how = "on the existing %s" % branch
    elif online and gitops.git(repo_path, "rev-parse", "--verify", "--quiet", remote_ref)[0] == 0:
        cmd = ["worktree", "add", "--track", "-b", branch, str(where), "%s/%s" % (remote, branch)]
        how = "on %s from %s" % (branch, remote)
    else:
        cut = start or base
        if online and gitops.git(repo_path, "rev-parse", "--verify", "--quiet",
                                 "refs/remotes/%s/%s" % (remote, cut))[0] == 0:
            cut = "%s/%s" % (remote, cut)
        if gitops.git(repo_path, "rev-parse", "--verify", "--quiet", cut + "^{commit}")[0] != 0:
            return dict(res, message="%s branch %s not found" % ("start" if start else "base", cut))
        cmd = ["worktree", "add", "--no-track", "-b", branch, str(where), cut]
        how = "on a new %s cut from %s" % (branch, cut)
        res["branch_made"] = True
    code, out, err = gitops.git(repo_path, *cmd)
    if code != 0:
        return dict(res, message="git worktree add failed: %s" % (err or out))
    msg = "worktree made %s" % how
    if moved:
        msg += ". A stale folder was in the way: moved to %s" % moved
    if not online:
        msg += " (no remote)"
    res.update(status="created", message=msg)
    if log:
        events.log(feature if hasattr(feature, "path") else _feature_dir(ws, feature), "worktree",
                   "Worktree for %s made at %s, %s." % (repo, where, how), repo=str(repo), branch=branch)
    return res


def _feature_dir(ws, feature):
    """The feature folder, for the event log, from a name."""
    name = _name(feature)
    return next((p for p in _ws(ws).feature_dirs() if p.name == name), _ws(ws).new_feature_dir(name))


def sync(where, branch, remote="origin"):
    """Bring commits someone else pushed to the feature branch into the worktree. Never force.

    Returns "up to date", "no remote", "merged the latest <remote>/<branch>", or raises
    gitops.GitError when the merge conflicts (the merge is undone first)."""
    if not gitops.has_remote(where, remote):
        return "no remote"
    gitops.git(where, "fetch", remote, branch)
    ref = "refs/remotes/%s/%s" % (remote, branch)
    if gitops.git(where, "rev-parse", "--verify", "--quiet", ref)[0] != 0:
        return "up to date"  # not pushed yet
    if gitops.git(where, "merge-base", "--is-ancestor", ref, "HEAD")[0] == 0:
        return "up to date"
    code, out, err = gitops.git(where, "merge", "--no-edit", "-q", ref)
    if code != 0:
        conflicts = gitops.git(where, "diff", "--name-only", "--diff-filter=U")[1].split()
        gitops.git(where, "merge", "--abort")
        raise gitops.GitError("Bringing the latest %s/%s into the worktree conflicts in: %s. The merge was undone. "
                              "A person must resolve it." % (remote, branch, ", ".join(conflicts) or err or out))
    return "merged the latest %s/%s" % (remote, branch)


def remove(ws, feature, repo, repo_path=None, log=True):
    """Remove the worktree of a feature and repo. The branch stays. Never removes uncommitted work.

    Returns {"status": removed | gone | kept | failed, "path", "message"}."""
    where = path(ws, feature, repo)
    res = {"repo": str(repo), "path": str(where)}
    if not where.exists():
        if repo_path is not None and gitops.is_repo(repo_path):
            _prune(repo_path)
        return dict(res, status="gone", message="no worktree")
    if not gitops.is_repo(where):
        if where.is_dir() and not any(where.iterdir()):
            where.rmdir()
            return dict(res, status="removed", message="empty folder removed")
        return dict(res, status="kept", message="%s is not a git worktree. Left as it is." % where)
    pending = _pending(where)
    if pending:
        return dict(res, status="kept", message="it has uncommitted or new files: %s. Left as it is."
                                                % ", ".join(pending[:5]))
    owner = repo_path
    if owner is None or not gitops.is_repo(owner):
        common = gitops.git(where, "rev-parse", "--path-format=absolute", "--git-common-dir")[1]
        owner = Path(common).parent if common else None
    if owner is None:
        return dict(res, status="failed", message="cannot find the repo of %s" % where)
    code, out, err = gitops.git(owner, "worktree", "remove", str(where))
    if code != 0:
        return dict(res, status="failed", message="git worktree remove failed: %s" % (err or out))
    if log:
        events.log(feature if hasattr(feature, "path") else _feature_dir(ws, feature), "worktree",
                   "Worktree for %s removed. The branch stays." % repo, repo=str(repo))
    return dict(res, status="removed", message="removed, the branch stays")


def cleanup(ws, feature, repo_paths=None):
    """After a merge: remove every worktree of the feature, keep the branches. For stream E (land).

    repo_paths: {repo: path of the user's checkout}, optional. Returns [remove() results]."""
    repo_paths = repo_paths or {}
    root = _ws(ws).worktrees_dir / _name(feature)
    names = sorted(set(repo_paths) | ({p.name for p in root.iterdir() if p.is_dir()} if root.is_dir() else set()))
    out = [remove(ws, feature, n, repo_paths.get(n)) for n in names]
    if root.is_dir() and not any(root.iterdir()):
        root.rmdir()
    return out


# --------------------------------------------------------------------------- which git model


def _plan_meta(feature_dir):
    from . import features
    return features.read_front_matter(layout.feature(feature_dir).tasks_dir / "plan.md")


def model(feature, auto_state=None, repo_paths=None, build_branch=None):
    """"worktree" or "build" for a feature. See the module notes.

    Order: a run in work/auto.json says it; then plan.md (git_model); then a v1 folder is "build";
    then a build branch that already exists in one of the repos is "build"; else "worktree"."""
    fdir = Path(getattr(feature, "path", feature))
    st = auto_state
    if st is None:
        f = layout.feature(fdir).auto
        try:
            st = json.loads(f.read_text(encoding="utf-8")) if f.is_file() else None
        except ValueError:
            st = None
    if isinstance(st, dict) and st.get("repos"):
        repos = list(st["repos"].values())
        if any(r.get("worktree") for r in repos):
            return WORKTREE
        if any(r.get("build_branch") and r.get("build_branch") != st.get("feature_branch") for r in repos):
            return BUILD
    said = str(_plan_meta(fdir).get("git_model") or "").strip()
    if said in (WORKTREE, BUILD):
        return said
    if layout.feature(fdir).version == layout.V1:
        return BUILD
    if build_branch:
        for p in (repo_paths or {}).values():
            if gitops.is_repo(p) and gitops.local_branch_exists(p, build_branch):
                return BUILD
    return WORKTREE

