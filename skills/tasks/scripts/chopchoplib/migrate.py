"""Move a v1 workspace (or one feature folder) to the v2 layout. Init calls it; tests use it too.

What moves (layout.py has every path):

  _chopchop/<NNN-name>/            -> _chopchop/features/<NNN-name>/
    requirements/requirement.md    -> requirement.md
    requirements/brief.md          -> scope.md
    requirements/grooming.md       -> work/triage.md
    requirements/<other>           -> work/requirements/<other>
    design/design.md               -> design.md
    design/<other>                 -> work/design/<other>
    spec/spec.md                   -> spec.md
    spec/spec.json                 -> work/spec.json
    spec/<other>                   -> work/spec/<other>
    check.md                       -> proof.md
    comments.md                    -> land.md
    work/groom/                    -> work/triage/
  _chopchop/system/                -> _chopchop/notes/
  _chopchop/repos/<name>.md        -> _chopchop/notes/<name>.md
  _chopchop/guidelines.md          -> its rules go to rules/all.yaml, the file to the backup

Before anything moves, everything that will move is copied to _chopchop/.backup/v1-<time>/.
Nothing is deleted that is not in the backup. Running it again on a v2 workspace does nothing.
"""

import re
import shutil
from datetime import datetime
from pathlib import Path

from . import layout

BACKUP_DIR = ".backup"

FEATURE_MOVES = [
    ("requirements/requirement.md", "requirement.md"),
    ("requirements/brief.md", "scope.md"),
    ("requirements/grooming.md", "work/triage.md"),
    ("design/design.md", "design.md"),
    ("spec/spec.md", "spec.md"),
    ("spec/spec.json", "work/spec.json"),
    ("check.md", "proof.md"),
    ("comments.md", "land.md"),
    ("work/groom", "work/triage"),
]
REST = [("requirements", "work/requirements"), ("design", "work/design"), ("spec", "work/spec")]

STARTER_RULES = """# rules/all.yaml: your team's rules for every repo.
# chopchop's own base review (B1 to B18) always runs too. These add to it.
# A rule for one repo goes in rules/<repo>.yaml. See docs/factory/PLAN.md section 7.

rules: []
#  - for: "**/*"                 # a glob. ** crosses folders. {a,b} is allowed
#    rule: No secrets, keys or passwords in code.
#    level: must                 # must (the default) blocks the commit. should is a note in the PR

skip: []                         # files never reviewed, like "**/generated/**"

base:
  "off": []                      # switch off one base check by its id, like B18. In quotes: a bare off is false in YAML
"""


class MigrateError(Exception):
    pass


def _move(src, dest, done):
    if not src.exists():
        return
    if dest.exists():
        raise MigrateError("%s is already there, so %s cannot move. Move one of them by hand." % (dest, src))
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src), str(dest))
    done.append((str(src), str(dest)))


def feature_v1_to_v2(folder, features_dir=None):
    """Move one v1 feature folder to v2, in features_dir (default: <workspace>/features/).
    Returns (new folder, [(from, to)]). A v2 folder is left as it is."""
    folder = Path(folder)
    if layout.detect(folder) == layout.V2:
        return folder, []
    target_root = Path(features_dir) if features_dir else layout.feature(folder).workspace / layout.FEATURES_DIR
    target = target_root / folder.name
    done = []
    if target != folder:
        if target.exists():
            raise MigrateError("%s is already there. Move or merge %s by hand." % (target, folder))
        target_root.mkdir(parents=True, exist_ok=True)
        shutil.move(str(folder), str(target))
        done.append((str(folder), str(target)))
    for src, dest in FEATURE_MOVES:
        _move(target / src, target / dest, done)
    for src, dest in REST:
        old = target / src
        if old.is_dir():
            for item in sorted(old.iterdir()):
                _move(item, target / dest / item.name, done)
            old.rmdir()
    return target, done


def guideline_rules(text):
    """The real rules in a guidelines.md: bullet lines outside comments. Headings and placeholders go."""
    text = re.sub(r"<!--.*?-->", "", text or "", flags=re.S)
    out = []
    for line in text.splitlines():
        m = re.match(r"^\s*[-*+]\s+(?:\[ \]\s*)?(.+?)\s*$", line)
        if m and m.group(1).strip():
            out.append(m.group(1).strip())
    return out


