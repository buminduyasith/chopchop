#!/usr/bin/env python3
"""Factory: the one command. Find or start a feature, say where it stands and what comes next.

Usage
  chopchop_factory.py --where ["text"] [--json] [--no-dashboard]   what the text is, and the next step
  chopchop_factory.py --list [--json]                              every feature and who it waits for
  chopchop_factory.py --approve REF scope|brief|design|spec --by "Name" [--result approved|conditions|changes] [--note "..."]
  chopchop_factory.py --reviewed REF scope|brief|design|spec --by AGENT   an agent's review mark (never an approval)
  chopchop_factory.py --drop REF --why "..." [--by "Name"]          a person drops the feature
  chopchop_factory.py --feedback REF scope|brief|design|spec --note "..." [--by "Name"]
                                                                   a person asks for changes at a gate

"text" can be a feature (number, epic key, part of its name), a tracker key or link that is not
here yet, or an idea in plain words. With no text: the only feature, or the list.

A v2 feature moves along the line: intake, triage, design, spec, build, proof, land, done.
A v1 feature (made by an older chopchop) keeps its steps: groom, brief, design, spec, tasks,
build, review, done. Gates: scope (brief in v1), design and spec. Who says yes at each gate
comes from chopchop.yaml (lines.factory.gates): you, lead, agent or none.
This script only reads the files and says where things stand (chopchoplib/stage.py). The skills
do the work. chopchop_run.py is a second name for this script.

--feedback (and --approve with --result conditions or changes) records the notes in the activity
log and, unless chopchop.yaml says `learning: {lessons: off}`, writes one gate_change lesson
candidate per note to _chopchop/lessons/inbox/ (docs/factory/CONTRACTS.md 5.5).

--where also starts the dashboard, unless chopchop.yaml says `dashboard: {auto: false}`.
A broken chopchop.yaml stops every command with its problems, each with its line.

Needs the tasks skill next to it. Standard library only. Python 3.8+.
"""

import argparse
import json
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

HERE = Path(__file__).resolve().parent
SKILLS = HERE.parents[1]
TASKS = SKILLS / "tasks"
if not (TASKS / "scripts" / "chopchoplib" / "stage.py").is_file():
    sys.exit("Error: factory needs the tasks skill next to it (%s not found)." % TASKS)
sys.path.insert(0, str(TASKS / "scripts"))

from chopchoplib import config as configlib  # noqa: E402
from chopchoplib import events, features, layout, reviewed, stage  # noqa: E402
from chopchoplib.config import CONFIG_FILE, ConfigError, find_workspace  # noqa: E402
from chopchoplib.features import FeatureError  # noqa: E402

DASHBOARD = SKILLS / "dashboard" / "scripts" / "chopchop_dashboard.py"
SCRIPTS = {"brief": SKILLS / "groom" / "scripts" / "chopchop_groom.py",
           "scope": SKILLS / "groom" / "scripts" / "chopchop_groom.py",
           "design": SKILLS / "design" / "scripts" / "chopchop_design.py",
           "spec": SKILLS / "spec" / "scripts" / "chopchop_spec.py"}
RESULTS = ["approved", "conditions", "changes"]
ORDER = {"you": 0, "lead": 1, "ba": 2, "agent": 3, "chopchop": 3, "reviewers": 4, None: 5}
SHORT_NAME_WORDS = 3


class UsageError(Exception):
    pass


def emit(args, data, lines):
    if args.json:
        print(json.dumps(data, indent=2, ensure_ascii=False, default=str))
    else:
        print("\n".join(lines))


# --------------------------------------------------------------------------- what is the text


OWN_FLAGS = ("--auto", "--locked", "--open", "--list", "--step")


def strip_flags(text):
    """The words the user typed, without the flags chopchop's skills read (--auto and friends). Any other
    word that starts with -- is the user's own (--max-rows in a change) and stays (trial 2, row 10)."""
    own = r"(?<!\S)(?:%s)(?![\w-])" % "|".join(re.escape(f) for f in OWN_FLAGS)
    flags = re.findall(own, text or "")
    clean = re.sub(own, " ", text or "")
    return re.sub(r"\s+", " ", clean).strip().strip("\"'"), flags


