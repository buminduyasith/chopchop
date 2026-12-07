#!/usr/bin/env python3
"""chopchop land: stay with a feature's PRs until a person can merge them.

Usage
  chopchop_land.py --start [REF]                    find the PRs, write land.json, catch up on what happened
  chopchop_land.py --refresh [REF]                  look once now: PRs, checks, comments, base, other commits
  chopchop_land.py --watch [REF] [--every 60] [--for 540]    look while checks run, until something needs a move
  chopchop_land.py --status [REF]                   where it stands, and the one next move
  chopchop_land.py --stop [REF]                     watching off

REF is a feature (number, key, part of the name). Every command takes it the way the other chopchop
scripts do: a number after the command (`--pack 1`, `--fix-group G1 1`) or `--feature 1`. With no REF:
the only feature that has a land.json, the feature that holds the PR named (`--ready api#12`), else the
only feature. `--post` takes its ids as its value, so give the feature there with --feature.
Every call ends with one `Next:` line.
--watch exits 0 when something needs a move, 2 when every PR is merged or closed, 3 when checks still
run after --for seconds, 4 at once when only people can move (reviewers, a merge, the user), 1 when gh
failed three times in a row. It never holds the turn open to wait for a person.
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

from chopchoplib import events, features, gitops, layout, proof, review  # noqa: E402
from chopchoplib import config as configlib  # noqa: E402
from chopchoplib import tasks as tasklib  # noqa: E402
from chopchoplib.features import FeatureError  # noqa: E402
from landlib import gh, replies, report, state  # noqa: E402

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
    new = [f for f in (out.splitlines() if code == 0 else []) if not review.tool_leftover(f)]
    files = [f for f in dict.fromkeys(files + new) if f.strip()]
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
            raise UsageError("No chopchop.yaml in %s. Run the init skill first." % self.ws)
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
        pr = self.pr_hint()
        if pr:  # a PR id like api#12 names its feature
            hits = [f for f in landed if any(x.get("id") == pr for x in (state.load(
                layout.feature(f.path).land_json, f.name).get("prs") or []))]
            if len(hits) == 1:
                return hits[0]
        return features.resolve(self.ws, "")

    def pr_hint(self):
        a = self.args
        for v in (getattr(a, "ready", None), (getattr(a, "fix_check", None) or [None])[0],
                  (getattr(a, "check_done", None) or [None])[0], getattr(a, "fix_request", None)):
            if v:
                return str(v)
        return None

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
        was = self.land.get("state")
        state.decide(self.land, self.opts())
        if self.land["state"] != was and self.land["state"] in ("ready", "to_you", "stopped"):
            self.log("land", self.land["text"])
        state.save(self.fl.land_json, self.land)
        self.report.parent.mkdir(parents=True, exist_ok=True)
        self.report.write_text(report.render(self.land, self.title()), encoding="utf-8")

    def log(self, kind, text, **extra):
        events.log(self.feature.path, kind, text, **extra)


def agent_line(ctx, role, repo=None):
    """The model and effort chopchop.yaml gives this agent, as one line. [] when it leaves both out."""
    try:
        a = ctx.cfg.agent(role, repo)
    except Exception:  # noqa: BLE001  an unknown role: leave the parameters out
        return []
    parts = ["%s %s" % (k, a[k]) for k in ("model", "effort") if a.get(k)]
    return ["Agent:    chopchop:%s, %s" % (role, ", ".join(parts))] if parts else []


WATCH_FOR = 540  # seconds one --watch may hold the turn: it waits only for checks that are running


def waits_soon(land, at=None):
    """What chopchop itself waits for that ends soon: running checks, and fresh general comments that are
    still settling. [] means only people can move now (reviewers, a merge, the user)."""
    at = at or now()
    live = [p for p in land.get("prs") or [] if p.get("state") not in ("merged", "closed")]
    out = ["check %s" % c["name"] for p in live for c in p.get("checks") or [] if c.get("state") == "running"]
    out += ["the checks of the newest commit of %s" % p["id"] for p in live
            if p.get("head_sha") and p.get("checks_sha") != p.get("head_sha")]
    ids = {p["id"] for p in live}
    out += ["comment %s" % c["id"] for c in land.get("comments") or []
            if c.get("pr") in ids and c.get("state") == "new" and not state.settled(c, at)]
    return out


AGAIN = "End the turn. /chopchop:factory picks it up again."


def next_lines(land):
    n = land.get("next") or {}
    if n.get("who") == "chopchop" and n.get("cmd"):
        return ["Next:     %s   (%s)" % (n["cmd"], n.get("say"))]
    if n.get("who") == "reviewers":
        soon = waits_soon(land)
        if soon:
            return ["Next:     --watch   (%s It waits for %s, at most %d minutes.)" % (
                n.get("say"), ", ".join(soon[:3]), WATCH_FOR // 60)]
        return ["Waiting:  on the reviewers. %s" % n.get("say"), "Next:     nothing now. %s" % AGAIN]
    if land.get("state") == "merged":
        return ["Next:     /chopchop:factory %d sorts the lessons and refreshes the system map by itself."
                % int(land.get("number") or 0)]
    if land.get("state") == "ready":
        return ["Waiting:  on a person to merge.",
                "Next:     tell the user: ready to merge. A person merges. %s" % AGAIN]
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
                where = ctx.workdir(name) or repo.path
                found = gh.pr_list(branch, gitops.origin_slug(where), cwd=where)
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
    # chopchop knows its own comments by the ids it posted, not by login: a developer who reviews
    # their own PR (same login as chopchop) is a reviewer like any other. land.ignore still drops a login.
    _, threads, left = threadhosts.normalise(entry, raw, o.get("ignore") or (), o.get("keep") or (),
                                             posted=state.posted_ids(ctx.land))
    if raw.get("me") and not ctx.land.get("me"):
        ctx.land["me"] = raw["me"]
    p["left_out"] = left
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
        pushed = p.get("pushed_sha")
        if pushed and p["head_sha"] != pushed:
            path = ctx.workdir(p["repo"])
            newer = path is not None and gitops.is_repo(path) and p["head_sha"] and \
                git(path, "merge-base", "--is-ancestor", pushed, p["head_sha"])[0] == 0
            if not newer:  # GitHub does not show the commit land pushed yet: its checks are not in
                p["head_sha"] = pushed
        if p.get("head_sha") and p["head_sha"] == view.get("headRefOid"):
            p.pop("pushed_sha", None)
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
        fresh_checks = gh.checks(view)
        if p.get("head_sha") and p["head_sha"] != view.get("headRefOid"):
            fresh_checks = []  # the checks gh shows are the old head's
        if p.get("head_sha") and p.get("checks_sha") != p["head_sha"]:
            # a new head commit: a check it has not reported yet is not known to pass (trial 2, row 3)
            names = {c["name"] for c in fresh_checks}
            for c in p["checks"]:
                if c["name"] not in names:
                    c["state"] = "running"
        p["checks_sha"] = p.get("head_sha") if p.get("head_sha") == view.get("headRefOid") else p.get("checks_sha")
        if fresh_checks:
            p["had_checks"] = True
        for line in state.merge_checks(p, fresh_checks):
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


def update_pr_text(ctx, p, proof_part=None):
    """Put land's part (flaky checks, follow-ups) into the PR text, and the Proof part when it was written
    again. The rest of the text stays as it is."""
    body = gh.pr_body(p["url"])
    new = report.with_block(proof.with_section(body, proof_part) if proof_part else body, report.pr_block(ctx.land, p))
    if new.strip() == body.strip():
        return False
    ctx.dir.mkdir(parents=True, exist_ok=True)
    tmp = ctx.dir / ("pr-%s.md" % re.sub(r"[^A-Za-z0-9]+", "-", p["id"]))
    tmp.write_text(new, encoding="utf-8")
    gh.pr_edit_body(p["url"], tmp)
    ctx.log("land", "%s: the PR text is updated." % p["id"], repo=p["repo"], pr=p["id"])
    return True


def proof_after_fix(ctx, p, sha, what):
    """A fix is pushed after the proof: the Proof part of every open PR of the feature is written again,
    so its "Not proved" list is not left stale (trial 1 round 2, issue 26)."""
    part = proof.note_landed(ctx.feature, p["id"], sha, what)
    if not part:
        return
    for other in ctx.land["prs"]:
        if other.get("state") not in ("merged", "closed") and other.get("url"):
            try:
                update_pr_text(ctx, other, part)
            except gh.GhError as e:
                ctx.log("land", "%s: the Proof part was not updated: %s" % (other["id"], e), pr=other["id"])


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
    land["merged_at"] = now()  # the system map is refreshed after this (stage.read names the learn skill)
    land["number"] = ctx.feature.number
    n = write_lessons(ctx)
    ctx.log("done", "Every PR of %s is merged.%s" % (ctx.feature.name, " %d lesson candidate(s)." % n if n else ""))


def glob_for(path):
    """A glob for the folder of a file: src/refund/Service.java -> src/refund/**."""
    folder = str(path or "").rsplit("/", 1)[0] if "/" in str(path or "") else ""
    return (folder + "/**") if folder else "**/*"


