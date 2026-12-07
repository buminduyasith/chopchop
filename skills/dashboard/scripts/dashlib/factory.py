"""The factory views of the dashboard: the line, the scope, the review reports, land, proof,
lessons and the waiting list. Everything here only reads files, in the shapes of
docs/factory/CONTRACTS.md section 5. A missing or broken file is "no data yet" (None), never an error.

  line(row, fl, cfg)         the six stations, the one the feature is on, and who it waits for
  doc_paths(fl)              {requirement, scope, design, spec, proof, land}: paths inside the feature folder
  scope_view(fl)             the verdict of each story and the questions (5.1)
  review_reports(fl, ids)    the review report of each task (5.3)
  land_view(fl)              each PR with its checks, each review comment with its verdict and reply (5.4)
  proof_view(fl)             tests, rules, spec match and what was not proved (5.6)
  numbers_view(fl)           the numbers of one feature (5.7)
  lessons(ws, cfg, rows)     the open proposals, the log and the numbers over time (5.5, 5.7)
  waiting(ws, rows, ...)     one list of everything that waits for a person, across features
"""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

from chopchoplib import layout

STATIONS = [("intake", "Intake"), ("triage", "Triage"), ("design", "Design"), ("spec", "Spec"),
            ("build", "Build"), ("land", "Land")]
STATION_IDS = [s for s, _ in STATIONS]

# stage.read() values, of both layouts, to the station they belong to.
STAGE_STATION = {
    # v2 (CONTRACTS 6.2)
    "intake": "intake", "triage": "triage", "design": "design", "spec": "spec", "build": "build",
    "proof": "build", "land": "land", "done": "done",
    # v1 (today's stage.read)
    "groom": "triage", "brief": "triage", "tasks": "build", "prs": "land",
}
# The part of the build station a stage is on. Proof is the last part of build.
BUILD_PART = {"tasks": "tasks", "build": "code", "proof": "proof"}
BUILD_PARTS = [("tasks", "Tasks"), ("code", "Code"), ("proof", "Proof")]

GATE_OF = {"triage": "scope", "design": "design", "spec": "spec"}
GATE_WHO = {"you": "you", "lead": "the lead", "agent": "an agent", "none": "nobody"}
V1_GATES = {"scope": "you", "design": "lead", "spec": "you"}

VERDICTS = ("fits", "gap", "extra", "clash", "unclear")
COMMENT_VERDICTS = ("fix", "part", "decline", "answer", "to_you", "none")
LESSON_ID = re.compile(r"^[0-9]{8}-[0-9]{6}-[0-9]{1,9}-[0-9]{1,6}$")
MAX_LESSONS = 300        # inbox files read at most, newest first
MAX_LOG = 256 * 1024     # bytes of lessons/log.md shown


# --------------------------------------------------------------------------- small helpers


def read_json(path):
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def dicts(value):
    return [v for v in value if isinstance(v, dict)] if isinstance(value, list) else []


def text(value):
    return None if value is None else str(value)


def strs(value):
    return [str(v) for v in value if v is not None] if isinstance(value, list) else []


def num(value):
    """An int or a float as it is, else None. A bool is not a number here."""
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def safe_url(value):
    if not isinstance(value, str):
        return None
    value = value.strip()
    return value if re.match(r"^https?://[^\s<>\"']+$", value, re.I) else None


def cfg_gate(cfg, doc, size):
    """Who says yes at a gate of a v2 feature: you, lead, agent or none. The defaults when there is no config."""
    if cfg is not None:
        try:
            return cfg.gate(doc, "factory", size)
        except Exception:  # noqa: BLE001  a config in an odd shape: use the default
            pass
    return V1_GATES[doc]


def load_cfg(ws):
    """The normalized config, or None. It never raises: a broken chopchop.yaml must not take the page down."""
    try:
        from chopchoplib import config as configlib
        return configlib.load(ws, strict=False)
    except Exception:  # noqa: BLE001
        return None


def lessons_mode(cfg):
    try:
        return str(cfg.lessons()) if cfg is not None else "ask"
    except Exception:  # noqa: BLE001
        return "ask"