# What a person says that is not a feature, a key or an idea. Checked before anything else, so
# "where are we" or "drop it" never starts a new idea.
INTENTS = [
    # "approve", "approve Asha", "approved by Trial Lead (delegated)": after "by" any name, with a part in brackets
    ("approve", re.compile(r"^(?i:approved?|approves|looks good|lgtm|go ahead|ship it|yes,? approved?)"
                           r"(?:\s+(?i:by\s+)[\w.'-]+(?:\s+[\w.'-]+){0,3}(?:\s*\([^()]{1,40}\))?"
                           r"|\s+[A-Z][\w.'-]*(?:\s+[A-Z][\w.'-]*)?(?:\s*\([^()]{1,40}\))?)?"
                           r"(?:\s+\d{1,4})?[.!]?$")),
    # "the story changed", "PAY-12 was updated", "the story changed: <what changed>" (the words after the colon)
    ("changed", re.compile(r"^(?:\S+\s+){0,3}(?:story|stories|epic|ticket|requirements?|idea)\s+"
                           r"(?:has\s+|have\s+|was\s+|were\s+|got\s+)?(?:changed|updated)"
                           r"(?:\s+(?:for|in|of|on)?\s*\S+)?(?:\s*[:,-]\s*(?P<change>\S.*))?[.!]?$",
                           re.I | re.S)),
    ("status", re.compile(r"^(?:where are we|where is it|what is waiting|what'?s waiting|what is next|what'?s next|"
                          r"status|show (?:me )?the list)(?:\s+(?:on|with|for)?\s*\d{1,4})?[.?!]?$", re.I)),
    ("drop", re.compile(r"^drop(?: it| this| that| the feature| feature)?(?:\s+\d{1,4})?[.!]?$", re.I)),
    ("stop", re.compile(r"^(?:stop|pause|hold on)(?:\s+\d{1,4})?[.!]?$", re.I)),
]
INTENT_NEXT = {
    "approve": "a yes at the open gate: step 3 (--approve <number> <gate> --by \"<name>\")",
    "changed": "The groom skill with `<number> the story changed` and the Change: line: a tracker feature is read "
               "again, an idea gets the change (--changed <number> --text \"<change>\"). It reopens only what changed",
    "status": "show the lines, stop",
    "drop": "ask why if they did not say, then --drop <number> --why \"<reason>\" --by \"<name>\"",
    "stop": "stop after the station that is running. Say: /chopchop:factory carries on from here",
}


def intent_of(ws, text):
    """{"kind": "intent", "intent", "feature" (or None), "by", "features"} or None."""
    for name, rx in INTENTS:
        m = rx.search(text or "")
        if not m:
            continue
        change = (m.groupdict().get("change") or "").strip() or None
        head = text[:m.start("change")] if change else text  # a number inside the change is not a feature
        rest = re.sub(r"^(?i:approved?|approves|looks good|lgtm|go ahead|ship it|yes,? approved?)\s*(?i:by\s+)?", "",
                      text.strip()).strip(" .,!:-")
        number = re.search(r"\b(\d{1,4})\b", head or "")
        found = features.all_features(ws)
        feature = None
        if number:
            feature = next((f for f in found if f.number == int(number.group(1))), None)
        elif name == "status":
            feature = None  # "where are we" shows every feature (trial 2, row 12)
        else:
            live = [f for f in found if stage.read(f)["stage"] not in ("done", "dropped")]
            feature = live[0] if len(live) == 1 else (found[0] if len(found) == 1 else None)
        by = None
        if name == "approve" and rest:
            words = [w for w in re.split(r"\s+", re.sub(r"^(by|from)\s+", "", rest, flags=re.I))
                     if w and not w.isdigit()]
            by = " ".join(words[:5]).strip(".,") or None
        return {"kind": "intent", "intent": name, "feature": feature, "by": by, "features": found, "change": change}
    return None


def still_open(feature):
    """True when the feature still has a next move (not done and not dropped, or done with lessons open)."""
    try:
        st = stage.read(feature)
    except Exception:  # noqa: BLE001  a feature that cannot be read is shown in the list, not picked
        return True
    return bool(st.get("next") or st.get("waiting_on"))


