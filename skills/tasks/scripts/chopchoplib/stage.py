"""Where a feature stands, read from its files. This module keeps no state of its own.

A v1 feature (made by an older chopchop) moves through:

  groom -> brief -> design -> spec -> tasks -> build -> prs -> done

A v2 feature moves along the factory line (docs/factory/PLAN.md):

  intake -> triage -> design -> spec -> build -> proof -> land -> done
              scope gate   design gate  spec gate

People (or agents, or nobody) decide at three gates. Who decides comes from chopchop.yaml
(config.Config.gate). /chopchop:factory, /chopchop:run and the dashboard all ask this module the
same question: which step is the feature on, who is it waiting for, and what is the next move.

Stations built by other streams plug in through their data files (docs/factory/CONTRACTS.md 6.3):
proof_view() reads work/proof-data.json, land_view() reads work/land.json, lessons_view() reads
lessons/inbox/. A station is on when its code is installed (STATION_FILES). While it is off,
the feature moves as before.
"""

import json
from pathlib import Path

from . import config as configlib
from . import layout
from . import plain
from . import reviewed as reviewed_lib
from . import tasks as tasklib
from .features import read_front_matter

STAGES = ["groom", "brief", "design", "spec", "tasks", "build", "prs", "done"]
STAGES_V2 = ["intake", "triage", "design", "spec", "build", "proof", "land", "done"]
LABELS = {"groom": "Groom", "brief": "Brief", "design": "Design", "spec": "Spec", "tasks": "Tasks",
          "build": "Build", "prs": "Review", "done": "Done", "intake": "Intake", "triage": "Triage",
          "scope": "Scope", "proof": "Proof", "land": "Land", "dropped": "Dropped", "lessons": "Lessons"}
GATES = {"brief": "you", "design": "lead", "spec": "you"}  # the defaults; the config decides (gate_owners)
WHO = {"you": "you", "lead": "the lead", "ba": "the BA", "reviewers": "the reviewers", "chopchop": "chopchop",
       "agent": "an agent"}
VERDICTS = ["real", "false-positive", "negotiable", "question", "praise", "outdated"]
NEEDS_DECISION = ("real", "false-positive", "negotiable", "question")

_SKILLS = Path(__file__).resolve().parents[3]
# A station is on when the file that brings it is installed.
STATION_FILES = {"proof": Path(__file__).resolve().parent / "proof.py",
                 "land": _SKILLS / "land" / "SKILL.md",
                 "lessons": _SKILLS / "lessons" / "SKILL.md"}
# The skill each gate's document belongs to (the agent review and the changes go there).
GATE_SKILL = {"brief": "groom", "scope": "groom", "design": "design", "spec": "spec"}


def station_on(name):
    return Path(STATION_FILES[name]).exists()


def paths(feature):
    """The feature's files by name, for either layout. "brief" and "scope" are the same file."""
    fl = layout.feature(feature)
    return {
        "requirement": fl.requirement,
        "grooming": fl.triage_notes,
        "triage": fl.triage_json,
        "brief": fl.scope,
        "scope": fl.scope,
        "design": fl.design,
        "options": fl.options,
        "spec": fl.spec,
        "spec_json": fl.spec_json,
        "tasks": fl.tasks_dir,
        "auto": fl.auto,
        "comments": fl.comments_dir,
        "check": fl.proof,
        "proof": fl.proof,
        "proof_data": fl.proof_data,
        "land": fl.land,
        "land_json": fl.land_json,
        "dropped": fl.dropped,
    }


def _json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _text(path):
    try:
        return Path(path).read_text(encoding="utf-8")
    except OSError:
        return ""


def approved(meta):
    """True when a design.md, spec.md or brief.md front matter says a person approved it and it has not changed since."""
    if not meta:
        return False
    status = str(meta.get("status") or "")
    ok = status.startswith("approved") or bool(meta.get("approved_by"))
    return ok and not meta.get("changed_since_approval")


