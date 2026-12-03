#!/usr/bin/env python3
"""chopchop land: stay with a feature's PRs until a person can merge them.

Usage
  chopchop_land.py --start [REF]                    find the PRs, write land.json, catch up on what happened
  chopchop_land.py --refresh [REF]                  look once now: PRs, checks, comments, base, other commits
  chopchop_land.py --watch [REF] [--every 60] [--for 1800]   look again and again until something needs a move
  chopchop_land.py --status [REF]                   where it stands, and the one next move
  chopchop_land.py --stop [REF]                     watching off

REF is a feature (number, key, part of the name). With no REF: the only feature that has a land.json,
else the only feature. Every call ends with one `Next:` line.
--watch exits 0 when something needs a move, 2 when every PR is merged or closed, 3 when nothing came in
time, 1 when gh failed three times in a row.
Options: --feature REF, --json, --workspace PATH, --settle SECONDS.

It never merges or closes a PR, never force-pushes, never pushes to the base branch and never asks
for a token. Needs the tasks skill (and the comments skill for review threads) next to it.
Standard library only. Python 3.8+.
"""

import argparse
import json
import re
import signal
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILLS = HERE.parents[1]
TASKS_SCRIPTS = SKILLS / "tasks" / "scripts"
COMMENTS_SCRIPTS = SKILLS / "comments" / "scripts"
if not (TASKS_SCRIPTS / "chopchoplib" / "layout.py").is_file():
    sys.exit("Error: land needs the tasks skill next to it (%s not found)." % TASKS_SCRIPTS)
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(COMMENTS_SCRIPTS))
sys.path.insert(0, str(TASKS_SCRIPTS))

from chopchoplib import events, features, gitops, layout  # noqa: E402
from chopchoplib import config as configlib  # noqa: E402
from chopchoplib import tasks as tasklib  # noqa: E402
from chopchoplib.features import FeatureError  # noqa: E402
from landlib import gh, report, state  # noqa: E402
from landlib.state import now  # noqa: E402

try:  # the comments skill reads review threads with gh. Without it, land sees no comments
    from commentslib import hosts as threadhosts
    from commentslib import store as storelib
except ImportError:  # pragma: no cover
    threadhosts = storelib = None


class UsageError(Exception):
    """The call cannot be done as asked: exit 2."""


def emit(args, data, lines):
    if args.json:
        print(json.dumps(data, indent=2, ensure_ascii=False, default=str))
    else:
        print("\n".join(lines))