def classify(ws, text):
    """Returns {"kind": feature|epic|idea|list|empty|choose|intent, ...}."""
    hit = intent_of(ws, text) if text else None
    if hit:
        return hit
    found = features.all_features(ws)
    if not text:
        if not found:
            return {"kind": "empty"}
        if len(found) == 1:
            return {"kind": "feature", "feature": found[0]}
        live = [f for f in found if still_open(f)]
        if len(live) == 1:  # the rest are done or dropped: carry on with the one that still needs something
            return {"kind": "feature", "feature": live[0]}
        return {"kind": "list", "features": found}

    key = features.normalize_key(text)
    if key:
        hit = features.find_by_epic(ws, key)
        if hit:
            return {"kind": "feature", "feature": hit}
        return {"kind": "epic", "key": key, "source": text}
    if "://" in text:
        return {"kind": "epic", "key": None, "source": text}
    if text.isdigit():
        hits = [f for f in found if f.number == int(text)]
        if hits:
            return {"kind": "feature", "feature": hits[0]}
        raise UsageError("No feature number %s. Use --list to see them, or give a tracker key or an idea." % text)

    exact = [f for f in found if f.name.lower() == text.lower()]
    if exact:
        return {"kind": "feature", "feature": exact[0]}
    # A few words that name one feature mean that feature. A sentence is a new idea.
    if len(text.split()) <= SHORT_NAME_WORDS:
        low = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
        hits = [f for f in found if low and (low in f.name.lower() or
                                             low in re.sub(r"[^a-z0-9]+", "-", str(f.meta.get("title") or "").lower()))]
        if len(hits) == 1:
            return {"kind": "feature", "feature": hits[0]}
        if len(hits) > 1:
            return {"kind": "choose", "features": hits, "text": text}
        if len(text.split()) == 1:
            raise UsageError("'%s' is not a feature, a tracker key or a link. To start from an idea, say it in a "
                             "few words, for example: let customers ask for a refund." % text)
    return {"kind": "idea", "text": text}


# --------------------------------------------------------------------------- dashboard


def dashboard(ws, cfg, off=False):
    """Start the dashboard if it is not running. Returns its URL, or None. Never fails the command."""
    conf = cfg.dashboard()
    if off or conf.get("auto") is False or not DASHBOARD.is_file():
        return None
    base = [sys.executable, str(DASHBOARD), "--workspace", str(ws), "--json"]
    try:
        out = subprocess.run(base + ["--status"], capture_output=True, text=True, timeout=20)
        data = json.loads(out.stdout) if out.stdout.strip().startswith("{") else {}
        if data.get("running") and data.get("url"):
            return data["url"]
        cmd = base + ["--start"]
        if conf.get("open") is False:
            cmd.append("--no-open")
        if conf.get("port"):
            cmd += ["--port", str(conf["port"])]
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=40)
        data = json.loads(out.stdout) if out.stdout.strip().startswith("{") else {}
        return data.get("url")
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


# --------------------------------------------------------------------------- where


def feature_view(feature, url, cfg=None):
    st = stage.read(feature, cfg)
    order = st["stages"]
    n = order.index(st["stage"]) + 1 if st["stage"] in order else len(order)
    nxt = st.get("next") or {}
    lines = ["Kind:     feature",
             "Feature:  %s" % stage.line(st),
             "Step:     %s (%d of %d)" % (st["stage"], n, len(order))]
    if st["waiting_on"]:
        lines.append("Waiting:  on %s. %s" % (st["waiting_who"], st["waiting"]))
    gate = st["gate"] if st["gate"] and st["waiting_on"] in ("you", "lead") else None
    agent_gate = st["gate"] if st["gate"] and st["waiting_on"] == "agent" else None
    if gate:
        who = "the lead" if st["waiting_on"] == "lead" else "you"
        lines.append("Gate:     %s must %s. When they say yes: --approve %d %s --by \"Name\"" % (
            who, nxt.get("say") or "approve the %s" % gate, feature.number, gate))
        lines.append("Read:     %s" % st["docs"].get(gate, ""))
    elif agent_gate:
        lines.append("Agent:    start chopchop:reviewer (lens cold-read) on %s. When it finds nothing to fix: "
                     "--reviewed %d %s --by chopchop:reviewer" % (st["docs"].get(agent_gate, ""), feature.number,
                                                                  agent_gate))
    elif st["stage"] == "dropped":
        lines.append("Next:     nothing. This feature was dropped.")
    elif st["waiting_on"] == "ba":
        lines.append("Next:     the groom skill with `%d` shows the BA questions. Go on when the answers are in." % feature.number)
    elif nxt.get("skill"):
        lines.append("Next:     the %s skill with `%s`" % (nxt["skill"], nxt["args"]))
    else:
        lines.append("Next:     nothing. This feature is done.")
    if url:
        lines.append("Dashboard: %s#/f/%s" % (url.rstrip("/") + "/", quote(feature.name)))
    data = dict(st, kind="feature", gate=gate, agent_gate=agent_gate, dashboard=url,
                link="%s#/f/%s" % (url.rstrip("/") + "/", quote(feature.name)) if url else None)
    return data, lines