def reviewed(meta, path=None):
    """True when an agent reviewed a design.md or spec.md and its words did not change since. Never an approval.
    With no path, only the front matter is read (the dashboard's doc list)."""
    if not meta or not str(meta.get("reviewed_by") or "").strip():  # an empty reviewed_by is no mark
        return False
    if meta.get("changed_since_approval"):
        return False
    return reviewed_lib.fresh(meta, path) if path else True


# --------------------------------------------------------------------------- the parts


def comments_view(folder):
    """Counts from work/comments: PRs, review comments, and how many still need a person."""
    folder = Path(folder)
    prs = (_json(folder / "prs.json") or {}).get("prs") or []
    threads = (_json(folder / "threads.json") or {}).get("threads") or []
    triage = _json(folder / "triage.json") or {}
    items = triage.get("items") or {}
    live = [t for t in threads if not t.get("resolved") and not t.get("outdated")]
    new = [t for t in live if t.get("id") not in items or items[t["id"]].get("hash") != t.get("hash")]
    by_verdict = {v: 0 for v in VERDICTS}
    undecided = to_fix = fixed = replied = 0
    for t in live:
        it = items.get(t.get("id"))
        if not it or it.get("hash") != t.get("hash"):
            continue
        if it.get("verdict") in by_verdict:
            by_verdict[it["verdict"]] += 1
        if it.get("state") == "fixed":
            fixed += 1
        elif it.get("state") == "replied":
            replied += 1
        elif it.get("decision") == "fix":
            to_fix += 1
        elif not it.get("decision") and it.get("verdict") in NEEDS_DECISION:
            undecided += 1
    return {
        "prs": prs,
        "open": sum(1 for p in prs if p.get("state") == "open"),
        "merged": sum(1 for p in prs if p.get("state") == "merged"),
        "closed": sum(1 for p in prs if p.get("state") == "closed"),
        "threads": len(threads), "live": len(live), "new": len(new), "undecided": undecided,
        "to_fix": to_fix, "fixed": fixed, "replied": replied, "by_verdict": by_verdict,
        "groups": len(triage.get("groups") or []),
        "watching": bool(((_json(folder / "prs.json") or {}).get("watch") or {}).get("on")),
    }


def auto_view(auto):
    """A short view of work/auto.json, or None when there is no run."""
    if not isinstance(auto, dict) or not isinstance(auto.get("tasks"), dict):
        return None
    states = {}
    for t in auto["tasks"].values():
        states[t.get("state")] = states.get(t.get("state"), 0) + 1
    repos = auto.get("repos") or {}
    return {
        "current": auto.get("current"),
        "states": states,
        "queue": auto.get("queue") or [],
        "finished": auto.get("finished"),
        "stopped": [tid for tid, t in auto["tasks"].items() if t.get("state") == "stopped"],
        "paused": [r["paused"].get("task") for r in repos.values() if isinstance(r.get("paused"), dict)],
        "prs": {name: r.get("pr") for name, r in repos.items() if r.get("pr")},
        "pushed": [name for name, r in repos.items() if r.get("pushed")],
        "repos": [name for name, r in repos.items() if any(t.get("repo") == name and t.get("state") == "committed"
                                                           for t in auto["tasks"].values())],
        "pr_mode": (auto.get("options") or {}).get("pr"),
        "task_state": {tid: t.get("state") for tid, t in auto["tasks"].items()},
    }


def title_of(feature, metas):
    for key in ("brief", "design", "spec"):
        if metas.get(key) and metas[key].get("title"):
            return str(metas[key]["title"])
    return str(feature.meta.get("title") or feature.slug.replace("-", " "))


def summary_of(f):
    """A few plain lines for the feature card: the newest document that has a Summary wins."""
    for key in ("brief", "design", "spec"):
        text = _text(f[key])
        points = plain.summary_points(text, 3) if text else []
        if points:
            return points
    return []


# --------------------------------------------------------------------------- the station hooks