def read_json(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data


class Lock:
    """One writer at a time: --watch runs in the background while other calls change land.json."""

    def __init__(self, path):
        self.path, self.fh = Path(path), None

    def __enter__(self):
        try:
            import fcntl
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.fh = open(str(self.path), "a")
            fcntl.flock(self.fh, fcntl.LOCK_EX)
        except (ImportError, OSError):
            self.fh = None
        return self

    def __exit__(self, *exc):
        if self.fh:
            self.fh.close()
        return False


# --------------------------------------------------------------------------- git


def git(path, *args, check=False, timeout=600):
    code, out, err = gitops.git(path, *args, timeout=timeout)
    if check and code != 0:
        raise UsageError("git %s failed in %s: %s" % (" ".join(args), path, (err or out).splitlines()[-1:] or ""))
    return code, out, err


def current_branch(path):
    code, out, _ = git(path, "branch", "--show-current")
    return out if code == 0 and out else None


def dirty(path, ws=None):
    """Changed files in a repo, leaving out the chopchop workspace when it lives inside it."""
    code, out, _ = git(path, "diff", "--name-only", "--no-renames", "HEAD")
    files = out.splitlines() if code == 0 else []
    code, out, _ = git(path, "ls-files", "--others", "--exclude-standard")
    files = [f for f in dict.fromkeys(files + (out.splitlines() if code == 0 else [])) if f.strip()]
    if ws is not None:
        try:
            inside = Path(ws).resolve().relative_to(Path(path).resolve()).as_posix().rstrip("/") + "/"
            files = [f for f in files if not (f + "/").startswith(inside)]
        except ValueError:
            pass
    return files


# --------------------------------------------------------------------------- the feature and its config


class Ctx:
    """One feature's land state: workspace, config, layout and land.json."""

    def __init__(self, args, ref=None):
        self.args = args
        self.ws = configlib.find_workspace(args.workspace)
        if not (self.ws / configlib.CONFIG_FILE).is_file():
            raise UsageError("No chopchop.yaml in %s. Run /chopchop:init first." % self.ws)
        self.cfg = configlib.load(self.ws, strict=False)
        self.feature = self.pick(ref)
        self.fl = layout.feature(self.feature.path)
        self.wsl = layout.workspace(self.ws)
        self.land = state.load(self.fl.land_json, self.feature.name)
        self.lock = Lock(self.fl.work / "land" / ".lock")

    def pick(self, ref):
        ref = str(ref or "").strip()
        if ref:
            return features.resolve(self.ws, ref)
        all_f = features.all_features(self.ws)
        landed = [f for f in all_f if (layout.feature(f.path).land_json).is_file()]
        if len(landed) == 1:
            return landed[0]
        return features.resolve(self.ws, "")

    @property
    def dir(self):
        """Land's own files: briefs, packs, answers."""
        return self.fl.work / "land"

    @property
    def report(self):
        """land.md in v2. A v1 feature keeps comments.md for the comments skill, so land writes work/land.md."""
        return self.fl.land if self.fl.is_v2 else self.fl.work / "land.md"

    def title(self):
        meta = self.feature.meta or {}
        return str(meta.get("title") or self.feature.slug.replace("-", " "))

    def opts(self):
        o = self.cfg.land()
        o.update(self.cfg.limits())
        return o

    def auto(self):
        data = read_json(self.fl.auto)
        return data if isinstance(data, dict) else {}

    def workdir(self, repo):
        """Where chopchop works on a repo's PR branch: the feature's worktree, else the repo itself."""
        wt = self.wsl.worktree(self.feature, repo)
        if (wt / ".git").exists():
            return wt
        try:
            return Path(self.cfg.repo(repo).path)
        except configlib.ConfigError:
            pass
        r = (self.auto().get("repos") or {}).get(repo)
        if isinstance(r, dict) and r.get("path"):
            return Path(r["path"])
        return None

    def save(self):
        state.decide(self.land, self.opts())
        state.save(self.fl.land_json, self.land)
        self.report.parent.mkdir(parents=True, exist_ok=True)
        self.report.write_text(report.render(self.land, self.title()), encoding="utf-8")

    def log(self, kind, text, **extra):
        events.log(self.feature.path, kind, text, **extra)


def next_lines(land):
    n = land.get("next") or {}
    if n.get("who") == "chopchop" and n.get("cmd"):
        return ["Next:     %s   (%s)" % (n["cmd"], n.get("say"))]
    if n.get("who") == "reviewers":
        return ["Next:     --watch   (%s)" % n.get("say")]
    if land.get("state") == "merged":
        return ["Next:     /chopchop:lessons %d to sort the lessons, then /chopchop:learn to refresh the system map."
                % int(land.get("number") or 0)]
    if land.get("state") == "ready":
        return ["Next:     tell the user: ready to merge. A person merges. Then --watch to see the merge."]
    return ["Next:     the user decides. %s" % (n.get("say") or land.get("text") or "")]


def status_lines(ctx):
    land = ctx.land
    lines = ["Feature:  %s" % ctx.feature.name, "State:    %s. %s" % (land["state"], land.get("text") or "")]
    for p in sorted(land["prs"], key=lambda x: x.get("order") or 0):
        checks = ", ".join("%s %s" % (c["name"], c["state"]) for c in p["checks"]) or "no checks yet"
        lines.append("PR:       %s · %s · review %s · %s" % (p["id"], p["state"], p.get("review") or "none", checks))
    counts = {}
    for c in land["comments"]:
        counts[c["state"]] = counts.get(c["state"], 0) + 1
    if counts:
        lines.append("Comments: %s" % ", ".join("%d %s" % (n, s) for s, n in sorted(counts.items())))
    lines.append("Report:   %s" % ctx.report)
    return lines


# --------------------------------------------------------------------------- finding the PRs


def branch_names(ctx):
    """Branch names the feature's PRs may come from: the build branches and the feature branch."""
    names = []
    if ctx.args.branch:
        names.append(ctx.args.branch)
    auto = ctx.auto()
    for r in (auto.get("repos") or {}).values():
        if isinstance(r, dict) and r.get("build_branch"):
            names.append(r["build_branch"])
    names.append(auto.get("feature_branch"))
    names.append(features.read_front_matter(ctx.fl.tasks_dir / "plan.md").get("feature_branch"))
    return [n for n in dict.fromkeys(names) if n]


def known_prs(ctx):
    """(repo, url) of PRs the feature already knows: auto.json and the task files."""
    out = []
    if storelib is not None:
        for item in storelib.feature_prs(ctx.feature):
            repo = item.get("repo")
            if not repo:
                repo = storelib.pick_repo_name(storelib.parse_pr_url(item["url"]), list(ctx.cfg.repos()))
            out.append((repo, item["url"]))
    return out


def gh_prs(ctx):
    """(repo, url) of PRs gh finds by branch, for a feature whose PRs chopchop did not write down."""
    out = []
    for name, repo in ctx.cfg.repos().items():
        for branch in branch_names(ctx):
            try:
                found = gh.pr_list(branch, cwd=ctx.workdir(name) or repo.path)
            except gh.GhError:
                continue
            found = sorted(found, key=lambda x: str(x.get("state")).upper() != "OPEN")
            if found:
                out.append((name, found[0]["url"]))
                break
    return out


def add_prs(ctx, found):
    land, added = ctx.land, []
    order = {n: i + 1 for i, n in enumerate(ctx.cfg.repos())}
    have = {p["url"].rstrip("/") for p in land["prs"]}
    for repo, url in found:
        if url.rstrip("/") in have:
            continue
        m = re.search(r"/(\d+)/?$", url)
        number = int(m.group(1)) if m else 0
        pid = "%s#%d" % (repo, number)
        if state.pr(land, pid):
            continue
        p = state.new_pr(pid, repo, url.rstrip("/"), number, order=order.get(repo, len(order) + 1))
        land["prs"].append(p)
        have.add(p["url"])
        added.append(pid)
    land["prs"].sort(key=lambda p: p.get("order") or 0)
    return added


def slug_of(url):
    m = re.match(r"^https?://[^/]+/([^/]+/[^/]+)/pull/\d+", str(url or ""))
    return m.group(1) if m else None


# --------------------------------------------------------------------------- looking at the PRs


def git_look(ctx, p):
    """Fetch the PR's branch and base. Sets behind_base and foreign (commits on the remote we do not have)."""
    path = ctx.workdir(p["repo"])
    if path is None or not gitops.is_repo(path) or not p.get("branch"):
        return []
    refs = [r for r in (p["branch"], p.get("into")) if r]
    git(path, "fetch", "-q", "origin", *refs)
    out = []
    local = "refs/heads/%s" % p["branch"]
    if git(path, "rev-parse", "-q", "--verify", local)[0] != 0:
        return out
    remote = "refs/remotes/origin/%s" % p["branch"]
    foreign = []
    if git(path, "rev-parse", "-q", "--verify", remote)[0] == 0 and \
            git(path, "merge-base", "--is-ancestor", remote, local)[0] != 0:
        code, log, _ = git(path, "log", "--format=%h %an: %s", "%s..%s" % (local, remote))
        foreign = [l for l in log.splitlines() if l.strip()] if code == 0 else []
    if foreign and not p.get("foreign"):
        out.append("%s: %d commit(s) from someone else on %s." % (p["id"], len(foreign), p["branch"]))
    p["foreign"] = foreign
    base = "refs/remotes/origin/%s" % p.get("into")
    if p.get("into") and git(path, "rev-parse", "-q", "--verify", base)[0] == 0:
        behind = git(path, "merge-base", "--is-ancestor", base, local)[0] != 0
        if behind and not p.get("behind_base"):
            out.append("%s: the base %s moved." % (p["id"], p["into"]))
        p["behind_base"] = behind
    return out


def read_threads(ctx, p):
    """The PR's review threads, in the comments skill's shape. [] when that skill is not here."""
    if threadhosts is None:
        return []
    entry = {"id": p["id"], "repo": p["repo"], "url": p["url"], "slug": slug_of(p["url"]), "number": p["number"]}
    raw = threadhosts.fetch(entry)
    o = ctx.cfg.land()
    _, threads, _ = threadhosts.normalise(entry, raw, o.get("ignore") or (), o.get("keep") or ())
    if raw.get("me") and not ctx.land.get("me"):
        ctx.land["me"] = raw["me"]
    return threads


def refresh(ctx):
    """Look at every open PR once. Returns event lines. Raises gh.GhError when gh cannot answer."""
    land, out = ctx.land, []
    if not land.get("me"):
        land["me"] = gh.whoami()
    for p in land["prs"]:
        if p["state"] in ("merged", "closed"):
            continue
        view = gh.pr_view(p["url"])
        was, was_review, was_conflicts = p["state"], p.get("review"), p.get("conflicts")
        p["state"] = gh.pr_state(view)
        p["review"] = gh.review_state(view)
        p["branch"] = view.get("headRefName") or p.get("branch")
        p["into"] = view.get("baseRefName") or p.get("into")
        p["conflicts"] = str(view.get("mergeable") or "").upper() == "CONFLICTING"
        p["merge_state"] = str(view.get("mergeStateStatus") or "").lower() or None
        p["head_sha"] = view.get("headRefOid") or p.get("head_sha")
        if p["state"] != was and p["state"] in ("merged", "closed"):
            out.append("%s: %s." % (p["id"], p["state"]))
            ctx.log("merge" if p["state"] == "merged" else "land", "%s is %s." % (p["id"], p["state"]),
                    repo=p["repo"], pr=p["id"])
            if p["state"] == "merged":
                tasks_done(ctx, p)
            continue
        if p["review"] != was_review and p["review"] != "none":
            out.append("%s: review is %s." % (p["id"], p["review"]))
        if p["conflicts"] and not was_conflicts:
            out.append("%s: conflicts with %s." % (p["id"], p["into"]))
        for line in state.merge_checks(p, gh.checks(view)):
            out.append(line)
            ctx.log("check", line, repo=p["repo"], pr=p["id"])
            if line.endswith("passed when run again."):
                update_pr_text(ctx, p)
        out += git_look(ctx, p)
        fresh = state.merge_threads(land, p["id"], read_threads(ctx, p), land.get("me"), settle_seconds(ctx))
        for line in fresh:
            ctx.log("comment", line, repo=p["repo"], pr=p["id"])
        out += fresh
    land["watch"]["last"] = now()
    if land["prs"] and all(p["state"] == "merged" for p in land["prs"]):
        on_merged(ctx)
    return [l for l in out if l]


def update_pr_text(ctx, p):
    """Put land's part (flaky checks, follow-ups) into the PR text. The rest of the text stays as it is."""
    body = gh.pr_body(p["url"])
    new = report.with_block(body, report.pr_block(ctx.land, p))
    if new.strip() == body.strip():
        return False
    ctx.dir.mkdir(parents=True, exist_ok=True)
    tmp = ctx.dir / ("pr-%s.md" % re.sub(r"[^A-Za-z0-9]+", "-", p["id"]))
    tmp.write_text(new, encoding="utf-8")
    gh.pr_edit_body(p["url"], tmp)
    ctx.log("land", "%s: the PR text is updated." % p["id"], repo=p["repo"], pr=p["id"])
    return True


def settle_seconds(ctx):
    return state.SETTLE if ctx.args.settle is None else max(0, int(ctx.args.settle))


def tasks_done(ctx, p):
    """A merged PR finishes the feature's tasks in its repo. The tasks skill keeps the plan in step."""
    done = []
    for t in tasklib.load_tasks(ctx.fl.tasks_dir):
        if str(t.get("repo") or "") == p["repo"] and t.get("status") != "done":
            t.meta["status"] = "done"
            t.save()
            done.append(t.id)
    return done


def on_merged(ctx):
    """Every PR is merged: hand the worktrees back to the git helper and write the lesson candidates once."""
    land = ctx.land
    if land.get("lessons_written"):
        return
    try:  # stream B's worktree helper: removes the feature's worktrees. Without it, they stay
        from chopchoplib import worktrees  # noqa: WPS433
        for name in ("cleanup", "remove_feature", "remove"):
            fn = getattr(worktrees, name, None)
            if callable(fn):
                fn(ctx.ws, ctx.feature)
                break
    except Exception:  # noqa: BLE001  cleanup is a nicety: land is done either way
        pass
    land["lessons_written"] = True
    land["number"] = ctx.feature.number
    n = write_lessons(ctx)
    ctx.log("done", "Every PR of %s is merged.%s" % (ctx.feature.name, " %d lesson candidate(s)." % n if n else ""))


def write_lessons(ctx):
    """Lesson candidates (CONTRACTS 5.5) from what land saw. Returns how many were written."""
    return 0


# --------------------------------------------------------------------------- commands


def cmd_start(args, ctx):
    found = known_prs(ctx)
    if not found and not gh.ready():
        found = gh_prs(ctx)
    added = add_prs(ctx, found)
    first = not ctx.fl.land_json.is_file()
    ctx.land["number"] = ctx.feature.number
    since = (ctx.land.get("watch") or {}).get("last")
    lines = ["Feature:  %s" % ctx.feature.name]
    if added:
        lines.append("PRs:      %s" % ", ".join(added))
        ctx.log("land", "Land watches %s." % ", ".join(added))
    seen = []
    if ctx.land["prs"]:
        why = gh.ready()
        if why:
            raise gh.GhError("%s. land needs gh to read the PRs. Fetch the comments with /chopchop:comments "
                             "and its --ingest path instead." % why)
        seen = refresh(ctx)
    ctx.save()
    if not first and seen:
        lines.append("Caught up since %s:" % (since or "the last look"))
    lines += ["Event:    %s" % e for e in seen]
    lines += status_lines(ctx)[1:] + next_lines(ctx.land)
    emit(args, {"feature": ctx.feature.name, "added": added, "events": seen, "land": ctx.land}, lines)
    return 0


def cmd_refresh(args, ctx):
    seen = refresh(ctx)
    ctx.save()
    lines = ["Feature:  %s" % ctx.feature.name] + ["Event:    %s" % e for e in seen]
    lines += status_lines(ctx)[1:] + next_lines(ctx.land)
    emit(args, {"feature": ctx.feature.name, "events": seen, "land": ctx.land}, lines)
    return 0


def cmd_status(args, ctx):
    state.decide(ctx.land, ctx.opts())
    emit(args, {"feature": ctx.feature.name, "land": ctx.land}, status_lines(ctx) + next_lines(ctx.land))
    return 0


def cmd_stop(args, ctx):
    ctx.land["watch"]["on"] = False
    ctx.save()
    emit(args, {"watch": False}, ["Watching: off for %s." % ctx.feature.name] + next_lines(ctx.land))
    return 0


def cmd_watch(args, ref):
    """Look every --every seconds until something needs a move. Takes the lock only while it writes."""
    every, limit = max(0.05, args.every), max(0.0, args.for_)
    deadline = time.monotonic() + limit
    failures = 0

    def stop(signum, frame):
        raise KeyboardInterrupt

    old = signal.signal(signal.SIGTERM, stop)
    try:
        while True:
            ctx = Ctx(args, ref)
            with ctx.lock:
                ctx.land = state.load(ctx.fl.land_json, ctx.feature.name)
                if not ctx.land["watch"].get("on"):
                    ctx.land["watch"].update(on=True, since=now())
                try:
                    seen = refresh(ctx)
                    failures = 0
                except gh.GhError:
                    failures += 1
                    if failures >= 3:
                        raise
                    seen = None
                over = bool(ctx.land["prs"]) and all(p["state"] in ("merged", "closed") for p in ctx.land["prs"])
                if over:
                    ctx.land["watch"]["on"] = False
                ctx.save()
            n = ctx.land.get("next") or {}
            act = n.get("who") == "chopchop" and n.get("cmd") not in (None, "--watch")
            lines = ["Feature:  %s" % ctx.feature.name] + ["Event:    %s" % e for e in seen or []]
            data = {"feature": ctx.feature.name, "events": seen or [], "land": ctx.land}
            if over:
                emit(args, dict(data, result="finished"), lines + status_lines(ctx)[1:] + next_lines(ctx.land))
                return 2
            if seen or act:
                emit(args, dict(data, result="move"), lines + status_lines(ctx)[1:] + next_lines(ctx.land))
                return 0
            if time.monotonic() + every > deadline:
                emit(args, dict(data, result="quiet"), ["Quiet:    nothing new on %s in %d seconds." % (
                    ctx.feature.name, round(limit))] + next_lines(ctx.land))
                return 3
            time.sleep(every)
    except KeyboardInterrupt:
        print("Stopped:  no longer watching.")
        return 130
    finally:
        signal.signal(signal.SIGTERM, old)


# --------------------------------------------------------------------------- commit, push, local checks


def need_pr(ctx, pid):
    p = state.pr(ctx.land, pid) or state.pr_of_repo(ctx.land, pid)
    if p is None:
        raise UsageError("'%s' is not a PR of %s. PRs: %s." % (pid, ctx.feature.name,
                                                             ", ".join(x["id"] for x in ctx.land["prs"]) or "none"))
    return p


def need_check(p, name):
    c = next((c for c in p["checks"] if c["name"] == name), None)
    if c is None:
        raise UsageError("%s has no check named '%s'. Checks: %s." % (p["id"], name,
                                                                     ", ".join(x["name"] for x in p["checks"]) or "none"))
    return c


def workpath(ctx, p):
    """The checkout to work in for a PR, on the PR's own branch. Raises UsageError when it is not safe."""
    path = ctx.workdir(p["repo"])
    if path is None or not gitops.is_repo(path):
        raise UsageError("chopchop does not know where %s is checked out. Add it to chopchop.yaml under repos."
                         % p["repo"])
    branch = p.get("branch")
    if not branch or branch == p.get("into") or branch.lower() in gitops.PROTECTED:
        raise UsageError("'%s' is the base or a protected branch. chopchop never commits or pushes there." % branch)
    on = current_branch(path)
    if on != branch:
        raise UsageError("%s is on '%s', not on the PR branch '%s'. A person must check it out (or use the "
                         "feature's worktree)." % (path, on, branch))
    return Path(path)


def run_checks(ctx, repo, path):
    """(ok, text): every local check of the repo, from chopchop.yaml. No checks set counts as ok."""
    import subprocess
    try:
        cmds = dict(ctx.cfg.repo(repo).checks or {})
    except configlib.ConfigError:
        cmds = {}
    if not cmds:
        return True, "No local checks are set for %s in chopchop.yaml." % repo
    for name, cmd in cmds.items():
        try:
            out = subprocess.run(cmd, shell=True, cwd=str(path), capture_output=True, text=True, timeout=3600)
        except (OSError, subprocess.SubprocessError) as e:
            return False, "%s could not run: %s" % (name, e)
        if out.returncode != 0:
            tail = "\n".join(((out.stdout or "") + (out.stderr or "")).strip().splitlines()[-40:])
            return False, "Local check %s (%s) failed:\n%s" % (name, cmd, gh.scrub(tail))
    return True, "Local checks pass: %s." % ", ".join(cmds)


def push(ctx, p, path):
    """Push the PR branch. Never forced. A refused push means someone else pushed: pull them in first."""
    code, out, err = git(path, "push", "origin", "HEAD:refs/heads/%s" % p["branch"])
    if code != 0:
        raise UsageError("The push of %s was refused (%s). Someone else may have pushed: run --sync %s first. "
                         "chopchop never force-pushes." % (p["branch"], (err or out).splitlines()[-1:] or "", p["repo"]))
    ctx.log("push", "Pushed %s." % p["branch"], repo=p["repo"], pr=p["id"])


def commit_push(ctx, p, path, subject, files=None):
    """Commit what changed in the PR's checkout (never the chopchop workspace), push it, and return the short sha."""
    files = files if files is not None else dirty(path, ctx.ws)
    if not files:
        raise UsageError("Nothing changed in %s. The builder made no change to commit." % path)
    paths = list(files)
    git(path, "add", "-A", "--", *paths, check=True)
    git(path, "commit", "-q", "-m", subject, check=True)
    sha = git(path, "rev-parse", "--short", "HEAD")[1]
    ctx.log("commit", "%s %s" % (sha, subject), repo=p["repo"], pr=p["id"])
    push(ctx, p, path)
    return sha


# --------------------------------------------------------------------------- checks


def cmd_ready(args, ctx):
    p = need_pr(ctx, args.ready)
    if p["state"] != "draft":
        raise UsageError("%s is not a draft (it is %s)." % (p["id"], p["state"]))
    bad = [c["name"] for c in p["checks"] if c["state"] not in ("pass", "flaky")]
    if not p["checks"] or bad:
        raise UsageError("%s is not green yet: %s." % (p["id"], ", ".join(bad) or "no checks have run"))
    gh.pr_ready(p["url"])
    p["state"] = "open"
    ctx.log("land", "%s is ready for review. Every check passes." % p["id"], repo=p["repo"], pr=p["id"])
    ctx.save()
    emit(args, {"pr": p}, ["Ready:    %s is marked ready for review." % p["id"]] + next_lines(ctx.land))
    return 0


def stop_check(ctx, p, c, why):
    c["stopped"] = True
    c.pop("brief", None)
    ctx.log("stop", "%s: check %s stopped. %s" % (p["id"], c["name"], why), repo=p["repo"], pr=p["id"])


def cmd_fix_check(args, ctx):
    p = need_pr(ctx, args.fix_check[0])
    c = need_check(p, args.fix_check[1])
    if c["state"] != "fail":
        raise UsageError("Check %s of %s is %s, not failing." % (c["name"], p["id"], c["state"]))
    limit = ctx.cfg.limit("check_tries")
    if c["tries"] >= limit:
        stop_check(ctx, p, c, "It failed after %d tries." % c["tries"])
        ctx.save()
        emit(args, {"check": c}, ["Stopped:  check %s of %s failed %d times (limits.check_tries is %d)." % (
            c["name"], p["id"], c["tries"], limit), "Found:    %s" % (c.get("cause") or "no cause yet.")]
            + next_lines(ctx.land))
        return 0
    path = workpath(ctx, p)
    try:
        log = gh.failed_log(slug_of(p["url"]), c.get("url"))
    except gh.GhError as e:
        log = "gh could not give the log: %s" % e
    c["tries"] += 1
    c["acted"] = c.get("url")
    folder = ctx.dir / "checks"
    folder.mkdir(parents=True, exist_ok=True)
    stem = "%s-%s-%d" % (p["repo"], re.sub(r"[^A-Za-z0-9._-]+", "-", c["name"]).strip("-"), c["tries"])
    brief, answer = folder / (stem + ".md"), folder / (stem + ".answer.json")
    try:
        cmds = dict(ctx.cfg.repo(p["repo"]).checks or {})
    except configlib.ConfigError:
        cmds = {}
    lines = ["# Fix a failing check: %s on %s" % (c["name"], p["id"]), "",
             "Work in `%s`, on branch `%s`. It is checked out. Stay on it. Do not commit or push: chopchop does." % (
                 path, p["branch"]), "",
             "Try %d of %d for this check. Link: %s" % (c["tries"], limit, c.get("url") or "none"), "",
             "## 1. The cause first", "",
             "Read the log below. Say the cause in one sentence before you change anything.", "",
             "- A code cause: a test, the build, lint or types fail because of this change. Fix it in the code.",
             "  Keep the fix small and inside this PR. Never turn a test off and never weaken it to make it pass.",
             "- No code cause: the network, a timeout, a runner that died, a test that passes and fails with no",
             "  change. Change nothing.", "",
             "## 2. The fix", "",
             "Fix the cause, not the sign of it. Then run the local checks:", ""]
    lines += ["- `%s`" % cmd for cmd in cmds.values()] or ["- the repo's own test command"]
    lines += ["", "## 3. Answer", "", "Write `%s`:" % answer, "", "```json",
              '{"cause": "one sentence", "kind": "code or flaky or infra", "subject": "the commit subject, in the repo\'s style"}',
              "```", "", "## The log (the failed steps)", "", "```text"]
    lines += (log or "No log: this check is not a GitHub Actions run. Read it at the link above.").splitlines()[-200:]
    lines += ["```", ""]
    brief.write_text("\n".join(lines), encoding="utf-8")
    c["brief"], c["answer"] = str(brief), str(answer)
    ctx.log("check", "%s: check %s failed. Try %d of %d." % (p["id"], c["name"], c["tries"], limit),
            repo=p["repo"], pr=p["id"])
    ctx.save()
    emit(args, {"check": c, "brief": str(brief), "answer": str(answer)},
         ["Brief:    %s" % brief, "Answer:   %s" % answer,
          "Next:     start one chopchop:builder: \"Fix the failing check in %s.\" Then --check-done %s %s"
          % (brief, p["id"], state.q(c["name"]))])
    return 0


def cmd_check_done(args, ctx):
    p = need_pr(ctx, args.check_done[0])
    c = need_check(p, args.check_done[1])
    path = Path(args.file or c.get("answer") or "")
    answer = read_json(path) if str(path) else None
    if not isinstance(answer, dict) or not str(answer.get("cause") or "").strip():
        raise UsageError("No answer with a cause at %s. The builder writes {\"cause\", \"kind\", \"subject\"} there."
                         % path)
    kind = str(answer.get("kind") or "code").lower()
    c["cause"] = " ".join(str(answer["cause"]).split())
    work = workpath(ctx, p)
    lines = ["Cause:    %s" % c["cause"]]
    if kind in ("flaky", "infra"):
        if dirty(work, ctx.ws):
            raise UsageError("The builder says there is no code cause, but files changed in %s. Undo them first." % work)
        if c.get("rerun"):
            stop_check(ctx, p, c, "It failed again with no code cause.")
            lines.append("Stopped:  it failed again after one more run, with no code cause. The user decides.")
        elif gh.rerun(slug_of(p["url"]), c.get("url")):
            c.update(rerun=True, state="running")
            c.pop("brief", None)
            ctx.log("check", "%s: check %s runs one more time (no code cause)." % (p["id"], c["name"]),
                    repo=p["repo"], pr=p["id"])
            lines.append("Rerun:    check %s runs one more time." % c["name"])
        else:
            stop_check(ctx, p, c, "No code cause, and gh cannot run it again.")
            lines.append("Stopped:  no code cause and gh cannot run it again. The user decides.")
    else:
        ok, text = run_checks(ctx, p["repo"], work)
        if not ok:
            c["local_fails"] = int(c.get("local_fails") or 0) + 1
            ctx.save()
            emit(args, {"ok": False, "output": text}, ["Local:    %s" % text,
                 "Next:     send this output to the same builder, then --check-done %s %s again."
                 % (p["id"], state.q(c["name"]))])
            return 2
        subject = str(answer.get("subject") or "").strip() or "fix: make the %s check pass" % c["name"]
        sha = commit_push(ctx, p, work, subject)
        c.update(commit=sha, state="running")
        c.pop("brief", None)
        ctx.log("fix", "%s: check %s fixed in %s. %s" % (p["id"], c["name"], sha, c["cause"]),
                repo=p["repo"], pr=p["id"])
        lines += ["Local:    %s" % text, "Pushed:   %s on %s." % (sha, p["branch"])]
    ctx.save()
    emit(args, {"check": c}, lines + next_lines(ctx.land))
    return 0


# --------------------------------------------------------------------------- main


REF_ACTIONS = ["start", "refresh", "status", "stop"]
COMMANDS = {"start": cmd_start, "refresh": cmd_refresh, "status": cmd_status, "stop": cmd_stop}


def build_parser():
    p = argparse.ArgumentParser(prog="chopchop_land.py", description=__doc__.split("\n")[0],
                                formatter_class=argparse.RawDescriptionHelpFormatter,
                                epilog="\n".join(__doc__.split("\n")[2:]))
    for name in REF_ACTIONS:
        p.add_argument("--" + name, nargs="?", const="", metavar="REF")
    p.add_argument("--watch", nargs="?", const="", metavar="REF", help="look until something needs a move")
    p.add_argument("--ready", metavar="PR", help="mark a green draft PR ready for review")
    p.add_argument("--fix-check", nargs=2, metavar=("PR", "CHECK"), help="write the builder brief for a failing check")
    p.add_argument("--check-done", nargs=2, metavar=("PR", "CHECK"),
                   help="take the builder's answer: run it again (no code cause), or check, commit and push")
    p.add_argument("--file", metavar="FILE", help="with --check-done: the answer file, when not the one the brief named")
    p.add_argument("--every", type=float, default=60, metavar="SECONDS", help="with --watch: seconds between looks")
    p.add_argument("--for", dest="for_", type=float, default=1800, metavar="SECONDS", help="with --watch: give up after")
    p.add_argument("--settle", type=int, default=None, metavar="SECONDS",
                   help="a general comment must be quiet this long before chopchop acts (default %d)" % state.SETTLE)
    p.add_argument("--branch", metavar="NAME", help="with --start: the PR branch, when chopchop did not write it down")
    p.add_argument("--feature", metavar="REF", help="the feature (number, key, part of the name)")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.add_argument("--workspace", help="path to the _chopchop folder")
    return p


def actions_of(args, parser_actions):
    return [a for a in parser_actions if getattr(args, a.replace("-", "_"), None) not in (None, False)]


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    names = REF_ACTIONS + ["watch"] + [a for a in EXTRA]
    chosen = actions_of(args, names)
    try:
        if len(chosen) != 1:
            raise UsageError("Use one of --%s." % ", --".join(names))
        action = chosen[0]
        value = getattr(args, action.replace("-", "_"))
        ref = (value if action in REF_ACTIONS + ["watch"] else None) or args.feature
        if action == "watch":
            return cmd_watch(args, ref)
        ctx = Ctx(args, ref)
        with ctx.lock:
            ctx.land = state.load(ctx.fl.land_json, ctx.feature.name)
            fn = COMMANDS.get(action) or EXTRA[action]
            return fn(args, ctx)
    except (UsageError, configlib.ConfigError, FeatureError, gitops.GitError) as e:
        print("Error: %s" % e, file=sys.stderr)
        return 2
    except gh.GhError as e:
        print("Error: %s" % e, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


EXTRA = {"ready": cmd_ready, "fix-check": cmd_fix_check, "check-done": cmd_check_done}


if __name__ == "__main__":
    sys.exit(main())