# --------------------------------------------------------------------------- the line


def is_factory(fl, row=None):
    """A feature of the factory line: the new (v2) layout, or a stage.read() that says so."""
    return bool(fl.is_v2 or (row or {}).get("line") == "factory")


def line(row, fl, cfg=None, size=None, proof=None):
    """The six stations from what stage.read() said. Each: {id, label, state, gate, who}.

    state: done, now (chopchop works), waiting (a person must act), todo, skipped. The build station
    has parts: tasks, code and proof. Who says yes at each gate comes from the config (v2) or is
    you, the lead, you (v1)."""
    stage = row.get("stage")
    station = STAGE_STATION.get(stage)
    if stage == "groom" and not fl.requirement.is_file():
        station = "intake"
    who = row.get("waiting_on")
    steps = {s.get("id"): s.get("state") for s in row.get("steps") or [] if isinstance(s, dict)}
    legacy = steps.get("groom") == "skipped" and steps.get("brief") == "skipped"
    if row.get("list") and stage == "done" and (row["list"] or {}).get("step") != "done":
        station, who = "land", row.get("waiting_on")    # pushed, not finished: land is on
    if stage == "dropped" and not row.get("error"):
        return dropped_line(fl, cfg, size)
    if row.get("error") or station is None:
        return {"stations": [], "at": None, "factory": is_factory(fl, row), "waiting_on": None, "waiting_who": None}
    done = station == "done"
    at = None if done else STATION_IDS.index(station)
    out = []
    for i, (sid, label) in enumerate(STATIONS):
        if legacy and sid in ("intake", "triage"):
            state = "skipped"
        elif done or i < at:
            state = "done"
        elif i == at:
            state = "waiting" if who and who != "chopchop" else "now"
        else:
            state = "todo"
        item = {"id": sid, "label": label, "state": state, "gate": None, "who": None}
        gate = GATE_OF.get(sid)
        if gate:
            g = cfg_gate(cfg, gate, size) if fl.is_v2 else V1_GATES[gate]
            item["gate"], item["who"] = g, GATE_WHO.get(g, g)
        out.append(item)
    build = out[STATION_IDS.index("build")]
    build["parts"] = build_parts(stage, build["state"], proof)
    # A done feature can still wait on a person: the lessons of its retro wait for a yes or a no.
    after = "lessons" if done and who and (row.get("next") or {}).get("skill") == "lessons" else None
    return {"stations": out, "at": None if done else station, "factory": is_factory(fl, row),
            "waiting_on": who if not done or after else None,
            "waiting_who": row.get("waiting_who") if not done or after else None,
            "part": BUILD_PART.get(stage) if station == "build" else None, "after": after}


STATION_DONE = {"intake": "requirement", "triage": "scope", "design": "design", "spec": "spec", "build": "tasks_dir",
                "land": "land_json"}


def dropped_line(fl, cfg=None, size=None):
    """A dropped feature: the stations it reached are done, the rest skipped. Nobody waits."""
    out = []
    for sid, label in STATIONS:
        path = getattr(fl, STATION_DONE[sid])
        reached = path.is_dir() and any(path.iterdir()) if sid == "build" else path.is_file()
        item = {"id": sid, "label": label, "state": "done" if reached else "skipped", "gate": None, "who": None}
        gate = GATE_OF.get(sid)
        if gate:
            g = cfg_gate(cfg, gate, size) if fl.is_v2 else V1_GATES[gate]
            item["gate"], item["who"] = g, GATE_WHO.get(g, g)
        out.append(item)
    return {"stations": out, "at": None, "factory": is_factory(fl), "waiting_on": None, "waiting_who": None,
            "part": None, "after": None, "dropped": True}


def build_parts(stage, state, proof):
    """The three parts of the build station: tasks cut, code built, proof. Proof is the last part."""
    part = BUILD_PART.get(stage)
    proof_state = (proof or {}).get("state")
    out = []
    for i, (pid, label) in enumerate(BUILD_PARTS):
        if state in ("done", "skipped"):
            s = "done"
        elif state == "todo":
            s = "todo"
        elif part is None:
            s = "now" if i == 1 else ("done" if i == 0 else "todo")
        else:
            at = [p for p, _ in BUILD_PARTS].index(part)
            s = "done" if i < at else ("todo" if i > at else ("waiting" if state == "waiting" else "now"))
        if pid == "proof" and s != "done" and proof_state == "done":
            s = "done"
        out.append({"id": pid, "label": label, "state": s})
    return out