def lesson_candidates(ctx):
    """(signal, source, proposal) for each thing worth learning from: CONTRACTS 5.5, the land signals."""
    out, land = [], ctx.land
    repo_of = {p["id"]: p["repo"] for p in land["prs"]}
    for c in land["comments"]:
        src = {"kind": "comment", "ref": c["id"], "url": c.get("url"), "text": c.get("body")}
        repo = repo_of.get(c["pr"])
        if c.get("verdict") in ("fix", "part") and c.get("commit"):
            out.append(("review_fix", src, {"lands_in": "rules/learned.yaml", "repo": repo, "for": glob_for(c.get("file")),
                                            "rule": c.get("fix") or c.get("why"), "text": None}))
        elif c.get("verdict") == "decline" and c["state"] == "replied":
            out.append(("decline_accepted", src, {"lands_in": "notes/learned.md", "repo": repo, "for": None,
                                                  "rule": None, "text": c.get("why")}))
    for p in land["prs"]:
        for c in p["checks"]:
            if c.get("commit") or c.get("fails"):
                out.append(("ci_after_local", {"kind": "check", "ref": "%s:%s" % (p["id"], c["name"]), "url": c.get("url"),
                                               "text": c.get("cause")},
                            {"lands_in": "config", "repo": p["repo"], "for": None, "rule": None,
                             "text": "CI check %s failed after the local checks passed: %s Add a local check that "
                                     "catches it." % (c["name"], c.get("cause") or "")}))
    return out


