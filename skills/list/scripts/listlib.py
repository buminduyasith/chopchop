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

from chopchoplib import events, features, layout, lists, stage  # noqa: E402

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


def both(it):
    """'item 2 (feature 003)': an error line names the item number and the feature number."""
    if it.get("feature"):
        return "item %d (feature %03d)" % (it["n"], it["feature"])
    return "item %d" % it["n"]


def item_of(ws, fl, ref):
    """(item, feature) for an ITEM number, never a feature number. Unknown: UsageError, exit 2."""
    items = (fl.state or {}).get("items") or []
    try:
        n = int(str(ref).strip())
    except (TypeError, ValueError):
        raise UsageError("List %03d has no item %s. Give the item number from --status." % (fl.number, ref))
    it = next((x for x in items if x["n"] == n), None)
    if it is None:
        other = next((x for x in items if x.get("feature") == n), None)
        hint = " Feature %03d is item %d: give %d." % (n, other["n"], other["n"]) if other else \
            " Give the item number from --status."
        raise UsageError("List %03d has no item %d.%s" % (fl.number, n, hint))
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
    """The Error: lines of spec --build, written as '- [high] ...' lines for the fixer."""
    _, out = spec_build(ws, feature)
    return ["- [high] %s" % m.group(1).strip() for m in re.finditer(r"(?m)^Error:\s+(.+)$", out)]


def save_round(feature, n, text, append=False):
    """Write or add to <child>/work/list-review/round-n.md."""
    folder = review_folder(feature)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / ("round-%d.md" % int(n))
    old = path.read_text(encoding="utf-8") if append and path.is_file() else ""
    body = text if text.endswith("\n") else text + "\n"
    path.write_text(old + body, encoding="utf-8")
    return path


# --------------------------------------------------------------------------- review findings

FINDING = re.compile(r"^- \[(high|fix|low|ask|answer)\] (.+)$")   # [fix] is the old word for [high]
NOTES = "open-notes.md"


REVIEW_DIR = "list-review"


def feature_layout(feature):
    """The FeatureLayout of a Feature, a FeatureLayout or a folder path (v1 or v2)."""
    return getattr(feature, "layout", None) or layout.feature(feature)


def review_folder(feature):
    """<child>/work/list-review/: the list's own review files of one child feature, in both layouts."""
    return feature_layout(feature).work / REVIEW_DIR


def review_name(feature, name):
    """'004-x/work/list-review/<name>': a review file as a person reads it, from the feature folder."""
    fl = feature_layout(feature)
    return "%s/%s" % (fl.name, (review_folder(fl) / name).relative_to(fl.folder).as_posix())


class ListPaths:
    """The paths of one list folder (_chopchop/lists/NNN-slug/) that are not in lists.py. A list is not a feature,
    so the layout API does not know them. Every other list path is built here, nowhere else."""

    def __init__(self, fl):
        self.folder = Path(fl.folder)

    @property
    def briefs(self):
        """briefs/: the agent briefs --next writes."""
        return self.folder / "briefs"

    def brief(self, name):
        return self.briefs / name

    @property
    def versions(self):
        """versions/: a copy of list.md at each --save."""
        return self.folder / "versions"

    def version(self, n):
        return self.versions / ("list-v%d.md" % int(n))


def list_paths(fl):
    return ListPaths(fl)


def round_files(feature):
    """[(n, path)] of round-N.md, in round order."""
    folder = review_folder(feature)
    found = []
    for p in folder.glob("round-*.md") if folder.is_dir() else []:
        m = re.match(r"^round-(\d+)\.md$", p.name)
        if m:
            found.append((int(m.group(1)), p))
    return sorted(found)


def findings_of(text):
    """{'high': [...], 'low': [...], 'ask': [...], 'answer': [...]} from the lines of one round file."""
    out = {"high": [], "low": [], "ask": [], "answer": []}
    for raw in str(text or "").splitlines():
        m = FINDING.match(raw.strip())
        if m:
            out["high" if m.group(1) == "fix" else m.group(1)].append(m.group(2).strip())
    return out


def open_findings(feature):
    """What is still open: the high lines and the unanswered asks of the last round, and the low lines of every round
    (a fixer never gets a low line, so none of them was fixed). Each text once."""
    rounds = round_files(feature)
    lows = []
    for _, path in rounds:
        for x in findings_of(path.read_text(encoding="utf-8"))["low"]:
            if x not in lows:
                lows.append(x)
    last = findings_of(rounds[-1][1].read_text(encoding="utf-8")) if rounds else findings_of("")
    return {"high": last["high"], "ask": [] if last["answer"] else last["ask"], "low": lows}


