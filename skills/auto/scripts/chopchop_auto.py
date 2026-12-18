#!/usr/bin/env python3
"""chopchop auto: build a feature's tasks one at a time, each one reviewed, then tested, then committed.

Usage
  chopchop_auto.py --plan [REF] [--max N] [--only T01,T02] [--repo NAME]   what a run would do, changes nothing
  chopchop_auto.py --start [REF] [same options] [--step | --wave] [--new]   make the build branches and the run
  chopchop_auto.py --next                       pick the next task and write the builder's brief
  chopchop_auto.py --review T02                 check the build, then write the review pack
  chopchop_auto.py --sort T02                   sort the review: another fix round, the tests, or stop
  chopchop_auto.py --test T02                   the test stage, after a clean review: pass to commit, fail to fix
  chopchop_auto.py --commit T02 [--message M] [--outside a,b]   commit the task on the build branch
  chopchop_auto.py --stop T02 --why "..."       stop a task: its repo waits for a person, the others go on
  chopchop_auto.py --retry T02 [--why "..."]    a person decided: start a stopped task again
  chopchop_auto.py --close failed --why "..."   end the run as failed: every open task is skipped
  chopchop_auto.py --finish                     push each build branch and write its PR text
  chopchop_auto.py --pr REPO URL                record a repo's PR: its tasks go to in-review
  chopchop_auto.py --status                     where the run is, and the next step

One build branch per repo, cut from the feature branch, one commit per task. One PR per repo
into the feature branch, never into the base branch. The run lives in work/auto.json, so a new
chat carries on with --status. --step pauses after each task, --wave (or auto.pause: wave in
chopchop.yaml) after each wave. --no-pause turns both off. Options: --feature REF, --json, --workspace PATH.

Needs the code and tasks skills next to this one. Standard library only. Python 3.8+.
"""

import argparse
import json
import re
import shlex
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILLS = HERE.parents[1]
CODE_SCRIPTS = SKILLS / "code" / "scripts"
for _need in (CODE_SCRIPTS / "chopchop_code.py", SKILLS / "tasks" / "scripts" / "chopchop_tasks.py"):
    if not _need.is_file():
        sys.exit("Error: auto needs the code and tasks skills next to it (%s not found)." % _need)
sys.path.insert(0, str(CODE_SCRIPTS))

import chopchop_code  # noqa: E402  (puts the tasks scripts on the path)
import chopchop_tasks  # noqa: E402
from codelib import profile  # noqa: E402
from chopchoplib import designdoc, events, features, gitops, plain, review, stage, worktrees  # noqa: E402
from chopchoplib import config as configlib  # noqa: E402
from chopchoplib import layout  # noqa: E402
from chopchoplib import rules as ruleslib  # noqa: E402
from chopchoplib import tasks as tasklib  # noqa: E402
from chopchoplib.config import ConfigError, find_workspace, load_config  # noqa: E402
from chopchoplib.features import FeatureError  # noqa: E402

STATE_FILE = "auto.json"
RUN_DIR = "auto"
REPORT = "report.json"
ACTIVE = ("building", "reviewing", "fixing", "reviewed", "ready")
TEST_TRIES = 3  # test stage failures of one task before it stops for a person
PR_MODES = ("draft", "ready", "push")
PAUSES = ("wave",)
CONVENTIONAL = re.compile(r"^[a-z]+(\([^)]*\))?!?: \S")
UsageError = chopchop_code.UsageError
KEEP = chopchop_code.KEEP
now = review.now


def emit(args, data, lines):
    if args.json:
        print(json.dumps(data, indent=2, ensure_ascii=False, default=str))
    else:
        print("\n".join(lines))


def settings(cfg, ws=None):
    """The run's options from chopchop.yaml. cfg is the Config, or the raw map from older callers."""
    c = chopchop_tasks.as_config(cfg, ws or (cfg.workspace if hasattr(cfg, "workspace") else "."))
    if c is None:
        return {"rounds": 2, "pr": "draft", "reviewer_model": None, "pause": None}
    o = c.auto_options()
    pr = o.get("pr") or "draft"
    pause = o.get("pause")
    return {"rounds": max(1, min(3, c.limit("fix_rounds"))), "pr": pr if pr in PR_MODES else "draft",
            "reviewer_model": reviewer_model(c), "pause": pause if pause in PAUSES else None}


def reviewer_model(c):
    """The model the code reviewer runs on, or None to use the chat's model.
    An old config sets it only with auto.reviewer_model, so the old shape's default is left out."""
    model = c.agent("reviewer")["model"]
    if c.shape == "old" and model == c.agent("default")["model"]:
        return None
    return model


def ids(text):
    return [p.strip().upper() for p in (text or "").split(",") if p.strip()]


def q(path):
    return shlex.quote(str(path))


# --------------------------------------------------------------------------- the run


class Run:
    def __init__(self, ws, cfg, feature):
        self.ws, self.cfg, self.feature = ws, cfg, feature
        self.layout = layout.feature(feature)
        self.work = self.layout.work
        self.file = self.layout.auto
        self.state = json.loads(self.file.read_text(encoding="utf-8")) if self.file.is_file() else None

    def save(self):
        self.work.mkdir(parents=True, exist_ok=True)
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        tmp.replace(self.file)
        chopchop_tasks.refresh(self.ws, self.feature, self.cfg)  # status.md shows the run

    def dir(self, tid):
        d = self.work / RUN_DIR / tid
        d.mkdir(parents=True, exist_ok=True)
        return d

    def task(self, tid, states=None):
        tid = tid.upper()
        t = self.state["tasks"].get(tid)
        if t is None:
            raise UsageError("%s is not in this run. Runs: %s" % (tid, ", ".join(self.state["queue"])))
        if states and t["state"] not in states:
            if t["state"] == "stopped":
                raise UsageError("%s is stopped: %s. When a person has decided to go on, start it again with "
                                 "--retry %s." % (tid, t.get("why") or "no reason given", tid))
            raise UsageError("%s is %s, not %s. Next: %s" % (tid, t["state"], " or ".join(states), next_step(self)))
        return tid, t

    def task_file(self, tid):
        return chopchop_code.reload(self.feature, tid)

    def repo(self, t):
        return self.state["repos"][t["repo"]]

    def verify_cmd(self, tid):
        """The full check: build, lint and tests (and e2e for a prove task). The test stage runs it."""
        return "python3 %s %s --verify --feature %d --workspace %s" % (
            q(CODE_SCRIPTS / "chopchop_code.py"), tid, self.feature.number, q(self.ws))

    def code_cmd(self, tid):
        """The code check before the review: build and lint, no tests. The builder runs it."""
        return self.verify_cmd(tid) + " --code-only"


def open_run(ws, args, need=True):
    cfg = configlib.load(ws)
    if args.feature:
        feature = features.resolve(ws, args.feature)
    else:
        runs = [f for f in features.all_features(ws) if f.layout.auto.is_file()]
        if len(runs) > 1:
            raise UsageError("More than one feature has an auto run: %s. Add --feature <number>."
                             % ", ".join(f.name for f in runs))
        feature = runs[0] if runs else features.resolve(ws, "")
    run = Run(ws, cfg, feature)
    if need and not run.state:
        raise UsageError("No auto run for %s yet. Start one with --plan, then --start." % feature.name)
    return run


def own_pending(path, ws):
    """Pending changes in a repo, leaving out the chopchop workspace when it lives inside it."""
    items = review.pending(path)
    try:
        inside = Path(ws).resolve().relative_to(Path(path).resolve())
    except ValueError:
        return items
    prefix = str(inside).replace("\\", "/").rstrip("/") + "/"
    return [x for x in items if not (x["path"] + "/").startswith(prefix)]


def known_risks(feature):
    """Risks the design already lists: section 10 of design.md, and the failure answers a person accepted."""
    out = []
    fl = layout.feature(feature.path)
    try:
        text = fl.design.read_text(encoding="utf-8")
        _, body = features.parse_front_matter(text)
        out += ["Design risk: %s" % line for line in designdoc.bullets(designdoc.section_text(body, 10), 10, 300)
                if line.strip().rstrip(".").lower() != "none"]
    except (OSError, ValueError):
        pass
    try:
        from chopchoplib import diagrams
        flow = json.loads(fl.flow.read_text(encoding="utf-8"))
        out += ["Flow message %s, %s: %s" % (r["n"], r["question"], r["answer"])
                for r in diagrams.failures(flow) if r.get("state") == "risk"]
    except (OSError, ValueError, KeyError, AttributeError):
        pass
    return out


def assumptions(feature):
    """The spec's assumptions: guesses a person should still confirm. Known, so not review findings."""
    try:
        spec = json.loads(layout.feature(feature.path).spec_json.read_text(encoding="utf-8"))
        return [str(a) for a in spec.get("assumptions") or []]
    except (OSError, ValueError, AttributeError):
        return []


def read_verify(feature, tid, name=None):
    f = layout.feature(feature).verify_dir / (name or "%s.json" % tid)
    return json.loads(f.read_text(encoding="utf-8")) if f.is_file() else None


def read_code_check(feature, tid):
    return read_verify(feature, tid, chopchop_code.CODE_CHECK % tid)


def review_fix_rounds(t):
    """How many times a review sent the task back for fixes. A run saved before this key: every round
    before this one asked for fixes, as the old loop did."""
    return t["review_fixes"] if "review_fixes" in t else max(t["round"] - 1, 0)


def read_report(run, tid):
    f = run.dir(tid) / REPORT
    if not f.is_file():
        raise UsageError("The builder wrote no report at %s. Ask it to finish, or start a new builder with %s."
                         % (f, run.dir(tid) / "brief.md"))
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
    except ValueError as e:
        raise UsageError("%s is not valid JSON: %s" % (f, e))
    if not isinstance(data, dict) or str(data.get("task", tid)).upper() != tid:
        raise UsageError("%s is not a report for %s." % (f, tid))
    return data


# --------------------------------------------------------------------------- plan


def order(all_tasks):
    """Open tasks, each after the tasks it depends on, lower waves first."""
    open_ = [t for t in all_tasks if t.get("status") in ("todo", "in-progress")]
    names = {t.id for t in open_}

    def wave(t):
        try:
            return int(t.get("wave") or 0)
        except (TypeError, ValueError):
            return 0

    rest = sorted(open_, key=lambda t: (wave(t), tasklib._id_number(t.id)))
    out, placed = [], set()
    while rest:
        pick = next((t for t in rest if all(d in placed for d in tasklib.as_list(t.get("depends_on")) if d in names)), None)
        if pick is None:
            return out + rest  # a loop in depends_on: the tasks check reports it
        out.append(pick)
        placed.add(pick.id)
        rest.remove(pick)
    return out