def write_lessons(ctx):
    """Write the lesson candidates to lessons/inbox/ unless learning.lessons is off. Returns how many."""
    if ctx.cfg.lessons() == "off":
        return 0
    from datetime import datetime
    stamp = datetime.now()
    inbox = ctx.wsl.lessons_inbox
    n = 0
    for signal_name, source, proposal in lesson_candidates(ctx):
        n += 1
        lid = "%s-%03d-%d" % (stamp.strftime("%Y%m%d-%H%M%S"), ctx.feature.number, n)
        data = {"version": 1, "id": lid, "created": stamp.strftime("%Y-%m-%dT%H:%M:%S"), "feature": ctx.feature.name,
                "signal": signal_name, "source": source, "proposal": proposal, "state": "candidate", "why": None,
                "decided_by": None, "decided": None}
        inbox.mkdir(parents=True, exist_ok=True)
        (inbox / (lid + ".json")).write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        ctx.log("lesson", "Lesson candidate %s (%s)." % (lid, signal_name))
    return n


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
            raise gh.GhError("%s. land needs gh to read the PRs. Fetch the comments with the comments skill "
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
            if seen is not None and not waits_soon(ctx.land):  # seen is None: gh failed, look again
                # only people can move now: do not hold the turn open for them
                emit(args, dict(data, result="people"), lines + status_lines(ctx)[1:] + next_lines(ctx.land))
                return 4
            if time.monotonic() + every > deadline:
                emit(args, dict(data, result="quiet"), ["Quiet:    %s still runs after %d seconds." % (
                    ", ".join(waits_soon(ctx.land)[:3]), round(limit)), "Next:     nothing now. %s" % AGAIN])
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
    """Push the PR branch. Never forced, never the base branch. A refused push means someone else pushed:
    pull them in first."""
    refused = gitops.push_refused(p.get("branch"), p.get("into") or ctx.cfg.land().get("pr_into"))
    if refused:
        raise UsageError(refused + ".")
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
    p["head_sha"] = p["pushed_sha"] = git(path, "rev-parse", "HEAD")[1]  # no "ready" until its checks are in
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
             "This PR is #%s (%s), from `%s` into `%s`. Some checks need what only exists once the PR is open, like "
             "a changelog line that ends with the PR number: use #%s." % (
                 p.get("number"), p.get("url"), p.get("branch"), p.get("into"), p.get("number")), "",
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
         ["Brief:    %s" % brief, "Answer:   %s" % answer] + agent_line(ctx, "builder", p["repo"]) +
         ["Next:     start one chopchop:builder: \"Fix the failing check in %s.\" Then --check-done %s %s"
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
        proof_after_fix(ctx, p, sha, "check %s: %s" % (c["name"], c.get("cause") or subject))
        c.pop("brief", None)
        ctx.log("fix", "%s: check %s fixed in %s. %s" % (p["id"], c["name"], sha, c["cause"]),
                repo=p["repo"], pr=p["id"])
        lines += ["Local:    %s" % text, "Pushed:   %s on %s." % (sha, p["branch"])]
    ctx.save()
    emit(args, {"check": c}, lines + next_lines(ctx.land))
    return 0


# --------------------------------------------------------------------------- review comments


AROUND = 12  # lines of code shown above and below a commented line


def code_around(ctx, p, c):
    """Numbered lines around a comment, from the PR's checkout. None when they cannot be read."""
    path = ctx.workdir(p["repo"])
    if not c.get("file") or path is None:
        return None
    f = Path(path) / c["file"]
    try:
        lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None
    at = int(c.get("line") or 1)
    lo, hi = max(1, at - AROUND), min(len(lines), at + AROUND)
    return "\n".join("%s%4d  %s" % (">" if n == at else " ", n, lines[n - 1]) for n in range(lo, hi + 1))


def rule_lines(ctx, repo, files):
    """The review rules that match these files (stream D's matcher). [] until that exists."""
    try:
        from chopchoplib import rules  # noqa: WPS433
        return rules.brief_lines(rules.match(ctx.ws, repo, files))
    except Exception:  # noqa: BLE001  no matcher yet, or broken rules: the triager reads the rules folder
        return []


def doc_lines(ctx):
    fl = ctx.fl
    out = []
    for label, path in (("Scope", fl.scope), ("Spec", fl.spec), ("Spec data", fl.spec_json), ("Tasks", fl.tasks_dir),
                        ("Review reports", fl.reviews_dir), ("Proof", fl.proof)):
        if Path(path).exists():
            out.append("- %s: `%s`" % (label, path))
    if ctx.wsl.rules_dir.is_dir():
        out.append("- Team rules: `%s`" % ctx.wsl.rules_dir)
    for policy in ctx.cfg.review_policy():
        out.append("- Review policy: `%s`" % policy)
    return out


def cmd_pack(args, ctx):
    at, land = now(), ctx.land
    live = {p["id"]: p for p in land["prs"] if p["state"] in ("draft", "open")}
    waiting = [c for c in land["comments"] if c["pr"] in live and c["state"] in ("new", "checking")]
    todo = [c for c in waiting if state.settled(c, at)]
    if todo:
        # a pack runs anyway: every waiting comment goes in, of all three kinds (inline, review body,
        # PR conversation), also one still settling. Trial 2, row 2: a conversation comment was left out.
        todo = waiting
    if not todo:
        emit(args, {"comments": []}, ["Pack:     no comment waits for a verdict."] + next_lines(land))
        return 0
    ctx.dir.mkdir(parents=True, exist_ok=True)
    pack, answer = ctx.dir / "pack.md", ctx.dir / "triage.json"
    limit = ctx.cfg.limit("push_back")
    out = ["# Land triage pack: %s" % ctx.feature.name, "",
           "Mode: land. Give each comment one verdict (fix, part, decline, answer, to_you, none), the facts",
           "behind it and the reply, as `agents/triager.md` says under \"Land mode\". Write `%s`." % answer, "",
           "## Where to look", ""] + doc_lines(ctx)
    for pid, p in live.items():
        out.append("- %s: `%s` on branch `%s` (into `%s`). Read history with git log, git blame, git show." % (
            pid, ctx.workdir(p["repo"]), p.get("branch"), p.get("into")))
    groups = [g for g in land["groups"] if not g.get("commit")]
    if groups:
        out += ["", "## Open groups (use an id to add a comment to one)", ""]
        out += ["- %s: %s" % (g["id"], g.get("title") or "") for g in groups]
    out += ["", "## Comments", ""]
    for c in todo:
        p = live[c["pr"]]
        files = [c["file"]] if c.get("file") else []
        out += ["### %s" % c["id"], "",
                "- From: %s%s. %s. %s" % (c["author"], " (a bot: same check as a person)" if c.get("bot") else "",
                                          "On %s:%s" % (c["file"], c["line"]) if c.get("file") else "A %s comment"
                                          % c.get("kind"), c.get("url") or ""),
                "- Pushed back so far: %d of %d." % (int(c.get("pushed_back") or 0), limit)]
        if c.get("was"):
            out.append("- Before: verdict %s. Our reply: %s" % (c["was"], c.get("reply") or "none"))
        out += ["", "> " + "\n> ".join(str(c["body"]).splitlines() or [""]), ""]
        for r in c.get("thread") or []:
            out += ["Reply from %s:" % r.get("author"), "", "> " + "\n> ".join(str(r.get("body")).splitlines() or [""]),
                    ""]
        code = code_around(ctx, p, c)
        if code:
            out += ["The code now:", "", "```text", code, "```", ""]
        out += ["- Rule: %s" % line for line in rule_lines(ctx, p["repo"], files)]
        c["state"] = "checking"
    out += ["", "## Answer shape", "", "```json",
            json.dumps({"mode": "land", "items": {todo[0]["id"]: {
                "verdict": "fix", "why": "R2 in the spec says a reason is never empty.",
                "facts": [{"kind": "code", "ref": "app/src/refund.py:3", "says": "No empty check."},
                          {"kind": "spec", "ref": "spec.md R2", "says": "A reason is 3 to 200 letters."}],
                "group": "G1", "fix": "Refuse an empty reason and add the test refuses_empty_reason.",
                "reply": "Fixed in {commit}. refund() now refuses an empty reason (test `refuses_empty_reason`).",
                "risk": None, "changes_design": False, "follow_up": None}},
                "groups": [{"id": "G1", "title": "Empty reason", "fix": "Check the reason.",
                            "files": ["app/src/refund.py"]}]}, indent=2),
            "```", ""]
    pack.write_text("\n".join(out), encoding="utf-8")
    ctx.save()
    emit(args, {"pack": str(pack), "answer": str(answer), "comments": [c["id"] for c in todo]},
         ["Pack:     %s (%d comment(s))" % (pack, len(todo)), "Answer:   %s" % answer] + agent_line(ctx, "triager") +
         ["Next:     start one chopchop:triager: \"Sort the review comments in %s (land mode).\" Then --triage %s"
          % (pack, answer)])
    return 0


def next_group_id(land):
    n = max([int(re.sub(r"\D", "", g["id"]) or 0) for g in land["groups"]] + [0])
    return "G%d" % (n + 1)


def cmd_triage(args, ctx):
    data = read_json(args.triage)
    if not isinstance(data, dict) or not isinstance(data.get("items"), dict):
        raise UsageError("%s is not a triage answer: it needs {\"items\": {...}, \"groups\": [...]}." % args.triage)
    land, opts = ctx.land, ctx.opts()
    checking = {c["id"]: c for c in land["comments"] if c["state"] in ("new", "checking")}
    problems, again, done = [], [], []
    rename = {}
    for g in data.get("groups") or []:
        if not isinstance(g, dict) or not g.get("id"):
            continue
        old = state.group(land, g["id"])
        gid = g["id"]
        if old is not None and old.get("commit"):
            gid = rename[g["id"]] = next_group_id(land)
            old = None
        if old is None:
            land["groups"].append({"id": gid, "title": g.get("title"), "fix": g.get("fix"), "files": g.get("files") or [],
                                   "tries": 0, "commit": None})
        else:
            old.update(title=g.get("title") or old.get("title"), fix=g.get("fix") or old.get("fix"),
                       files=sorted(set(old.get("files") or []) | set(g.get("files") or [])))
    for tid, item in data["items"].items():
        c = checking.get(tid)
        if c is None:
            problems.append("%s: not a comment that waits for a verdict." % tid)
            continue
        found = replies.check_item(tid, item, c)
        if found:
            c["tries"] = int(c.get("tries") or 0) + 1
            if c["tries"] >= 2:  # sent back once already: a person sees it, with the draft as a suggestion
                item = item if isinstance(item, dict) else {}
                c.update(verdict="to_you", state="to_you", suggested=item.get("verdict"), facts=item.get("facts") or [],
                         reply=item.get("reply"), why="The triager could not write a reply that passes the checks: %s"
                         % "; ".join(found))
                done.append(tid)
            else:
                problems += found
                again.append(tid)
            continue
        verdict, note = replies.enforce(c, item, int(opts.get("push_back", 1)))
        gid = rename.get(item.get("group"), item.get("group"))
        if verdict in ("fix", "part") and state.group(land, gid) is None:
            land["groups"].append({"id": gid, "title": item.get("why"), "fix": item.get("fix"), "files": [],
                                   "tries": 0, "commit": None})
        why = " ".join(x for x in (str(item.get("why") or "").strip(), note) if x) or None
        c.update(verdict=verdict, why=why, facts=item.get("facts") or [], reply=str(item.get("reply") or "").strip() or None,
                 group=gid if verdict in ("fix", "part") else None, fix=item.get("fix"),
                 follow_up=item.get("follow_up") if verdict == "part" else None,
                 risk=item.get("risk") or replies.risk_of(c.get("body")), suggested=item.get("verdict"))
        c["state"] = {"fix": "fixing", "part": "fixing", "decline": "reply_ready", "answer": "reply_ready",
                      "to_you": "to_you", "none": "done"}[verdict]
        if verdict == "none":
            c["reply"] = None
        ctx.log("triage", "%s: %s.%s" % (tid, verdict, " " + note if note else ""), pr=c["pr"])
        done.append(tid)
    missing = [tid for tid, c in checking.items() if c["state"] == "checking" and tid not in data["items"]]
    ctx.save()
    counts = {}
    for tid in done:
        v = state.comment(land, tid)["verdict"]
        counts[v] = counts.get(v, 0) + 1
    lines = ["Triage:   %d comment(s): %s." % (len(done), ", ".join("%d %s" % (n, v) for v, n in sorted(counts.items()))
                                                or "none")]
    lines += ["To you:   %s. %s" % (c["id"], c.get("why") or "") for c in land["comments"]
              if c["id"] in done and c["state"] == "to_you"]
    if missing:
        lines.append("Missing:  %s. Run --pack again for them." % ", ".join(missing))
    if problems:
        lines += ["Problem:  %s" % x for x in problems]
        lines.append("Next:     send these problems to the same triager once, then --triage %s again." % args.triage)
        emit(args, {"problems": problems, "again": again, "done": done}, lines)
        return 2
    posted, _, post_lines = post_allowed(ctx)
    ctx.save()
    emit(args, {"done": done, "missing": missing, "posted": posted}, lines + post_lines + next_lines(land))
    return 0


def group_comments(ctx, gid):
    g = state.group(ctx.land, gid)
    if g is None:
        raise UsageError("No group %s. Groups: %s." % (gid, ", ".join(x["id"] for x in ctx.land["groups"]) or "none"))
    members = [c for c in ctx.land["comments"] if c.get("group") == gid and c["state"] == "fixing"]
    if not members and not g.get("pr"):
        raise UsageError("Group %s has no comment to fix." % gid)
    if not members and g.get("commit"):
        raise UsageError("Group %s is fixed already (%s)." % (gid, g["commit"]))
    return g, members


def group_prs(ctx, g, members):
    """{pr id: pr} a group touches: the PRs of its comments, and the PR the user named (--fix-request)."""
    prs = {c["pr"]: state.pr(ctx.land, c["pr"]) for c in members}
    if g.get("pr") and g["pr"] not in prs:
        prs[g["pr"]] = state.pr(ctx.land, g["pr"])
    return prs


def cmd_fix_request(args, ctx):
    """A fix the user asks for on a PR with no review comment (trial 1, issue 23): it goes through the
    builder, the local checks and land's commit and push like any other fix. The chat never writes it."""
    p = need_pr(ctx, args.fix_request)
    if not (args.text or "").strip():
        raise UsageError("Say what to fix, in the user's words: --fix-request %s --text \"...\"" % p["id"])
    gid = next_group_id(ctx.land)
    ctx.land["groups"].append({"id": gid, "title": "A fix on %s" % p["id"], "fix": args.text.strip(),
                               "files": [], "tries": 0, "commit": None, "pr": p["id"], "by_user": True})
    ctx.log("fix", "%s: a fix on %s: %s" % (gid, p["id"], args.text.strip()[:120]), pr=p["id"])
    ctx.save()
    emit(args, {"group": gid, "pr": p["id"]}, ["Group:    %s on %s: %s" % (gid, p["id"], args.text.strip()),
                                              "Next:     --fix-group %s   (the builder fixes it, then --commit-group)"
                                              % gid])
    return 0


def check_cmds(ctx, repo):
    try:
        return dict(ctx.cfg.repo(repo).checks or {})
    except configlib.ConfigError:
        return {}


def cmd_fix_group(args, ctx):
    g, members = group_comments(ctx, args.fix_group)
    prs = group_prs(ctx, g, members)
    folder = ctx.dir / "fix"
    folder.mkdir(parents=True, exist_ok=True)
    brief = folder / ("%s.md" % g["id"])
    out = ["# Fix review comments: group %s" % g["id"], "", "%s" % (g.get("title") or ""), "",
           "One cause, one fix. Every comment below is answered by the same change. Do not commit or push: "
           "chopchop does.", "", "## Where", ""]
    for pid, p in prs.items():
        out.append("- %s: `%s`, branch `%s`. It is checked out. Stay on it." % (pid, ctx.workdir(p["repo"]),
                                                                                p.get("branch")))
    if g.get("fix"):
        out += ["", "## The fix", "", g["fix"]]
    if g.get("files"):
        out += ["", "Files: %s" % ", ".join("`%s`" % f for f in g["files"])]
    out += ["", "## The comments", ""] if members else ["", "No review comment goes with this fix.", ""]
    for c in members:
        out += ["### %s (%s)" % (c["id"], c["verdict"]), "",
                "%s on %s:%s said:" % (c["author"], c.get("file") or "the PR", c.get("line") or ""), "",
                "> " + "\n> ".join(str(c["body"]).splitlines() or [""]), "", "- Why: %s" % (c.get("why") or "")]
        out += ["- Fact (%s) %s: %s" % (f.get("kind"), f.get("ref"), f.get("says")) for f in c.get("facts") or []]
        if c.get("fix"):
            out.append("- Fix: %s" % c["fix"])
        if c.get("follow_up"):
            out.append("- Not in this PR (leave it): %s" % c["follow_up"])
        out.append("")
    for pid, p in prs.items():
        out += ["- Rule: %s" % line for line in rule_lines(ctx, p["repo"], [c["file"] for c in members
                                                                             if c["pr"] == pid and c.get("file")])]
    out += ["## Then", "", "Write a test that fails without the fix, then the fix. Run the local checks:"]
    for pid, p in prs.items():
        out += ["- %s: `%s`" % (p["repo"], cmd) for cmd in check_cmds(ctx, p["repo"]).values()]
    out += ["", "Say in one line what you changed and the commit subject, in the repo's own style.", ""]
    brief.write_text("\n".join(out), encoding="utf-8")
    g["brief"] = str(brief)
    ctx.save()
    emit(args, {"group": g, "brief": str(brief)},
         ["Brief:    %s" % brief] + agent_line(ctx, "builder", next(iter(prs.values()))["repo"]) +
         ["Next:     start one chopchop:builder: \"Fix the review comments in %s.\" Then "
          "--commit-group %s --message \"<subject>\"" % (brief, g["id"])])
    return 0


def cmd_commit_group(args, ctx):
    g, members = group_comments(ctx, args.commit_group)
    if not args.message:
        raise UsageError("Give the commit subject: --message \"...\" (the builder's commit line).")
    prs = group_prs(ctx, g, members)
    work = {pid: workpath(ctx, p) for pid, p in prs.items()}
    changed = {pid: dirty(path, ctx.ws) for pid, path in work.items()}
    if not any(changed.values()):
        raise UsageError("Nothing changed for group %s. The builder made no change." % g["id"])
    for pid, files in changed.items():
        if not files:
            continue
        ok, text = run_checks(ctx, prs[pid]["repo"], work[pid])
        if not ok:
            g["tries"] = int(g.get("tries") or 0) + 1
            if g["tries"] >= ctx.cfg.limit("fix_rounds"):
                for c in members:
                    c.update(state="to_you", verdict="to_you", why="%s The fix did not pass the local checks after %d "
                             "tries." % (c.get("why") or "", g["tries"]))
                ctx.save()
                emit(args, {"ok": False, "output": text}, ["Local:    %s" % text, "Stopped:  group %s goes to the user."
                                                           % g["id"]] + next_lines(ctx.land))
                return 2
            ctx.save()
            emit(args, {"ok": False, "output": text}, ["Local:    %s" % text,
                 "Next:     send this output to the same builder, then --commit-group %s again." % g["id"]])
            return 2
    shas = {}
    for pid, files in changed.items():
        if files:
            shas[pid] = commit_push(ctx, prs[pid], work[pid], args.message, files)
    first = next(iter(shas.values()))
    g["commit"] = ", ".join(shas.values())
    for pid, sha in shas.items():
        proof_after_fix(ctx, prs[pid], sha, g.get("title") or args.message)
    lines = ["Pushed:   %s" % ", ".join("%s on %s" % (sha, pid) for pid, sha in shas.items())]
    for c in members:
        c["commit"] = shas.get(c["pr"], first)
        c["reply"] = str(c.get("reply") or "Fixed in {commit}.").replace("{commit}", c["commit"])
        c["reply"] = c["reply"].replace(" The change does what the comment asks.", "")
        touched = changed.get(c["pr"]) or []
        if touched and len(replies.sentences(c["reply"])) < 2:  # trial 2, row 12: "Fixed in x." with no proof
            c["reply"] = "%s It changes %s." % (c["reply"].rstrip(), ", ".join("`%s`" % f for f in touched[:3]))
        bad = replies.check_reply(c["verdict"], c["reply"])
        c["state"] = "reply_ready" if not bad else "to_you"
        if bad:
            c["why"] = "%s The reply needs a person: %s" % (c.get("why") or "", "; ".join(bad))
        ctx.log("fix", "%s: fixed in %s." % (c["id"], c["commit"]), pr=c["pr"])
    ctx.save()
    posted, _, post_lines = post_allowed(ctx)
    ctx.save()
    emit(args, {"group": g, "commits": shas, "posted": posted}, lines + post_lines + next_lines(ctx.land))
    return 0


def post_one(ctx, c, body):
    p = state.pr(ctx.land, c["pr"])
    entry = {"id": p["id"], "slug": slug_of(p["url"]), "number": p["number"], "url": p["url"]}
    if threadhosts is None:
        raise UsageError("The comments skill is not next to land, so it cannot post replies.")
    try:
        link = threadhosts.post_reply(entry, {"kind": c.get("kind") or "inline", "id": c["id"]}, body)
    except threadhosts.GhError as e:
        raise gh.GhError(str(e))
    c.update(state="replied", posted=link, reply=body, seen_replies=len(c.get("thread") or []) + 1)
    pid = state.posted_id(link)
    if pid:
        ctx.land.setdefault("posted_ids", [])
        if pid not in ctx.land["posted_ids"]:
            ctx.land["posted_ids"].append(pid)
    if c.get("verdict") == "decline":
        c["pushed_back"] = int(c.get("pushed_back") or 0) + 1
    if c.get("verdict") == "part" and c.get("follow_up"):
        if not any(f.get("comment") == c["id"] for f in ctx.land["follow_ups"]):
            ctx.land["follow_ups"].append({"comment": c["id"], "pr": p["id"], "text": c["follow_up"], "url": c.get("url")})
        update_pr_text(ctx, p)
    ctx.log("reply", "%s: replied (%s)." % (c["id"], c.get("verdict")), pr=c["pr"])
    return link


def post_allowed(ctx, want=None, yes=False):
    """Post every ready reply land.replies allows (all of them with the user's yes). Returns (posted, held,
    lines). --triage and --commit-group call it too, so a reply the setting allows is never held back by
    the chat (trial 2, row 8)."""
    mode = ctx.cfg.land()["replies"]
    ready = [c for c in ctx.land["comments"] if c["state"] == "reply_ready"]
    if want:
        unknown = [x for x in want if x not in {c["id"] for c in ready}]
        if unknown:
            raise UsageError("Not ready to post: %s." % ", ".join(unknown))
        ready = [c for c in ready if c["id"] in want]
    posted, held, lines = [], [], []
    for c in ready:
        if not (yes or state.may_post(c, mode)):
            held.append(c)
            continue
        risk = c.get("risk") or replies.risk_of(c.get("body"))
        if not yes and c.get("verdict") in ("decline", "part") and risk:
            c.update(state="to_you", verdict="to_you", suggested=c.get("verdict"),
                     why="%s It is about %s. chopchop never declines that by itself." % (c.get("why") or "", risk))
            continue
        bad = replies.check_reply(c["verdict"], c["reply"])
        if bad or "{commit}" in str(c["reply"]):
            c.update(state="to_you", why="%s The reply needs a person: %s" % (c.get("why") or "", "; ".join(bad)))
            continue
        post_one(ctx, c, c["reply"])
        posted.append(c["id"])
        lines.append("Posted:   %s: %s" % (c["id"], c["reply"]))
    for c in held:
        lines.append("Waiting:  %s (%s): %s" % (c["id"], c["verdict"], c["reply"]))
    if held:
        lines.append("Ask:      land.replies is %s. Show these to the user. Only after a yes: --post %s --yes"
                     % (mode, ",".join(c["id"] for c in held)))
    return posted, held, lines


def cmd_post(args, ctx):
    want = [x.strip() for x in (args.post or "").split(",") if x.strip()]
    posted, held, lines = post_allowed(ctx, want, args.yes)
    ctx.save()
    emit(args, {"posted": posted, "held": [c["id"] for c in held]}, lines + next_lines(ctx.land))
    return 0


def cmd_decide(args, ctx):
    """The user's answer on a comment that went to them: post, reply (their own words), fix or skip."""
    cid, call = args.decide
    c = state.comment(ctx.land, cid)
    if c is None or c["state"] not in ("to_you", "reply_ready"):
        raise UsageError("%s does not wait for your call." % cid)
    call = call.lower()
    if call == "post":
        if not c.get("reply") or "{commit}" in c["reply"]:
            raise UsageError("%s has no reply to post. Say the words: --decide %s reply --text \"...\"" % (cid, cid))
        c["verdict"] = c.get("suggested") if c.get("suggested") in ("decline", "answer", "part") else "answer"
        link = post_one(ctx, c, c["reply"])
        lines = ["Posted:   %s: %s" % (cid, link)]
    elif call == "reply":
        if not args.text:
            raise UsageError("Give the words: --decide %s reply --text \"...\"" % cid)
        c["verdict"] = "answer" if c.get("verdict") in (None, "to_you") else c["verdict"]
        link = post_one(ctx, c, args.text.strip())
        lines = ["Posted:   %s: %s (your words)" % (cid, link)]
    elif call == "fix":
        gid = c.get("group")
        if not gid or state.group(ctx.land, gid) is None or state.group(ctx.land, gid).get("commit"):
            gid = next_group_id(ctx.land)
            ctx.land["groups"].append({"id": gid, "title": "A fix the user asked for: %s" % c["id"],
                                       "fix": args.text or c.get("fix") or c["body"], "files": [], "tries": 0,
                                       "commit": None})
        c.update(verdict="fix", state="fixing", group=gid, decided_by="you")
        if not str(c.get("reply") or "").startswith("Fixed in {commit}."):
            c["reply"] = "Fixed in {commit}."  # the files it changes are added after the commit
        lines = ["Fix:      %s goes to group %s." % (cid, gid)]
    elif call == "skip":
        c.update(state="done", decided_by="you")
        lines = ["Skip:     %s gets no reply." % cid]
    else:
        raise UsageError("The call is post, reply, fix or skip.")
    ctx.log("answer", "%s: the user said %s." % (cid, call), pr=c["pr"])
    ctx.save()
    emit(args, {"comment": c}, lines + next_lines(ctx.land))
    return 0


# --------------------------------------------------------------------------- the base moved, someone else pushed


def unmerged(path):
    code, out, _ = git(path, "diff", "--name-only", "--diff-filter=U")
    return out.splitlines() if code == 0 else []


def merging(path):
    return git(path, "rev-parse", "-q", "--verify", "MERGE_HEAD")[0] == 0


def conflict_brief(ctx, p, path, files, what, note=None):
    """Write the builder brief for a merge that needs a person's hands: conflicts, or checks that fail after it."""
    folder = ctx.dir / "merge"
    folder.mkdir(parents=True, exist_ok=True)
    brief = folder / ("%s.md" % p["repo"])
    out = ["# Finish a merge: %s into %s" % (what, p["id"]), "",
           "Work in `%s`, on branch `%s`. A merge is in progress there. Do not commit, push, rebase or abort it: "
           "chopchop does the rest." % (path, p["branch"]), ""]
    if files:
        out += ["## Conflicts", "", "Each file below has conflict marks (<<<<<<<, =======, >>>>>>>). Keep what both "
                "sides meant: the base's change and this PR's change. Remove every mark.", ""]
        out += ["- `%s`" % f for f in files]
        out += ["", "Read both sides with `git diff`, `git log --merge -p <file>` and `git show MERGE_HEAD`.", ""]
    if note:
        out += ["## The local checks fail after the merge", "", "```text", note, "```", ""]
    out += ["## Then", "", "Run the local checks:"]
    out += ["- `%s`" % cmd for cmd in check_cmds(ctx, p["repo"]).values()] or ["- the repo's own test command"]
    out += ["", "Say in one line what you kept from each side.", ""]
    brief.write_text("\n".join(out), encoding="utf-8")
    p["merging"] = True
    p["merge_brief"] = str(brief)
    return brief


def start_merge(ctx, args, p, path, ref, what):
    """Merge ref into the PR branch. Clean and green: commit and push. Else a brief for the builder."""
    code, out, err = git(path, "merge", "--no-edit", "--no-ff", ref)
    files = unmerged(path)
    if code != 0 and not files:
        git(path, "merge", "--abort")
        raise UsageError("git could not merge %s into %s: %s" % (ref, p["branch"], (err or out).splitlines()[-1:]))
    if files:
        brief = conflict_brief(ctx, p, path, files, what)
        ctx.log("land", "%s: %d conflict(s) after merging %s." % (p["id"], len(files), what), repo=p["repo"], pr=p["id"])
        ctx.save()
        emit(args, {"conflicts": files, "brief": str(brief)},
             ["Conflict: %s" % ", ".join(files), "Brief:    %s" % brief] + agent_line(ctx, "builder", p["repo"]) + [
              "Next:     start one chopchop:builder: \"Finish the merge in %s.\" Then --merge-done %s"
              % (brief, p["repo"])])
        return 0
    ok, text = run_checks(ctx, p["repo"], path)
    if not ok:
        brief = conflict_brief(ctx, p, path, [], what, text)
        ctx.save()
        emit(args, {"ok": False, "brief": str(brief)}, ["Local:    %s" % text, "Brief:    %s" % brief,
             "Next:     start one chopchop:builder: \"Finish the merge in %s.\" Then --merge-done %s"
             % (brief, p["repo"])])
        return 0
    push(ctx, p, path)
    p.update(merging=False, conflicts=False, behind_base=False, foreign=[])
    ctx.log("land", "%s: merged %s in and pushed." % (p["id"], what), repo=p["repo"], pr=p["id"])
    ctx.save()
    emit(args, {"ok": True}, ["Merged:   %s into %s. %s Pushed." % (what, p["branch"], text)] + next_lines(ctx.land))
    return 0


def clean_start(ctx, p):
    path = workpath(ctx, p)
    if merging(path):
        raise UsageError("A merge is already in progress in %s. Finish it: --merge-done %s" % (path, p["repo"]))
    if dirty(path, ctx.ws):
        raise UsageError("%s has changes nobody committed. A person must look first." % path)
    return path


def cmd_sync(args, ctx):
    """Someone else pushed to the PR branch: pull their commits in. Never overwrite them."""
    p = need_pr(ctx, args.sync)
    path = clean_start(ctx, p)
    git(path, "fetch", "-q", "origin", p["branch"], check=True)
    remote = "refs/remotes/origin/%s" % p["branch"]
    count = len(p.get("foreign") or [])
    if git(path, "merge-base", "--is-ancestor", "HEAD", remote)[0] == 0:
        git(path, "merge", "--ff-only", "-q", remote, check=True)
        p["foreign"] = []
        ctx.log("land", "%s: pulled in %d commit(s) from someone else." % (p["id"], count), repo=p["repo"], pr=p["id"])
        ctx.save()
        emit(args, {"ok": True}, ["Pulled:   %d commit(s) from someone else into %s. Carry on from them." % (
            count, p["branch"])] + next_lines(ctx.land))
        return 0
    return start_merge(ctx, args, p, path, remote, "the new commits on %s" % p["branch"])


def cmd_merge_base(args, ctx):
    """The base moved (conflicts, or the branch must be up to date): merge the base in. Never rebase or force."""
    p = need_pr(ctx, args.merge_base)
    path = clean_start(ctx, p)
    git(path, "fetch", "-q", "origin", p["into"], check=True)
    return start_merge(ctx, args, p, path, "refs/remotes/origin/%s" % p["into"], "the base %s" % p["into"])


def cmd_merge_done(args, ctx):
    p = need_pr(ctx, args.merge_done)
    path = workpath(ctx, p)
    left = unmerged(path)
    files = dirty(path, ctx.ws)
    marked = []
    for f in files:
        try:
            text = (Path(path) / f).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if re.search(r"^(<<<<<<< |>>>>>>> |=======$)", text, re.M):
            marked.append(f)
    if marked:
        raise UsageError("Conflict marks are still in: %s. Send this to the same builder." % ", ".join(marked))
    ok, text = run_checks(ctx, p["repo"], path)
    if not ok:
        emit(args, {"ok": False, "output": text}, ["Local:    %s" % text,
             "Next:     send this output to the same builder, then --merge-done %s again." % p["repo"]])
        return 2
    if files or left:
        git(path, "add", "-A", "--", *(files or left), check=True)
    if merging(path):
        git(path, "commit", "-q", "--no-edit", check=True)
    elif files:
        git(path, "commit", "-q", "-m", args.message or "fix: make the checks pass after the merge", check=True)
    sha = git(path, "rev-parse", "--short", "HEAD")[1]
    push(ctx, p, path)
    p.update(merging=False, conflicts=False, behind_base=False, foreign=[])
    p.pop("merge_brief", None)
    ctx.log("land", "%s: the merge is done in %s and pushed." % (p["id"], sha), repo=p["repo"], pr=p["id"])
    ctx.save()
    emit(args, {"ok": True, "commit": sha}, ["Merged:   %s on %s. %s Pushed." % (sha, p["branch"], text)]
         + next_lines(ctx.land))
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
    p.add_argument("ref", nargs="?", metavar="FEATURE",
                   help="the feature (number, key, part of the name), as the other chopchop scripts take it")
    p.add_argument("--watch", nargs="?", const="", metavar="REF", help="look until something needs a move")
    p.add_argument("--ready", metavar="PR", help="mark a green draft PR ready for review")
    p.add_argument("--fix-check", nargs=2, metavar=("PR", "CHECK"), help="write the builder brief for a failing check")
    p.add_argument("--check-done", nargs=2, metavar=("PR", "CHECK"),
                   help="take the builder's answer: run it again (no code cause), or check, commit and push")
    p.add_argument("--pack", action="store_true", help="write the triager pack for the comments that wait")
    p.add_argument("--triage", metavar="FILE", help="check the triager's answer, enforce the rules, set the verdicts")
    p.add_argument("--fix-group", metavar="GROUP", help="write the builder brief for one group of comments")
    p.add_argument("--commit-group", metavar="GROUP", help="run the local checks, commit, push, fill in the replies")
    p.add_argument("--message", help="with --commit-group: the commit subject")
    p.add_argument("--post", nargs="?", const="", metavar="IDS", help="post the replies land.replies allows")
    p.add_argument("--yes", action="store_true", help="with --post: the user said yes to these replies")
    p.add_argument("--decide", nargs=2, metavar=("ID", "CALL"), help="the user's call on a comment: post, reply, fix, skip")
    p.add_argument("--fix-request", metavar="PR", help="a fix the user asks for on a PR, with --text: what to fix")
    p.add_argument("--text", help="with --decide reply: the user's own words. With --decide fix or --fix-request: "
                                  "what to fix")
    p.add_argument("--sync", metavar="REPO", help="pull in commits someone else pushed to the PR branch")
    p.add_argument("--merge-base", metavar="REPO", help="merge the PR's base into its branch (no rebase, no force)")
    p.add_argument("--merge-done", metavar="REPO", help="after the builder fixed the merge: checks, commit, push")
    p.add_argument("--file", metavar="FILE", help="with --check-done: the answer file, when not the one the brief named")
    p.add_argument("--every", type=float, default=60, metavar="SECONDS", help="with --watch: seconds between looks")
    p.add_argument("--for", dest="for_", type=float, default=WATCH_FOR, metavar="SECONDS",
                   help="with --watch: give up after (default %d)" % WATCH_FOR)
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
        ref = (value if action in REF_ACTIONS + ["watch"] else None) or args.ref or args.feature
        if args.ref and args.feature and str(args.ref) != str(args.feature):
            raise UsageError("Two features named: %s and --feature %s. Give one." % (args.ref, args.feature))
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


EXTRA = {"ready": cmd_ready, "fix-check": cmd_fix_check, "check-done": cmd_check_done, "pack": cmd_pack,
         "triage": cmd_triage, "fix-group": cmd_fix_group, "commit-group": cmd_commit_group, "post": cmd_post,
         "decide": cmd_decide, "sync": cmd_sync, "merge-base": cmd_merge_base, "merge-done": cmd_merge_done,
         "fix-request": cmd_fix_request}



if __name__ == "__main__":
    sys.exit(main())