def proof_view(fl, cfg=None):
    """work/proof-data.json in short, or None when there is none (CONTRACTS.md 5.6)."""
    data = _json(layout.feature(fl).proof_data)
    if not isinstance(data, dict):
        return None
    sm = data.get("spec_match") if isinstance(data.get("spec_match"), dict) else {}
    tests = data.get("tests") if isinstance(data.get("tests"), dict) else {}
    return {"state": str(data.get("state") or "running"), "built": sm.get("built"), "partly": sm.get("partly"),
            "missing": sm.get("missing"), "tests": tests, "not_proved": data.get("not_proved") or [],
            "updated": data.get("updated")}


def map_is_older_than_merge(fl):
    """True when the feature's PRs merged (land.json merged_at) after the system map was last written.
    No system map yet: False (learn has never run, so there is nothing to refresh)."""
    data = _json(layout.feature(fl).land_json)
    merged = data.get("merged_at") if isinstance(data, dict) else None
    if not merged:
        return False
    ws = layout.workspace(layout.feature(fl).workspace)
    maps = [p for p in (ws.system_map_json, ws.system_map_md) if p.is_file()]
    if not maps:
        return False
    from datetime import datetime
    try:
        at = datetime.strptime(str(merged)[:19], "%Y-%m-%dT%H:%M:%S").timestamp()
    except ValueError:
        return False
    return max(p.stat().st_mtime for p in maps) < at


def land_view(fl):
    """work/land.json in short, or None when there is none (CONTRACTS.md 5.4)."""
    data = _json(layout.feature(fl).land_json)
    if not isinstance(data, dict):
        return None
    prs = [p for p in data.get("prs") or [] if isinstance(p, dict)]
    comments = [c for c in data.get("comments") or [] if isinstance(c, dict)]
    who = data.get("waiting_on")
    return {"state": str(data.get("state") or "working"), "waiting_on": who if who in WHO else None,
            "text": str(data.get("text") or ""), "prs": len(prs),
            "merged": sum(1 for p in prs if p.get("state") == "merged"),
            "to_you": sum(1 for c in comments if c.get("state") == "to_you" or c.get("verdict") == "to_you"
                          and c.get("state") not in ("replied", "done")),
            "failing": sum(1 for p in prs for c in p.get("checks") or [] if isinstance(c, dict)
                           and c.get("state") == "fail"),
            "watching": bool((data.get("watch") or {}).get("on")) if isinstance(data.get("watch"), dict) else False}


def lessons_view(ws, fl, cfg=None):
    """Lesson files of this feature in lessons/inbox/ (CONTRACTS.md 5.5): counts by state."""
    name = layout.feature(fl).name
    inbox = layout.workspace(ws).lessons_inbox
    counts = {"candidate": 0, "proposed": 0, "taken": 0, "dropped": 0}
    if inbox.is_dir():
        for p in sorted(inbox.glob("*.json")):
            data = _json(p)
            if isinstance(data, dict) and data.get("feature") == name and data.get("state") in counts:
                counts[data["state"]] += 1
    return counts


# --------------------------------------------------------------------------- gates


def load_config(fl):
    """The feature's Config, or None when there is none or it is broken (then the defaults hold)."""
    try:
        return configlib.load(layout.feature(fl).workspace, strict=False)
    except configlib.ConfigError:
        return None


def gate_owners(fl, cfg=None, size=None):
    """{gate: owner} with the gate names of this layout: you, lead, agent or none."""
    fl = layout.feature(fl)
    if cfg is not None:
        owners = cfg.gates("factory", size)
    else:
        owners = {"scope": GATES["brief"], "design": GATES["design"], "spec": GATES["spec"]}
        if size == "small" and owners["design"] == "lead":
            owners["design"] = "you"
    names = dict(zip(("scope", "design", "spec"), fl.gates))
    return {names[k]: v for k, v in owners.items()}


def passed(meta, path, owner, exists, agent_mark=True):
    """True when the gate's document is past its gate. agent_mark: an agent's review mark counts."""
    if not exists:
        return False
    if owner == "none":
        return True
    if approved(meta):
        return True
    return (agent_mark or owner == "agent") and reviewed(meta, path)


