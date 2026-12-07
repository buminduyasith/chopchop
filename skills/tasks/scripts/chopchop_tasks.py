#!/usr/bin/env python3
"""chopchop tasks: cut a design into small tasks and track them in _chopchop/<NNN-feature>/tasks/.

Usage (the same words you type after the tasks skill)
  chopchop_tasks.py --new design.md specs/ --name refunds   new feature 00N-refunds, design copied in
  chopchop_tasks.py --new design.md --feature 1             add or refresh the design of feature 001
  chopchop_tasks.py --from-spec 1                           cut tasks from the feature's spec/spec.json
  chopchop_tasks.py --check 1                               check the task files, refresh plan.md and status.md
  chopchop_tasks.py --branch 1                              show the feature branch chopchop suggests
  chopchop_tasks.py --branch 1 --create                     create it in every repo the tasks use, and push
  chopchop_tasks.py --status 1 [--open]                     write status.md (--open: start the dashboard)
  chopchop_tasks.py --set T02 in-review --feature 1 [--owner dev-b] [--pr URL]
  chopchop_tasks.py --list                                  list features and their tasks
  chopchop_tasks.py --init --base dev [--repo api=../api]   create _chopchop/chopchop.yaml
  chopchop_tasks.py --base dev | --repo api=../api          save the base branch or a repo in chopchop.yaml

A feature is a number (1, 001), an epic key (PAY-120) or part of the folder name. With only one
feature you can leave it out. Options: --json (machine-readable), --workspace PATH (the _chopchop folder).

Standard library only. Python 3.8+.
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from chopchoplib import board, cite, events, features, gitops, layout, plain, specdata, stage, tasks, worktrees  # noqa: E402
from chopchoplib import config as configlib  # noqa: E402
from chopchoplib.config import ConfigError, exclude_workspace, find_workspace, git_toplevel, load_config  # noqa: E402
from chopchoplib.features import FeatureError, parse_front_matter, render_front_matter  # noqa: E402

SKILL_DIR = Path(__file__).resolve().parents[1]
SOURCES_FILE = "SOURCES.md"


class UsageError(Exception):
    pass


# --------------------------------------------------------------------------- config


def load_cfg(ws):
    """The raw map of chopchop.yaml, or {} when there is none. Kept for code that is not moved to the Config yet."""
    try:
        return load_config(ws)
    except ConfigError:
        if layout.workspace(ws).config.exists():
            raise
        return {}


def load_conf(ws):
    """The normalized Config of chopchop.yaml, or None when there is no chopchop.yaml yet."""
    if not layout.workspace(ws).config.exists():
        return None
    return configlib.load(ws)


def as_config(cfg, ws):
    """A Config from a Config, a raw map (older callers) or nothing. None when there is no config at all."""
    if cfg is None:
        return None
    if hasattr(cfg, "repos") and callable(cfg.repos):
        return cfg
    if isinstance(cfg, dict) and cfg:
        return configlib.Config(ws, cfg)
    return None


def base_of(cfg, ws):
    """The base branch from chopchop.yaml, or None."""
    c = as_config(cfg, ws)
    return c.base_branch() if c else None


def patterns_of(cfg, ws):
    """The branch name patterns from chopchop.yaml, or None for the built-in ones."""
    c = as_config(cfg, ws)
    return c.branches() if c else None


def repos_of(cfg, ws):
    """{name: path} from chopchop.yaml. Falls back to the repo that holds _chopchop/.

    cfg is the Config or the raw map. A path is relative to the folder that holds _chopchop/
    (repo_dir turns it into a full path)."""
    c = as_config(cfg, ws)
    if c is not None and c.repos_listed():
        return {name: _short(ws, r.path) for name, r in c.repos().items()}, True
    top = git_toplevel(Path(ws).parent) or Path(ws).parent
    return {Path(top).name: "."}, False


def _short(ws, path):
    """A repo path relative to the folder that holds _chopchop/, like ../payments-api or ".".
    A repo further away keeps its full path."""
    try:
        short = os.path.relpath(str(path), str(Path(ws).parent))
    except ValueError:  # another drive on Windows
        return str(path)
    return short if Path(short).parts.count("..") <= 1 else str(path)


def repo_dir(ws, path):
    p = Path(path).expanduser()
    return p if p.is_absolute() else (Path(ws).parent / p).resolve()


def set_scalar(cfg_path, key, value):
    text = cfg_path.read_text(encoding="utf-8")
    line = "%s: %s" % (key, value)
    if re.search(r"(?m)^%s\s*:.*$" % re.escape(key), text):
        text = re.sub(r"(?m)^%s\s*:.*$" % re.escape(key), lambda m: line, text, count=1)
    else:
        text = text.rstrip("\n") + "\n\n" + line + "\n"
    cfg_path.write_text(text, encoding="utf-8")


def set_repo(cfg_path, name, path):
    lines = cfg_path.read_text(encoding="utf-8").split("\n")
    entry = "  %s: %s" % (name, path)
    head = next((i for i, l in enumerate(lines) if re.match(r"^repos\s*:", l)), None)
    if head is None:
        lines = [l for l in lines]
        while lines and not lines[-1].strip():
            lines.pop()
        lines += ["", "repos:", entry, ""]
    else:
        lines[head] = "repos:"
        end = head + 1
        while end < len(lines) and (lines[end].startswith((" ", "\t")) or not lines[end].strip()):
            end += 1
        while end > head + 1 and not lines[end - 1].strip():
            end -= 1
        hit = next((i for i in range(head + 1, end)
                    if re.match(r"^\s+%s\s*:" % re.escape(name), lines[i])), None)
        if hit is not None:
            if not lines[hit].split(":", 1)[1].strip():
                raise UsageError("repos.%s has more settings than a path. Edit it in chopchop.yaml by hand." % name)
            lines[hit] = entry
        else:
            lines.insert(end, entry)
    cfg_path.write_text("\n".join(lines), encoding="utf-8")


def parse_repo_args(values):
    out = []
    for v in values or []:
        if "=" not in v:
            raise UsageError("--repo needs name=path, for example payments-api=../payments-api")
        name, path = v.split("=", 1)
        if not re.match(r"^[A-Za-z0-9_.-]+$", name.strip()):
            raise UsageError("Repo name '%s' may only use letters, numbers, dot, dash and underscore." % name)
        out.append((name.strip(), path.strip() or "."))
    return out


# --------------------------------------------------------------------------- feature files


def tasks_dir(feature):
    return layout.feature(feature).tasks_dir


def in_feature(feature, path):
    """A path inside the feature folder, as text, like spec/spec.json (v1) or work/spec.json (v2)."""
    try:
        return Path(path).relative_to(layout.feature(feature).folder).as_posix()
    except ValueError:
        return str(path)


def read_plan(feature, cfg):
    path = tasks_dir(feature) / tasks.PLAN_FILE
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    meta, _ = parse_front_matter(text)
    meta.setdefault("feature", feature.name)
    meta.setdefault("feature_branch", None)
    return meta, text


def read_sources(feature):
    path = layout.feature(feature).sources
    meta = features.read_front_matter(path)
    return meta.get("files") or []


def write_sources(feature, files):
    lines = [render_front_matter({"files": files}).rstrip(), "",
             "# Design sources", "",
             "_Written by chopchop. These files are copies. Change the original, then run "
             "The tasks skill (`--new <files> --feature %03d`) again._" % feature.number, "",
             plain.summary_block([
                 ("What", "the design files this feature was cut from, and where each copy came from."),
                 ("Files", "%d" % len(files)),
                 ("To change one", "change the original, then copy it in again.")]),
             "| File | Copied from | Copied at |", "| --- | --- | --- |"]
    for f in files:
        lines.append("| [%s](%s) | `%s` | %s |" % (f["file"], f["file"], f["from"], f["copied"][:16].replace("T", " ")))
    path = layout.feature(feature).sources
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def collect_inputs(inputs):
    """[(source path, name inside design/)]. Folders keep their inner layout."""
    pairs = []
    for raw in inputs:
        src = Path(raw).expanduser().resolve()
        if src.is_file():
            pairs.append((src, src.name))
        elif src.is_dir():
            for f in sorted(src.rglob("*")):
                rel = f.relative_to(src)
                if f.is_file() and not any(part.startswith(".") for part in rel.parts):
                    pairs.append((f, rel.as_posix()))
        else:
            raise UsageError("Design input not found: %s" % raw)
    seen = {}
    for src, name in pairs:
        if name == SOURCES_FILE:
            raise UsageError("%s uses the name %s, which chopchop keeps for itself. Rename it." % (src, name))
        if name in seen and seen[name] != src:
            raise UsageError("Two inputs would both be copied as design/%s:\n  %s\n  %s\nRename one."
                             % (name, seen[name], src))
        seen[name] = src
    if not pairs:
        raise UsageError("No design files found in: %s" % ", ".join(inputs))
    return list(dict(((n, (s, n)) for s, n in pairs)).values())


def copy_design(feature, inputs):
    design = layout.feature(feature).design_dir
    design.mkdir(parents=True, exist_ok=True)
    known = {f["file"]: f for f in read_sources(feature)}
    report = []
    for src, name in collect_inputs(inputs):
        target = layout.feature(feature).source(name)
        digest = sha(src)
        old = known.get(name)
        if target.exists() and target.resolve() == src:
            status = "unchanged"
        elif target.exists() and sha(target) == digest:
            status = "unchanged"
        else:
            status = "changed" if target.exists() else "added"
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(str(src), str(target))
        if status != "unchanged" or not old:
            known[name] = {"file": name, "from": str(src), "sha256": digest, "copied": board.now()}
        report.append({"file": name, "from": str(src), "status": status})
    write_sources(feature, sorted(known.values(), key=lambda f: f["file"]))
    return report


def ensure_tasks_dir(feature):
    d = tasks_dir(feature)
    d.mkdir(parents=True, exist_ok=True)
    log = d / tasks.CHANGELOG_FILE
    if not log.exists():
        log.write_text(tasks.CHANGELOG_TEMPLATE.format(feature=feature.name), encoding="utf-8")
    return d


def refresh(ws, feature, cfg):
    """Rewrite the parts chopchop owns: ## Branch in each task, plan.md and status.md."""
    d = ensure_tasks_dir(feature)
    found = tasks.load_tasks(d)
    plan_meta, plan_text = read_plan(feature, cfg)
    repos, _ = repos_of(cfg, ws)
    patterns = patterns_of(cfg, ws)
    fbranch = plan_meta.get("feature_branch")
    in_trees = fbranch and worktrees.model(feature) == worktrees.WORKTREE
    c = as_config(cfg, ws) if in_trees else None
    pr_into = (c.land().get("pr_into") if c is not None else None) or plan_meta.get("base_branch")
    for t in found:
        branch = tasks.task_branch_name(feature, t, patterns)
        tree = worktrees.path(ws, feature, t.get("repo")) if in_trees and t.get("repo") else None
        section = tasks.branch_section(t, fbranch, branch, repos.get(t.get("repo"), None),
                                       worktree=tree and _short(ws, tree), pr_into=pr_into)
        t.body = tasks.replace_section(t.body, "Branch", section)
        t.save()

    base = plan_meta.get("base_branch") or base_of(cfg, ws)
    board.write_if_changed(d / tasks.PLAN_FILE, board.render_plan(
        feature, found, plan_meta, read_sources(feature), board.read_notes(plan_text), base))
    board.write_if_changed(d / tasks.STATUS_FILE, board.render_status(feature, found, auto_view(feature)))
    log = d / tasks.CHANGELOG_FILE
    text = log.read_text(encoding="utf-8")
    if tasks.find_section(text, "Summary"):  # keep its count right when a person adds an entry by hand
        board.write_if_changed(log, tasks.changelog_with_summary(text))
    return found, plan_meta