# --------------------------------------------------------------------------- documents


DOC_LABELS = {
    1: {"requirement": "Requirement, as given", "scope": "Brief", "triage_notes": "Grooming notes", "design": "Design",
        "options": "Design options", "spec": "Spec", "proof": "Check report", "land": "Review comments report"},
    2: {"requirement": "Requirement, as given", "scope": "Scope", "triage_notes": "Triage notes", "design": "Design",
        "options": "Design options", "spec": "Spec", "proof": "Proof", "land": "Land report"},
}
DOC_STATION = {"requirement": "intake", "scope": "triage", "triage_notes": "triage", "design": "design",
               "options": "design", "spec": "spec", "proof": "build", "land": "land"}


def rel(fl, path):
    try:
        return Path(path).relative_to(fl.folder).as_posix()
    except ValueError:
        return None


def doc_paths(fl):
    """The main documents of the line, as paths inside the feature folder, whether they exist or not."""
    return {k: rel(fl, getattr(fl, k)) for k in ("requirement", "scope", "triage_notes", "design", "options", "spec",
                                                  "proof", "land")}


def doc_label(fl, key):
    return DOC_LABELS[2 if fl.is_v2 else 1].get(key)


# --------------------------------------------------------------------------- triage: the scope


def scope_view(fl):
    """The triage result (CONTRACTS 5.1): each story's verdict and the questions, open ones first. None when
    there is no result yet, or only the old grooming shape (v1), which has no verdicts."""
    data = read_json(fl.triage_json)
    if not data or not isinstance(data.get("stories"), list):
        return None
    stories, counts = [], {v: 0 for v in VERDICTS}
    for s in dicts(data.get("stories")):
        verdict = str(s.get("verdict") or "")
        if verdict in counts:
            counts[verdict] += 1
        stories.append({"id": text(s.get("id")), "verdict": verdict or None, "plain": text(s.get("plain")),
                        "repos": strs(s.get("repos")), "touches": strs(s.get("touches")),
                        "evidence": strs(s.get("evidence")), "reason": text(s.get("reason")), "added": bool(s.get("added"))})
    order = {"open": 0, "to_ba": 1, "assumed": 2, "answered": 3}
    questions = []
    for q in dicts(data.get("questions")):
        questions.append({"id": text(q.get("id")), "story": text(q.get("story")), "text": text(q.get("text")),
                          "why": text(q.get("why")), "ask": text(q.get("ask")), "options": strs(q.get("options")),
                          "blocking": bool(q.get("blocking")), "state": text(q.get("state")) or "open",
                          "answer": text(q.get("answer")), "by": text(q.get("by"))})
    questions.sort(key=lambda q: (order.get(q["state"], 4), not q["blocking"]))
    opened = data.get("open") if isinstance(data.get("open"), dict) else {}
    return {"updated": text(data.get("updated")), "mode": text(data.get("mode")), "size": text(data.get("size")),
            "has_states": bool(data.get("has_states")), "ready": bool(data.get("ready")),
            "stories": stories, "questions": questions, "counts": counts,
            "open": {k: num(opened.get(k)) or 0 for k in ("clash", "unclear", "dev", "ba")},
            "open_questions": sum(1 for q in questions if q["state"] in ("open", "to_ba"))}


def triage_size(fl):
    data = read_json(fl.triage_json)
    size = (data or {}).get("size")
    return size if size in ("small", "medium", "large") else None


# --------------------------------------------------------------------------- build: review reports


