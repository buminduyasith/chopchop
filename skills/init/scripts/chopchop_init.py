#!/usr/bin/env python3
"""chopchop init: set up _chopchop/chopchop.yaml for a team.

Usage
  chopchop_init.py --detect                         what is here: repos, branches, style files, existing config
  chopchop_init.py --write answers.json             write chopchop.yaml (the new shape) and the v2 folders
  chopchop_init.py --check [--workspace WS]          check chopchop.yaml: every problem with its line
  chopchop_init.py --move-to-v2 [--workspace WS]     move a v1 workspace to v2, with a backup
  chopchop_init.py --style-skeleton NAME --repo-path PATH   start notes/NAME-style.md from what the code uses

answers.json:
  {"workspace": "/work/_chopchop", "project": "payments", "base_branch": "dev", "tracker": "jira",
   "repos": [{"name": "payments-api", "path": "/work/payments-api", "knowledge": ["docs/code-style.md"]}]}
  "team" is read as "project", and a repo's "style" as "knowledge". "agents" may be the old
  {max, model, effort, roles} or the new {default: {model, effort}, architect: {...}}.

--write keeps every setting of an existing chopchop.yaml (an old one is turned into the new
shape) and backs it up as chopchop.yaml.bak. It makes features/, rules/ (with a starter
rules/all.yaml), notes/ and lessons/inbox/. It never moves old feature folders: --move-to-v2 does.

Options: --json, --force (overwrite an existing style skeleton).
Needs tasks next to it (shared config code). Standard library only. Python 3.8+.
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
TASKS_SCRIPTS = HERE.parents[1] / "tasks" / "scripts"
if not (TASKS_SCRIPTS / "chopchoplib" / "config.py").is_file():
    sys.exit("Error: init needs the tasks skill next to it (%s not found)." % TASKS_SCRIPTS)
sys.path.insert(0, str(TASKS_SCRIPTS))

from chopchoplib import config as configlib  # noqa: E402
from chopchoplib import guidelines, helpers, layout, migrate  # noqa: E402,F401
from chopchoplib.config import CONFIG_FILE, WORKSPACE_DIR, exclude_workspace, find_workspace, git_toplevel, parse_yaml  # noqa: E402

BASE_CANDIDATES = ["dev", "develop", "development", "main", "master"]
STYLE_NAMES = re.compile(r"(style|convention|coding|guideline|standards?)[\w.-]*\.md$", re.I)
GUIDES = ["CLAUDE.md", "AGENTS.md", "CONTRIBUTING.md"]
FORMATTERS = {".editorconfig": "EditorConfig", ".prettierrc": "Prettier", ".prettierrc.json": "Prettier",
              "prettier.config.js": "Prettier", ".eslintrc": "ESLint", ".eslintrc.json": "ESLint",
              ".eslintrc.js": "ESLint", "eslint.config.js": "ESLint", "eslint.config.mjs": "ESLint",
              "biome.json": "Biome", "ruff.toml": "Ruff", ".flake8": "Flake8", "pyproject.toml": "pyproject",
              "checkstyle.xml": "Checkstyle", ".golangci.yml": "golangci-lint", "rustfmt.toml": "rustfmt",
              ".rubocop.yml": "RuboCop", ".stylelintrc": "Stylelint", ".clang-format": "clang-format",
              "detekt.yml": "detekt", ".scalafmt.conf": "scalafmt", ".swiftlint.yml": "SwiftLint"}
SKIP_DIRS = {".git", "node_modules", "build", "dist", "target", "out", ".venv", "venv", "__pycache__", ".gradle",
             ".idea", "vendor", "bin", "obj", ".next", "coverage", "_chopchop"}
LANGS = {".py": "Python", ".js": "JavaScript", ".jsx": "JavaScript", ".ts": "TypeScript", ".tsx": "TypeScript",
         ".java": "Java", ".kt": "Kotlin", ".go": "Go", ".rs": "Rust", ".cs": "C#", ".rb": "Ruby", ".php": "PHP",
         ".swift": "Swift", ".scala": "Scala", ".c": "C", ".cpp": "C++", ".vue": "Vue", ".dart": "Dart"}


class UsageError(Exception):
    pass


def git(path, *args):
    try:
        out = subprocess.run(["git"] + list(args), cwd=str(path), capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return ""
    return out.stdout.strip() if out.returncode == 0 else ""


def is_repo(path):
    return Path(path).is_dir() and git(path, "rev-parse", "--is-inside-work-tree") == "true"


# --------------------------------------------------------------------------- detect


def repo_facts(path):
    path = Path(path)
    remote = set()
    for line in git(path, "branch", "-r", "--format=%(refname:short)").splitlines():
        if line.startswith("origin/") and line != "origin/HEAD":
            remote.add(line[len("origin/"):])
    local = set(git(path, "branch", "--format=%(refname:short)").splitlines())
    head = git(path, "symbolic-ref", "--short", "refs/remotes/origin/HEAD").replace("origin/", "")
    styles = []
    for folder in (path, path / "docs", path / "doc", path / ".github"):
        if folder.is_dir():
            for f in sorted(folder.iterdir()):
                if f.is_file() and STYLE_NAMES.search(f.name):
                    styles.append(f.relative_to(path).as_posix())
    return {
        "name": path.name, "path": str(path), "origin": git(path, "remote", "get-url", "origin"),
        "current_branch": git(path, "branch", "--show-current"), "origin_head": head or None,
        "base_candidates": [b for b in BASE_CANDIDATES if b in remote or b in local],
        "style_files": styles, "guides": [g for g in GUIDES if (path / g).is_file()],
    }


def detect(cwd):
    cwd = Path(cwd).resolve()
    top = git_toplevel(cwd)
    # same rule as every other skill: CHOPCHOP_HOME, a workspace inside this repo, or a parent
    # workspace that lists this repo. A parent config that does not list it is not ours.
    found = find_workspace(start=cwd)
    existing = found if (found / CONFIG_FILE).is_file() else None
    repos = []
    if top and is_repo(top):
        repos.append(repo_facts(top))
        parent = Path(top).parent
    else:
        parent = cwd  # a folder that holds the repos: look at its children
    for sib in sorted(parent.iterdir()):
        if len(repos) >= 12:
            break
        if sib.is_dir() and sib != Path(top or "/nonexistent") and not sib.name.startswith(".") and (sib / ".git").exists():
            repos.append(repo_facts(sib))
    votes = Counter(b for r in repos for b in r["base_candidates"])
    base = next((b for b in BASE_CANDIDATES if votes.get(b)), None)
    locations = []
    if top:
        locations.append({"path": str(Path(top) / WORKSPACE_DIR), "why": "inside this repo (kept out of git on this machine)"})
        if len(repos) > 1:
            locations.append({"path": str(Path(top).parent / WORKSPACE_DIR),
                              "why": "next to all the repos, so every repo finds it"})
    else:
        locations.append({"path": str(cwd / WORKSPACE_DIR),
                          "why": "next to all the repos, so every repo finds it" if repos else "in this folder"})
    config = None
    if existing:
        try:
            config = parse_yaml((existing / CONFIG_FILE).read_text(encoding="utf-8")) or {}
        except Exception:  # a broken config: init offers to write a new one
            config = None
    return {"cwd": str(cwd), "git_top": str(top) if top else None, "existing_workspace": str(existing) if existing else None,
            "existing_config": config, "existing_shape": ("new" if isinstance(config, dict) and any(
                k in config for k in configlib.NEW_KEYS) else "old") if config is not None else None,
            "existing_layout": layout.workspace(existing).version if existing else None,
            "v1_to_move": migrate.plan(existing) if existing and migrate.needs_move(existing) else None,
            "workspace_options": locations, "suggested_base": base,
            "suggested_team": Path(top or cwd).name, "repos": repos}


# --------------------------------------------------------------------------- style skeleton


def style_facts(path, limit=4000):
    path = Path(path)
    langs, tools, seen = Counter(), [], 0
    for name, tool in FORMATTERS.items():
        if (path / name).exists() and tool not in tools:
            tools.append(tool)
    stack = [path]
    while stack and seen < limit:
        folder = stack.pop()
        try:
            entries = list(folder.iterdir())
        except OSError:
            continue
        for p in entries:
            if p.is_dir():
                if p.name not in SKIP_DIRS and not p.name.startswith("."):
                    stack.append(p)
            elif p.suffix in LANGS:
                langs[LANGS[p.suffix]] += 1
                seen += 1
    top = [d.name for d in sorted(path.iterdir()) if d.is_dir() and d.name not in SKIP_DIRS and not d.name.startswith(".")]
    return {"languages": [l for l, _ in langs.most_common(4)], "tools": tools, "top_folders": top[:15]}


def style_skeleton(name, facts):
    return "\n".join([
        "# Code style · %s" % name, "",
        "_chopchop follows this file for every task in %s. Started by init from the code; "
        "keep it short, real and checked by the team._" % name, "",
        "## Summary", "",
        "- **What:** how code is written in %s. chopchop follows it for every task." % name,
        "- **Languages:** %s" % (", ".join(facts["languages"]) or "?"),
        "- **Formatters and linters:** %s (their config wins on formatting)" % (", ".join(facts["tools"]) or "none found"),
        "- **Top folders:** %s" % (", ".join("`%s/`" % f for f in facts["top_folders"]) or "-"), "",
        "## Structure", "", "_Where things go: layers, folders, one example feature to copy._", "",
        "## Naming", "", "_Files, classes, functions, variables, tests._", "",
        "## Errors and logging", "", "_How errors are raised, returned and logged._", "",
        "## Tests", "", "_Framework, where tests live, how they are named, what to mock._", "",
        "## Do", "", "_Patterns the team wants._", "",
        "## Avoid", "", "_Things reviewers always push back on._", ""])


# --------------------------------------------------------------------------- write


def rel_to(base, path):
    path, base = Path(path).resolve(), Path(base).resolve()
    try:
        return path.relative_to(base).as_posix() or "."
    except ValueError:
        pass
    try:
        relpath = os.path.relpath(str(path), str(base))
        return relpath if not relpath.startswith(os.sep.join(["..", "..", ".."])) else str(path)
    except ValueError:
        return str(path)


def scalar(value):
    if value is None:
        return "null"
    if value is True or value is False:
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    s = str(value)
    if s == "" or re.search(r"^[\s\-?:,\[\]{}#&*!|>'\"%@`]|: | #|\s$|[{}]", s) or s.lower() in (
            "true", "false", "yes", "no", "on", "off", "null", "~") or re.match(r"^-?\d+(\.\d+)?$", s):
        return json.dumps(s)
    return s


def dump(value, indent=0):
    pad = "  " * indent
    lines = []
    for k, v in value.items():
        if isinstance(v, dict) and v:
            lines.append("%s%s:" % (pad, k))
            lines += dump(v, indent + 1)
        elif isinstance(v, list) and v and all(not isinstance(x, (dict, list)) for x in v):
            lines.append("%s%s: [%s]" % (pad, k, ", ".join(scalar(x) for x in v)))
        elif isinstance(v, list) and v:
            lines.append("%s%s:" % (pad, k))
            for item in v:
                sub = dump(item, indent + 2) if isinstance(item, dict) else ["%s    %s" % (pad, scalar(item))]
                sub[0] = "%s  - %s" % (pad, sub[0].strip())
                lines += sub
        else:
            lines.append("%s%s: %s" % (pad, k, scalar(v) if not isinstance(v, (dict, list)) else ("{}" if isinstance(v, dict) else "[]")))
    return lines


NEW_SECTIONS = ("lines", "review", "proof", "land", "learning", "agents", "limits", "branches", "dashboard")
OLD_ROLE_TO_NEW = {"architect": "architect", "reviewer": "reviewer", "explorer": "analyst", "verifier": "reviewer"}


def agents_block(agents):
    """Turn old helper settings {max, model, effort, roles} or new ones into (agents map, helpers_at_once)."""
    if not isinstance(agents, dict):
        return {}, None
    if any(k in agents for k in ("default",) + configlib.ROLES):
        return {k: v for k, v in agents.items() if isinstance(v, dict)}, None
    out = {}
    default = {k: str(agents[k]) for k in ("model", "effort") if agents.get(k) and str(agents[k]) != "inherit"}
    if default:
        out["default"] = default
    for role, conf in (agents.get("roles") or {}).items():
        new = OLD_ROLE_TO_NEW.get(role)
        if new and isinstance(conf, dict) and new not in out:
            clean = {k: str(conf[k]) for k in ("model", "effort") if conf.get(k)}
            if clean:
                out[new] = clean
    mx = agents.get("max")
    return out, (mx if isinstance(mx, int) and not isinstance(mx, bool) else None)


def carried_sections(existing, ws):
    """The settings of an existing chopchop.yaml, in the new shape: {section: value}, plus notes on what was dropped."""
    if not isinstance(existing, dict) or not existing:
        return {}, []
    if any(k in existing for k in configlib.NEW_KEYS):  # already the new shape: keep the sections as they are
        return {k: existing[k] for k in NEW_SECTIONS if existing.get(k) not in (None, {}, [])}, []
    out, dropped = {}, []
    agents, mx = agents_block(existing.get("agents"))
    auto = existing.get("auto") if isinstance(existing.get("auto"), dict) else {}
    if auto.get("reviewer_model"):
        agents.setdefault("reviewer", {})["model"] = str(auto["reviewer_model"])
    if agents:
        out["agents"] = agents
    limits = {}
    if mx is not None and mx != configlib.LIMITS["helpers_at_once"][0]:
        limits["helpers_at_once"] = mx
    if auto.get("rounds") not in (None, configlib.LIMITS["fix_rounds"][0]):
        limits["fix_rounds"] = auto["rounds"]
    if limits:
        out["limits"] = limits
    land = {}
    if str(auto.get("pr") or "draft") == "ready":
        land["open_as"] = "ready"
    com = existing.get("comments") if isinstance(existing.get("comments"), dict) else {}
    for key in ("ignore", "keep"):
        if com.get(key):
            land[key] = com[key]
    if land:
        out["land"] = land
    for key in ("branches", "dashboard"):
        if isinstance(existing.get(key), dict) and existing[key]:
            out[key] = existing[key]
    if auto.get("pause"):
        dropped.append("auto.pause (pass --wave to auto instead)")
    if str(auto.get("pr") or "") == "push":
        dropped.append("auto.pr: push")
    if existing.get("guidelines"):
        dropped.append("guidelines (its rules belong in rules/all.yaml)")
    known = {"team", "base_branch", "repos", "agents", "auto", "comments", "branches", "dashboard", "guidelines"}
    for key, value in existing.items():
        if key not in known and not str(key).startswith("_"):
            dropped.append("%s (not a setting any more)" % key)
            out.setdefault("_old", {})[key] = value
    return out, dropped


def repo_knowledge(ws, repo_path, items):
    """Knowledge paths for a repo entry, relative to the repo. A file found in _chopchop/ gets a path from the repo."""
    out = []
    for item in items or []:
        found = find_style(ws, repo_path, item)
        if found and not (Path(repo_path) / item).is_file():
            out.append(rel_to(repo_path, found))
        else:
            out.append(str(item))
    return out


def render(answers, ws, existing):
    """chopchop.yaml in the new shape. Paths are relative to the config file (the _chopchop folder)."""
    ws = Path(ws)
    old_project = (existing or {}).get("project") if isinstance((existing or {}).get("project"), dict) else {}
    name = answers.get("project") or answers.get("team") or old_project.get("name") or \
        (existing or {}).get("team") or ws.parent.name
    tracker = answers.get("tracker") or old_project.get("tracker")
    lines = ["# chopchop.yaml: written by init. Run the init skill again to change it; it keeps a backup.",
             "# Only project and repos are needed. Everything else has a default (docs/factory/PLAN.md section 4).",
             "# Paths are relative to this file. Inside a repo entry they are relative to that repo.",
             "# No secrets here: ${VAR} values come from environment variables.", "",
             "project:",
             "  name: %s" % scalar(name),
             "  base_branch: %s           # PRs go here. Only a person merges into it." % scalar(answers["base_branch"])]
    if tracker:
        lines.append("  tracker: %s" % scalar(tracker))
    if old_project.get("update_tracker") is not None:
        lines.append("  update_tracker: %s" % scalar(old_project["update_tracker"]))
    knowledge = answers.get("knowledge") if answers.get("knowledge") is not None else old_project.get("knowledge")
    if knowledge:
        lines += ["  knowledge:"] + ["    - %s" % scalar(k) for k in knowledge]
    lines += ["", "repos:"]
    old_repos = (existing or {}).get("repos") if isinstance((existing or {}).get("repos"), dict) else {}
    for r in answers["repos"]:
        entry = {"path": rel_to(ws, r["path"])}
        items = [s for s in (r.get("knowledge") or r.get("style") or []) if s]
        old = old_repos.get(r["name"]) if isinstance(old_repos.get(r["name"]), dict) else {}
        if not items and old.get("knowledge"):
            items = old["knowledge"] if isinstance(old["knowledge"], list) else [old["knowledge"]]
            entry["knowledge"] = items
        elif items:
            entry["knowledge"] = repo_knowledge(ws, r["path"], items)
        for key in ("checks", "agents"):
            value = r.get(key) or old.get(key)
            if value:
                entry[key] = value
        lines.append("  %s:" % r["name"])
        lines += dump(entry, 2)
    carried, dropped = carried_sections(existing, ws)
    old_extra = carried.pop("_old", None)
    agents, _ = agents_block(answers.get("agents"))
    if agents:
        carried["agents"] = agents
    mx = (answers.get("agents") or {}).get("max") if isinstance(answers.get("agents"), dict) else None
    if isinstance(mx, int) and not isinstance(mx, bool):
        carried.setdefault("limits", {})
        if mx != configlib.LIMITS["helpers_at_once"][0]:
            carried["limits"]["helpers_at_once"] = mx
        else:
            carried["limits"].pop("helpers_at_once", None)
        if not carried["limits"]:
            carried.pop("limits")
    for key in NEW_SECTIONS:
        if key in carried:
            lines += ["", "%s:" % key] + dump(carried[key], 1)
    lines += ["", "# More settings, with their defaults (uncomment to change):",
              "# lines: {factory: {questions: ask, gates: {scope: you, design: lead, spec: you}, small_work_skips_lead: true}}",
              "# land: {pr_into: base, open_as: draft, replies: all}",
              "# learning: {lessons: ask}",
              "# agents: {default: {model: sonnet, effort: high}}",
              "# limits: {fix_rounds: 2, check_tries: 3, push_back: 1, helpers_at_once: 3, run_hours: 6}"]
    if old_extra:
        lines += ["", "# Kept from the old chopchop.yaml, not read any more:"]
        lines += ["# " + l for l in dump(old_extra)]
    return "\n".join(lines).rstrip() + "\n", dropped


def validate(answers):
    if not isinstance(answers, dict):
        raise UsageError("answers must be a JSON object")
    if not answers.get("workspace"):
        raise UsageError("answers.workspace is missing (the _chopchop folder path)")
    if not answers.get("base_branch"):
        raise UsageError("answers.base_branch is missing")
    repos = answers.get("repos")
    if not isinstance(repos, list) or not repos:
        raise UsageError("answers.repos needs at least one repo")
    names = set()
    for r in repos:
        if not re.match(r"^[A-Za-z0-9_.-]+$", str(r.get("name") or "")):
            raise UsageError("repo name '%s' may only use letters, numbers, dot, dash and underscore" % r.get("name"))
        if r["name"] in names:
            raise UsageError("repo name '%s' is used twice" % r["name"])
        names.add(r["name"])
        if not is_repo(r.get("path") or ""):
            raise UsageError("%s (%s) is not a git repo" % (r["name"], r.get("path")))
        for key in ("style", "knowledge"):
            if isinstance(r.get(key), str):
                r[key] = [r[key]]
    agents = answers.get("agents")
    if agents is not None:
        if not isinstance(agents, dict):
            raise UsageError("answers.agents must be an object: {max, model, effort}")
        try:
            helpers.check_values(agents.get("max", helpers.DEFAULT_MAX), agents.get("model", "inherit"),
                                 agents.get("effort", "inherit"), agents.get("roles"))
        except ValueError as e:
            raise UsageError("answers.agents: %s" % e)
    return answers


def find_style(ws, repo_path, style):
    p = Path(style).expanduser()
    if p.is_absolute():
        return p if p.is_file() else None
    for base in (Path(repo_path), Path(ws)):
        if (base / p).is_file():
            return base / p
    return None


def ignore_workspace(ws):
    """Add _chopchop/ to .git/info/exclude. Returns the file it changed, or None."""
    return exclude_workspace(ws)[0]


def make_folders(ws):
    """The v2 folders and a starter rules/all.yaml. Never overwrites. Returns the rules file and if it is new."""
    w = layout.workspace(ws)
    for d in (w.features_dir, w.rules_dir, w.notes_dir, w.lessons_inbox):
        d.mkdir(parents=True, exist_ok=True)
    if w.rules_all.exists():
        return str(w.rules_all), False
    w.rules_all.write_text(migrate.STARTER_RULES, encoding="utf-8")
    return str(w.rules_all), True


def check_text(ws, text):
    """The problems the config loader finds in a config text, each with its line."""
    data = parse_yaml(text) or {}
    if not isinstance(data, dict):
        return ["%s must be a map at the top level." % CONFIG_FILE]
    data = configlib.expand_env(data, [])
    return configlib.Config(ws, data, text).errors


def write(answers):
    answers = validate(answers)
    ws = Path(answers["workspace"]).expanduser().resolve()
    if ws.name != WORKSPACE_DIR:
        raise UsageError("The workspace folder must be called %s (got %s)" % (WORKSPACE_DIR, ws))
    missing = [(r["name"], s) for r in answers["repos"] for s in r.get("knowledge") or r.get("style") or []
               if not find_style(ws, r["path"], s)]
    if missing:
        raise UsageError("Style file(s) not found: %s. Paths are relative to the repo or to %s."
                         % (", ".join("%s: %s" % m for m in missing), ws))
    cfg = ws / CONFIG_FILE
    existing = parse_yaml(cfg.read_text(encoding="utf-8")) if cfg.is_file() else None
    text, dropped = render(answers, ws, existing if isinstance(existing, dict) else None)
    problems = check_text(ws, text)
    if problems:
        raise UsageError("The new %s would not load:\n  - %s" % (CONFIG_FILE, "\n  - ".join(problems)))
    ws.mkdir(parents=True, exist_ok=True)
    backup = None
    if cfg.is_file():
        backup = cfg.with_name(CONFIG_FILE + ".bak")
        shutil.copyfile(str(cfg), str(backup))
    cfg.write_text(text, encoding="utf-8")
    rules, created = make_folders(ws)
    move = migrate.plan(ws)
    return {"config": str(cfg), "backup": str(backup) if backup else None, "git_exclude": ignore_workspace(ws),
            "rules": rules, "rules_created": created, "dropped": dropped,
            "v1": move if migrate.needs_move(ws) else None, "text": text}


def move_to_v2(ws):
    """Move a v1 workspace to v2 (features, notes, rules) and its config to the new shape. Both backed up."""
    ws = Path(ws)
    if not (ws / CONFIG_FILE).is_file():
        raise UsageError("No %s in %s. Run init first." % (CONFIG_FILE, ws))
    raw = parse_yaml((ws / CONFIG_FILE).read_text(encoding="utf-8")) or {}
    text, dropped = None, []
    if isinstance(raw, dict) and not any(k in raw for k in configlib.NEW_KEYS):
        cfg = configlib.load(ws, strict=False)
        old_repos = raw.get("repos") if isinstance(raw.get("repos"), dict) else {}
        repos = []
        for n, r in cfg.repos().items():
            if not r.listed:
                continue
            entry = old_repos.get(n)
            style = entry.get("style") if isinstance(entry, dict) else None
            repos.append({"name": n, "path": str(r.path),
                          "knowledge": [style] if isinstance(style, str) else list(style or [])})
        if not repos:
            raise UsageError("%s lists no repos. Run init to add them first." % CONFIG_FILE)
        answers = {"workspace": str(ws), "base_branch": cfg.base_branch() or "main", "repos": repos}
        text, dropped = render(answers, ws, raw)
        problems = check_text(ws, text)
        if problems:
            raise UsageError("The new %s would not load:\n  - %s" % (CONFIG_FILE, "\n  - ".join(problems)))
    result = migrate.workspace_v1_to_v2(ws)
    result.update(config=None, config_backup=None, dropped=dropped)
    if text:
        backup = ws / (CONFIG_FILE + ".bak")
        shutil.copyfile(str(ws / CONFIG_FILE), str(backup))
        (ws / CONFIG_FILE).write_text(text, encoding="utf-8")
        result.update(config=str(ws / CONFIG_FILE), config_backup=str(backup))
    return result


# --------------------------------------------------------------------------- main


def main(argv=None):
    p = argparse.ArgumentParser(prog="chopchop_init.py", description=__doc__.split("\n")[0],
                                formatter_class=argparse.RawDescriptionHelpFormatter,
                                epilog="\n".join(__doc__.split("\n")[2:]))
    p.add_argument("--detect", action="store_true", help="show repos, branches, style files and any existing config")
    p.add_argument("--write", metavar="ANSWERS_JSON", help="write chopchop.yaml from an answers file")
    p.add_argument("--check", action="store_true", help="check chopchop.yaml and list every problem with its line")
    p.add_argument("--move-to-v2", dest="move", action="store_true", help="move a v1 workspace to v2, with a backup")
    p.add_argument("--style-skeleton", metavar="NAME", help="start _chopchop/notes/NAME-style.md from the code")
    p.add_argument("--repo-path", help="with --style-skeleton: the repo folder")
    p.add_argument("--workspace", help="the _chopchop folder (default: found from here)")
    p.add_argument("--force", action="store_true", help="with --style-skeleton: overwrite")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    args = p.parse_args(argv)
    try:
        if args.detect:
            data = detect(Path.cwd())
            if args.json:
                print(json.dumps(data, indent=2, ensure_ascii=False))
            else:
                print("Config:    %s" % (data["existing_workspace"] + "/chopchop.yaml" if data["existing_workspace"] else "none yet"))
                print("Base:      %s" % (data["suggested_base"] or "?"))
                for loc in data["workspace_options"]:
                    print("Folder:    %s (%s)" % (loc["path"], loc["why"]))
                for r in data["repos"]:
                    print("Repo:      %-20s %s · branches %s · style %s · guides %s" % (
                        r["name"], r["path"], ", ".join(r["base_candidates"]) or "-",
                        ", ".join(r["style_files"]) or "-", ", ".join(r["guides"]) or "-"))
            return 0
        if args.write:
            result = write(json.loads(Path(args.write).read_text(encoding="utf-8")))
            if args.json:
                print(json.dumps(result, indent=2, ensure_ascii=False))
            else:
                print("Wrote:     %s" % result["config"])
                if result["backup"]:
                    print("Backup:    %s" % result["backup"])
                if result["git_exclude"]:
                    print("Updated:   %s (added _chopchop/, local only, nothing to commit)" % result["git_exclude"])
                print("Rules:     %s (%s)" % (result["rules"], "new, no rules yet: the team adds rules for every repo"
                                              if result["rules_created"] else "kept as it was"))
                for d in result["dropped"]:
                    print("Dropped:   %s" % d)
                if result["v1"]:
                    print("Old:       %d feature folder(s) in the old place. Move them with --move-to-v2 (it keeps a "
                          "backup)." % len(result["v1"]["features"]))
                print()
                print(result["text"], end="")
            return 0
        if args.check or args.move:
            ws = Path(args.workspace).expanduser().resolve() if args.workspace else find_workspace()
        if args.check:
            if not (ws / CONFIG_FILE).is_file():
                raise UsageError("No %s in %s. Run init first." % (CONFIG_FILE, ws))
            cfg = configlib.load(ws, strict=False)
            data = {"config": str(cfg.path), "shape": cfg.shape, "errors": cfg.errors, "warnings": cfg.warnings,
                    "layout": layout.workspace(ws).version, "v1": migrate.plan(ws) if migrate.needs_move(ws) else None}
            if args.json:
                print(json.dumps(data, indent=2, ensure_ascii=False))
            else:
                print("Config:    %s (%s shape)" % (data["config"], cfg.shape))
                print("Problems:  %s" % ("none" if not cfg.errors else len(cfg.errors)))
                for e in cfg.errors:
                    print("  - %s" % e)
                for w in cfg.warnings:
                    print("Warning:   %s" % w)
                if data["v1"]:
                    print("Old:       v1 folders here. Move them with --move-to-v2.")
            return 1 if cfg.errors else 0
        if args.move:
            result = move_to_v2(ws)
            if args.json:
                print(json.dumps(result, indent=2, ensure_ascii=False))
            else:
                if not result["backup"] and not result["config"]:
                    print("Moved:     nothing. The workspace is already v2.")
                else:
                    print("Backup:    %s" % (result["backup"] or result["config_backup"]))
                    print("Moved:     %d feature(s), %d file(s) in all" % (len(result["features"]), len(result["moved"])))
                    if result["config"]:
                        print("Config:    %s (now the new shape, old one in %s)" % (result["config"], result["config_backup"]))
                    print("Rules:     %s" % result["rules"])
                    for d in result["dropped"]:
                        print("Dropped:   %s" % d)
            return 0
        if args.style_skeleton:
            if not args.repo_path or not args.workspace:
                raise UsageError("--style-skeleton needs --repo-path and --workspace")
            wsl = layout.workspace(args.workspace)
            target = wsl.style_file(args.style_skeleton)
            if target.exists() and not args.force:
                raise UsageError("%s exists. Use --force to start it again." % target)
            facts = style_facts(args.repo_path)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(style_skeleton(args.style_skeleton, facts), encoding="utf-8")
            data = {"path": str(target), "style": target.relative_to(wsl.root).as_posix(), **facts}
            print(json.dumps(data, indent=2) if args.json else "Started:   %s (in chopchop.yaml: style: %s)\nFound:     %s · %s"
                  % (target, data["style"], ", ".join(facts["languages"]) or "?", ", ".join(facts["tools"]) or "no formatter config"))
            return 0
        raise UsageError("Nothing to do. See --help.")
    except (UsageError, ValueError, OSError, configlib.ConfigError, migrate.MigrateError) as e:
        print("Error: %s" % e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