def cmd_where(args, ws):
    if not (ws / CONFIG_FILE).is_file():
        emit(args, {"kind": "setup", "workspace": str(ws)},
             ["Kind:     setup", "Setup:    no %s in %s yet." % (CONFIG_FILE, ws),
              "Next:     the init skill first, then run again with the same words"])
        return 0
    cfg = configlib.load(ws)
    w = layout.workspace(ws)
    if w.version == layout.V2:  # a workspace made another way still gets every folder (trial 2, row 12)
        for d in (w.features_dir, w.rules_dir, w.notes_dir, w.lessons_inbox):
            d.mkdir(parents=True, exist_ok=True)
    text, flags = strip_flags(args.where or "")
    found = classify(ws, text)
    url = dashboard(ws, cfg, off=args.no_dashboard)
    kind = found["kind"]
    if kind == "feature":
        data, lines = feature_view(found["feature"], url, cfg)
        data["flags"] = flags
        emit(args, data, lines)
        return 0
    extra = ["Dashboard: %s" % url] if url else []
    if kind == "intent":
        lines = ["Kind:     %s" % found["intent"]]
        data = {"kind": found["intent"], "intent": found["intent"], "by": found["by"], "dashboard": url}
        if found["feature"] is not None:
            view, flines = feature_view(found["feature"], url, cfg)
            data.update(view, kind=found["intent"], intent=found["intent"], by=found["by"])
            lines += [l for l in flines if not l.startswith("Kind:")]
        else:
            rows = sorted((stage.read(f, cfg) for f in found["features"]),
                          key=lambda st: (ORDER.get(st["waiting_on"], 5), st["number"]))
            data["features"] = rows
            lines += ["Which feature?" if rows else "Features: none yet."] + ["  " + stage.line(r) for r in rows]
        if found["by"]:
            lines.append("By:       %s" % found["by"])
        if found.get("change"):
            data["change"] = found["change"]
            lines.append("Change:   %s" % found["change"])
        lines.append("Do:       %s" % INTENT_NEXT[found["intent"]])
        emit(args, data, lines + extra)
        return 0
    if kind == "empty":
        emit(args, {"kind": kind, "dashboard": url},
             ["Kind:     empty", "Features: none yet.",
              "Next:     ask the user for a tracker key or an idea, then the groom skill with it"] + extra)
    elif kind == "epic":
        emit(args, {"kind": kind, "key": found["key"], "source": found["source"], "flags": flags, "dashboard": url},
             ["Kind:     new epic", "Epic:     %s (not here yet)" % (found["key"] or found["source"]),
              "Next:     the groom skill with `%s`" % found["source"]] + extra)
    elif kind == "idea":
        emit(args, {"kind": kind, "text": found["text"], "flags": flags, "dashboard": url},
             ["Kind:     new idea", "Idea:     %s" % found["text"],
              "Next:     the groom skill with the idea, word for word"] + extra)
    else:
        rows = sorted((stage.read(f, cfg) for f in found["features"]),
                      key=lambda s: (ORDER.get(s["waiting_on"], 5), s["number"]))
        head = "Which feature?" if kind == "list" else "'%s' fits more than one feature. Which one?" % found["text"]
        emit(args, {"kind": kind, "features": rows, "dashboard": url},
             ["Kind:     %s" % kind, head] + ["  " + stage.line(s) for s in rows] +
             ["Next:     ask the user which one, then --where <number>"] + extra)
    return 0


def cmd_list(args, ws):
    cfg = configlib.load(ws) if (ws / CONFIG_FILE).is_file() else None
    rows = sorted((stage.read(f, cfg) for f in features.all_features(ws)),
                  key=lambda s: (ORDER.get(s["waiting_on"], 5), s["number"]))
    lines = ["Features: %d" % len(rows)] + ["  " + stage.line(s) for s in rows]
    if not rows:
        lines = ["Features: none yet. Start one with a tracker key or an idea."]
    emit(args, {"features": rows}, lines)
    return 0


# --------------------------------------------------------------------------- approve