def review_report(path):
    """One review report (CONTRACTS 5.3), in a shape the page can trust, or None."""
    data = read_json(path)
    if not data:
        return None
    rules = [{"id": text(r.get("id")), "level": text(r.get("level")), "files": strs(r.get("files")),
              "result": text(r.get("result")), "findings": strs(r.get("findings"))} for r in dicts(data.get("rules"))]
    base = [{"id": text(b.get("id")), "result": text(b.get("result")), "findings": strs(b.get("findings"))}
            for b in dicts(data.get("base"))]
    findings = [{"id": text(x.get("id")), "rule": text(x.get("rule")), "reviewer": text(x.get("reviewer")),
                 "group": text(x.get("group")), "severity": text(x.get("severity")), "file": text(x.get("file")),
                 "line": num(x.get("line")), "text": text(x.get("text")), "state": text(x.get("state")),
                 "commit": text(x.get("commit"))} for x in dicts(data.get("findings"))]
    checked = [r for r in rules + base if r["result"] != "off"]
    return {"task": text(data.get("task")), "repo": text(data.get("repo")), "rounds": num(data.get("rounds")) or 0,
            "updated": text(data.get("updated")), "verdict": text(data.get("verdict")), "rules": rules, "base": base,
            "reviewers": [{"name": text(r.get("name")), "rounds": num(r.get("rounds")) or 0} for r in dicts(data.get("reviewers"))],
            "findings": findings, "notes": strs(data.get("notes")),
            "counts": {"checked": len(checked), "broken": sum(1 for r in checked if r["result"] == "broken"),
                       "notes": sum(1 for r in checked if r["result"] == "note"),
                       "off": sum(1 for r in rules + base if r["result"] == "off"),
                       "open": sum(1 for x in findings if x["state"] == "open")}}


def review_reports(fl, task_ids):
    """{task id: report} for the tasks that have one."""
    out = {}
    for tid in task_ids:
        rep = review_report(fl.review_report(tid))
        if rep:
            out[str(tid)] = rep
    return out


# --------------------------------------------------------------------------- land


def land_view(fl):
    """land.json (CONTRACTS 5.4) in a shape the page can trust, or None when the land station has not started."""
    data = read_json(fl.land_json)
    if not data:
        return None
    prs = []
    for p in dicts(data.get("prs")):
        checks = [{"name": text(c.get("name")), "state": text(c.get("state")), "tries": num(c.get("tries")) or 0,
                   "url": safe_url(c.get("url")), "cause": text(c.get("cause")), "commit": text(c.get("commit")),
                   "stopped": bool(c.get("stopped"))} for c in dicts(p.get("checks"))]
        prs.append({"id": text(p.get("id")), "repo": text(p.get("repo")), "url": safe_url(p.get("url")),
                    "number": num(p.get("number")), "branch": text(p.get("branch")), "into": text(p.get("into")),
                    "order": num(p.get("order")), "state": text(p.get("state")), "review": text(p.get("review")),
                    "behind_base": bool(p.get("behind_base")), "conflicts": bool(p.get("conflicts")), "checks": checks,
                    "failing": sum(1 for c in checks if c["state"] == "fail")})
    prs.sort(key=lambda p: (p["order"] if p["order"] is not None else 99, p["id"] or ""))
    comments = []
    for c in dicts(data.get("comments")):
        verdict = text(c.get("verdict"))
        state = text(c.get("state"))
        comments.append({"id": text(c.get("id")), "pr": text(c.get("pr")), "author": text(c.get("author")),
                         "bot": bool(c.get("bot")), "file": text(c.get("file")), "line": num(c.get("line")),
                         "url": safe_url(c.get("url")), "body": text(c.get("body")) or "",
                         "facts": [{"kind": text(x.get("kind")), "ref": text(x.get("ref")), "says": text(x.get("says"))}
                                   for x in dicts(c.get("facts"))],
                         "verdict": verdict, "why": text(c.get("why")), "reply": text(c.get("reply")),
                         "commit": text(c.get("commit")), "pushed_back": num(c.get("pushed_back")) or 0,
                         "group": text(c.get("group")), "follow_up": text(c.get("follow_up")), "state": state,
                         "to_you": state == "to_you" or (verdict == "to_you" and state not in ("replied", "done"))})
    comments.sort(key=lambda c: (not c["to_you"], c["state"] in ("replied", "done"), c["id"] or ""))
    watch = data.get("watch") if isinstance(data.get("watch"), dict) else {}
    follow = []
    for x in data.get("follow_ups") if isinstance(data.get("follow_ups"), list) else []:
        follow.append(x if isinstance(x, str) else json.dumps(x, ensure_ascii=False))
    return {"updated": text(data.get("updated")), "state": text(data.get("state")),
            "waiting_on": text(data.get("waiting_on")), "text": text(data.get("text")),
            "watch": {"on": bool(watch.get("on")), "since": text(watch.get("since")), "last": text(watch.get("last"))},
            "prs": prs, "comments": comments, "follow_ups": follow,
            "counts": {"prs": len(prs), "comments": len(comments), "to_you": sum(1 for c in comments if c["to_you"]),
                       "failing": sum(p["failing"] for p in prs),
                       "by_verdict": {v: sum(1 for c in comments if c["verdict"] == v) for v in COMMENT_VERDICTS}}}