def make_plan(ws, cfg, feature, args):
    """What a run would do. Two git models (chopchoplib.worktrees.model):

    worktree (new features): tasks are committed on the feature branch, in the feature's worktree
    of each repo. The user's checkout is never touched. One PR per repo into land.pr_into.
    build (older features): a build branch per repo, cut from the feature branch, checked out in the
    user's checkout. One PR per repo into the feature branch."""
    all_tasks = tasklib.load_tasks(feature.path / tasklib.TASKS_DIR)
    if not all_tasks:
        raise UsageError("%s has no tasks yet. Cut them with the tasks skill first." % feature.name)
    conf = configlib.load(ws)
    by_id = {t.id: t for t in all_tasks}
    plan_meta, _ = chopchop_tasks.read_plan(feature, cfg)
    fb = plan_meta.get("feature_branch")
    patterns = conf.branches()
    repo_paths = {n: r.path for n, r in conf.repos().items()}
    model = worktrees.model(feature, repo_paths=repo_paths, build_branch=tasklib.build_branch_name(feature, patterns))
    in_tree = model == worktrees.WORKTREE
    build = fb if in_tree else tasklib.build_branch_name(feature, patterns)
    only = ids(args.only)
    who = {}
    queue, left_out, warnings, blockers = [], [], [], []
    for t in order(all_tasks):
        name = str(t.get("repo") or "")
        if (only and t.id not in only) or (args.repo and name != args.repo):
            continue
        if name not in who:
            who[name] = chopchop_code.me(repo_paths.get(name))
        why = None
        if t.get("owner") and t.get("owner") != who[name]:
            why = "owned by %s" % t.get("owner")
        for d in tasklib.as_list(t.get("depends_on")):
            dt = by_id.get(d)
            if why or (dt is not None and (dt.get("status") == "done" or d in queue)):
                continue
            if dt is not None and dt.get("repo") != name and dt.get("status") in ("in-progress", "in-review"):
                warnings.append("%s codes against the contract of %s (%s, %s)." % (t.id, d, dt.get("status"), dt.get("repo")))
                continue
            why = "needs %s (%s), which is not in this run" % (d, dt.get("status") if dt else "missing")
        if why:
            left_out.append({"task": t.id, "why": why})
        else:
            queue.append(t.id)
    if args.max:
        queue = queue[:args.max]
    if not queue:
        blockers.append("No task can run: every open task is left out, done or in review.")
    if not fb:
        blockers.append("The feature branch is not created yet. Run the tasks skill --branch, then --create.")
    base = plan_meta.get("base_branch") or conf.base_branch()
    if not in_tree:
        problem = gitops.safe_name(build, base or "")
        if problem:
            blockers.append("Build branch: %s Set branches.build in chopchop.yaml." % problem)

    repos = {}
    for tid in queue:
        name = str(by_id[tid].get("repo") or "")
        if name in repos:
            continue
        try:
            path, options = chopchop_code.repo_of(ws, cfg, name)
        except UsageError as e:
            blockers.append(str(e))
            continue
        path = repo_paths.get(name, path)
        where = worktrees.path(ws, feature, name) if in_tree else path
        info = {"path": str(where), "build_branch": build, "feature_branch": fb, "online": False, "exists": False}
        if in_tree:
            info.update(worktree=True, repo_path=str(path))
        repos[name] = info
        if not gitops.is_repo(path):
            blockers.append("%s is not a git repo (%s). Fix its path in chopchop.yaml." % (name, path))
            continue
        info["online"] = gitops.has_remote(path)
        if in_tree:
            info["exists"] = worktrees.find(ws, feature, name, path) is not None
            dirty = own_pending(where, ws) if info["exists"] and gitops.is_repo(where) else []
            if dirty:
                blockers.append("The %s worktree (%s) has uncommitted or new files: %s. A person must look first."
                                % (name, where, ", ".join(x["path"] for x in dirty[:5])))
        else:
            info["exists"] = gitops.local_branch_exists(path, build) or (info["online"] and gitops.remote_branch_exists(path, build))
            dirty = own_pending(path, ws)
            if dirty:
                blockers.append("%s has uncommitted or new files: %s. Commit, stash or remove them first."
                                % (name, ", ".join(x["path"] for x in dirty[:5])))
        if fb and not (gitops.local_branch_exists(path, fb) or (info["online"] and gitops.remote_branch_exists(path, fb))):
            blockers.append("The feature branch %s is not in %s. Run the tasks skill --branch --create." % (fb, name))
        if not info["online"]:
            warnings.append("%s has no origin remote, so its %s branch will not be pushed." % (name, "feature" if in_tree else "build"))
        meta, _ = profile.load(ws, name)
        if meta is None or not meta.get("test"):
            blockers.append("chopchop does not know how to test %s. Run the code skill --profile %s first." % (name, name))
        missing = [s["file"] for s in chopchop_code.style_files(path, options, ws) if not s["exists"]]
        if missing:
            blockers.append("Style file %s (repos.%s.style) is not there. Fix the path." % (", ".join(missing), name))
    s = settings(cfg)
    land = conf.land()
    if in_tree and s["pr"] != "push":
        s["pr"] = land["open_as"]
    pause = (None if args.no_pause else "step" if args.step else
             "wave" if (args.wave or s["pause"] == "wave") else None)
    return {"feature": feature.name, "queue": queue, "left_out": left_out, "repos": repos, "titles":
            {tid: by_id[tid].get("title") for tid in queue}, "task_repo": {tid: by_id[tid].get("repo") for tid in queue},
            "waves": {tid: by_id[tid].get("wave") for tid in queue},
            "feature_branch": fb, "base_branch": base, "build_branch": build, "settings": s, "pause": pause,
            "git_model": model, "pr_into": (land["pr_into"] or base) if in_tree else fb,
            "blockers": blockers, "warnings": warnings}


def plan_lines(ws, plan):
    s = plan["settings"]
    lines = ["Feature:  %s" % plan["feature"],
             "Order:    %s" % (" -> ".join("%s (%s)" % (t, plan["task_repo"][t]) for t in plan["queue"]) or "nothing")]
    lines += ["Left out: %s %s" % (x["task"], x["why"]) for x in plan["left_out"]]
    in_tree = plan.get("git_model") == worktrees.WORKTREE  # stream B: the worktree model has its own lines
    for name, r in plan["repos"].items():
        if in_tree:
            lines.append("Repo:     %s · %s on %s in %s · %s" % (
                name, "worktree there" if r["exists"] else "new worktree", r["build_branch"], r["path"],
                "pushed at the end" if r["online"] else "not pushed (no remote)"))
            continue
        lines.append("Repo:     %s · %s %s from %s · %s" % (
            name, "resume" if r["exists"] else "new", r["build_branch"], r["feature_branch"],
            "pushed at the end" if r["online"] else "not pushed (no remote)"))
    pr = {"draft": "one draft PR per repo", "ready": "one PR per repo", "push": "you open one PR per repo"}[s["pr"]]
    lines.append("Review:   up to %d rounds per task%s" % (s["rounds"], ", reviewer model %s" % s["reviewer_model"]
                                                            if s["reviewer_model"] else ""))
    if in_tree:
        lines.append("PRs:      %s, from %s into %s. Your own checkouts are not touched." % (
            pr, plan["feature_branch"] or "the feature branch", plan.get("pr_into") or "the base branch"))
    else:
        lines.append("PRs:      %s, into %s. Never into %s." % (pr, plan["feature_branch"] or "the feature branch",
                                                             plan["base_branch"] or "the base branch"))
    if plan.get("pause"):
        lines.append("Pause:    after each %s, the run waits for a go" % ("task" if plan["pause"] == "step" else "wave"))
    lines += ["Blocked:  %s" % b for b in plan["blockers"]]
    lines += ["Warning:  %s" % w for w in plan["warnings"]]
    return lines


def cmd_plan(args, ws):
    cfg = configlib.load(ws)
    feature = features.resolve(ws, args.plan or args.feature or "")
    plan = make_plan(ws, cfg, feature, args)
    lines = plan_lines(ws, plan)
    lines.append("Next:     %s" % ("fix what is blocked, then --plan again" if plan["blockers"] else
                                   "show this to the user, ask once, then --start with the same options"))
    emit(args, plan, lines)
    return 1 if plan["blockers"] else 0


def open_build_branch(path, build, fb, online):
    """Create the build branch from the latest feature branch, or resume it and bring that in."""
    git = chopchop_code.git
    if online:
        code, _, err = git(path, "fetch", "origin", fb)
        if code != 0:
            raise UsageError("Cannot fetch %s from origin in %s: %s" % (fb, path, err))
        git(path, "fetch", "origin", build)  # fine when it does not exist yet
    start = "origin/%s" % fb if online else fb
    if chopchop_code.current_branch(path) == build:
        action = "already on"
    elif gitops.local_branch_exists(path, build):
        git(path, "checkout", "-q", build, check=True)
        action = "switched to"
    elif online and git(path, "rev-parse", "--verify", "--quiet", "refs/remotes/origin/" + build)[0] == 0:
        git(path, "checkout", "-q", "-b", build, "--track", "origin/" + build, check=True)
        action = "checked out"
    else:
        git(path, "checkout", "-q", "-b", build, "--no-track", start, check=True)
        return "created"
    if git(path, "merge-base", "--is-ancestor", start, "HEAD")[0] != 0:
        code, out, err = git(path, "merge", "--no-edit", "-q", start)
        if code != 0:
            conflicts = git(path, "diff", "--name-only", "--diff-filter=U")[1].split()
            git(path, "merge", "--abort")
            raise UsageError("Bringing the latest %s into %s conflicts in: %s. The merge was undone. A person "
                             "must resolve it." % (fb, build, ", ".join(conflicts) or err or out))
        action += ", merged the latest %s" % fb
    return action


def open_worktree(ws, feature, name, r, base):
    """Make or resume the feature's worktree of one repo, and bring in what others pushed to the
    feature branch. The user's checkout is never touched."""
    res = worktrees.make(ws, feature, name, Path(r["repo_path"]), r["build_branch"], base)
    if res["status"] == "failed":
        raise UsageError("Worktree for %s: %s" % (name, res["message"]))
    action = "made" if res["status"] == "created" else "resumed"
    try:
        synced = worktrees.sync(Path(r["path"]), r["build_branch"])
    except gitops.GitError as e:
        raise UsageError(str(e))
    if synced.startswith("merged"):
        action += ", %s" % synced
    return action


def cmd_start(args, ws):
    cfg = load_config(ws)
    feature = features.resolve(ws, args.start or args.feature or "")
    run = Run(ws, cfg, feature)
    if run.state and not args.new and not run.state.get("finished"):
        open_ = [tid for tid, t in run.state["tasks"].items() if t["state"] in ACTIVE + ("queued",)]
        if open_:
            raise UsageError("A run is going for %s (%s still open). Carry on with --status, or add --new to "
                             "drop it and start again." % (feature.name, ", ".join(open_)))
    plan = make_plan(ws, cfg, feature, args)
    if plan["blockers"]:
        emit(args, plan, plan_lines(ws, plan) + ["Next:     fix what is blocked, then --start again"])
        return 1
    lines = []
    in_tree = plan["git_model"] == worktrees.WORKTREE
    for name, r in plan["repos"].items():
        if in_tree:
            action = open_worktree(ws, feature, name, r, plan["base_branch"])
            lines.append("Worktree: %s %s in %s (%s)" % (action, r["build_branch"], name, r["path"]))
            continue
        r["was_on"] = chopchop_code.current_branch(Path(r["path"]))
        action = open_build_branch(Path(r["path"]), r["build_branch"], r["feature_branch"], r["online"])
        lines.append("Branch:   %s %s in %s" % (action, r["build_branch"], name))
    s = plan["settings"]
    run.state = {
        "version": 1, "feature": feature.name, "started": now(), "by": chopchop_code.me(None), "finished": None,
        "feature_branch": plan["feature_branch"], "base_branch": plan["base_branch"],
        "git_model": plan["git_model"], "pr_into": plan["pr_into"],
        "options": {"rounds": s["rounds"], "pr": s["pr"], "reviewer_model": s["reviewer_model"],
                    "step": plan["pause"] == "step", "wave": plan["pause"] == "wave",
                    "max": args.max, "only": ids(args.only), "repo": args.repo},
        "repos": {n: dict({"path": r["path"], "build_branch": r["build_branch"], "online": r["online"],
                           "paused": None, "pushed": None, "pr": None, "was_on": r.get("was_on")},
                          **({"worktree": True, "repo_path": r["repo_path"]} if in_tree else {}))
                  for n, r in plan["repos"].items()},
        "queue": plan["queue"], "current": None,
        "tasks": {tid: {"title": plan["titles"][tid], "repo": plan["task_repo"][tid], "wave": plan["waves"][tid],
                        "state": "queued", "round": 0, "asked": [], "asked_total": 0, "asked_all": [], "parked": [], "left": [],
                        "fixed": 0} for tid in plan["queue"]},
        "left_out": plan["left_out"],
    }
    run.save()
    events.log(feature, "run", "Build run started: %d tasks (%s)." % (len(plan["queue"]), ", ".join(plan["queue"])),
               by=run.state["by"])
    lines += ["Run:      %d tasks: %s" % (len(plan["queue"]), ", ".join(plan["queue"])),
              "Saved:    %s" % run.file, "Next:     --next"]
    emit(args, run.state, lines)
    return 0