def cmd_approve(args, ws):
    ref, what = args.approve
    what = what.lower()
    if what not in SCRIPTS:
        raise UsageError("Approve what? One of: scope, brief, design, spec (scope and brief are the same gate).")
    name = (args.by or "").strip()
    if not name:
        raise UsageError("Who approves? Add --by \"Name\". A person decides, never chopchop.")
    feature = features.resolve(ws, ref)
    what = gate_name(feature, what)
    script = SCRIPTS[what]
    if not script.is_file():
        raise UsageError("The %s skill is not installed next to run (%s)." % (what, script))
    cmd = [sys.executable, str(script), str(feature.number), "--approve", name, "--workspace", str(ws)]
    if what == "design":
        result = (args.result or "approved").lower()
        if result not in RESULTS:
            raise UsageError("--result must be one of %s" % ", ".join(RESULTS))
        cmd += ["--result", result]
    elif args.result and args.result.lower() != "approved":
        raise UsageError("Only the design takes --result. For the %s: change it, then approve." % what)
    for note in args.note or []:
        cmd += ["--note", note]
    out = subprocess.run(cmd, capture_output=True, text=True)
    if out.stdout.strip():
        print(out.stdout.rstrip("\n"))
    if out.returncode != 0:
        print(out.stderr.rstrip("\n") or "Error: the %s could not be approved." % what, file=sys.stderr)
        return out.returncode
    if what == "design" and (args.result or "approved").lower() != "approved":
        for path in gate_lessons(ws, feature, what, args.note or [], name):
            print("Lesson:   %s" % path)
    st = stage.read(features.resolve(ws, str(feature.number)))
    events.log(feature, "run", "Now at %s" % st["label"].lower())
    print("Now:      %s" % stage.line(st))
    return 0


# --------------------------------------------------------------------------- lessons from the gates


def gate_lessons(ws, feature, gate, notes, by=None):
    """One gate_change lesson candidate per note (CONTRACTS.md 5.5). Nothing when lessons are off.
    Never fails the command: a broken config or a full disk only means no candidate."""
    notes = [str(n).strip() for n in notes if str(n).strip()]
    try:
        cfg = configlib.load(ws, strict=False)
        if not notes or cfg.lessons() == "off":
            return []
        inbox = layout.workspace(ws).lessons_inbox
        inbox.mkdir(parents=True, exist_ok=True)
        now = datetime.now()
        stamp = now.strftime("%Y%m%d-%H%M%S")
        doc = feature.layout.gate_doc(gate)
        written = []
        for note in notes:
            n = len(list(inbox.glob("%s-%03d-*.json" % (stamp, feature.number)))) + 1
            lid = "%s-%03d-%d" % (stamp, feature.number, n)
            data = {"version": 1, "id": lid, "created": now.strftime("%Y-%m-%dT%H:%M:%S"),
                    "feature": feature.name, "signal": "gate_change",
                    "source": {"kind": "gate", "ref": "%s %s" % (gate, doc.name), "url": None, "text": note,
                               "by": by or None},
                    "proposal": {"lands_in": "notes/learned.md", "repo": None, "for": None, "rule": None,
                                 "text": "A standing note for the writer of the %s: %s" % (gate, note)},
                    "state": "candidate", "why": None, "decided_by": None, "decided": None}
            path = inbox / ("%s.json" % lid)
            path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            written.append(str(path))
        return written
    except Exception:  # noqa: BLE001  a lesson must never break a gate
        return []


def cmd_feedback(args, ws):
    """A person asks for changes at a gate. The notes go to the log and become lesson candidates.
    The document's own skill makes the changes; this only records them."""
    ref, what = args.feedback
    what = what.lower()
    if what not in SCRIPTS:
        raise UsageError("Feedback on what? One of: scope, brief, design, spec.")
    notes = [n for n in args.note or [] if n.strip()]
    if not notes:
        raise UsageError('Give the notes: --note "what to change" (can repeat).')
    feature = features.resolve(ws, ref)
    gate = gate_name(feature, what)
    for note in notes:
        events.log(feature, gate if gate in events.KINDS else "note", "Change asked at the %s gate: %s" % (gate, note),
                   by=(args.by or "").strip() or None, gate=gate, change=True, note=note)
    written = gate_lessons(ws, feature, gate, notes, (args.by or "").strip())
    skill = stage.GATE_SKILL[gate]
    emit(args, {"gate": gate, "notes": notes, "lessons": written, "next": {"skill": skill, "args": str(feature.number)}},
         ["Noted:    %d change(s) asked at the %s gate" % (len(notes), gate)] +
         ["Lesson:   %s" % p for p in written] +
         ["Next:     the %s skill with `%d` and these notes, then --where %d" % (skill, feature.number, feature.number)])
    return 0