# --------------------------------------------------------------------------- proof and numbers


def proof_view(fl):
    """proof-data.json (CONTRACTS 5.6), or None while the proof has not run."""
    data = read_json(fl.proof_data)
    if not data:
        return None

    def counts(d):
        d = d if isinstance(d, dict) else {}
        return {k: num(d.get(k)) for k in ("new", "total", "passed", "failed")}

    tests = data.get("tests") if isinstance(data.get("tests"), dict) else {}
    repos = tests.get("repos") if isinstance(tests.get("repos"), dict) else {}
    rules = data.get("rules") if isinstance(data.get("rules"), dict) else {}
    match = data.get("spec_match") if isinstance(data.get("spec_match"), dict) else {}
    items = [{"id": text(i.get("id")), "kind": text(i.get("kind")), "result": text(i.get("result")),
              "where": text(i.get("where")), "note": text(i.get("note"))} for i in dicts(match.get("items"))]
    rank = {"missing": 0, "partly": 1, "built": 2}
    items.sort(key=lambda i: rank.get(i["result"], 3))
    return {"updated": text(data.get("updated")), "state": text(data.get("state")),
            "tests": dict(counts(tests), repos={str(k): counts(v) for k, v in repos.items()}),
            "rules": {k: num(rules.get(k)) for k in ("checked", "broken", "notes")},
            "spec_match": {"built": num(match.get("built")), "partly": num(match.get("partly")),
                           "missing": num(match.get("missing")), "rounds": num(match.get("rounds")), "items": items}
            if match else None,
            "not_proved": strs(data.get("not_proved"))}


NUMBER_KEYS = ("hours_to_ready", "questions_asked", "ci_failed_after_local")


def numbers_view(fl):
    """numbers.json (CONTRACTS 5.7) of one feature, flat, or None."""
    data = read_json(fl.numbers)
    if not data:
        return None
    rc = data.get("review_comments") if isinstance(data.get("review_comments"), dict) else {}
    fr = data.get("fix_rounds") if isinstance(data.get("fix_rounds"), dict) else {}
    gc = data.get("gate_changes") if isinstance(data.get("gate_changes"), dict) else {}
    out = {k: num(data.get(k)) for k in NUMBER_KEYS}
    out.update(feature=text(data.get("feature")) or fl.name, updated=text(data.get("updated")),
               started=text(data.get("started")), ready=text(data.get("ready")),
               comments_per_pr=num(rc.get("per_pr")), comments_total=num(rc.get("total")), comments_real=num(rc.get("real")),
               fix_rounds_per_task=num(fr.get("per_task")),
               gate_changes=sum(num(v) or 0 for v in gc.values()) if gc else None)
    return out


# --------------------------------------------------------------------------- lessons


def lessons_script():
    """skills/lessons/scripts/chopchop_lessons.py, when stream G's skill is there. Else None."""
    path = Path(__file__).resolve().parents[3] / "lessons" / "scripts" / "chopchop_lessons.py"
    return path if path.is_file() else None


def lesson_commands(lid):
    script = "${CLAUDE_PLUGIN_ROOT}/skills/lessons/scripts/chopchop_lessons.py"
    return {"take": "python3 %s --take %s" % (script, lid),
            "drop": 'python3 %s --drop %s --why "<why>"' % (script, lid)}