# --------------------------------------------------------------------------- the loop


def skip(t, why, because=None):
    """because: the task that made this one wait. A retry of that task brings this one back."""
    t.update(state="skipped", why=why, ended=now(), because=because)


def pick_next(run, by_id):
    st = run.state
    for tid in st["queue"]:
        t = st["tasks"][tid]
        if t["state"] != "queued":
            continue
        if tid not in by_id:
            skip(t, "the task file is gone")
            continue
        paused = run.repo(t).get("paused")
        if paused:
            skip(t, "%s waits for %s" % (t["repo"], paused["task"]), paused["task"])
            continue
        deps = [d for d in tasklib.as_list(by_id[tid].get("depends_on")) if d in st["tasks"]]
        bad = [d for d in deps if st["tasks"][d]["state"] in ("stopped", "skipped")]
        if bad:
            skip(t, "needs %s, which %s" % (bad[0], st["tasks"][bad[0]]["state"]), bad[0])
            continue
        if all(st["tasks"][d]["state"] == "committed" for d in deps):
            return tid
    return None


def write_brief(run, tid, ctx, forbid=()):
    d = run.dir(tid)
    st = run.state
    r = run.repo(st["tasks"][tid])
    log = 'python3 %s %s --log --change "<what changed>" --why "<why>" --feature %d --workspace %s' % (
        q(CODE_SCRIPTS / "chopchop_code.py"), tid, run.feature.number, q(run.ws))
    lines = ["# Build %s · %s" % (tid, ctx["title"]), "",
             plain.summary_block([
                 ("What", "build task %s, %s, and nothing else." % (tid, ctx["title"])),
                 ("Where", "%s, on branch `%s`" % (ctx["repo"], r["build_branch"])),
                 ("Do not use", ", ".join("`%s`" % n for n in forbid) if forbid else None),
                 ("When done", "write the report at `%s`." % (d / REPORT))]),
             "Build this one task. This brief and the task file are all you need.", "",
             "- Repo: %s at `%s`, on branch `%s`. It is checked out. Stay on it." % (ctx["repo"], ctx["repo_path"], r["build_branch"]),
             "- Task file: `%s`. Read all of it, the `## Code` part first." % ctx["task_file"],
             "- Files you may touch: %s" % (", ".join("`%s`" % p for p in ctx["touches"]) or "not listed: keep the change small")]
    if forbid:
        lines.append("- Do not use these names: %s. New code must not use them: the commit is refused if it does. "
                     "A name is still fine as an object key and in a comment." % ", ".join("`%s`" % n for n in forbid))
    lines += ["- Style file (follow it first): `%s`" % s["path"] for s in ctx["style"]] or [
        "- Style: no style file. Follow the code next to yours, then the profile rules."]
    if ctx["guidelines"]["filled"]:
        lines.append("- Team guidelines for every repo (follow them; the style file wins if they disagree): `%s`" % ctx["guidelines"]["path"])
    lines += ["- Guide: `%s`" % (Path(ctx["repo_path"]) / g) for g in ctx["guides"]]
    if ctx["profile"]["exists"]:
        lines.append("- Profile (commands and rules): `%s`" % ctx["profile"]["path"])
    lines += ["- Code check: `%s`. It runs build and lint, not the tests. Run it until it passes." % run.code_cmd(tid),
              "- Tests: write them, and you may run your new tests on their own while you code. Do not run the "
              "whole test suite: the test stage runs it after the review.",
              "- Log a small drift from the task: `%s`" % log, ""]
    lines += brief_rules(run, ctx)
    if ctx["changes"]:
        lines += ["## Changes that affect this task", ""]
        lines += ["- %s (from %s): %s" % (c["id"], c["task"] or "?", " / ".join(l for l in c["text"].splitlines() if l.strip()))
                  for c in ctx["changes"]]
        lines.append("")
    if ctx["heads_up"]:
        lines += ["## Heads-up", "", ctx["heads_up"], ""]
    built = [(x, st["tasks"][x]) for x in st["queue"] if st["tasks"][x]["state"] == "committed"]
    if built:
        lines += ["## Built earlier in this run", ""]
        lines += ["- %s (%s, %s) %s: %s" % (x, b["repo"], b.get("commit"), b["title"], b.get("note") or "no note")
                  for x, b in built]
        lines.append("")
    style = gitops.commit_style(ctx["repo_path"]) if Path(ctx["repo_path"]).is_dir() else {}
    if style.get("examples"):
        lines += ["## Commit style", "",
                  "Write the `commit` subject the way this repo does. Its last subjects:", ""]
        lines += ["- `%s`" % x for x in style["examples"][:5]]
        lines += ["", "The script fixes the form (conventional or not) and adds the task id. Never commit yourself.",
                  ""]
    example = {"task": tid, "ok": True, "blocked": None, "files": ["path/of/each/file/you/changed"],
               "tests": ["the_test_names_you_wrote"],
               "notes": "1 to 3 lines later tasks need: what you added and where.",
               "commit": "<subject in this repo's commit style; the task id is added for you>"}
    lines += ["## When you finish", "", "Write `%s`:" % (d / REPORT), "", "```json",
              json.dumps(example, indent=2), "```", "",
              "`blocked` is null, or one line on why the task cannot be built as written. Then stop."]
    (d / "brief.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return d / "brief.md"


def brief_rules(run, ctx):
    """The brief's part about review rules: the rules that match the task's files, the base review,
    the policy documents and the knowledge paths. The builder reads them before it writes."""
    rc = ruleslib.context(run.ws, ctx["repo"], [], ctx["repo_path"], touches=ctx["touches"])
    rules_cmd = "python3 %s --rules <file> [<file> ...] --repo %s --workspace %s" % (
        q(SKILLS / "review" / "scripts" / "chopchop_review.py"), q(ctx["repo_path"]), q(run.ws))
    lines = ["## Review rules for your files", "",
             "The reviewer checks these. Follow them while you write, so the review finds nothing.", ""]
    lines += ruleslib.brief_lines(rc["match"])
    lines += ["", "- A file not listed here may have rules too. Check it: `%s`" % rules_cmd,
              "- The base review is always on: %s." % ", ".join(
                  "%s %s" % (b["id"], b["text"][0].lower() + b["text"][1:].rstrip(".")) for b in ruleslib.base()
                  if b["id"] in ruleslib.base_on(rc["match"])), ""]
    if rc["policy"]:
        lines += ["## Policy documents", "", "Every reviewer follows these. Read them before you write.", ""]
        lines += ["- `%s`" % p for p in rc["policy"]] + [""]
    if rc["knowledge"]:
        lines += ["## Knowledge", "", "The team's documents. Read what your task needs.", ""]
        lines += ["- `%s`" % p for p in rc["knowledge"]] + [""]
    return lines


def cmd_next(args, ws):
    run = open_run(ws, args)
    st = run.state
    if st.get("current"):
        cur = st["current"]
        raise UsageError("%s is still %s. Next: %s" % (cur, st["tasks"][cur]["state"], next_step(run)))
    by_id = {t.id: t for t in tasklib.load_tasks(run.layout.tasks_dir)}
    tid = pick_next(run, by_id)
    if tid is None:
        run.save()
        skipped = [(x, st["tasks"][x]) for x in st["queue"] if st["tasks"][x]["state"] == "skipped"]
        lines = ["Next:     nothing left to build."]
        lines += ["Skipped:  %s: %s" % (x, t["why"]) for x, t in skipped]
        then = next_step(run)
        lines.append("Then:     %s" % then)
        emit(args, {"next": None, "then": then, "skipped": [x for x, _ in skipped]}, lines)
        return 0
    t = st["tasks"][tid]
    r = run.repo(t)
    path = Path(r["path"])
    if chopchop_code.current_branch(path) != r["build_branch"]:
        if own_pending(path, ws):
            raise UsageError("%s has uncommitted changes and is not on %s. A person must look first." % (t["repo"], r["build_branch"]))
        chopchop_code.git(path, "checkout", "-q", r["build_branch"], check=True)
    dirty = own_pending(path, ws)
    if dirty:
        raise UsageError("%s has uncommitted changes: %s. Each task starts from a clean tree. Commit or stash them, "
                         "then --next again." % (t["repo"], ", ".join(x["path"] for x in dirty[:5])))
    task = by_id[tid]
    ctx = chopchop_code.context(ws, run.cfg, run.feature, task)
    chopchop_code.set_status(ws, run.cfg, run.feature, tid,
                             status="in-progress" if task.get("status") == "todo" else KEEP,
                             owner=ctx["me"] if not task.get("owner") else KEEP)
    t.update(state="building", since=now(), started=now())
    st["current"] = tid
    brief = write_brief(run, tid, ctx, tasklib.as_list(task.get("forbid")))
    run.save()
    events.log(run.feature, "build", "%s picked: %s. A builder starts." % (tid, t["title"]), task=tid, repo=t["repo"])
    data = {"task": tid, "repo": t["repo"], "brief": str(brief), "report": str(run.dir(tid) / REPORT)}
    lines = ["Task:     %s %s (%s)" % (tid, t["title"], t["repo"]),
             "Brief:    %s" % brief,
             "Next:     start chopchop:builder with the brief. When it is back: --review %s" % tid]
    emit(args, data, lines)
    return 0


def stop(run, tid, why, args):
    st = run.state
    t = st["tasks"][tid]
    r = run.repo(t)
    t.update(state="stopped", why=why, ended=now())
    r["paused"] = {"task": tid, "why": why}
    if st.get("current") == tid:
        st["current"] = None
    run.save()
    events.log(run.feature, "stop", "%s stopped: %s" % (tid, why), task=tid, repo=t["repo"])
    lines = ["Stopped:  %s: %s" % (tid, why),
             "Waits:    %s. Its changes stay uncommitted on %s for a person. The other repos go on."
             % (t["repo"], r["build_branch"]),
             "Retry:    when a person has decided to go on: --retry %s" % tid,
             "Next:     %s" % next_step(run)]
    emit(args, {"task": tid, "state": "stopped", "why": why, "retry": "--retry %s" % tid}, lines)
    return 1


def cmd_review(args, ws):
    run = open_run(ws, args)
    tid, t = run.task(args.review, ("building", "fixing"))
    report = read_report(run, tid)
    if report.get("blocked"):
        return stop(run, tid, "the builder could not build it as written: %s" % report["blocked"], args)
    v = read_code_check(run.feature, tid)
    if not v or str(v.get("when", "")) < t["since"]:
        raise UsageError("No code check of %s since its last change. Run: %s, then --review %s again."
                         % (tid, run.code_cmd(tid), tid))
    if not v.get("ok"):
        return stop(run, tid, "the code check (build and lint) still fails after the builder's tries", args)
    path = Path(run.repo(t)["path"])
    files = own_pending(path, ws)
    if not files:
        return stop(run, tid, "the builder changed nothing", args)
    task = run.task_file(tid)
    ctx = chopchop_code.context(ws, run.cfg, run.feature, task)
    t["round"] += 1
    rc = ruleslib.context(ws, t["repo"], files, path)
    info = {"repo": t["repo"], "repo_path": str(path), "mode": "pending", "base": None, "files": files,
            "rules": rc["match"], "policy": rc["policy"], "knowledge": rc["knowledge"],
            "rule_problems": [x for x in rc["problems"] if "rules" in x],
            "round": t["round"], "task": review.task_rules(task), "task_file": str(task.path),
            "style": [s["path"] for s in ctx["style"] if s["exists"]],
            "guidelines": ctx["guidelines"]["path"] if ctx["guidelines"]["filled"] else None,
            "guides": [str(path / g) for g in ctx["guides"]],
            "profile": ctx["profile"]["path"] if ctx["profile"]["exists"] else None,
            "parked": [review.one_line(p) for p in t["parked"]], "fixed_last": t["asked"],
            "test_fix": t.get("test_fix"),
            "risks": known_risks(run.feature), "assumptions": assumptions(run.feature),
            "decided": ["It stopped on: %s. A person decided: %s" % (x["stopped"].rstrip("."), x.get("note") or "go on.")
                        for x in t.get("retries") or []]}
    model = run.state["options"].get("reviewer_model") or rc["agent"].get("model")
    info.update(model=model, effort=rc["agent"].get("effort"))
    extras = extra_reviewers(run, tid, t["round"], rc["reviewers"])
    packs = review.write_round(run.dir(tid) / ("review-%d" % t["round"]), info, review.pending_diff(path, files), extras)
    pack = Path(packs[0]["pack"])
    t.update(state="reviewing", pack=str(pack), packs=packs)
    run.save()
    hit = ruleslib.matched(rc["match"])
    events.log(run.feature, "rule", "%s round %d: %d team rule(s) match (%s), %d base checks on%s." % (
        tid, t["round"], len(hit), ", ".join(r["id"] for r in hit) or "none", len(ruleslib.base_on(rc["match"])),
        "; extra reviewers: %s" % ", ".join(x["name"] for x in extras) if extras else ""), task=tid, repo=t["repo"])
    data = {"task": tid, "round": t["round"], "pack": str(pack), "findings": str(pack.parent / review.FINDINGS),
            "reviewer_model": model, "packs": packs, "rules": [r["id"] for r in hit]}
    lines = ["Review:   %s round %d · %d files" % (tid, t["round"], len(files)),
             "Pack:     %s" % pack,
             "Rules:    %d team rule%s (%s), %d base checks on" % (
                 len(hit), "" if len(hit) == 1 else "s", ", ".join(r["id"] for r in hit) or "none",
                 len(ruleslib.base_on(rc["match"])))]
    lines += ["Problem:  %s" % " ".join(x.split()) for x in info["rule_problems"]]
    for x in packs[1:]:
        lines.append("Extra:    %s reviewer%s: %s" % (x["reviewer"], " (model: %s)" % x["model"] if x["model"] else "", x["pack"]))
    if extras:
        lines.append("Next:     start one chopchop:code-reviewer per pack%s (base and each extra, at the same time). "
                     "When all are back: --sort %s" % (" (base model: %s)" % model if model else "", tid))
    else:
        lines.append("Next:     start chopchop:code-reviewer with the pack%s. When it is back: --sort %s"
                     % (" (model: %s)" % model if model else "", tid))
    emit(args, data, lines)
    return 0


def extra_reviewers(run, tid, round_no, reviewers):
    """The extra reviewers of this round: all that match in round 1. In a later round only the ones
    that asked for a fix in the round before, to check that fix."""
    if round_no <= 1 or not reviewers:
        return list(reviewers or [])
    f = run.dir(tid) / ("review-%d" % (round_no - 1)) / review.SORTED
    try:
        prev = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    asked = {i.get("reviewer") for i in prev.get("fix") or []}
    return [r for r in reviewers if r["name"] in asked]


def task_report(run, tid, t, match):
    """Write the task's review report (work/reviews/<TID>.json) from every round so far.
    Then write lesson candidates for a rule broken in 3 or more tasks. Returns the report."""
    rounds = []
    ran = {}  # every reviewer that ran a round, also when it found nothing
    for k in range(1, t["round"] + 1):
        f = run.dir(tid) / ("review-%d" % k) / review.SORTED
        if f.is_file():
            try:
                rounds.append(json.loads(f.read_text(encoding="utf-8")))
            except ValueError:
                continue
            ran["base"] = ran.get("base", 0) + 1
            for extra in sorted(run.dir(tid).glob("review-%d-*" % k)):
                if (extra / "findings.json").is_file():
                    name = extra.name[len("review-%d-" % k):]
                    ran[name] = ran.get(name, 0) + 1
    report = review.build_report(tid, t["repo"], rounds, match, reviewers=ran or None)
    review.write_report(layout.feature(run.feature.path).review_report(tid), report)
    try:
        lessons = ruleslib.context(run.ws, t["repo"], []).get("lessons", "off")
        for c in ruleslib.write_repeat_candidates(run.ws, run.feature.path, lessons):
            events.log(run.feature, "lesson", "A lesson candidate: a rule broken in 3 or more tasks (%s)." % c.name,
                       task=tid, repo=t["repo"])
    except Exception:  # noqa: BLE001  a lesson candidate must never stop the build
        pass
    return report


def write_fix(path, tid, round_no, fixes, parked, verify, note=None):
    lines = ["# Fix %s · review round %d" % (tid, round_no), "",
             plain.summary_block([
                 ("What", "%d thing%s to fix in %s, inside the task's files." % (len(fixes), "" if len(fixes) == 1 else "s", tid)),
                 ("Parked", "%d idea%s at the end. Do not do them." % (len(parked), "" if len(parked) == 1 else "s")
                  if parked else None),
                 ("Then", "run the code check again until it passes. The review and the tests come after.")]),
             "Fix each item, inside the task's files. Then run the code check again:", "", "`%s`" % verify, ""]
    if note:
        lines += [note, ""]
    lines += ["%d. %s" % (n, review.one_line(f)) for n, f in enumerate(fixes, 1)]
    if any(f.get("rule") for f in fixes):
        lines += ["", "An id in the brackets is the rule the item breaks (B1 to B18 is the base review). "
                  "Your brief lists the team rules."]
    if parked:
        lines += ["", "## Parked, do not do", "", "These change the direction. The spec decides, so leave them.", ""]
        lines += ["- %s" % review.one_line(p) for p in parked]
    lines += ["", "When the code check passes, update `notes` in report.json if what you built changed."]
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")


def ask_fix(run, tid, t, fixes, name, note=None):
    fix_file = run.dir(tid) / name
    write_fix(fix_file, tid, t["round"], fixes, t["parked"], run.code_cmd(tid), note)
    t.update(state="fixing", since=now(), fix=str(fix_file), asked=[review.one_line(f) for f in fixes])
    t["asked_total"] += len(fixes)
    t.setdefault("asked_all", []).extend(t["asked"])
    return fix_file


def fixed_count(t):
    """Fix items the builder was asked for in any round, less the ones the last review found again.
    A fix round followed by a passing review counts, and so does a fix in the last allowed round."""
    if "asked_all" not in t:  # a run saved before this key: the old count
        return max(0, t["asked_total"] - len(t["left"]))
    return len([x for x in set(t["asked_all"]) if x not in t["left"]])


def cmd_sort(args, ws):
    run = open_run(ws, args)
    tid, t = run.task(args.sort, ("reviewing",))
    folder = Path(t["pack"]).parent
    try:
        info, found = review.load_round(folder)
    except review.ReviewError as e:
        raise UsageError(str(e))
    result = review.sort(found, info.get("task"), [f["path"] for f in info.get("files", [])], info.get("rules"))
    (folder / review.SORTED).write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    seen = {(p.get("file"), p["what"]) for p in t["parked"]}
    for p in result["park"]:
        if (p.get("file"), p["what"]) not in seen:
            t["parked"].append(dict(p, round=t["round"]))
    notes = result.get(review.NOTE) or []
    have = set(t.setdefault("notes", []))
    t["notes"] += [x for x in ("%s (should): %s" % (n["rule"], n["what"].strip().rstrip(".")) for n in notes) if x not in have]
    report = task_report(run, tid, t, info.get("rules"))
    head = "Sorted:   %d fix, %d park, %d stop%s" % (len(result["fix"]), len(result["park"]), len(result["stop"]),
                                                    ", %d note" % len(notes) if notes else "")
    events.log(run.feature, "review", "%s review round %d sorted: %d fix, %d park, %d stop." % (
        tid, t["round"], len(result["fix"]), len(result["park"]), len(result["stop"])), task=tid, repo=t["repo"])
    broken = [r["id"] for r in report["rules"] + report["base"] if r["result"] == "broken"]
    if broken or notes:
        events.log(run.feature, "rule", "%s round %d: broken %s%s." % (
            tid, t["round"], ", ".join(broken) or "nothing", "; %d should note(s) for the PR" % len(notes) if notes else ""),
            task=tid, repo=t["repo"])
    if result["stop"]:
        if not args.json:
            print(head)
        return stop(run, tid, "the review found something a person must decide: %s" % review.one_line(result["stop"][0]), args)
    fixes = result["fix"]
    # rounds is how many reviews may run, so a fix round needs a review left after it. A retry gives the task
    # its rounds again, and each failed test stage gives one more: the fix for the tests is new code.
    rounds = run.state["options"]["rounds"] + t.get("bonus", 0) + t.get("test_fails", 0)
    data = {"task": tid, "round": t["round"], "fix": len(fixes), "park": len(result["park"])}
    if fixes and review_fix_rounds(t) + 1 < rounds:
        t["review_fixes"] = review_fix_rounds(t) + 1
        fix_file = ask_fix(run, tid, t, fixes, "fix-%d.md" % t["round"])
        run.save()
        events.log(run.feature, "fix", "%s fix round %d: %d item(s) go back to the builder." % (tid, t["round"], len(fixes)),
                   task=tid, repo=t["repo"])
        lines = [head, "Fix:      %s" % fix_file,
                 "Next:     send the fix list to the same builder, or a new one with the brief. When it is back: --review %s" % tid]
        emit(args, dict(data, action="fix", fix_file=str(fix_file)), lines)
        return 0
    t["left"] = [review.one_line(f) for f in fixes]
    t.setdefault("review_fixes", review_fix_rounds(t))
    t["state"] = "reviewed"
    run.save()
    lines = [head]
    if fixes:
        lines.append("Left:     %d fix items, no rounds left. They go in the PR text for a person." % len(fixes))
    lines.append("Next:     --test %s" % tid)
    emit(args, dict(data, action="test"), lines)
    return 0


def failed_steps(v):
    return [s for s in (v or {}).get("steps") or [] if s.get("ok") is False]


def write_test_fix(path, tid, n, verify_out, code_cmd):
    """The fix list for a failed test stage: the failing steps and the end of their output."""
    lines = ["# Fix %s · test stage try %d" % (tid, n), "",
             plain.summary_block([
                 ("What", "the test stage failed after a clean review. Find the cause and fix it, inside the task's files."),
                 ("Then", "run the code check. The fix is reviewed, then the tests run again.")]),
             "Fix the cause, not the test, unless the test itself is wrong for what the task says. "
             "Then run the code check:", "", "`%s`" % code_cmd, ""]
    for r in verify_out.get("results") or []:
        if r.get("ok") is False:
            lines += ["## %s failed: `%s`" % (r["step"], r["command"]), "", "```", r.get("output_tail") or "", "```", ""]
    lines += ["When the code check passes, update `notes` in report.json if what you built changed."]
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")


def cmd_test(args, ws):
    """The test stage: the full check, after the review is clean. A pass goes to the commit.
    A failure goes back to the builder, then to the review again, then here again."""
    run = open_run(ws, args)
    tid, t = run.task(args.test, ("reviewed",))
    cmd = run.verify_cmd(tid) + " --json"
    try:
        out = subprocess.run(cmd, shell=True, capture_output=True, text=True)
    except OSError as e:
        raise UsageError("Could not run the test stage: %s" % e)
    try:
        verify_out = json.loads(out.stdout or "{}")
    except ValueError:
        verify_out = {}
    if out.returncode not in (0, 1) or "ok" not in verify_out:
        raise UsageError("The test stage could not run for %s: %s" % (tid, (out.stderr or out.stdout).strip()[-1500:]))
    steps = [r["step"] for r in verify_out.get("results") or []]
    if verify_out["ok"]:
        t.update(state="ready", tested=now(), test_fix=None)
        run.save()
        events.log(run.feature, "build", "%s test stage passed (%s)." % (tid, ", ".join(steps)), task=tid, repo=t["repo"])
        lines = ["Tested:   %s passed: %s" % (tid, ", ".join(steps)), "Next:     --commit %s" % tid]
        emit(args, {"task": tid, "ok": True, "steps": steps}, lines)
        return 0
    failed = [r["step"] for r in verify_out.get("results") or [] if r.get("ok") is False] or ["a step was skipped"]
    t["test_fails"] = t.get("test_fails", 0) + 1
    events.log(run.feature, "build", "%s test stage failed (%s), try %d of %d." % (
        tid, ", ".join(failed), t["test_fails"], TEST_TRIES), task=tid, repo=t["repo"])
    if t["test_fails"] >= TEST_TRIES:
        if not args.json:
            print("Tested:   %s failed: %s" % (tid, ", ".join(failed)))
        return stop(run, tid, "the tests still fail after %d tries of the test stage (%s)" % (TEST_TRIES, ", ".join(failed)),
                    args)
    fix_file = run.dir(tid) / ("fix-test-%d.md" % t["test_fails"])
    write_test_fix(fix_file, tid, t["test_fails"], verify_out, run.code_cmd(tid))
    t.update(state="fixing", since=now(), fix=str(fix_file),
             asked=["The test stage failed: %s. See %s" % (", ".join(failed), fix_file.name)],
             test_fix="The tests failed (%s) after the last review. This round checks the fix for that, and "
                      "anything the fix touched." % ", ".join(failed))
    run.save()
    lines = ["Tested:   %s failed: %s (try %d of %d)" % (tid, ", ".join(failed), t["test_fails"], TEST_TRIES),
             "Fix:      %s" % fix_file,
             "Next:     send the fix list to the same builder, or a new one with the brief. When it is back: --review %s. "
             "The fix is reviewed before the tests run again." % tid]
    emit(args, {"task": tid, "ok": False, "failed": failed, "fix_file": str(fix_file)}, lines)
    return 0


def cmd_commit(args, ws):
    run = open_run(ws, args)
    tid, t = run.task(args.commit, ("ready",))
    v = read_verify(run.feature, tid)
    if not v or not v.get("ok") or str(v.get("when", "")) < t["since"]:
        raise UsageError("%s has no passing test stage since its last change. Run: --test %s" % (tid, tid))
    r = run.repo(t)
    path = Path(r["path"])
    files = own_pending(path, ws)
    if not files:
        raise UsageError("Nothing to commit for %s in %s." % (tid, t["repo"]))
    rules = review.task_rules(run.task_file(tid))
    stray = review.outside([f["path"] for f in files], rules, ids_or_paths(args.outside))
    if stray:
        lines = ["Outside:  %s changed files its task does not list: %s" % (tid, ", ".join(stray)),
                 "Next:     ask the builder to undo them. If the task truly needs them, it logs the change with "
                 "--log, then --commit %s --outside %s" % (tid, ",".join(stray))]
        emit(args, {"task": tid, "outside": stray}, lines)
        return 1
    diff = review.pending_diff(path, files)
    banned = review.banned_uses(diff, rules)
    if banned:
        places = review.banned_places(diff, rules)
        fixes = [{"file": x["file"], "line": x["line"], "kind": "scope", "severity": "medium",
                  "what": "This line uses `%s`, which the task says not to use: `%s`" % (x["name"], x["text"][:120]),
                  "fix": "Use what the task's Code part says instead, or another name."} for x in places]
        fixes += [{"file": "", "line": None, "kind": "scope", "severity": "medium",
                   "what": "The change uses `%s`, which the task says not to use" % n,
                   "fix": "Use what the task's Code part says instead."}
                  for n in banned if n not in {x["name"] for x in places}]
        fix_file = ask_fix(run, tid, t, fixes, "fix-not-allowed.md",
                           "Only the lines listed here must change. A forbidden name is still allowed as an object "
                           "key (`{ %s: 1 }`) and in a comment, so leave those as they are." % banned[0])
        run.save()
        events.log(run.feature, "fix", "%s uses a name its task does not allow (%s): back to the builder." % (
            tid, ", ".join(banned)), task=tid, repo=t["repo"])
        where = ", ".join("%s:%s" % (x["file"], x["line"]) for x in places[:5]) or "a place the diff does not show"
        lines = ["Not allowed: the change uses %s, which the task says not to use, at %s%s. Object keys and "
                 "comments are allowed." % (", ".join(banned), where, " and %d more" % (len(places) - 5) if len(places) > 5 else ""),
                 "Fix:      %s" % fix_file,
                 "Next:     send the fix list to the builder. When it is back: --review %s" % tid]
        emit(args, {"task": tid, "banned": banned, "places": places, "fix_file": str(fix_file)}, lines)
        return 1
    report = read_report(run, tid)
    subject = (args.message or report.get("commit") or "%s %s" % (tid, t["title"])).strip().splitlines()[0]
    if not args.message:  # a subject a person typed stays as it is
        subject = fit_style(path, tid, subject)
    subject = task_subject(tid, subject)
    git = chopchop_code.git
    git(path, "add", "-A", "--", *[f["path"] for f in files], check=True)
    code, out, err = git(path, "commit", "-q", "-m", subject)
    if code != 0:
        lines = ["Commit:   failed in %s: %s" % (t["repo"], (err or out).strip()[-1500:]),
                 "Next:     treat it like a failed check: send it to the builder, then --commit %s again" % tid]
        emit(args, {"task": tid, "error": err or out}, lines)
        return 1
    sha = git(path, "rev-parse", "--short", "HEAD")[1]
    t.update(state="committed", commit=sha, subject=subject, note=str(report.get("notes") or "").strip(),
             tests=report.get("tests") or [], ended=now(), fixed=fixed_count(t))
    run.state["current"] = None
    if (r.get("paused") or {}).get("task") == tid:
        r["paused"] = None  # the task this repo waited for is in: the repo goes on, and --finish pushes it
    run.save()
    events.log(run.feature, "commit", "%s committed %s on %s: %s" % (tid, sha, r["build_branch"], subject),
               task=tid, repo=t["repo"])
    lines = ["Commit:   %s %s on %s · %s" % (tid, sha, r["build_branch"], subject),
             "Review:   %d fixed, %d parked, %d left" % (t["fixed"], len(t["parked"]), len(t["left"]))]
    pause = None
    if run.state["options"].get("step"):
        pause = "step"
        lines.append("Pause:    --step is on. Show the user what %s did and wait for a go." % tid)
    elif run.state["options"].get("wave"):
        ended = wave_ended(run, tid)
        if ended:
            pause = "wave"
            lines.append("Pause:    wave %s is done (%s committed%s). Show the user what it built and wait for a go. "
                         "To go on: --next" % (ended["wave"], ", ".join(ended["built"]),
                                               ", %s not built" % ", ".join(ended["not_built"]) if ended["not_built"] else ""))
    lines.append("Next:     %s" % next_step(run))
    emit(args, {"task": tid, "commit": sha, "subject": subject, "fixed": t["fixed"], "parked": len(t["parked"]),
                "left": len(t["left"]), "pause": pause}, lines)
    return 0


def waves(run):
    """{task id: wave} for the run. An older run did not save it, so the task files fill the gaps."""
    out = {tid: t.get("wave") for tid, t in run.state["tasks"].items()}
    if any(w is None for w in out.values()):
        files = {t.id: t.get("wave") for t in tasklib.load_tasks(run.layout.tasks_dir)}
        out = {tid: files.get(tid) if w is None else w for tid, w in out.items()}
    return out


def wave_ended(run, tid):
    """When tid was the last open task of its wave and more tasks wait: {"wave", "built", "not_built"}."""
    st = run.state
    of = waves(run)
    same = [x for x in st["queue"] if of.get(x) == of.get(tid)]
    if any(st["tasks"][x]["state"] in ACTIVE + ("queued",) for x in same):
        return None
    if not any(t["state"] == "queued" for t in st["tasks"].values()):
        return None  # nothing left to wait for: the run goes straight to --finish
    return {"wave": of.get(tid), "built": [x for x in same if st["tasks"][x]["state"] == "committed"],
            "not_built": [x for x in same if st["tasks"][x]["state"] in ("stopped", "skipped")]}


def fit_style(path, tid, subject):
    """Match the repo's own commit style (gitops.commit_style): conventional commits or not."""
    rest = subject[len(tid):].strip() if subject.startswith(tid + " ") else subject
    fitted = gitops.fit_subject(rest, gitops.commit_style(path))
    return subject if fitted == rest else fitted


def task_subject(tid, subject):
    """Keep the repo's style: 'feat(orders): add x (T01)' for conventional commits, else 'T01 add x'."""
    rest = subject[len(tid):].strip() if subject.startswith(tid + " ") else subject
    if CONVENTIONAL.match(rest):
        return rest if tid in rest else "%s (%s)" % (rest, tid)
    return subject if tid in subject else "%s %s" % (tid, subject)


def ids_or_paths(text):
    return [p.strip() for p in (text or "").split(",") if p.strip()]


def cmd_stop(args, ws):
    run = open_run(ws, args)
    if not (args.why or "").strip():
        raise UsageError('--stop needs --why "the reason".')
    tid, t = run.task(args.stop, ACTIVE + ("queued",))
    if t["state"] == "queued":
        skip(t, args.why.strip())
        run.save()
        emit(args, {"task": tid, "state": "skipped"}, ["Skipped:  %s: %s" % (tid, args.why.strip()),
                                                        "Next:     %s" % next_step(run)])
        return 0
    return stop(run, tid, args.why.strip(), args)


def cmd_close(args, ws):
    run = open_run(ws, args)
    if args.close != "failed":
        raise UsageError("Only --close failed is known.")
    why = (args.why or "").strip()
    if not why:
        raise UsageError('--close needs --why "the reason".')
    st = run.state
    if st.get("closed"):
        emit(args, st, ["Closed:   already, as %s" % st["closed"], "Next:     nothing. The run is closed."])
        return 0
    left = [tid for tid in st["queue"] if st["tasks"][tid]["state"] not in ("committed", "skipped")]
    for tid in left:
        skip(st["tasks"][tid], why)
    for r in st["repos"].values():
        r["paused"] = None
    st.update(current=None, finished=now(), closed="failed", why=why)
    run.save()
    events.log(run.feature, "stop", "Run closed as failed: %s" % why)
    emit(args, st, ["Closed:   %s as failed: %s" % (run.feature.name, why), "Skipped:  %s" % (", ".join(left) or "none"),
                    "Next:     nothing. The run is closed."])
    return 0


def revive(st, tid):
    """Queue again every task that was skipped only because tid stopped. Returns their ids."""
    back, causes, grew = [], {tid}, True
    while grew:
        grew = False
        for x in st["queue"]:
            t = st["tasks"][x]
            if t["state"] != "skipped" or x in causes:
                continue
            cause = t.get("because")
            if "because" not in t:  # a run saved before "because" existed: read it from the reason
                m = re.search(r"(?:waits for|needs) (T\d+)", t.get("why") or "")
                cause = m.group(1) if m else None
            if cause in causes:
                for key in ("why", "ended", "because"):
                    t.pop(key, None)
                t["state"] = "queued"
                back.append(x)
                causes.add(x)
                grew = True
    return back


def write_retry(path, tid, why, note, verify, report):
    lines = ["# Retry %s" % tid, "",
             plain.summary_block([
                 ("What", "%s stopped. A person looked and decided to go on." % tid),
                 ("It stopped because", why),
                 ("The person says", note or None),
                 ("The work so far", "is in the repo, not committed.")]),
             "Read the task file again, then check the work that is there. Fix what stopped the task, inside the "
             "task's files. Then run the code check (build and lint). The review and the tests come after:", "",
             "`%s`" % verify, "",
             "When it passes, write `%s` again: `blocked` is null, `ok` is true, and `notes` says what you built. "
             "If the task still cannot be built as written, set `blocked` to one line on why, and stop." % report]
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")


def cmd_retry(args, ws):
    """A person decided a stopped task goes on: back to fixing when its work is there, else back in the queue."""
    run = open_run(ws, args)
    st = run.state
    tid, t = run.task(args.retry)
    if t["state"] != "stopped":
        raise UsageError("%s is %s, not stopped. Only a stopped task is retried. Next: %s" % (tid, t["state"], next_step(run)))
    cur = st.get("current")
    if cur and cur != tid:
        raise UsageError("%s is still %s. Finish it or --stop it first, then --retry %s."
                         % (cur, st["tasks"][cur]["state"], tid))
    r = run.repo(t)
    path = Path(r["path"])
    has_work = gitops.is_repo(path) and bool(own_pending(path, ws))
    if has_work and chopchop_code.current_branch(path) != r["build_branch"]:
        raise UsageError("%s has uncommitted changes, but it is not on %s. A person must look first."
                         % (t["repo"], r["build_branch"]))
    why = t.get("why") or "no reason given"
    note = (args.why or "").strip()
    t.setdefault("retries", []).append({"at": now(), "stopped": why, "note": note or None})
    n = len(t["retries"])
    for key in ("why", "ended"):
        t.pop(key, None)
    if (r.get("paused") or {}).get("task") == tid:
        r["paused"] = None
    back = revive(st, tid)
    st["finished"] = None
    t["bonus"] = review_fix_rounds(t)
    t["test_fails"] = 0  # a person's yes gives the test stage its tries again
    d = run.dir(tid)
    old = d / REPORT
    if old.is_file():  # keep the report of the stop, and never read it as the new one
        (d / ("report-stop-%d.json" % n)).write_text(old.read_text(encoding="utf-8"), encoding="utf-8")
    if has_work:
        if old.is_file():
            try:
                report = json.loads(old.read_text(encoding="utf-8"))
            except ValueError:
                report = None
            if isinstance(report, dict):  # the person's yes ends the stop, so the report must not say blocked
                report.update(blocked=None, ok=True)
                old.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        fix_file = d / ("retry-%d.md" % n)
        write_retry(fix_file, tid, why, note, run.code_cmd(tid), old)
        t.update(state="fixing", since=now(), fix=str(fix_file))
        st["current"] = tid
        lines = ["Retry:    %s goes on. Its work is still in %s, on %s." % (tid, t["repo"], r["build_branch"]),
                 "Fix:      %s" % fix_file]
    else:
        if old.is_file():
            old.unlink()
        t.update(state="queued")
        lines = ["Retry:    %s is back in the queue. Nothing was built, so it starts again." % tid]
    run.save()
    events.log(run.feature, "run", "%s retried: a person decided to go on. It had stopped because: %s" % (tid, why),
               task=tid, repo=t["repo"])
    if back:
        lines.append("Back:     %s queued again, they only waited for %s" % (", ".join(back), tid))
    if has_work:
        lines.append("Next:     send the retry note to a builder (a new one, with the brief), then --review %s. "
                     "Already fixed by hand: run the code check, then --review %s" % (tid, tid))
    else:
        lines.append("Next:     %s" % next_step(run))
    emit(args, {"task": tid, "state": t["state"], "back": back, "fix_file": t.get("fix") if has_work else None}, lines)
    return 0


# --------------------------------------------------------------------------- finish


def feature_title(feature):
    return feature.meta.get("title") or feature.slug.replace("-", " ")


def earlier_pr(ws, name, branch):
    """The PR of the earlier feature whose build branch in repo `name` is `branch`, or None."""
    for f in features.all_features(ws):
        file = layout.feature(f).auto
        if not file.is_file():
            continue
        try:
            r = (json.loads(file.read_text(encoding="utf-8")).get("repos") or {}).get(name) or {}
        except ValueError:
            continue
        if r.get("build_branch") == branch and r.get("pr"):
            return r["pr"]
    return None


def review_notes(run, name):
    """Lines for the PR: an agent, not a person, checked the design and spec; and which PR to merge first."""
    f = run.feature
    fl = layout.feature(f.path)
    dpath, spath = fl.design, fl.spec
    d, s = features.read_front_matter(dpath), features.read_front_matter(spath)
    out = []
    # both must carry a fresh agent mark (stage.reviewed checks the words hash); a person's approval on both wins
    if stage.reviewed(d, dpath) and stage.reviewed(s, spath) and not (d.get("approved_by") and s.get("approved_by")):
        out.append("Design and spec reviewed by an agent, not a person.")
    branch = (features.read_front_matter(fl.tasks_dir / "plan.md").get("stacked_on") or {}).get(name)
    if branch:
        url = earlier_pr(run.ws, name, branch)
        out.append("Merge after %s: this branch starts from %s, the earlier feature's build branch. The earlier PR must "
                   "merge first. This PR's diff is only this feature." % (url or "the PR of " + branch, branch))
    return out


NOTES_LIMIT = 15


def list_notes(feature):
    """The review notes a feature list left open (work/list-review/open-notes.md), as bullet lines. At most
    NOTES_LIMIT, then a line saying how many more are in the file."""
    path = layout.feature(feature).work / "list-review" / "open-notes.md"
    try:
        found = [x.strip() for x in path.read_text(encoding="utf-8").splitlines() if x.strip().startswith("- [")]
    except OSError:
        return []
    out = found[:NOTES_LIMIT]
    if len(found) > NOTES_LIMIT:
        out.append("- and %d more in work/list-review/open-notes.md" % (len(found) - NOTES_LIMIT))
    return out


def merge_order(run):
    """The repos of the run in the order their PRs should merge: a repo others depend on goes first.

    Dependencies come from the spec's work packages (a package that depends on a package in another
    repo), then from the tasks' depends_on. Ties: the spec's package order, then the lowest wave."""
    st = run.state
    names = list(st["repos"])
    after = {n: set() for n in names}  # repo -> repos that must merge before it
    rank = {}
    try:
        spec = json.loads(run.feature.layout.spec_json.read_text(encoding="utf-8"))
        packages = [p for p in spec.get("packages") or [] if isinstance(p, dict)]
    except (OSError, ValueError, AttributeError):
        packages = []
    repo_of_pkg = {p.get("id"): p.get("repo") for p in packages}
    for i, p in enumerate(sorted(packages, key=lambda p: p.get("wave") if isinstance(p.get("wave"), int) else 9)):
        rank.setdefault(p.get("repo"), i)
        for d in tasklib.as_list(p.get("depends_on")):
            if repo_of_pkg.get(d) in after and p.get("repo") in after and repo_of_pkg[d] != p.get("repo"):
                after[p["repo"]].add(repo_of_pkg[d])
    files = {x.id: x for x in tasklib.load_tasks(run.feature.path / tasklib.TASKS_DIR)}
    for task in files.values():
        mine = str(task.get("repo") or "")
        for d in tasklib.as_list(task.get("depends_on")):
            theirs = str(files[d].get("repo") or "") if d in files else ""
            if mine in after and theirs in after and theirs != mine:
                after[mine].add(theirs)

    def wave(n):
        found = [t.get("wave") for t in st["tasks"].values() if t["repo"] == n and isinstance(t.get("wave"), int)]
        return min(found) if found else 99

    out, left = [], sorted(names, key=lambda n: (rank.get(n, 99), wave(n), n))
    while left:
        pick = next((n for n in left if after[n] <= set(out)), left[0])  # a loop: keep the tie order
        out.append(pick)
        left.remove(pick)
    return out


def pr_links(run, name):
    """Lines that link the other PRs of the feature and say the merge order. None with one repo."""
    st = run.state
    order_ = [n for n in merge_order(run) if n == name or st["repos"][n].get("pr") or
              any(t["repo"] == n and t["state"] == "committed" for t in st["tasks"].values())]
    if len(order_) < 2:
        return None
    lines = ["Merge in this order. A repo the others depend on goes first.", ""]
    for i, n in enumerate(order_, 1):
        r = st["repos"][n]
        where = r.get("pr") or "branch `%s`, PR not open yet" % r["build_branch"]
        lines.append("%d. %s: %s%s" % (i, n, where, " (this PR)" if n == name else ""))
    return lines


def extra_parts(run, done):
    """The Proof part (stream F) and the `should` notes of the review rules (stream D), when those
    modules exist. Without them both are left out."""
    proof_text, notes = None, []
    try:
        from chopchoplib import proof  # stream F
    except ImportError:
        proof = None
    if proof is not None:
        try:
            got = proof.pr_section(run.feature)
            proof_text = "\n".join(got) if isinstance(got, (list, tuple)) else (str(got).strip() if got else None)
        except Exception as e:  # noqa: BLE001  a broken part must not stop the PR
            proof_text = "_The proof part could not be written: %s_" % e
    try:
        from chopchoplib import rules  # stream D
    except ImportError:
        rules = None
    if rules is not None:
        reports = []
        for tid in done:
            try:
                reports.append(json.loads(run.feature.layout.review_report(tid).read_text(encoding="utf-8")))
            except (OSError, ValueError, AttributeError):
                continue
        try:
            notes = [str(x) for x in rules.pr_notes(reports) or []]
        except Exception:  # noqa: BLE001
            notes = []
    return proof_text, notes


TEMPLATE_KEYS = {
    "summary": ("summary", "description", "what", "overview", "why", "context", "about"),
    "testing": ("test", "verif", "qa", "how to check", "how was"),
    "links": ("related", "link", "issue", "ticket", "depend", "merge"),
}
TEMPLATE_HEADS = {"summary": "## Summary", "links": "## Other PRs of this feature", "testing": "## How it was tested"}


def _kind(heading):
    h = heading.lower()
    return next((kind for kind, words in TEMPLATE_KEYS.items() if any(w in h for w in words)), None)


def fill_template(template, parts, rest):
    """The repo's PR template, with chopchop's parts under the headings that ask for them.

    parts: {"summary": [...], "testing": [...], "links": [...]}. Headings chopchop has nothing for
    keep the template's own text. Checklists stay. HTML comments go. Everything else chopchop has
    goes in one last part, after the template."""
    out, used, kind = [], set(), None
    for line in re.sub(r"(?s)<!--.*?-->", "", template).splitlines():
        if re.match(r"^#{1,6} ", line):
            kind = _kind(line)
            out.append(line)
            if kind and kind not in used and parts.get(kind):
                out += [""] + parts[kind] + [""]
                used.add(kind)
            else:
                kind = None
            continue
        if kind and not re.match(r"^\s*[-*] \[[ xX]\]", line):
            continue  # the template's hint text under a part chopchop filled
        out.append(line)
    rest = [(TEMPLATE_HEADS[k], parts[k]) for k in ("summary", "links", "testing")
            if k not in used and parts.get(k)] + list(rest)
    if rest:
        out += ["", "---", "", "## Details from chopchop", ""]
        for heading, lines in rest:
            out += [heading.replace("## ", "### ", 1), ""] + lines + [""]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip() + "\n"


def pr_text(run, name, done):
    st, feature = run.state, run.feature
    in_tree = st.get("git_model") == worktrees.WORKTREE
    into = st.get("pr_into") if in_tree else st["feature_branch"]
    title = "%s: %s (%s)" % (feature.epic or "%03d" % feature.number, feature_title(feature), name)
    tasks = st["tasks"]
    summary = plain.summary_block([
        ("What", "%d task%s of %s, in %s." % (len(done), "" if len(done) == 1 else "s", feature_title(feature), name)),
        ("Tasks", ", ".join(done)),
        ("Review", "%d fixed, %d parked for the lead, %d left for a person" % (
            sum(tasks[x]["fixed"] for x in done), sum(len(tasks[x]["parked"]) for x in done),
            sum(len(tasks[x]["left"]) for x in done))),
        ("Into", "`%s`. Only a person merges it." % into if in_tree else "`%s`, never the base branch" % into)])
    if in_tree:
        intro = ("Built by chopchop from the task files, one commit per task, on the feature branch `%s`. Each task "
                 "passed its checks and a review before its commit." % st["feature_branch"])
    else:
        intro = ("Built by the auto skill from the task files, one commit per task. Each task passed its checks and a "
                 "review before its commit.")
    sections = []  # (heading, lines), in the order of the default text
    notes = review_notes(run, name)
    if notes:
        sections.append(("## Design and spec", ["- %s" % n for n in notes]))
    links = pr_links(run, name) if in_tree else None
    if links:
        sections.append(("## Other PRs of this feature", links))
    task_lines = []
    for tid in done:
        t = tasks[tid]
        task_lines.append("- **%s** %s · `%s` · review: %d fixed, %d parked" % (tid, t["title"], t["commit"], t["fixed"],
                                                                                len(t["parked"])))
        if t.get("note"):
            task_lines.append("  %s" % t["note"])
    sections.append(("## Tasks", task_lines))
    from_list = list_notes(feature)
    if from_list:
        sections.append(("## Review notes from the feature list",
                         ["The agent review of the feature list left these open. They did not block the build.", ""]
                         + from_list))
    proof_text, should = extra_parts(run, done)
    if should:
        sections.append(("## Notes from the review rules", ["Rules marked `should`. They did not block a commit.", ""]
                         + ["- %s" % n.lstrip("- ") for n in should]))
    parked = [(tid, p) for tid in done for p in tasks[tid]["parked"]]
    if parked:
        sections.append(("## Review ideas not done (the spec decides)",
                         ["These would change the direction, so they were not applied. Raise them with the lead.", ""]
                         + ["- %s · %s" % (tid, review.one_line(p)) for tid, p in parked]))
    left = [(tid, x) for tid in done for x in tasks[tid]["left"]]
    if left:
        sections.append(("## Left for a person", ["Found in the last review round, with no rounds left.", ""]
                         + ["- %s · %s" % (tid, x) for tid, x in left]))
    log = tasklib.read_changelog(feature.path / tasklib.TASKS_DIR / tasklib.CHANGELOG_FILE)
    changed = [c for c in log if c["task"] in done]
    if changed:
        sections.append(("## Changes from the plan",
                         ["- %s (%s): %s" % (c["id"], c["task"], " / ".join(l for l in c["text"].splitlines() if l.strip()))
                          for c in changed]))
    steps = []
    for tid in done:
        for step in (read_verify(feature, tid) or {}).get("steps", []):
            if step.get("ok") and "`%s`" % step["command"] not in steps:
                steps.append("`%s`" % step["command"])
    testing = ["- %s passed" % x for x in steps]
    if testing:
        sections.append(("## How it was tested", testing))
    if proof_text:
        sections.append(("## Proof", [l for l in proof_text.splitlines() if not re.match(r"^#{1,6} +Proof\s*$", l)]))
    other = [(x, t) for x, t in tasks.items() if t["repo"] == name and t["state"] in ("stopped", "skipped")]
    if other:
        sections.append(("## Not in this PR", ["- %s %s: %s" % (x, t["state"], t.get("why")) for x, t in other]))

    template = gitops.pr_template(Path(st["repos"][name]["path"]))
    if template:
        points = [l for l in summary.strip().splitlines() if not l.startswith("#")]  # no heading in a heading
        parts = {"summary": [l for l in points if l.strip()] + ["", intro], "links": links or [], "testing": testing}
        placed = {TEMPLATE_HEADS["links"], TEMPLATE_HEADS["testing"]}
        body = fill_template(template.read_text(encoding="utf-8"), parts, [x for x in sections if x[0] not in placed])
        return title, "# %s\n\n%s" % (title, body)
    lines = ["# %s" % title, "", summary, intro, ""]
    for heading, body in sections:
        lines += [heading, ""] + body + [""]
    return title, "\n".join(lines).rstrip("\n") + "\n"


def write_pr_file(run, name, done):
    """work/auto/pr-<repo>.md (the title on the first line) and pr-<repo>.body.md (the text only, for gh)."""
    title, body = pr_text(run, name, done)
    pr_file = run.work / RUN_DIR / ("pr-%s.md" % name)
    pr_file.parent.mkdir(parents=True, exist_ok=True)
    pr_file.write_text(body, encoding="utf-8")
    body_file = pr_file.with_name("pr-%s.body.md" % name)
    body_file.write_text(body.split("\n", 1)[1].lstrip("\n") if body.startswith("# ") else body, encoding="utf-8")
    return title, pr_file, body_file


def record_pr(run, ws, name, url):
    """Keep a repo's PR in the run, and move its committed tasks to in-review."""
    st = run.state
    st["repos"][name]["pr"] = url
    done = [x for x in st["queue"] if st["tasks"][x]["repo"] == name and st["tasks"][x]["state"] == "committed"]
    for tid in done:
        chopchop_code.set_status(ws, run.cfg, run.feature, tid, status="in-review", pr=url)
    run.save()
    events.log(run.feature, "pr", "PR recorded for %s: %s (%s in review)." % (name, url, ", ".join(done) or "no task"),
               repo=name)
    return done


def cmd_finish(args, ws):
    run = open_run(ws, args)
    st = run.state
    if st.get("current"):
        cur = st["current"]
        raise UsageError("%s is still %s. Finish it or --stop it first. Next: %s" % (cur, st["tasks"][cur]["state"], next_step(run)))
    by_id = {t.id: t for t in tasklib.load_tasks(run.feature.path / tasklib.TASKS_DIR)}
    waiting = pick_next(run, by_id)
    if waiting:
        run.save()
        raise UsageError("%s can still be built. Run --next, or --stop %s --why \"...\" to leave it out." % (waiting, waiting))
    if st.get("git_model") == worktrees.WORKTREE:
        return finish_worktrees(args, ws, run)
    rows, lines = [], []
    for name, r in st["repos"].items():
        done = [x for x in st["queue"] if st["tasks"][x]["repo"] == name and st["tasks"][x]["state"] == "committed"]
        row = {"repo": name, "branch": r["build_branch"], "into": st["feature_branch"], "commits": len(done)}
        rows.append(row)
        if r.get("paused"):
            row["result"] = "not pushed: waits for %s (%s)" % (r["paused"]["task"], r["paused"]["why"])
        elif not done:
            row["result"] = "nothing committed"
        else:
            title, pr_file, _ = write_pr_file(run, name, done)
            row.update(title=title, pr_file=str(pr_file))
            refused = gitops.push_refused(r["build_branch"], st.get("base_branch")) or (
                r["build_branch"] == st.get("feature_branch") and "the build branch is the feature branch")
            if not r["online"]:
                row["result"] = "not pushed: no origin remote"
            elif refused:
                row["result"] = "not pushed: %s" % refused
            else:
                code, out, err = chopchop_code.git(Path(r["path"]), "push", "-u", "origin", r["build_branch"])
                if code != 0:
                    row["result"] = "push failed: %s" % ((err or out).strip().splitlines() or ["no output"])[-1]
                else:
                    r["pushed"] = now()
                    row["result"] = "pushed"
                    events.log(run.feature, "push", "%s pushed %s (%d commits)." % (name, r["build_branch"], len(done)),
                               repo=name)
        back = r.get("was_on")
        if back and not r.get("paused") and back != r["build_branch"] and not own_pending(Path(r["path"]), ws):
            if chopchop_code.git(Path(r["path"]), "checkout", "-q", back)[0] == 0:
                row["result"] += ", back on %s" % back
        lines.append("%-14s %s · %s (%d commits)%s" % (name, row["result"], r["build_branch"], len(done),
                                                       " · PR text: %s" % row["pr_file"] if row.get("pr_file") else ""))
    if all(not r.get("paused") for r in st["repos"].values()):
        st["finished"] = now()
    run.save()
    mode = st["options"]["pr"]
    pushed = [x for x in rows if str(x.get("result", "")).startswith("pushed")]
    if pushed and mode != "push":
        lines.append("PRs:      open a %sPR from each pushed build branch into %s, with the title and text from its PR "
                     "file. Then --pr <repo> <url>." % ("draft " if mode == "draft" else "", st["feature_branch"]))
    elif pushed:
        lines.append("PRs:      the user opens them (auto.pr is push). Give them the branches and the PR files.")
    emit(args, {"repos": rows, "pr_mode": mode}, lines)
    return 0


def finish_worktrees(args, ws, run):
    """The worktree model: bring in what others pushed, push the feature branch, and open one PR
    per repo into pr_into (a draft when open_as is draft). Then link the PRs to each other."""
    st = run.state
    mode, into, fb = st["options"]["pr"], st.get("pr_into"), st["feature_branch"]
    rows, lines = [], []
    for name in merge_order(run):
        r = st["repos"][name]
        path = Path(r["path"])
        done = [x for x in st["queue"] if st["tasks"][x]["repo"] == name and st["tasks"][x]["state"] == "committed"]
        row = {"repo": name, "branch": fb, "into": into, "commits": len(done), "worktree": str(path)}
        rows.append(row)
        if r.get("paused"):
            row["result"] = "not pushed: waits for %s (%s)" % (r["paused"]["task"], r["paused"]["why"])
        elif not done:
            row["result"] = "nothing committed"
        elif not r["online"]:
            title, pr_file, _ = write_pr_file(run, name, done)
            row.update(title=title, pr_file=str(pr_file), result="not pushed: no origin remote")
        else:
            try:
                synced = worktrees.sync(path, fb)
            except gitops.GitError as e:
                synced, row["result"] = None, "not pushed: %s" % e
            if synced is not None:
                ok, msg = gitops.push(path, fb, base=st.get("pr_into") or st.get("base_branch"))
                if ok:
                    r["pushed"] = now()
                    msg = "pushed" + (", %s first" % synced if synced.startswith("merged") else "")
                    events.log(run.feature, "push", "%s pushed %s (%d commits)." % (name, fb, len(done)), repo=name)
                row["result"] = msg
            title, pr_file, body_file = write_pr_file(run, name, done)
            row.update(title=title, pr_file=str(pr_file))
            if r.get("pushed") and not r.get("pr") and mode != "push":
                res = gitops.open_pr(path, fb, into, title, body_file, draft=mode == "draft")
                row["pr"] = res
                if res["url"]:
                    record_pr(run, ws, name, res["url"])
                    row["result"] += ", PR %s: %s" % (res["message"], res["url"])
                else:
                    row["result"] += ". PR not opened: %s" % res["message"]
            elif r.get("pr"):
                row["result"] += ", PR %s" % r["pr"]
        lines.append("%-14s %s · %s (%d commits)%s" % (name, row["result"], fb, len(done),
                                                       " · PR text: %s" % row["pr_file"] if row.get("pr_file") else ""))
    opened = [n for n in merge_order(run) if st["repos"][n].get("pr")]
    if len(opened) > 1:  # now that every PR has a link, each one lists the others in merge order
        for name in opened:
            done = [x for x in st["queue"] if st["tasks"][x]["repo"] == name and st["tasks"][x]["state"] == "committed"]
            _, _, body_file = write_pr_file(run, name, done)
            ok, msg = gitops.edit_pr_body(Path(st["repos"][name]["path"]), st["repos"][name]["pr"], body_file)
            if not ok:
                lines.append("Links:    %s: %s" % (name, msg))
        lines.append("Order:    merge %s" % " -> ".join(opened))
    if all(not r.get("paused") for r in st["repos"].values()):
        st["finished"] = now()
    run.save()
    manual = [x for x in rows if x.get("pr") and not x["pr"]["url"]]
    if mode == "push" and any(r.get("pushed") for r in st["repos"].values()):
        lines.append("PRs:      the user opens them (auto.pr is push): from %s into %s, with the PR files." % (fb, into))
    elif manual:
        lines.append("PRs:      open a %sPR from %s into %s for %s, with the title and text from its PR file. Then "
                     "--pr <repo> <url>." % ("draft " if mode == "draft" else "", fb, into,
                                              ", ".join(x["repo"] for x in manual)))
    lines.append("Next:     %s" % next_step(run))
    emit(args, {"repos": rows, "pr_mode": mode, "into": into}, lines)
    return 0


def cmd_pr(args, ws):
    run = open_run(ws, args)
    name, url = args.pr
    if run.state["repos"].get(name) is None:
        raise UsageError("%s is not in this run. Repos: %s" % (name, ", ".join(run.state["repos"])))
    done = record_pr(run, ws, name, url)
    emit(args, {"repo": name, "pr": url, "tasks": done},
         ["PR:       %s · %s" % (name, url), "Review:   %s now in review" % (", ".join(done) or "no task"),
          "Next:     %s" % next_step(run)])
    return 0


# --------------------------------------------------------------------------- status


def proof_first(run):
    """True when the proof station must run before the PRs open: a v2 feature, the proof installed and on, and
    the proof not done yet (chopchoplib/stage.py decides, so the factory and this script agree)."""
    try:
        return stage.read(run.feature)["stage"] == "proof"
    except Exception:  # noqa: BLE001  never block the run on a status read
        return False


def next_step(run):
    st = run.state
    cur = st.get("current")
    if cur:
        t = st["tasks"][cur]
        d = run.work / RUN_DIR / cur
        if t["state"] == "building":
            if (d / REPORT).is_file():
                return "--review %s" % cur
            return "start chopchop:builder with %s, then --review %s" % (d / "brief.md", cur)
        if t["state"] == "reviewing":
            if (Path(t["pack"]).parent / review.FINDINGS).is_file():
                return "--sort %s" % cur
            return "start chopchop:code-reviewer with %s, then --sort %s" % (t["pack"], cur)
        if t["state"] == "fixing":
            return "send %s to the builder, then --review %s" % (t["fix"], cur)
        if t["state"] == "reviewed":
            return "--test %s" % cur
        return "--commit %s" % cur
    if any(t["state"] == "queued" for t in st["tasks"].values()):
        return "--next"
    unpushed = [n for n, r in st["repos"].items() if not r.get("pushed") and not r.get("paused") and any(
        t["repo"] == n and t["state"] == "committed" for t in st["tasks"].values())]
    if unpushed and not st.get("finished"):
        if st.get("git_model") == worktrees.WORKTREE and proof_first(run):
            return ("nothing to build. The proof comes before the PRs: back to /chopchop:factory, which runs "
                    "The check skill with `%d --proof`. The land station runs --finish after it." % run.feature.number)
        return "--finish"
    no_pr = [n for n, r in st["repos"].items() if r.get("pushed") and not r.get("pr")]
    if no_pr and st["options"]["pr"] != "push":
        return "open the PR for %s, then --pr <repo> <url>" % ", ".join(no_pr)
    paused = [r["paused"]["task"] for r in st["repos"].values() if r.get("paused")]
    if paused:
        return "a person decides on %s. Then --retry %s to go on, or plan a new run." % (", ".join(paused), paused[0])
    return "nothing. The run is done. A person reviews and merges the PRs."


def cmd_status(args, ws):
    run = open_run(ws, args)
    st = run.state
    o = st["options"]
    lines = ["Run:      %s · started %s · up to %d review rounds · PR %s%s" % (
        st["feature"], st["started"], o["rounds"], o["pr"],
        " · step" if o.get("step") else " · pause after each wave" if o.get("wave") else "")]
    for name, r in st["repos"].items():
        n = sum(1 for t in st["tasks"].values() if t["repo"] == name and t["state"] == "committed")
        extra = " · waits for %s" % r["paused"]["task"] if r.get("paused") else ""
        extra += " · pushed" if r.get("pushed") else ""
        extra += " · PR %s" % r["pr"] if r.get("pr") else ""
        lines.append("Repo:     %s · %s · %d committed%s" % (name, r["build_branch"], n, extra))
    for tid in st["queue"]:
        t = st["tasks"][tid]
        if t["state"] == "committed":
            detail = "%s · %d fixed · %d parked%s" % (t["commit"], t["fixed"], len(t["parked"]),
                                                      " · %d left" % len(t["left"]) if t["left"] else "")
        elif t["state"] in ("stopped", "skipped"):
            detail = t.get("why") or ""
        elif t["round"]:
            detail = "round %d" % t["round"]
        else:
            detail = ""
        lines.append("  %-4s %-14s %-10s %s" % (tid, t["repo"], t["state"], detail))
    lines.append("Next:     %s" % next_step(run))
    emit(args, dict(st, next=next_step(run)), lines)
    return 0


# --------------------------------------------------------------------------- main


ACTIONS = ["plan", "start", "next", "review", "sort", "test", "commit", "stop", "retry", "finish", "pr", "status", "close"]


def build_parser():
    p = argparse.ArgumentParser(prog="chopchop_auto.py", description=__doc__.split("\n")[0],
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--plan", nargs="?", const="", metavar="REF", help="what a run would do, changes nothing")
    p.add_argument("--start", nargs="?", const="", metavar="REF", help="make the build branches and the run")
    p.add_argument("--next", action="store_true", help="pick the next task and write its brief")
    p.add_argument("--review", metavar="TASK", help="check the build, then write the review pack")
    p.add_argument("--sort", metavar="TASK", help="sort the review into fix, park and stop")
    p.add_argument("--test", metavar="TASK", help="the test stage after a clean review: the full check")
    p.add_argument("--commit", metavar="TASK", help="commit the task on its build branch")
    p.add_argument("--stop", metavar="TASK", help="stop a task (with --why)")
    p.add_argument("--retry", metavar="TASK", help="start a stopped task again, when a person decided to go on")
    p.add_argument("--finish", action="store_true", help="push the build branches and write the PR texts")
    p.add_argument("--pr", nargs=2, metavar=("REPO", "URL"), help="record a repo's PR")
    p.add_argument("--status", action="store_true", help="where the run is, and the next step")
    p.add_argument("--close", metavar="RESULT", help="end the run: failed (with --why and --feature)")
    p.add_argument("--max", type=int, metavar="N", help="with --plan or --start: at most N tasks")
    p.add_argument("--only", metavar="IDS", help="with --plan or --start: only these tasks, e.g. T01,T02")
    p.add_argument("--repo", metavar="NAME", help="with --plan or --start: only this repo's tasks")
    p.add_argument("--step", action="store_true", help="with --start: pause after each task")
    p.add_argument("--wave", action="store_true", help="with --start: pause after each wave")
    p.add_argument("--no-pause", dest="no_pause", action="store_true",
                   help="with --plan or --start: no pause, even when chopchop.yaml says auto.pause: wave")
    p.add_argument("--new", action="store_true", help="with --start: drop an open run and start again")
    p.add_argument("--why", help="with --stop: the reason. With --retry: what the person decided. "
                                 "With --close: why the feature failed")
    p.add_argument("--message", help="with --commit: the commit subject")
    p.add_argument("--outside", metavar="FILES", help="with --commit: files outside the task that it may commit")
    p.add_argument("--feature", metavar="REF", help="feature number, epic key or name")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.add_argument("--workspace", help="path to the _chopchop folder")
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    chosen = [a for a in ACTIONS if getattr(args, a) not in (None, False)]
    try:
        if len(chosen) != 1:
            raise UsageError("Use one of --%s." % ", --".join(ACTIONS))
        if args.max is not None and args.max < 1:
            raise UsageError("--max must be 1 or more.")
        ws = find_workspace(args.workspace)
        return globals()["cmd_" + chosen[0]](args, ws)
    except (UsageError, ConfigError, FeatureError, gitops.GitError, review.ReviewError) as e:
        print("Error: %s" % e, file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
