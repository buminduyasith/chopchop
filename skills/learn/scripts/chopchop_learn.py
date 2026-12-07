#!/usr/bin/env python3
"""Learn: build and refresh the system map of every repo in chopchop.yaml.

Usage
  chopchop_learn.py --prepare [--repo NAME ...] [--json]   what each explorer should read, and what changed
  chopchop_learn.py --write UPDATE.json [UPDATE.json ...]  check helper updates, merge, write the map
  chopchop_learn.py --status [--json]                      how fresh the map is

The map is _chopchop/notes/system-map.json (system/ in an older workspace), with system-map.md
beside it for people.
--prepare gives each repo a mode:
  full     the map has never read it (or its commit is gone): read the whole repo
  refresh  the map read it before: read only the changed files listed
  fresh    nothing changed since the map read it: skip it
  missing  the path is not a git repo

An update covers one or more repos. See the learn skill's SCHEMA.md for its shape. The script
fills commit, owners (from CODEOWNERS), hotspots (from git log) and ADRs by itself.

Needs the tasks skill next to it. Standard library only. Python 3.8+.
"""

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
TASKS_SCRIPTS = HERE.parents[1] / "tasks" / "scripts"
if not (TASKS_SCRIPTS / "chopchoplib" / "systemmap.py").is_file():
    sys.exit("Error: learn needs the tasks skill next to it (%s not found)." % TASKS_SCRIPTS)
sys.path.insert(0, str(TASKS_SCRIPTS))

from chopchoplib import gitops, helpers, layout, systemmap  # noqa: E402
from chopchoplib import config as configlib  # noqa: E402
from chopchoplib.config import ConfigError, find_workspace  # noqa: E402

WORK_DIR = "work"


class UsageError(Exception):
    pass


MAP_TREES = "_map"


def repos(cfg, ws):
    """{name: full path} of every repo in chopchop.yaml. cfg is the Config."""
    if not cfg.repos_listed():
        raise UsageError("chopchop.yaml has no repos. Run the init skill first.")
    return {name: Path(r.path).resolve() for name, r in cfg.repos().items()}


def base_tree(ws, name, path, base, make=True):
    """(the folder to map, what it is). The map is of the merged code: the tip of origin/<base>, fetched and
    checked out detached in chopchop's own worktree (.worktrees/_map/<repo>). The user's checkout is never
    moved or changed: it may be on another branch, or behind (trial 1 round 2, issue 27). With no origin
    or no base branch there, the checkout itself is mapped."""
    path = Path(path)
    if not base or not gitops.is_repo(path) or not gitops.has_remote(path, "origin"):
        return path, None
    gitops.git(path, "fetch", "-q", "origin", "refs/heads/%s:refs/remotes/origin/%s" % (base, base))
    code, sha, _ = gitops.git(path, "rev-parse", "-q", "--verify", "refs/remotes/origin/%s^{commit}" % base)
    if code != 0 or not sha:
        return path, None
    tree = layout.workspace(ws).worktrees_dir / MAP_TREES / name
    if gitops.is_repo(tree):
        code = gitops.git(tree, "checkout", "-q", "--detach", sha)[0]
    elif make:
        tree.parent.mkdir(parents=True, exist_ok=True)
        code = gitops.git(path, "worktree", "add", "-q", "--detach", str(tree), sha)[0]
    else:
        return path, None
    return (tree, "origin/%s at %s" % (base, sha[:7])) if code == 0 else (path, None)


def drop_trees(ws, paths):
    """Remove chopchop's map worktrees once the map is written. Never touches the user's checkout."""
    root = layout.workspace(ws).worktrees_dir / MAP_TREES
    for name, path in paths.items():
        tree = root / name
        if tree.is_dir():
            gitops.git(path, "worktree", "remove", str(tree))
    try:
        root.rmdir()
    except OSError:
        pass


def work_dir(ws):
    """Where the explorers write their updates: a work/ folder beside the map."""
    return layout.workspace(ws).system_dir / WORK_DIR


def prepare(ws, cfg, only=None):
    paths = repos(cfg, ws)
    if only:
        unknown = [r for r in only if r not in paths]
        if unknown:
            raise UsageError("Not in chopchop.yaml: %s. Repos: %s" % (", ".join(unknown), ", ".join(paths)))
    m = systemmap.load(ws) or systemmap.empty()
    work = work_dir(ws)
    out = []
    for name, path in paths.items():
        if only and name not in only:
            continue
        where, reads = base_tree(ws, name, path, cfg.base_branch())
        fact = systemmap.repo_facts(name, where, m["repos"].get(name))
        fact.update(update_file=str(work / ("%s.json" % name)), checkout=str(path),
                    reads=reads or "your checkout (no origin/%s to read)" % (cfg.base_branch() or "base"))
        out.append(fact)
    return {"workspace": str(ws), "map": str(systemmap.path_of(ws)), "map_exists": systemmap.path_of(ws).is_file(),
            "work": str(work), "repos": out,
            "to_read": [f["name"] for f in out if f["mode"] in ("full", "refresh")],
            "calls": {"explorer": helpers.for_role(helpers.settings(cfg), "explorer")},
            # only an old config without agents: asks the helper questions; the new shape has defaults
            "helpers_ask": not helpers.settings(cfg)["set"]}