def lesson_row(data, name):
    src = data.get("source") if isinstance(data.get("source"), dict) else {}
    prop = data.get("proposal") if isinstance(data.get("proposal"), dict) else {}
    lid = text(data.get("id")) or name
    return {"id": lid, "created": text(data.get("created")), "feature": text(data.get("feature")),
            "signal": text(data.get("signal")), "state": text(data.get("state")) or "candidate",
            "why": text(data.get("why")), "decided_by": text(data.get("decided_by")), "decided": text(data.get("decided")),
            "source": {"kind": text(src.get("kind")), "ref": text(src.get("ref")), "url": safe_url(src.get("url")),
                       "text": text(src.get("text"))},
            "proposal": {"lands_in": text(prop.get("lands_in")), "repo": text(prop.get("repo")), "for": text(prop.get("for")),
                         "rule": text(prop.get("rule")), "text": text(prop.get("text")),
                         "remove": bool(prop.get("remove")), "rule_id": text(prop.get("rule_id")),
                         "evidence": strs(prop.get("evidence"))},
            "valid": bool(LESSON_ID.match(lid or "")), "commands": lesson_commands(lid)}


def inbox(ws):
    """Every lesson file in lessons/inbox/, newest first, at most MAX_LESSONS."""
    folder = layout.workspace(ws).lessons_inbox
    try:
        files = sorted((p for p in folder.glob("*.json") if p.is_file()), key=lambda p: p.name, reverse=True)
    except OSError:
        return []
    out = []
    for p in files[:MAX_LESSONS]:
        data = read_json(p)
        if data:
            out.append(lesson_row(data, p.stem))
    return out


def open_proposals(ws, cfg=None):
    """The proposals that wait for a yes or a no. Only in `ask` mode: `auto` takes them, `off` collects none."""
    if lessons_mode(cfg) != "ask":
        return []
    return [x for x in inbox(ws) if x["state"] == "proposed"]


def trend(ws):
    """The numbers of every feature that has them, oldest first, for the numbers over time."""
    out = []
    for folder in layout.workspace(ws).feature_dirs():
        fl = layout.feature(folder)
        n = numbers_view(fl)
        if n:
            m = layout.FOLDER_RE.match(fl.name)
            n["number"] = int(m.group(1)) if m else None
            n["folder"] = fl.name
            out.append(n)
    out.sort(key=lambda n: (n.get("started") or "", n.get("number") or 0))
    return out


def lessons(ws, cfg=None, md_render=None):
    """The lessons page: mode, open proposals, other candidates, the log and the trend."""
    ws = Path(ws)
    mode = lessons_mode(cfg)
    rows = inbox(ws)
    log_path = layout.workspace(ws).lessons_log
    log = None
    try:
        raw = log_path.read_text(encoding="utf-8", errors="replace")[:MAX_LOG] if log_path.is_file() else ""
    except OSError:
        raw = ""
    if raw.strip():
        log = {"raw": raw, "html": md_render(raw)["html"] if md_render else None}
    script = lessons_script()
    return {"mode": mode, "script": bool(script),
            "proposals": [x for x in rows if x["state"] == "proposed"] if mode == "ask" else [],
            "candidates": [x for x in rows if x["state"] == "candidate"],
            "decided": [x for x in rows if x["state"] in ("taken", "dropped")][:50],
            "log": log, "trend": trend(ws),
            "how": None if script else "The lessons skill is not installed here. Run the command in Claude Code instead."}


class LessonError(Exception):
    """A yes or no that cannot be done. status is the HTTP answer, command what to run instead."""

    def __init__(self, message, status=400, command=None):
        Exception.__init__(self, message)
        self.status = status
        self.command = command


def who_decides(ws, by=None):
    """The name logged with a yes or a no: the one the page sent, else git's user.name of the project, else "dashboard"."""
    by = " ".join(str(by or "").split())[:80]
    if by:
        return by
    try:
        out = subprocess.run(["git", "config", "user.name"], capture_output=True, text=True, timeout=5,
                             cwd=str(Path(ws).resolve().parent), stdin=subprocess.DEVNULL)
        name = out.stdout.strip() if out.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        name = ""
    return name[:80] or "dashboard"