def write_notes(feature, found, why):
    """<child>/work/list-review/open-notes.md with the open findings. None when nothing is open."""
    if not any(found.get(k) for k in ("high", "ask", "low")):
        return None
    parts = ["# Open notes of the agent review", "", why, ""]
    for kind, head in (("high", "High: would change the build"), ("ask", "Asks with no answer"),
                       ("low", "Low: did not block the build")):
        if found.get(kind):
            parts += ["## " + head, ""] + ["- [%s] %s" % (kind, x) for x in found[kind]] + [""]
    folder = review_folder(feature)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / NOTES
    path.write_text("\n".join(parts), encoding="utf-8")
    return path


def plural(n, word):
    return "%d %s%s" % (n, word, "" if n == 1 else "s")


# --------------------------------------------------------------------------- the list's status


BAD = ("failed", "dropped", "blocked")


def runnable(fl):
    """Items the list can still work on: not ended and not blocked."""
    return [x for x in fl.state.get("items") or [] if x["step"] not in lists.ENDED and x["step"] != "blocked"]


def settle(fl):
    """The list's status from its items. A failed item stops the list only when nothing else can run."""
    st = fl.state
    if st.get("status") == "draft":
        return st["status"]
    items = st.get("items") or []
    if st.get("asking"):
        st["status"] = "stopped"
    elif runnable(fl):
        st["status"] = "running"
    elif any(x["step"] == "blocked" for x in items):
        st["status"] = "stopped"
    elif items:
        st["status"] = "done"
    return st["status"]


def end_item(fl, it, step, why):
    """lists.end, with the step it ended in (failed_at), and the status settled again. Returns the items it blocked."""
    was = it.get("step")
    hit = lists.end(fl, it, step, why)
    if step == "failed":
        it["failed_at"] = was
    settle(fl)
    fl.save()
    return hit


def unblock(fl):
    """A blocked item whose needs can all go on again goes back to queued. List order, so a chain clears in one pass."""
    back = []
    for x in fl.state.get("items") or []:
        if x["step"] != "blocked" or not str(x.get("reason") or "").startswith("needs "):
            continue
        steps = {y["n"]: y["step"] for y in fl.state["items"]}
        if not any(steps.get(n) in BAD for n in x["needs"]):
            x.update(step="queued", reason=None)
            back.append(x)
    return back


def failed_in_build(it):
    """True when the item failed in tasks, its build or --skip, not in its design, spec or review."""
    where = it.get("failed_at")
    if where:
        return where in ("tasks", "building", "saving")
    reason = str(it.get("reason") or "")
    return bool(re.match(r"T\d+ stopped", reason)) or reason.startswith(("the build", "the tasks"))


def can_accept(it):
    """A failed item to offer --accept for: it failed in its review, so its spec was ready. --accept checks again."""
    if it.get("step") != "failed" or not it.get("feature"):
        return False
    where = it.get("failed_at")
    if where:
        return where == "reviewing"
    reason = str(it.get("reason") or "")
    return "finding" in reason or "review" in reason


def sync_hand_builds(ws, fl):
    """A failed or blocked item whose child feature's auto run finished and pushed was built outside the list: done.
    Returns the items it moved."""
    moved = []
    for it in fl.state.get("items") or []:
        if it["step"] not in ("failed", "blocked") or not it.get("feature"):
            continue
        feature = next((f for f in features.all_features(ws) if f.number == it["feature"]), None)
        raw = read_json(feature.layout.auto) if feature else None
        if not isinstance(raw, dict) or raw.get("closed") == "failed":
            continue
        run = stage.auto_view(raw)
        if run and run["finished"] and (run["pushed"] or run["prs"]):
            it.update(step="done", result="built outside the list", reason=None)
            events.log(fl.folder, "list", "%03d %s is done: built outside the list." % (it["feature"], it["title"]))
            moved.append(it)
    if moved:
        unblock(fl)
        settle(fl)
        fl.save()
    return moved


def done(fl, lines, code):
    """Save list.json, print the lines, return code."""
    fl.save()
    print("\n".join(lines))
    return code