def auto_view(feature):
    """What the auto skill did to each task, for status.md."""
    f = layout.feature(feature).auto
    try:
        st = json.loads(f.read_text(encoding="utf-8")) if f.is_file() else None
        if not st:
            return {}
        return {tid: {"state": t.get("state"), "commit": t.get("commit"), "fixed": t.get("fixed", 0),
                      "parked": len(t.get("parked") or []), "left": len(t.get("left") or []), "why": t.get("why"),
                      "round": t.get("round", 0), "branch": st["repos"][t["repo"]]["build_branch"]}
                for tid, t in st.get("tasks", {}).items()}
    except (ValueError, KeyError, TypeError, OSError):
        return {}


def rel(ws, path):
    try:
        return str(Path(path).relative_to(Path(ws).parent))
    except ValueError:
        return str(path)


def emit(args, data, lines):
    if args.json:
        print(json.dumps(data, indent=2, ensure_ascii=False))
    else:
        print("\n".join(lines))


# --------------------------------------------------------------------------- commands


def cmd_new(args, ws):
    cfg = load_conf(ws)
    if args.feature is not None and args.name:
        raise UsageError("Use --feature for an existing feature or --name for a new one, not both.")
    created = False
    if args.feature is not None:
        feature = features.resolve(ws, args.feature)
    elif args.name:
        epic = features.normalize_key(args.epic) if args.epic else None
        if args.epic and not epic:
            raise UsageError("'%s' does not look like an epic key (for example PAY-120)." % args.epic)
        if epic and features.find_by_epic(ws, epic):
            raise UsageError("Epic %s already has a folder. Use --feature %s." % (epic, epic))
        number = features.next_number(ws)
        name = (features.folder_name(number, epic, args.name) if epic
                else "%03d-%s" % (number, features.slugify(args.name)))
        if name.endswith("-"):
            raise UsageError("--name '%s' has no letters or numbers to use." % args.name)
        # The layout picks the place: features/<name> in a v2 workspace, _chopchop/<name> in a v1 one.
        # An empty workspace has no v2 folder yet, so it counts as v1 until init moves it.
        Path(ws).mkdir(parents=True, exist_ok=True)
        path = layout.workspace(ws).new_feature_dir(name)
        path.mkdir(parents=True)
        feature = features.Feature(path)
        created = True
    else:
        raise UsageError("Say which feature: --feature <number|epic|name> for an existing one, or "
                         "--name <short-name> for a new one. Run --list to see features.")

    report = copy_design(feature, args.new)
    ensure_tasks_dir(feature)
    plan_meta, _ = read_plan(feature, cfg)
    if created:
        plan_meta["title"] = args.name
        if epic:
            plan_meta["epic"] = epic
    plan_path = tasks_dir(feature) / tasks.PLAN_FILE
    if created or not plan_path.exists():
        plan_path.write_text(render_front_matter(plan_meta), encoding="utf-8")
    found, plan_meta = refresh(ws, feature, cfg)
    repos, configured = repos_of(cfg, ws)
    has_req = feature.file.exists()

    base = base_of(cfg, ws)
    design_dir = layout.feature(feature).design_dir
    data = {"feature": feature.name, "created": created, "path": str(feature.path),
            "design": report, "design_dir": str(design_dir),
            "tasks_dir": str(tasks_dir(feature)), "tasks": len(found),
            "requirement": str(feature.file) if has_req else None,
            "base_branch": base, "repos": repos, "repos_configured": configured,
            "config": cfg is not None}
    lines = ["Feature:  %s (%s)" % (feature.name, "new" if created else "existing")]
    for r in report:
        lines.append("Design:   %s (%s)" % (in_feature(feature, layout.feature(feature).source(r["file"])), r["status"]))
    lines.append("Story:    %s" % (rel(ws, feature.file) if has_req else "no requirement.md (design only)"))
    lines.append("Tasks:    %s (%d task files)" % (rel(ws, tasks_dir(feature)), len(found)))
    lines.append("Base:     %s" % (base or "NOT SET. Ask the user, then run --base <branch>"))
    lines.append("Repos:    %s%s" % (", ".join("%s = %s" % kv for kv in repos.items()),
                                     "" if configured else "  (a guess. Confirm with the user, then run --repo name=path)"))
    if cfg is None:
        lines.append("Config:   no chopchop.yaml yet. Run --init --base <branch>")
    changed = [r["file"] for r in report if r["status"] == "changed"]
    if changed and found:
        lines.append("Changed:  %s changed since the tasks were cut. Check which tasks it affects."
                     % ", ".join(changed))
    emit(args, data, lines)
    return 0