def decide(ws, lid, action, why=None, script=None, timeout=60, by=None):
    """Say yes (take) or no (drop) to one lesson by calling the lessons script. The dashboard writes nothing itself.

    Without the script it raises LessonError with the command to run in Claude Code."""
    lid = str(lid or "")
    if not LESSON_ID.match(lid):
        raise LessonError("That is not a lesson id.")
    if action not in ("take", "drop"):
        raise LessonError("Say take or drop.")
    why = " ".join(str(why or "").split())[:500]
    if action == "drop" and not why:
        raise LessonError("Say why, in a few words, when you say no.")
    script = script if script is not None else lessons_script()
    cmd = lesson_commands(lid)[action].replace("<why>", why.replace('"', "'"))
    if not script:
        raise LessonError("The lessons skill is not installed here. Run this in Claude Code: " + cmd, 409, cmd)
    ws_abs = str(Path(ws).resolve())
    argv = [sys.executable, str(script), "--" + action, lid, "--workspace", ws_abs, "--by", who_decides(ws, by)]
    argv += ["--why", why] if why else []
    env = dict(os.environ, CHOPCHOP_HOME=ws_abs)
    try:
        done = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, cwd=str(Path(ws).resolve().parent),
                              env=env, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as e:
        raise LessonError("The lessons script did not run: %s" % e, 500, cmd)
    said = (done.stdout or "").strip()
    if done.returncode != 0:
        raise LessonError("The lessons script said no: %s" % short(done.stderr or said or "no reason", 400), 409, cmd)
    return {"ok": True, "id": lid, "action": action, "said": short(said, 2000)}


# --------------------------------------------------------------------------- the waiting list