def _yaml_text(value):
    return '"%s"' % str(value).replace("\\", "\\\\").replace('"', '\\"')


def rules_yaml(rules):
    """rules/all.yaml text: the starter file, or one that holds the given rules for every file."""
    if not rules:
        return STARTER_RULES
    lines = ["# rules/all.yaml: your team's rules for every repo, moved from guidelines.md by init.",
             "# chopchop's own base review (B1 to B18) always runs too. These add to it.", "", "rules:"]
    for r in rules:
        lines += ['  - for: "**/*"', "    rule: %s" % _yaml_text(r), "    level: should"]
    lines += ["", "skip: []", "", "base:", "  off: []"]
    return "\n".join(lines) + "\n"


def needs_move(ws):
    """True when the workspace has anything in the v1 places."""
    w = layout.workspace(ws)
    if any(p.parent == w.root for p in w.feature_dirs()):
        return True
    return any((w.root / name).exists() for name in ("system", "repos", "guidelines.md"))


def plan(ws):
    """What a move would do, without doing it: {"features": [names], "system", "repos", "guidelines"}."""
    w = layout.workspace(ws)
    return {"features": [p.name for p in w.feature_dirs() if p.parent == w.root],
            "system": (w.root / "system").is_dir(), "repos": (w.root / "repos").is_dir(),
            "guidelines": (w.root / "guidelines.md").is_file()}


def workspace_v1_to_v2(ws, now=None):
    """Move a whole workspace to v2 with a backup. Returns {"backup", "moved": [(from, to)], "rules", ...}."""
    w = layout.workspace(ws)
    if not w.root.is_dir():
        raise MigrateError("No workspace at %s." % w.root)
    todo = plan(ws)
    moved = []
    result = {"backup": None, "moved": moved, "features": [], "rules": None, "rules_written": False}
    if not needs_move(ws):
        for d in (w.features_dir, w.rules_dir, w.notes_dir, w.lessons_inbox):
            d.mkdir(parents=True, exist_ok=True)
        if not w.rules_all.exists():
            w.rules_all.write_text(STARTER_RULES, encoding="utf-8")
            result["rules"], result["rules_written"] = str(w.rules_all), True
        return result

    stamp = (now or datetime.now()).strftime("%Y%m%d-%H%M%S")
    backup = w.root / BACKUP_DIR / ("v1-%s" % stamp)
    backup.mkdir(parents=True, exist_ok=False)
    for name in todo["features"] + [n for n in ("system", "repos", "guidelines.md", layout.CONFIG_FILE)
                                    if (w.root / n).exists()]:
        src = w.root / name
        if src.is_dir():
            shutil.copytree(str(src), str(backup / name))
        else:
            shutil.copy2(str(src), str(backup / name))
    result["backup"] = str(backup)

    for d in (w.features_dir, w.rules_dir, w.notes_dir, w.lessons_inbox):
        d.mkdir(parents=True, exist_ok=True)
    for name in todo["features"]:
        new, done = feature_v1_to_v2(w.root / name, w.features_dir)
        moved += done
        result["features"].append(str(new))
    if todo["system"]:
        for item in sorted((w.root / "system").iterdir()):
            _move(item, w.notes_dir / item.name, moved)
        (w.root / "system").rmdir()
    if todo["repos"]:
        for item in sorted((w.root / "repos").iterdir()):
            _move(item, w.notes_dir / item.name, moved)
        (w.root / "repos").rmdir()
    rules = []
    if todo["guidelines"]:
        rules = guideline_rules((w.root / "guidelines.md").read_text(encoding="utf-8", errors="replace"))
        (w.root / "guidelines.md").unlink()  # it is in the backup
        moved.append((str(w.root / "guidelines.md"), str(w.rules_all)))
    if not w.rules_all.exists():
        w.rules_all.write_text(rules_yaml(rules), encoding="utf-8")
        result["rules_written"] = True
    result["rules"] = str(w.rules_all)
    result["rules_from_guidelines"] = len(rules)
    return result