def write(ws, cfg, files):
    paths = repos(cfg, ws)
    current = systemmap.load(ws) or systemmap.empty()
    merged, notes = current, []
    for f in files:
        try:
            update = json.loads(Path(f).read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            raise UsageError("Cannot read %s: %s" % (f, e))
        errors, warnings = systemmap.validate(update, set(paths), merged)
        if errors:
            raise UsageError("%s has problems, nothing was written:\n  - %s" % (f, "\n  - ".join(errors)))
        facts = {name: systemmap.repo_facts(name, base_tree(ws, name, paths[name], cfg.base_branch(), make=False)[0],
                                            merged["repos"].get(name))
                 for name in update.get("repos") or {}}
        merged = systemmap.merge(merged, update, facts)
        notes += ["%s: %s" % (Path(f).name, w) for w in warnings]
    path = systemmap.save(ws, merged)
    drop_trees(ws, paths)
    return {"map": str(path), "md": str(path.parent / systemmap.MD_FILE), "warnings": notes,
            "repos": len(merged["repos"]), "nodes": len(merged["nodes"]), "links": len(merged["links"])}


def status(ws, cfg):
    paths = repos(cfg, ws)
    m = systemmap.load(ws)
    rows = []
    for name, path in paths.items():
        known = (m or {}).get("repos", {}).get(name)
        fact = systemmap.repo_facts(name, base_tree(ws, name, path, cfg.base_branch(), make=False)[0], known)
        rows.append({"repo": name, "mode": fact["mode"], "learned": (known or {}).get("learned"),
                     "behind": fact.get("behind"), "changed": fact.get("changed_count", 0),
                     "owners": (known or {}).get("owners") or (fact.get("owners") or {}).get("repo", [])})
    stale = [r["repo"] for r in rows if r["mode"] != "fresh"]
    return {"map_exists": m is not None, "updated": (m or {}).get("updated"), "repos": rows, "stale": stale}


def print_prepare(d):
    print("Map:      %s" % (d["map"] if d["map_exists"] else "none yet, every repo is a full read"))
    for f in d["repos"]:
        extra = ""
        if f["mode"] == "refresh":
            extra = "%d changed file(s) since %s" % (f["changed_count"], (f.get("map_commit") or "")[:7])
        elif f["mode"] == "full" and f.get("files") is not None:
            extra = "%d files (%s)" % (f["files"], ", ".join(f.get("languages") or []))
        elif f["mode"] == "missing":
            extra = "not a git repo: %s" % f["path"]
        owners = ", ".join((f.get("owners") or {}).get("repo") or []) or "no CODEOWNERS"
        if f.get("reads"):
            print("Reads:    %-20s %s, in %s" % (f["name"], f["reads"], f["path"]))
        print("Repo:     %-20s %-8s %s%s" % (f["name"], f["mode"], extra,
                                          "" if f["mode"] == "missing" else " · owners: %s" % owners))
    if d["to_read"]:
        print("Read:     %s (one explorer each, up to agents.max at once)" % ", ".join(d["to_read"]))
    else:
        print("Read:     nothing, the map is fresh")


def main(argv=None):
    p = argparse.ArgumentParser(prog="chopchop_learn.py", description=__doc__.split("\n")[0],
                                formatter_class=argparse.RawDescriptionHelpFormatter,
                                epilog="\n".join(__doc__.split("\n")[2:]))
    p.add_argument("--prepare", action="store_true", help="what to read in each repo")
    p.add_argument("--write", nargs="+", metavar="UPDATE_JSON", help="merge helper updates into the map")
    p.add_argument("--status", action="store_true", help="how fresh the map is")
    p.add_argument("--repo", action="append", help="only this repo (with --prepare); can repeat")
    p.add_argument("--workspace", help="the _chopchop folder (default: found from here)")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    args = p.parse_args(argv)
    ws = find_workspace(args.workspace)
    try:
        cfg = configlib.load(ws)
        if args.prepare:
            d = prepare(ws, cfg, args.repo)
            print(json.dumps(d, indent=2)) if args.json else print_prepare(d)
        elif args.write:
            d = write(ws, cfg, args.write)
            if args.json:
                print(json.dumps(d, indent=2))
            else:
                print("Map:      %s (%d repos, %d parts, %d links)" % (d["map"], d["repos"], d["nodes"], d["links"]))
                print("Read it:  %s" % d["md"])
                for w in d["warnings"]:
                    print("Warning:  %s" % w)
        elif args.status:
            d = status(ws, cfg)
            if args.json:
                print(json.dumps(d, indent=2))
            else:
                print("Map:      %s" % ("updated %s" % d["updated"] if d["map_exists"] else "none yet. Run the learn skill."))
                for r in d["repos"]:
                    print("Repo:     %-20s %-8s%s" % (r["repo"], r["mode"],
                                                     " (%d commits behind, %d files changed)" % (r["behind"] or 0, r["changed"])
                                                     if r["mode"] == "refresh" else ""))
        else:
            raise UsageError("Use --prepare, --write or --status. See --help.")
    except (UsageError, ConfigError, ValueError) as e:
        print("Error: %s" % e, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