def gate_name(feature, what):
    """brief and scope are one gate: its name in this feature's layout."""
    if what in ("brief", "scope"):
        return feature.layout.scope_gate
    return what


def cmd_reviewed(args, ws):
    """An agent's review mark on a gate's document. It passes an `agent` gate. It is never an approval."""
    ref, what = args.reviewed
    what = what.lower()
    if what not in SCRIPTS:
        raise UsageError("Mark what? One of: scope, brief, design, spec.")
    by = (args.by or "").strip()
    if not by:
        raise UsageError("Which agent reviewed it? Add --by AGENT, like --by chopchop:reviewer.")
    feature = features.resolve(ws, ref)
    gate = gate_name(feature, what)
    doc = feature.layout.gate_doc(gate)
    if not doc.is_file():
        raise UsageError("There is no %s yet (%s)." % (gate, doc))
    changed = reviewed.mark(doc, by)
    if changed:
        events.log(feature, gate if gate in events.KINDS else "note", "%s reviewed the %s." % (by, gate))
    st = stage.read(features.resolve(ws, str(feature.number)))
    emit(args, dict(st, marked=changed), ["Marked:   %s reviewed by %s%s" % (doc, by, "" if changed else " (no change)"),
                                          "Now:      %s" % stage.line(st)])
    return 0


def cmd_drop(args, ws):
    """A person drops the feature. The branches and PRs stay; nothing is closed."""
    why = (args.why or "").strip()
    if not why:
        raise UsageError('Say why: --why "the reason".')
    feature = features.resolve(ws, args.drop)
    fl = feature.layout
    data = {"by": (args.by or "").strip() or None, "when": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"), "why": why}
    fl.dropped.parent.mkdir(parents=True, exist_ok=True)
    fl.dropped.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    events.log(feature, "drop", "Dropped: %s" % why, by=data["by"])
    st = stage.read(feature)
    emit(args, st, ["Dropped:  %s" % stage.line(st), "Kept:     the branches and any open PRs. Nothing was closed."])
    return 0


# --------------------------------------------------------------------------- main


def build_parser():
    p = argparse.ArgumentParser(prog="chopchop_factory.py", description=__doc__.split("\n")[0],
                                formatter_class=argparse.RawDescriptionHelpFormatter,
                                epilog="\n".join(__doc__.split("\n")[2:]))
    p.add_argument("--where", nargs="?", const="", metavar="TEXT", help="a feature, a tracker key or link, or an idea")
    p.add_argument("--list", action="store_true", help="every feature and who it waits for")
    p.add_argument("--approve", nargs=2, metavar=("REF", "WHAT"), help="a person approves: scope (brief), design or spec")
    p.add_argument("--reviewed", nargs=2, metavar=("REF", "WHAT"), help="an agent's review mark on scope, design or spec")
    p.add_argument("--drop", metavar="REF", help="a person drops the feature")
    p.add_argument("--feedback", nargs=2, metavar=("REF", "WHAT"), help="a person asks for changes at a gate")
    p.add_argument("--why", help="with --drop: the reason")
    p.add_argument("--by", help="with --approve: who approves. With --reviewed: which agent. With --drop: who")
    p.add_argument("--result", help="with --approve design: approved, conditions or changes")
    p.add_argument("--note", action="append", help="with --approve or --feedback: a condition or a change; can repeat")
    p.add_argument("--no-dashboard", dest="no_dashboard", action="store_true", help="do not start the dashboard")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.add_argument("--workspace", help="the _chopchop folder (default: found from here)")
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    ws = find_workspace(args.workspace)
    try:
        if args.approve:
            return cmd_approve(args, ws)
        if args.reviewed:
            return cmd_reviewed(args, ws)
        if args.drop:
            return cmd_drop(args, ws)
        if args.feedback:
            return cmd_feedback(args, ws)
        if args.list:
            return cmd_list(args, ws)
        return cmd_where(args, ws)
    except (UsageError, FeatureError, ConfigError) as e:
        print("Error: %s" % e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