def cmd_from_spec(args, ws):
    cfg = load_conf(ws)
    feature = features.resolve(ws, args.from_spec)
    fl = layout.feature(feature)
    spec_path = fl.spec_json
    if not spec_path.is_file():
        hint = (" The feature has a design: run the spec skill first, tasks are cut from the spec."
                if fl.design.is_file() else "")
        raise UsageError("No %s in %s.%s" % (in_feature(fl, spec_path), feature.name, hint))
    try:
        spec = json.loads(spec_path.read_text(encoding="utf-8"))
    except ValueError as e:
        raise UsageError("%s is not valid JSON: %s" % (in_feature(fl, spec_path), e))
    report = fl.work / "spec-build.json"
    try:
        built = json.loads(report.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        built = None
    if not built or not built.get("ready"):
        raise UsageError("The spec is not ready: run the spec skill --build %s until it says ready." % feature.number)
    smeta = features.read_front_matter(fl.spec)
    notes = []
    if not smeta.get("approved_by") and stage.reviewed(smeta, fl.spec):
        notes.append("the spec was reviewed by an agent (%s), not approved by a person." % smeta["reviewed_by"])
    elif not smeta.get("approved_by"):
        notes.append("the spec is not approved yet. A person says yes with the spec skill --approve \"Name\".")
    elif smeta.get("changed_since_approval"):
        notes.append("the spec changed after %s approved it. A person approves it again with "
                     "The spec skill --approve \"Name\"." % smeta.get("approved_by"))
    d = ensure_tasks_dir(feature)
    repos, _ = repos_of(cfg, ws)
    dirs = {name: repo_dir(ws, path) for name, path in repos.items()}
    snippets = {}
    for r in cite.check_all(specdata.cites(spec), dirs):
        lines = r.get("now") or r.get("old")
        if lines:
            snippets[r["raw"]] = "\n".join(cite.mask(x)[0] for x in lines[:cite.MAX_LINES])
    wanted = specdata.to_tasks(spec, snippets)
    existing = tasks.load_tasks(d)
    if existing:
        have = {t.get("package") or t.get("journey") for t in existing}
        new = [w for w in wanted if (w["meta"].get("package") or w["meta"].get("journey")) not in have]
        data = {"feature": feature.name, "written": [], "existing": len(existing),
                "not_cut": [w["meta"].get("package") or w["meta"].get("journey") for w in new]}
        lines = ["Tasks:    %d already exist. chopchop never rewrites them." % len(existing)]
        if new:
            lines.append("Not cut:  %s are in the spec but have no task. Ask the user before adding them."
                         % ", ".join(data["not_cut"]))
        lines += ["Warning:  %s" % w for w in notes]
        emit(args, dict(data, warnings=notes), lines)
        return 1 if new else 0
    plan_path = d / tasks.PLAN_FILE
    if not plan_path.exists():
        plan_path.write_text(render_front_matter({"title": spec.get("title") or feature.name}), encoding="utf-8")
    written = []
    for w in wanted:
        path = d / w["file"]
        path.write_text(render_front_matter(w["meta"]) + w["body"], encoding="utf-8")
        written.append(w["file"])
    found, _ = refresh(ws, feature, cfg)
    repos, configured = repos_of(cfg, ws)
    errors, warnings = tasks.check(found, list(repos) if configured else None)
    warnings = notes + warnings + tasks.lint(found)
    events.log(feature, "tasks", "%d tasks cut from the spec: %s" % (len(written), ", ".join(t.id for t in found)))
    data = {"feature": feature.name, "written": written, "errors": errors, "warnings": warnings,
            "tasks": [{"id": t.id, "title": t.get("title"), "repo": t.get("repo"), "wave": t.get("wave"),
                       "size": t.get("size"), "depends_on": t.get("depends_on"),
                       "from": t.get("package") or t.get("journey")} for t in found]}
    lines = ["Cut:      %d tasks from %s" % (len(written), rel(ws, spec_path))]
    for t in found:
        lines.append("  %s  %-34s %-16s wave %s  %s  from %s%s" % (
            t.id, str(t.get("title"))[:34], t.get("repo"), t.get("wave"), t.get("size"),
            t.get("package") or t.get("journey"),
            "  after %s" % ", ".join(t.get("depends_on")) if t.get("depends_on") else ""))
    lines += ["Error:    %s" % e for e in errors]
    lines += ["Warning:  %s" % w for w in warnings]
    if not errors:
        lines.append("Next:     show the plan and the branch: --branch %03d" % feature.number)
    emit(args, data, lines)
    return 0 if not errors else 1


def cmd_check(args, ws):
    cfg = load_conf(ws)
    feature = features.resolve(ws, args.check)
    found, _ = refresh(ws, feature, cfg)
    repos, configured = repos_of(cfg, ws)
    errors, warnings = tasks.check(found, list(repos) if configured else None)
    warnings += tasks.lint(found)
    if not found:
        errors.append("No task files yet in %s" % rel(ws, tasks_dir(feature)))
    waves = sorted({t.get("wave") for t in found if isinstance(t.get("wave"), int)})
    data = {"feature": feature.name, "ok": not errors, "tasks": len(found), "waves": waves,
            "repos": sorted({str(t.get("repo")) for t in found if t.get("repo")}),
            "errors": errors, "warnings": warnings}
    lines = ["Check:    %s · %d tasks · waves %s · repos %s" % (
        feature.name, len(found), ", ".join(map(str, waves)) or "-", ", ".join(data["repos"]) or "-")]
    lines += ["Error:    %s" % e for e in errors]
    lines += ["Warning:  %s" % w for w in warnings]
    lines.append("Result:   %s" % ("OK" if not errors else "%d error(s). Fix the task files and run --check again."
                                   % len(errors)))
    emit(args, data, lines)
    return 0 if not errors else 1


def branch_config(ws):
    """(Config or None, {repo: Path}, repos listed). None when there is no chopchop.yaml yet."""
    if not layout.workspace(ws).config.is_file():
        repos, configured = repos_of({}, ws)
        return None, {n: repo_dir(ws, p) for n, p in repos.items()}, configured
    conf = configlib.load(ws)
    return conf, {n: r.path for n, r in conf.repos().items()}, conf.repos_listed()


def cmd_branch(args, ws):
    """The feature branch, the same name in every repo of the feature.

    New features (git model "worktree"): the branch is cut from the base branch and checked out in
    a worktree per repo under _chopchop/.worktrees/. It is pushed when the PR opens. No build or
    task branches. Older features ("build"): the branch is cut and pushed, as before."""
    cfg = load_cfg(ws)
    conf, repos, configured = branch_config(ws)
    feature = features.resolve(ws, args.branch)
    plan_meta, _ = read_plan(feature, cfg)
    base = args.base or plan_meta.get("base_branch") or (conf.base_branch() if conf else None)
    if not base:
        raise UsageError("Base branch is not set. Ask the user which branch they work from (for example "
                         "dev), then run --base <branch>.")
    patterns = conf.branches() if conf else None
    current = plan_meta.get("feature_branch")
    name = args.branch_name or current or tasks.feature_branch_name(feature, patterns)
    if current and args.branch_name and args.branch_name != current:
        raise UsageError("This feature already uses %s. chopchop does not rename it." % current)

    found = tasks.load_tasks(tasks_dir(feature))
    used = sorted({str(t.get("repo")) for t in found if t.get("repo")}) or sorted(repos)
    unknown = [r for r in used if r not in repos]
    if unknown:
        raise UsageError("Tasks use repos that are not in chopchop.yaml: %s. Add them with --repo name=path."
                         % ", ".join(unknown))
    problem = gitops.safe_name(name, base)
    if problem:
        raise UsageError(problem)
    starts = {}
    for item in args.from_branch or []:
        repo, _, branch = item.partition("=")
        if repo not in used or not branch:
            raise UsageError("--from names %s, which is not one of this feature's repos: %s" % (repo, ", ".join(used)))
        starts[repo] = branch
    model = worktrees.model(feature, repo_paths={r: repos[r] for r in used},
                            build_branch=tasks.build_branch_name(feature, patterns))

    results = []
    for r in used:
        path = repos[r]
        if model == worktrees.WORKTREE:
            res = branch_worktree(ws, feature, r, path, name, base, starts.get(r), args.create)
        elif args.create:
            res = gitops.create_branch(path, name, base, push=not args.no_push, start=starts.get(r))
        else:
            exists = gitops.is_repo(path) and (gitops.local_branch_exists(path, name) or
                                               (gitops.has_remote(path) and gitops.remote_branch_exists(path, name)))
            res = {"status": "exists" if exists else "planned",
                   "message": "already there" if exists else
                   ("will be created from origin/%s and pushed" % starts.get(r, base) if gitops.is_repo(path)
                    else "%s is not a git repo" % path)}
        res.update({"repo": r, "path": str(path)})
        results.append(res)

    ok = all(r["status"] != "failed" for r in results)
    if args.create and any(r["status"] in ("created", "exists") for r in results):
        plan_meta["base_branch"] = base
        plan_meta["feature_branch"] = name
        plan_meta["git_model"] = model
        cut = {r["repo"]: starts[r["repo"]] for r in results
               if r["status"] == "created" and r["repo"] in starts and r.get("branch_made", True)}
        if cut:  # only a branch that was really cut from the start branch is stacked on it
            plan_meta["stacked_on"] = dict(plan_meta.get("stacked_on") or {}, **cut)  # base_branch stays base
        plan_meta["branch_repos"] = sorted(set(plan_meta.get("branch_repos") or []) |
                                           {r["repo"] for r in results if r["status"] in ("created", "exists")})
        plan_path = tasks_dir(feature) / tasks.PLAN_FILE
        _, text = read_plan(feature, cfg)
        _, body = parse_front_matter(text)
        tasks_dir(feature).mkdir(parents=True, exist_ok=True)
        plan_path.write_text(render_front_matter(plan_meta) + body, encoding="utf-8")
        refresh(ws, feature, cfg)
        made = [r["repo"] for r in results if r["status"] == "created" and r.get("branch_made", True)]
        if made:
            events.log(feature, "tasks", "Feature branch %s created from %s in %s" % (name, base, ", ".join(made)))

    data = {"feature": feature.name, "branch": name, "base": base, "created": bool(args.create),
            "ok": ok, "repos": results, "repos_configured": configured, "git_model": model}
    lines = ["Feature:  %s" % feature.name,
             "Branch:   %s (from %s)" % (name, base)]
    for r in results:
        lines.append("Repo:     %-20s %-8s %s" % (r["repo"], r["status"], r["message"]))
        if r.get("worktree"):
            lines.append("          worktree %s" % r["worktree"])
    if not args.create:
        lines.append("Next:     ask the user to approve this name, then run --branch %03d --create" % feature.number)
    elif ok and model == worktrees.WORKTREE:
        lines.append("Done:     every task of this feature is built on %s, in the worktrees above. Your own "
                     "checkouts were not touched." % name)
    elif ok:
        lines.append("Done:     every task file now shows how to cut its branch from %s." % name)
    emit(args, data, lines)
    return 0 if ok else 1


def branch_worktree(ws, feature, repo, path, name, base, start, create):
    """One repo of a worktree-model feature: show the plan, or make the branch and the worktree."""
    where = worktrees.path(ws, feature, repo)
    if not create:
        if not gitops.is_repo(path):
            return {"status": "planned", "message": "%s is not a git repo" % path}
        there = worktrees.find(ws, feature, repo, path)
        if there and there.get("registered") and there.get("branch") == name:
            return {"status": "exists", "message": "already there", "worktree": str(where)}
        has = gitops.local_branch_exists(path, name) or (gitops.has_remote(path) and gitops.remote_branch_exists(path, name))
        return {"status": "planned", "worktree": str(where),
                "message": "the branch is there, a worktree will be made" if has else
                "will be cut from %s%s, in a worktree" % ("origin/" if gitops.has_remote(path) else "", start or base)}
    res = worktrees.make(ws, feature, repo, path, name, base, start=start)
    res["worktree"] = res.pop("path")
    return res


def cmd_status(args, ws):
    cfg = load_conf(ws)
    feature = features.resolve(ws, args.status)
    found, plan_meta = refresh(ws, feature, cfg)
    by_id = {t.id: t for t in found}
    path = tasks_dir(feature) / tasks.STATUS_FILE
    columns = {s: [t for t in found if t.get("status") == s] for s in tasks.STATUSES}
    data = {"feature": feature.name, "status_md": str(path),
            "feature_branch": plan_meta.get("feature_branch"),
            "columns": {s: [{"id": t.id, "title": t.get("title"), "owner": t.get("owner"),
                             "waiting_on": tasks.waiting_on(t, by_id)} for t in ts] for s, ts in columns.items()}}
    lines = ["Feature:  %s · %d tasks · %d done" % (feature.name, len(found), len(columns["done"]))]
    for s in tasks.STATUSES:
        items = ["%s%s" % (t.id, " (waiting on %s)" % ", ".join(tasks.waiting_on(t, by_id))
                           if s == "todo" and tasks.waiting_on(t, by_id) else "") for t in columns[s]]
        lines.append("%-13s%s" % (tasks.STATUS_TITLES[s] + ":", ", ".join(items) or "-"))
    lines.append("File:        %s" % rel(ws, path))
    if args.open:
        data["dashboard"] = board.open_dashboard(ws)
        lines.append(data["dashboard"] or "Read:        %s (no dashboard skill next to this one)" % path)
    emit(args, data, lines)
    return 0


def cmd_set(args, ws):
    task_id, status = args.set
    task_id = task_id.upper()
    if status not in tasks.STATUSES:
        raise UsageError("Status must be one of: %s" % ", ".join(tasks.STATUSES))
    cfg = load_conf(ws)
    feature = features.resolve(ws, args.feature or "")
    found = tasks.load_tasks(tasks_dir(feature))
    hit = [t for t in found if t.id == task_id]
    if not hit:
        raise UsageError("No task %s in %s. Tasks: %s" % (task_id, feature.name, ", ".join(t.id for t in found) or "none"))
    t = hit[0]
    old = t.get("status")
    t.meta["status"] = status
    if args.owner is not None:
        t.meta["owner"] = args.owner or None
    if args.pr is not None:
        t.meta["pr"] = args.pr or None
    t.save()
    refresh(ws, feature, cfg)
    if old != status:
        events.log(feature, "done" if status == "done" else "tasks", "%s set to %s (was %s)" % (task_id, status, old),
                   task=task_id, repo=t.get("repo"))
    by_id = {x.id: x for x in tasks.load_tasks(tasks_dir(feature))}
    waiting = tasks.waiting_on(by_id[task_id], by_id)
    data = {"feature": feature.name, "task": task_id, "from": old, "to": status, "waiting_on": waiting}
    lines = ["Task:     %s %s: %s -> %s" % (task_id, t.get("title"), old, status)]
    if status == "in-progress" and waiting:
        lines.append("Warning:  still waiting on %s" % ", ".join(waiting))
    emit(args, data, lines)
    return 0


def cmd_list(args, ws):
    rows = []
    for f in features.all_features(ws):
        found = tasks.load_tasks(tasks_dir(f))
        rows.append({"number": "%03d" % f.number, "folder": f.name, "epic": f.epic, "tasks": len(found),
                     "done": sum(1 for t in found if t.get("status") == "done")})
    if args.json:
        print(json.dumps(rows, indent=2, ensure_ascii=False))
        return 0
    if not rows:
        print("No features yet in %s" % ws)
        return 0
    print("  No.  Epic       Folder                                           Tasks")
    for r in rows:
        print("  %s  %-10s %-48s %s" % (r["number"], r["epic"] or "-", r["folder"],
                                       "%d (%d done)" % (r["tasks"], r["done"]) if r["tasks"] else "none yet"))
    return 0


def cmd_config(args, ws):
    cfg_path = layout.workspace(ws).config
    lines = []
    if args.init:
        ws.mkdir(parents=True, exist_ok=True)
        if cfg_path.exists():
            lines.append("Exists:   %s (left as is)" % cfg_path)
        else:
            top = git_toplevel(Path(ws).parent) or Path(ws).parent
            text = (SKILL_DIR / "templates" / "chopchop.yaml").read_text(encoding="utf-8")
            if args.repo:
                text = text.replace("  my-app: .\n", "")  # the user named the repos
            else:
                text = text.replace("my-app: .", "%s: ." % re.sub(r"[^A-Za-z0-9_.-]", "-", Path(top).name))
            cfg_path.write_text(text, encoding="utf-8")
            lines.append("Created:  %s" % cfg_path)
        lines += ignore_workspace(ws)
    if not cfg_path.exists():
        raise UsageError("No chopchop.yaml in %s. Run --init first." % ws)
    if args.base:
        set_scalar(cfg_path, "base_branch", args.base)
        lines.append("Saved:    base_branch: %s" % args.base)
    for name, path in parse_repo_args(args.repo):
        set_repo(cfg_path, name, path)
        lines.append("Saved:    repos.%s: %s" % (name, path))
    cfg = load_conf(ws)
    base = base_of(cfg, ws)
    if not base:
        lines.append("Next:     ask the user which branch they work from, then run --base <branch>")
    emit(args, {"config": str(cfg_path), "base_branch": base,
                "repos": repos_of(cfg, ws)[0]}, lines)
    return 0


def ignore_workspace(ws):
    changed, already = exclude_workspace(ws)
    if changed:
        return ["Updated:  %s (added _chopchop/, local only, nothing to commit)" % changed]
    return ["Ignored:  _chopchop/ is already ignored"] if already else []


# --------------------------------------------------------------------------- main


def build_parser():
    p = argparse.ArgumentParser(prog="chopchop_tasks.py", description=__doc__.split("\n")[0],
                                formatter_class=argparse.RawDescriptionHelpFormatter,
                                epilog="\n".join(__doc__.split("\n")[2:]))
    p.add_argument("--new", nargs="+", metavar="PATH", help="design or spec files or folders to copy in")
    p.add_argument("--name", help="short name for a new feature (with --new)")
    p.add_argument("--epic", help="epic key for a new feature (with --new --name)")
    p.add_argument("--feature", metavar="REF", help="which feature (with --new or --set)")
    p.add_argument("--from-spec", nargs="?", const="", metavar="REF", help="cut tasks from spec/spec.json")
    p.add_argument("--check", nargs="?", const="", metavar="REF", help="check the task files")
    p.add_argument("--branch", nargs="?", const="", metavar="REF", help="show or create the feature branch")
    p.add_argument("--create", action="store_true", help="with --branch: create and push it")
    p.add_argument("--branch-name", help="with --branch: use this name instead of the suggested one")
    p.add_argument("--no-push", action="store_true", help="with --branch --create: do not push")
    p.add_argument("--from", dest="from_branch", action="append", metavar="REPO=BRANCH",
                   help="with --branch --create: cut this repo's branch from BRANCH (a stacked feature)")
    p.add_argument("--status", nargs="?", const="", metavar="REF", help="write status.md and say where each task stands")
    p.add_argument("--open", action="store_true", help="with --status: start the live dashboard and open it")
    p.add_argument("--set", nargs=2, metavar=("TASK", "STATUS"), help="set a task's status")
    p.add_argument("--owner", help="with --set: who owns the task")
    p.add_argument("--pr", help="with --set: link to the PR")
    p.add_argument("--list", action="store_true", help="list features")
    p.add_argument("--init", action="store_true", help="create _chopchop/chopchop.yaml")
    p.add_argument("--base", help="save the base branch (for example dev) in chopchop.yaml")
    p.add_argument("--repo", action="append", metavar="NAME=PATH", help="save a code repo in chopchop.yaml")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.add_argument("--workspace", help="path to the _chopchop folder")
    return p


def pick_command(args):
    chosen = [name for name, on in (("new", args.new is not None), ("from_spec", args.from_spec is not None),
                                    ("check", args.check is not None),
                                    ("branch", args.branch is not None), ("status", args.status is not None),
                                    ("set", args.set is not None), ("list", args.list)) if on]
    if len(chosen) > 1:
        raise UsageError("Use one of --%s at a time." % ", --".join(chosen))
    if chosen:
        if chosen[0] != "branch" and (args.init or args.repo):
            raise UsageError("Run --init / --base / --repo on their own.")
        return chosen[0]
    if args.init or args.base or args.repo:
        return "config"
    raise UsageError("Nothing to do. See --help.")


COMMANDS = {"new": cmd_new, "from_spec": cmd_from_spec, "check": cmd_check, "branch": cmd_branch, "status": cmd_status,
            "set": cmd_set, "list": cmd_list, "config": cmd_config}


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        ws = find_workspace(args.workspace)
        return COMMANDS[pick_command(args)](args, ws)
    except (UsageError, ConfigError, FeatureError, gitops.GitError, ValueError) as e:
        print("Error: %s" % e, file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
