#!/usr/bin/env python3
"""chopchop review: review a code change before it is committed or merged.

Usage
  chopchop_review.py --pack                    pending changes in this repo (new files too)
  chopchop_review.py --pack T02                the same, for a chopchop task: also checks the task's limits
  chopchop_review.py --pack --branch [BASE]    this branch against its base
  chopchop_review.py --pack --repo PATH        a repo other than the one you are in
  chopchop_review.py --sort FINDINGS           sort the reviewer's findings into fix, park and stop
  chopchop_review.py --rules FILE [FILE ...]   the review rules that match these repo files

The pack lists the review rules the script picked for the changed files: the base review
(B1 to B18), the team's rules from _chopchop/rules/, the policy documents and the knowledge
paths. Each extra reviewer in chopchop.yaml (review.reviewers) whose repos and `for` globs
match the change gets a pack of its own next to the base one; --sort reads them all.

The reviewer (the chopchop:code-reviewer agent) reads pack.md and writes findings.json next to
it. A task id needs a chopchop workspace and the code and tasks skills next to this one.
Without a task it works in any git repo and keeps its files inside .git/, so nothing shows up
in the change. Options: --feature REF, --json, --workspace PATH.

Standard library only. Python 3.8+.
"""

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILLS = HERE.parents[1]
TASKS_SCRIPTS = SKILLS / "tasks" / "scripts"
CODE_SCRIPTS = SKILLS / "code" / "scripts"
if not (TASKS_SCRIPTS / "chopchoplib").is_dir():
    sys.exit("Error: review needs the tasks skill next to it (%s not found)." % TASKS_SCRIPTS)
sys.path.insert(0, str(TASKS_SCRIPTS))

from chopchoplib import events, layout, review  # noqa: E402
from chopchoplib import rules as ruleslib  # noqa: E402
from chopchoplib.config import ConfigError  # noqa: E402
from chopchoplib.features import FeatureError  # noqa: E402


class UsageError(Exception):
    pass


def emit(args, data, lines):
    if args.json:
        print(json.dumps(data, indent=2, ensure_ascii=False, default=str))
    else:
        print("\n".join(lines))


def task_setup(args):
    """Repo, pack folders and limits for a chopchop task."""
    sys.path.insert(0, str(CODE_SCRIPTS))
    import chopchop_code
    from chopchoplib.config import find_workspace, load_config
    ws = find_workspace(args.workspace)
    cfg = load_config(ws)
    try:
        feature, task = chopchop_code.find_task(ws, args.task, args.feature)
        ctx = chopchop_code.context(ws, cfg, feature, task)
    except chopchop_code.UsageError as e:
        raise UsageError(str(e))
    repo = Path(ctx["repo_path"])
    if not ctx["repo_ok"]:
        raise UsageError("%s is not a git repo. Fix its path in chopchop.yaml." % repo)
    base = "origin/%s" % ctx["feature_branch"] if ctx["feature_branch"] else None
    extra = {"task": review.task_rules(task), "task_file": str(task.path),
             "style": [s["path"] for s in ctx["style"] if s["exists"]],
             "guidelines": ctx["guidelines"]["path"] if ctx["guidelines"]["filled"] else None,
             "guides": [str(repo / g) for g in ctx["guides"]],
             "profile": ctx["profile"]["path"] if ctx["profile"]["exists"] else None,
             "workspace": str(ws), "feature_dir": str(feature.path)}
    reviews = layout.feature(feature.path).reviews_dir
    return repo, ctx["repo"], base, extra, lambda n: reviews / ("%s-r%d" % (task.id, n))