def feature_size(fl, metas, triage):
    for value in ((triage or {}).get("size"), (metas.get("brief") or {}).get("size"),
                  (metas.get("design") or {}).get("size")):
        if str(value or "").lower() in ("small", "medium", "large"):
            return str(value).lower()
        if str(value or "").upper() in ("S", "M", "L"):
            return {"S": "small", "M": "medium", "L": "large"}[str(value).upper()]
    return None


SHORT_CAP = {"design": 80, "spec": 200}  # lines of small work (PLAN 5); far over is more than OVER_CAP times


OVER_CAP = 1.5


def doc_lines(text):
    """Lines a person reads: no front matter, no HTML comments, no blank lines."""
    import re as _re
    text = _re.sub(r"(?s)\A---\n.*?\n---\n", "", str(text or ""))
    text = _re.sub(r"(?s)<!--.*?-->", "", text)
    return sum(1 for line in text.splitlines() if line.strip())


def size_hold(feature, doc, text):
    """(error, warning) for a small feature's design or spec that is far over its cap (trial 2, row 5).

    The first time it is an error, so the document goes back to its writer once, with the cap in the
    brief. After that it is a warning: one cut is asked for, never a loop."""
    if triage_size(feature) != "small":
        return None, None
    cap, n = SHORT_CAP[doc], doc_lines(text)
    if n <= cap * OVER_CAP:
        return None, None
    mark = layout.feature(feature).work / ("size-%s.json" % doc)
    msg = ("%s is %d lines; small work gets %s Cut it to about %d lines: keep the rules, the decisions and "
           "the files, drop what repeats or explains the obvious." % (doc, n, SHORT_FORM[doc], cap))
    if mark.is_file():
        return None, msg + " (Asked once already: it goes on as it is.)"
    mark.parent.mkdir(parents=True, exist_ok=True)
    mark.write_text(json.dumps({"lines": n, "cap": cap}), encoding="utf-8")
    return "too long for small work. Send it back to its writer once with this: " + msg, None


SHORT_FORM = {"design": "a short design, under about 80 lines: the Summary, the flow, the one decision and why, "
                        "and the scope (in and out). No other sections.",
              "spec": "a short spec, under about 200 lines: one work package when it fits, and only the sections "
                      "it needs."}


def triage_size(feature):
    """small, medium, large or None: the size triage gave the feature (v2 triage.json), else the scope's
    (or brief's) front matter. Small work gets the short form of the design and the spec."""
    fl = layout.feature(feature)
    triage = _json(fl.triage_json) if fl.is_v2 else None
    scope = read_front_matter(fl.scope) if fl.scope.is_file() else None
    return feature_size(fl, {"brief": scope}, triage if isinstance(triage, dict) else None)


# --------------------------------------------------------------------------- the stage