def waiting(ws, rows, cfg=None, lands=None):
    """Everything that waits for a person, across features: a gate, a comment for you, a stopped task, PRs to merge,
    a lesson. Each item says what to do (`do`) and what to say in Claude Code (`say`).
    `lands` maps a feature number to its land_view (read here when missing)."""
    ws = Path(ws)
    out = []
    by_folder = {}
    for r in rows:
        if r.get("error") or not r.get("number"):
            continue
        n, title = r["number"], r.get("title") or r.get("folder")
        by_folder[r.get("folder")] = r
        base = {"number": n, "folder": r.get("folder"), "title": title, "factory": bool((r.get("line") or {}).get("factory"))}
        cmd = "/chopchop:factory %d" % n if base["factory"] else "/chopchop:run %d" % n
        at = (r.get("line") or {}).get("at") or STAGE_STATION.get(r.get("stage"))
        who = r.get("waiting_on")
        stopped = ((r.get("auto") or {}).get("stopped") or []) if isinstance(r.get("auto"), dict) else []
        if r.get("stage") in ("done", "dropped"):
            continue
        land = (lands or {}).get(n)
        if land is None and r.get("path"):
            land = land_view(layout.feature(r["path"]))
        to_you = [c for c in (land or {}).get("comments") or [] if c.get("to_you")]
        for c in to_you:
            out.append(dict(base, kind="comment", who="you", at="land",
                            text="A review comment on %s needs your call: %s" % (c.get("pr") or "the PR", short(c.get("body"), 160)),
                            reply=c.get("reply"), url=c.get("url"), link="review",
                            do="Read the facts and the suggested reply. Then tell chopchop: post it, or what to say instead.",
                            say=cmd))
        if stopped and who == "you":
            why = stop_reasons(r, stopped)
            sentence = r.get("waiting") or "%s stopped." % ", ".join(stopped)
            out.append(dict(base, kind="task", who="you", at="build", text=sentence + (" Why: %s" % why if why else ""),
                            link="tasks/" + stopped[0] if len(stopped) == 1 else "tasks",
                            do="Read why it stopped, then tell chopchop how to go on: retry it, change the task, or skip it.",
                            say=cmd))
        elif who in ("you", "lead", "ba") and at in GATE_OF and not to_you:
            nxt = r.get("next") or {}
            gate = r.get("gate")
            say = nxt.get("say") or cmd
            if gate and who == "lead":
                say = "%s, approved by <the lead's name>" % say
            elif not gate and at == "triage":
                say = cmd
            out.append(dict(base, kind="gate", who=who, at=at, text=r.get("waiting") or "",
                            link="doc/" + ({"triage": "scope" if r.get("layout") == 2 else "brief",
                                            "design": "design", "spec": "spec"}[at]),
                            do=gate_do(at, who, r.get("stage"), r.get("layout") == 2, gate), say=say))
        elif at == "land" and who == "you" and not to_you and (land or {}).get("state") == "ready":
            prs = [p for p in (land or {}).get("prs") or [] if p.get("state") in ("open", "draft")]
            order = ", then ".join(p.get("id") or "?" for p in prs)
            out.append(dict(base, kind="merge", who="you", at="land", text=r.get("waiting") or "Ready to merge.",
                            link="review", do=("Merge the PRs in this order: %s. A person merges, never chopchop. "
                                               "chopchop sees the merge and finishes the feature." % order) if order else
                            "Merge the PRs. A person merges, never chopchop.", say=cmd))
        elif who in ("you", "lead", "ba") and not to_you and not stopped:
            land_turn = at == "land" and land is not None
            out.append(dict(base, kind="turn", who=who, at=at, text=r.get("waiting") or "", link="review" if land_turn else "",
                            do="Read what chopchop found on the Land tab, then tell it how to go on." if land_turn
                            else "Open the feature to see the steps.", say=(r.get("next") or {}).get("say") or cmd))
    for x in open_proposals(ws, cfg):
        r = by_folder.get(x.get("feature")) or {}
        p = x["proposal"]
        what = ("Remove the learned rule %s: %s" % (p.get("rule_id") or "", p.get("rule") or "")) if p.get("remove") \
            else (p.get("rule") or p.get("text") or "")
        out.append({"kind": "lesson", "who": "you", "at": None, "number": r.get("number"), "folder": x.get("feature"),
                    "title": r.get("title") or x.get("feature") or "Learned rules", "factory": True,
                    "text": "A lesson waits for yes or no: %s" % short(what, 160),
                    "id": x["id"], "link": "lessons", "do": "Say yes to keep it, or no with a reason, on the Lessons page.",
                    "say": "/chopchop:factory %d" % r["number"] if r.get("number") else x["commands"]["take"]})
    rank = {"gate": 0, "comment": 1, "task": 2, "merge": 3, "turn": 4, "lesson": 5}
    out.sort(key=lambda x: (rank.get(x["kind"], 9), x.get("number") or 0))
    return out


def stop_reasons(row, stopped):
    """Why each stopped task stopped, from work/auto.json, in one line."""
    if not row.get("path"):
        return ""
    auto = read_json(layout.feature(row["path"]).auto) or {}
    tasks = auto.get("tasks") if isinstance(auto.get("tasks"), dict) else {}
    out = []
    for tid in stopped:
        t = tasks.get(tid) if isinstance(tasks.get(tid), dict) else {}
        if t.get("why"):
            out.append(("%s: %s" % (tid, t["why"])) if len(stopped) > 1 else str(t["why"]))
    return short(" ".join(out), 240)


def gate_do(at, who, stage=None, v2=True, gate=None):
    """What a person does at a gate, in one sentence. `gate` is the open gate of stage.read() (None while
    triage still has questions)."""
    doc = {"triage": "scope" if v2 else "brief", "design": "design", "spec": "spec"}[at]
    if who == "lead":
        return "Send the %s to your lead. Then tell chopchop who approved it, or paste the notes." % doc
    if who == "ba":
        return "Send the open questions to the BA. Paste the answers in Claude Code."
    if stage in ("groom", "triage") and at == "triage" and not gate:
        return "Answer the open questions. Each has answers to pick and an \"ask the BA\" choice."
    return "Read the %s. Say approve, or say what to change." % doc


def short(value, limit):
    value = " ".join(str(value or "").split())
    return value if len(value) <= limit else value[:limit - 3].rsplit(" ", 1)[0] + " ..."
