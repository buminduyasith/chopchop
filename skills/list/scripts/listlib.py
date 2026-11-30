"""Helpers the list commands share: chopchop_list.py (P3), liststeps.py (P4) and listskip.py (P10)."""

import json
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILLS = HERE.parents[1]
TASKS_SKILL = SKILLS / "tasks"
if not (TASKS_SKILL / "scripts" / "chopchoplib" / "stage.py").is_file():
    sys.exit("Error: list needs the tasks skill next to it (%s not found)." % TASKS_SKILL)
if str(TASKS_SKILL / "scripts") not in sys.path:
    sys.path.insert(0, str(TASKS_SKILL / "scripts"))

from chopchoplib import features, lists  # noqa: E402

GROOM = SKILLS / "groom" / "scripts" / "chopchop_groom.py"
AUTO = SKILLS / "auto" / "scripts" / "chopchop_auto.py"
TASKS = SKILLS / "tasks" / "scripts" / "chopchop_tasks.py"
SPEC = SKILLS / "spec" / "scripts" / "chopchop_spec.py"
TIMEOUT = 120   # seconds, for one script call


class UsageError(Exception):
    pass


def emit(args, data, lines):
    if getattr(args, "json", False):
        print(json.dumps(data, indent=2, ensure_ascii=False, default=str))
    else:
        print("\n".join(lines))


def line(label, text):
    return "%-10s%s" % (label + ":", text)          # "Step:     ...", like auto


def find_list(ws, ref):
    """[LIST]: a list number (1 or 001) or its slug. None: the open list, else the newest."""
    try:
        found = lists.all_lists(ws)
        ref = str(ref).strip() if ref is not None else ""
        if not ref:
            fl = lists.open_list(ws) or (found[-1] if found else None)
            if fl is None:
                raise UsageError('There is no list yet. Start one with --new "what you want".')
        elif ref.isdigit():
            fl = lists.find(ws, ref)
        else:
            hits = [x for x in found if ref in (x.slug, x.folder.name)]
            if not hits:
                raise UsageError("There is no list called %s." % ref)
            fl = hits[0]
    except lists.ListError as e:
        raise UsageError(str(e))
    if fl.state is None:
        raise UsageError("%s has no list.json. Delete the folder, or start again with --new." % fl.folder.name)
    return fl


def item_of(ws, fl, ref):
    """(item, feature) for an item number or a child feature number. Unknown: UsageError, exit 2."""
    try:
        it = fl.item(ref)
    except (lists.ListError, ValueError, TypeError):
        raise UsageError("List %03d has no item or feature %s." % (fl.number, ref))
    feature = None
    if it.get("feature"):
        feature = next((f for f in features.all_features(ws) if f.number == it["feature"]), None)
    return it, feature


def read_json(path):
    """JSON or None, never raises (a half written auto.json reads as no run)."""
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def call(script, *args, ws):
    """Another skill's script as a subprocess, with --workspace. Returns (exit code, stdout, stderr)."""
    try:
        out = subprocess.run([sys.executable, str(script)] + [str(a) for a in args] + ["--workspace", str(ws)],
                             capture_output=True, text=True, timeout=TIMEOUT)
    except (OSError, subprocess.SubprocessError) as e:
        raise UsageError("%s could not run: %s" % (Path(str(script)).stem, e))
    return out.returncode, out.stdout, out.stderr


def run_script(script, *args, ws, ok=(0,)):
    """Another skill's script as a subprocess, with --workspace. Returns stdout, or raises UsageError."""
    code, stdout, stderr = call(script, *args, ws=ws)
    if code not in ok:
        what = next((str(a) for a in args if str(a).startswith("--")), str(args[0]) if args else "")
        raise UsageError("%s %s failed: %s" % (Path(str(script)).stem, what, (stderr or stdout).strip()[-500:]))
    return stdout


def feature_ref(feature):
    """What another script takes as a feature: its number (002) for a Feature, else the value as text."""
    number = getattr(feature, "number", None)
    return "%03d" % number if isinstance(number, int) else str(feature)


def last_error(text):
    """The last 'Error:' line of a script's output, else its last line. What a person needs to see why."""
    rows = [x.strip() for x in str(text or "").splitlines() if x.strip()]
    errors = [x for x in rows if x.startswith("Error:")]
    return (errors or rows or ["no output"])[-1]


def spec_build(ws, feature):
    """(exit code, stdout) of spec --build N. Exit 0 or 1 is an answer; anything else raises with the stderr line."""
    code, out, err = call(SPEC, feature_ref(feature), "--build", ws=ws)
    if code not in (0, 1):
        raise UsageError("chopchop_spec --build failed with exit %d: %s" % (code, last_error(err or out)))
    return code, out


def spec_ready(ws, feature):
    """spec --build N exits 0."""
    return spec_build(ws, feature)[0] == 0


def build_errors(ws, feature):
    """The Error: lines of spec --build, written as '- [fix] ...' lines for the fixer."""
    _, out = spec_build(ws, feature)
    return ["- [fix] %s" % m.group(1).strip() for m in re.finditer(r"(?m)^Error:\s+(.+)$", out)]


def save_round(feature, n, text, append=False):
    """Write or add to <child>/work/list-review/round-n.md."""
    folder = Path(getattr(feature, "path", feature)) / "work" / "list-review"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / ("round-%d.md" % int(n))
    old = path.read_text(encoding="utf-8") if append and path.is_file() else ""
    body = text if text.endswith("\n") else text + "\n"
    path.write_text(old + body, encoding="utf-8")
    return path


def done(fl, lines, code):
    """Save list.json, print the lines, return code."""
    fl.save()
    print("\n".join(lines))
    return code