def read(feature, cfg=None, _ignore_drop=False):
    """Everything /chopchop:factory, /chopchop:run and the dashboard need to know about one feature.

    cfg is the workspace's Config. Left out, it is loaded from the feature's workspace.
    A dropped feature has stage "dropped", and `reached`: the station it was on when it was dropped."""
    fl = layout.feature(feature)
    v2 = fl.is_v2
    if cfg is None:
        cfg = load_config(fl)
    f = paths(feature)
    exists = {k: (v.is_dir() if k in ("tasks", "comments") else v.is_file()) for k, v in f.items()}
    metas = {k: (read_front_matter(f[k]) if exists[k] else None) for k in ("grooming", "brief", "design", "spec")}
    triage = _json(f["triage"]) if v2 and exists["triage"] else None
    triage = triage if isinstance(triage, dict) else None
    found = tasklib.load_tasks(f["tasks"]) if exists["tasks"] else []
    counts = {s: sum(1 for t in found if t.get("status") == s) for s in tasklib.STATUSES}
    auto = auto_view(_json(f["auto"])) if exists["auto"] else None
    com = comments_view(f["comments"])
    groom, brief, design, spec = metas["grooming"], metas["brief"], metas["design"], metas["spec"]
    size = feature_size(fl, metas, triage)
    owners = gate_owners(fl, cfg, size)
    scope_gate = fl.scope_gate

    # A v1 feature made before grooming existed has a design but no brief: do not send it back.
    legacy = not v2 and not exists["grooming"] and not exists["brief"] and \
        (exists["design"] or exists["spec_json"] or bool(found))
    committed = set()
    if auto:
        committed = {tid for tid, st in auto["task_state"].items() if st == "committed"}
    open_tasks = [t for t in found if t.get("status") in ("todo", "in-progress") and t.id not in committed]

    stage, who, text, nxt, gate = None, None, "", None, None
    num = str(feature.number)

    def at(s, w, sentence, skill=None, args=None, say=None):
        return s, w, sentence, ({"skill": skill, "args": args or num, "say": say} if skill or say else None)

    def waiting_gate(s, name, doc_word, extra=""):
        """The stage waits at a gate: on its owner, or on an agent's review."""
        owner = owners[name]
        if owner == "agent":
            return at(s, "agent", "An agent reviews the %s and marks it reviewed.%s" % (doc_word, extra),
                      GATE_SKILL[name], None, "agent review of the %s" % doc_word)
        reader = "The lead reads" if owner == "lead" else "Read"
        sentence = ("%s the %s. Say approve when it is right.%s" % (reader, doc_word, extra) if owner == "you"
                    else "%s the %s and approves it.%s" % (reader, doc_word, extra))
        return at(s, owner, sentence, None, None, "approve the %s" % doc_word)

    dropped = _json(f["dropped"]) if exists["dropped"] and not _ignore_drop else None
    first = "intake" if v2 else "groom"
    scope_stage = "triage" if v2 else "brief"
    tasks_stage = "build" if v2 else "tasks"
    prs_stage = "land" if v2 else "prs"

    if dropped is not None:
        why = (dropped or {}).get("why") if isinstance(dropped, dict) else None
        stage, who, text, nxt = "dropped", None, "Dropped%s. The branches and PRs are kept." % (
            ": %s" % why if why else ""), None
    elif not legacy and not exists["brief"]:
        g = groom or {}
        t_open = (triage or {}).get("open") if isinstance((triage or {}).get("open"), dict) else {}
        open_dev = int(t_open.get("dev") or g.get("open_dev") or 0)
        open_ba = int(t_open.get("ba") or g.get("open_ba") or 0)
        checked = exists["grooming"] or triage is not None
        if not exists["requirement"] and not checked:
            stage, who, text, nxt = at(first, "chopchop", "Nothing is written yet. %s starts it."
                                       % ("Intake" if v2 else "Grooming"), "groom")
        elif not checked:
            stage, who, text, nxt = at(scope_stage if v2 else "groom", "chopchop",
                                       "The stories are in. Next: check them against the code.", "groom")
        elif open_dev:
            stage, who, text, nxt = at(scope_stage if v2 else "groom", "you",
                                       "%d question(s) wait for your answer." % open_dev, "groom")
        elif open_ba:
            stage, who, text, nxt = at(scope_stage if v2 else "groom", "ba", "%d question(s) wait for the BA. Paste "
                                       "the answers when you have them." % open_ba, "groom")
        elif triage is not None and not triage.get("ready"):
            stage, who, text, nxt = at(scope_stage, "chopchop", "Some stories still clash or are unclear. Next: "
                                       "settle them.", "groom")
        else:
            stage, who, text, nxt = at(scope_stage if v2 else "groom", "chopchop",
                                       "All questions are answered. Next: write the %s." % scope_gate, "groom")
    elif not legacy and not passed(brief, f["brief"], owners[scope_gate], exists["brief"], agent_mark=False):
        stage, who, text, nxt = waiting_gate(scope_stage, scope_gate, scope_gate)
        gate = scope_gate
    elif not exists["design"]:
        stage, who, text, nxt = at("design", "chopchop", "Next: write the design.", "design")
    elif str((design or {}).get("status") or "") == "changes-needed":
        stage, who, text, nxt = at("design", "chopchop", "The lead asked for changes. Next: change the design.", "design")
    elif not passed(design, f["design"], owners["design"], True):
        again = " It changed after the last approval." if (design or {}).get("changed_since_approval") else ""
        stage, who, text, nxt = waiting_gate("design", "design", "design", again)
        gate = "design"
    elif not exists["spec_json"] or str((spec or {}).get("status") or "draft") == "draft":
        stage, who, text, nxt = at("spec", "chopchop", "Next: write the spec." if not exists["spec_json"]
                                   else "The spec has open checks. Next: finish it.", "spec")
    elif not found and not passed(spec, f["spec"], owners["spec"], exists["spec"]):
        stage, who, text, nxt = waiting_gate("spec", "spec", "spec")
        gate = "spec"
    elif not found:
        stage, who, text, nxt = at(tasks_stage, "chopchop", "Next: cut the spec into tasks.", "tasks")
    elif found and counts["done"] == len(found) and not (v2 and station_on("land")):
        stage, who, text, nxt = at("done", None, "Every task is done.")
    elif open_tasks:
        stopped = (auto or {}).get("stopped") or []
        if stopped:
            stage, who, text, nxt = at("build", "you", "%s stopped. A person decides, then the build goes on."
                                       % ", ".join(stopped), "auto", "--status")
        elif auto and auto.get("current"):
            stage, who, text, nxt = at("build", "chopchop", "Building %s." % auto["current"], "auto", "--resume")
        else:
            left = len(open_tasks)
            stage, who, text, nxt = at("build", "chopchop", "%d task(s) left to build." % left, "auto",
                                       "--resume" if auto and not auto.get("finished") else num)
    else:
        pv = proof_view(fl, cfg) if v2 and station_on("proof") else None
        spec_match = cfg.proof()["spec_match"] if cfg is not None else True
        lv = land_view(fl) if v2 and station_on("land") else None
        if v2 and station_on("proof") and spec_match and (pv is None or pv["state"] != "done"):
            sentence = {"back": "Missing spec items went back to the build.", "running": "The proof is running."}.get(
                (pv or {}).get("state"), "Everything is built. Next: prove it matches the spec.")
            stage, who, text, nxt = at("proof", "chopchop", sentence, "check", num + " --proof")
        elif v2 and station_on("land"):
            if lv is None:
                stage, who, text, nxt = at("land", "chopchop", "Next: open the PRs and stay with them.", "land")
            elif lv["state"] == "merged":
                stage, who, text, nxt = at("done", None, "The PRs are merged.")
            else:
                w = lv["waiting_on"] or ("you" if lv["state"] == "to_you" else
                                         "reviewers" if lv["state"] in ("waiting", "ready") else "chopchop")
                default = "Ready to merge. A person merges." if lv["state"] == "ready" else "The PRs are open."
                stage, who, text, nxt = at("land", w, lv["text"] or default, "land")
        else:
            no_pr = bool(committed) and not com["prs"] and not (auto or {}).get("prs") and \
                not any(t.get("pr") for t in found)
            pushed_all = bool(auto) and bool(auto["repos"]) and all(r in auto["pushed"] for r in auto["repos"])
            if no_pr and pushed_all:
                stage, who, text, nxt = at(prs_stage, "you", "Everything is built and pushed. Open the PR for %s, "
                                           "then give chopchop the link." % ", ".join(auto["repos"]), "auto", "--status")
            elif no_pr:
                stage, who, text, nxt = at(prs_stage, "chopchop", "Everything is built. Next: push and open the PRs.",
                                           "auto", "--resume")
            elif com["new"]:
                stage, who, text, nxt = at(prs_stage, "chopchop", "%d new review comment(s) to explain." % com["new"],
                                           "comments")
            elif com["undecided"]:
                stage, who, text, nxt = at(prs_stage, "you", "%d review comment(s) need your call: fix, reply or skip."
                                           % com["undecided"], "comments")
            elif com["to_fix"]:
                stage, who, text, nxt = at(prs_stage, "chopchop", "%d review comment(s) to fix." % com["to_fix"],
                                           "comments", num + " --fix")
            else:
                stage, who, text, nxt = at(prs_stage, "reviewers", "The PRs wait for review and merge.", "comments")

    lessons = None
    mode = cfg.lessons() if cfg is not None else "ask"
    if v2 and stage == "done" and station_on("lessons") and mode != "off":
        lessons = lessons_view(fl.workspace, fl, cfg)
        if lessons["candidate"]:  # the retro has not sorted them yet: that is chopchop's work
            who, text = "chopchop", "%d lesson candidate(s). Next: the retro sorts them." % lessons["candidate"]
            nxt = {"skill": "lessons", "args": num, "say": None}
        elif lessons["proposed"] and mode == "ask":
            who, text = "you", "%d lesson(s) wait for your yes or no." % lessons["proposed"]
            nxt = {"skill": "lessons", "args": num, "say": None}
    if v2 and stage == "done" and not nxt and map_is_older_than_merge(fl):
        who, text = "chopchop", "The PRs are merged. Next: refresh the system map with what changed."
        nxt = {"skill": "learn", "args": "", "say": None}

    order = STAGES_V2 if v2 else STAGES
    steps = []
    reached = read(feature, cfg, _ignore_drop=True)["stage"] if stage == "dropped" else None
    i = order.index(stage) if stage in order else order.index(reached) if reached in order else len(order)
    for n, s in enumerate(order):
        if (legacy and s in ("groom", "brief")) or (s == "proof" and not station_on("proof")):
            state = "skipped"
        elif stage == "dropped":
            state = "done" if n < i else "skipped"
        elif n < i or stage == "done":
            state = "done"
        elif n == i:
            state = "waiting" if who and who != "chopchop" else "now"
        else:
            state = "todo"
        steps.append({"id": s, "label": LABELS[s], "state": state})

    return {
        "number": feature.number, "folder": feature.name, "path": str(feature.path), "epic": feature.epic,
        "layout": fl.version, "stages": list(order),
        "title": title_of(feature, metas), "mode": (groom or triage or {}).get("mode") or (
            "locked" if feature.epic and not str(feature.epic).upper().startswith("IDEA") else "open"),
        "stage": stage, "label": LABELS[stage], "steps": steps, "gate": gate, "gates": owners, "size": size,
        "waiting_on": who, "waiting_who": WHO.get(who) if who else None, "waiting": text, "next": nxt,
        "summary": summary_of(f),
        "docs": {k: str(v) for k, v in f.items() if exists.get(k) and k not in
                 ("tasks", "comments", "auto", "triage", "proof_data", "land_json", "dropped")},
        "status": {"brief": (brief or {}).get("status"), "design": (design or {}).get("status"),
                   "spec": (spec or {}).get("status"), "brief_ok": approved(brief), "design_ok": approved(design),
                   "spec_ok": approved(spec), "design_reviewed": reviewed(design, f["design"]),
                   "spec_reviewed": reviewed(spec, f["spec"]),
                   "reviewed_by": (spec or {}).get("reviewed_by") or (design or {}).get("reviewed_by")},
        # built: committed by the build loop, or past it (in review, done). Each task counted once.
        "tasks": dict(counts, total=len(found), committed=len(committed),
                      built=sum(1 for t in found if t.id in committed or t.get("status") in ("in-review", "done"))),
        "reached": reached,
        "auto": auto, "comments": {k: v for k, v in com.items() if k != "prs"}, "prs": com["prs"],
        "triage": {k: triage.get(k) for k in ("size", "has_states", "ready", "open")} if triage else None,
        "proof": proof_view(fl, cfg) if v2 else None, "land": land_view(fl) if v2 else None, "lessons": lessons,
        "dropped": dropped if isinstance(dropped, dict) else None,
    }


def line(st):
    """One plain line: where the feature is and who it waits for."""
    who = "" if not st.get("waiting_on") else " · waiting on %s" % st["waiting_who"]
    return "%03d %s · %s%s · %s" % (st["number"], st["title"], st["label"], who, st["waiting"])