def team_rules(repo, workspace=None):
    """The style files, team guidelines and profile chopchop.yaml sets for this repo, when there is a workspace."""
    try:
        from chopchoplib.config import find_workspace, load_config
        import os
        here = os.getcwd()
        try:
            os.chdir(str(repo))
            ws = find_workspace(workspace)
        finally:
            os.chdir(here)
        cfg = load_config(ws)
        sys.path.insert(0, str(CODE_SCRIPTS))
        import chopchop_code
        from codelib import profile
        from chopchoplib import guidelines
    except Exception:  # no workspace, or no code skill: a plain review
        return None, [], None, None, None
    paths, _ = chopchop_code.chopchop_tasks.repos_of(cfg, ws)
    for name, raw in paths.items():
        if chopchop_code.chopchop_tasks.repo_dir(ws, raw).resolve() == repo.resolve():
            _, options = chopchop_code.repo_of(ws, cfg, name)
            style = [x["path"] for x in chopchop_code.style_files(repo, options, ws) if x["exists"]]
            prof = profile.path_for(ws, name)
            return name, style, str(prof) if prof.is_file() else None, guidelines.active(ws, cfg), ws
    return None, [], None, None, ws


def plain_setup(args):
    repo = review.toplevel(Path(args.repo or ".").expanduser().resolve())
    name, style, prof, rules, ws = team_rules(repo, args.workspace)
    extra = {"task": None, "task_file": None, "style": style, "guidelines": rules, "profile": prof,
             "guides": [str(repo / g) for g in review.GUIDES if (repo / g).is_file()],
             "workspace": str(ws) if ws else None, "feature_dir": None}
    return repo, name or repo.name, None, extra, lambda n: review.git_dir(repo) / "chopchop-review" / ("r%d" % n)


def rules_info(ws, name, files, repo):
    """The pack keys about rules, and the extra reviewers for this change."""
    rc = ruleslib.context(Path(ws) if ws else None, name, files, repo)
    return {"rules": rc["match"], "policy": rc["policy"], "knowledge": rc["knowledge"],
            "rule_problems": [p for p in rc["problems"] if "rules/" in p or "rules.yaml" in p]}, rc["reviewers"]


def earlier(folder_of, n):
    """Parked ideas from every earlier round, and the fixes asked for in the last one."""
    parked, fixed = [], []
    for k in range(1, n):
        f = Path(folder_of(k)) / review.SORTED
        if f.is_file():
            data = json.loads(f.read_text(encoding="utf-8"))
            parked += [review.one_line(i) for i in data.get("park", [])]
            if k == n - 1:
                fixed = [review.one_line(i) for i in data.get("fix", [])]
    return sorted(set(parked)), fixed


def cmd_pack(args):
    repo, name, task_base, extra, folder_of = task_setup(args) if args.task else plain_setup(args)
    if args.branch is not None:
        base = args.branch or task_base or review.default_base(repo)
        files, diff = review.branch_changes(repo, base)
        mode = "branch"
    else:
        base, mode = None, "pending"
        files = review.pending(repo)
        diff = review.pending_diff(repo, files)
    if not files:
        print("Nothing to review: %s has no %s." % (name, "changes against %s" % base if base else "pending changes"))
        return 1
    n = review.next_round(folder_of)
    parked, fixed = earlier(folder_of, n)
    more, reviewers = rules_info(extra.get("workspace"), name, files, repo)
    info = dict(extra, repo=name, repo_path=str(repo), mode=mode, base=base, files=files, round=n,
                parked=parked, fixed_last=fixed, **more)
    packs = review.write_round(folder_of(n), info, diff, reviewers)
    pack = Path(packs[0]["pack"])
    folder = pack.parent
    data = {"pack": str(pack), "diff": str(folder / review.DIFF), "findings": str(folder / review.FINDINGS),
            "round": n, "files": files, "task": args.task, "packs": packs,
            "rules": [r["id"] for r in ruleslib.matched(info["rules"])]}
    lines = ["Pack:     %s" % pack,
             "Diff:     %s (%d files, %d lines)" % (data["diff"], len(files), len(diff.splitlines())),
             "Rules:    %s" % rules_line(info["rules"]),
             "Findings: %s  (the reviewer writes them here)" % data["findings"]]
    lines += ["Problem:  %s" % " ".join(p.split()) for p in info["rule_problems"]]
    for x in packs[1:]:
        lines.append("Extra:    %s reviewer%s: %s" % (x["reviewer"], " (model: %s)" % x["model"] if x["model"] else "", x["pack"]))
    if len(packs) > 1:
        lines.append("Next:     start one chopchop:code-reviewer per pack (base and each extra), then --sort %s"
                     % data["findings"])
    else:
        lines.append("Next:     start chopchop:code-reviewer with the pack, then --sort %s" % data["findings"])
    emit(args, data, lines)
    return 0


def rules_line(m):
    hit = ruleslib.matched(m)
    on = ruleslib.base_on(m)
    return "%d team rule%s match%s (%s), %d base checks on" % (
        len(hit), "" if len(hit) == 1 else "s", "" if len(hit) == 1 else "", ", ".join(r["id"] for r in hit) or "none", len(on))


def task_report(info, folder):
    """In a feature: write the task's review report (work/reviews/<TID>.json) from every round so far."""
    task, feature_dir = info.get("task"), info.get("feature_dir")
    if not task or not feature_dir:
        return None
    rounds = []
    for k in range(1, int(info.get("round") or 1) + 1):
        f = Path(folder).parent / ("%s-r%d" % (task["id"], k)) / review.SORTED
        if f.is_file():
            rounds.append(json.loads(f.read_text(encoding="utf-8")))
    report = review.build_report(task["id"], info.get("repo"), rounds, info.get("rules"))
    path = review.write_report(layout.feature(feature_dir).review_report(task["id"]), report)
    broken = [r["id"] for r in report["rules"] + report["base"] if r["result"] == "broken"]
    if broken or report["notes"]:
        events.log(feature_dir, "rule", "%s review: %s broken%s." % (
            task["id"], ", ".join(broken) or "no rule", ", %d should note(s)" % len(report["notes"]) if report["notes"] else ""),
            task=task["id"], repo=info.get("repo"))
    return path


def cmd_sort(args):
    path = Path(args.sort).expanduser().resolve()
    if path.is_dir():
        path = path / review.FINDINGS
    folder = path.parent
    info, found = review.load_round(folder)
    result = review.sort(found, info.get("task"), [f["path"] for f in info.get("files", [])], info.get("rules"))
    (folder / review.SORTED).write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    lines = review.sort_lines(result) + ["Saved:    %s" % (folder / review.SORTED)]
    report = task_report(info, folder)
    if report:
        lines.append("Report:   %s" % report)
    emit(args, result, lines)
    return 1 if result["stop"] else 0


def cmd_rules(args):
    """The review rules that match some files of a repo. For a builder about to add a file."""
    repo = review.toplevel(Path(args.repo or ".").expanduser().resolve())
    name, _, _, _, ws = team_rules(repo, args.workspace)
    rc = ruleslib.context(ws, name or repo.name, args.rules, repo)
    m = rc["match"]
    data = {"repo": name or repo.name, "match": m, "problems": rc["problems"]}
    lines = ["Repo:     %s" % (name or repo.name), "Rules:    %s" % rules_line(m), ""] + ruleslib.brief_lines(m)
    lines += ["Problem:  %s" % " ".join(p.split()) for p in rc["problems"] if "rules" in p]
    emit(args, data, lines)
    return 0


def build_parser():
    p = argparse.ArgumentParser(prog="chopchop_review.py", description=__doc__.split("\n")[0],
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("task", nargs="?", help="with --pack: a chopchop task id, e.g. T02")
    p.add_argument("--pack", action="store_true", help="write the review pack for the reviewer")
    p.add_argument("--sort", metavar="FINDINGS", help="sort the findings file into fix, park and stop")
    p.add_argument("--rules", nargs="+", metavar="FILE", help="the review rules that match these repo files")
    p.add_argument("--branch", nargs="?", const="", metavar="BASE", help="with --pack: review this branch against BASE")
    p.add_argument("--repo", metavar="PATH", help="with --pack: the repo to review (default: the one you are in)")
    p.add_argument("--feature", metavar="REF", help="feature number, epic key or name")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.add_argument("--workspace", help="path to the _chopchop folder")
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        if args.rules:
            return cmd_rules(args)
        if args.pack == bool(args.sort):
            raise UsageError("Use --pack or --sort (or --rules).")
        if args.task:
            args.task = args.task.upper()
        return cmd_pack(args) if args.pack else cmd_sort(args)
    except (UsageError, review.ReviewError, ConfigError, FeatureError, ruleslib.RulesError) as e:
        print("Error: %s" % e, file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
