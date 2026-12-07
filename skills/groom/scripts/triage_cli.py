"""The groom script's commands for new (v2) features: triage and scope.md.

chopchop_groom.py parses the command line, finds the feature, and sends a v2 feature here.
Each command keeps the state in triage.json and prints the one next move.
"""

import json
import re
from datetime import date
from pathlib import Path

import triage as t
from chopchoplib import events, layout, plain
from chopchoplib.features import parse_front_matter, render_front_matter


def emit(args, data, lines):
    if getattr(args, "json", False):
        print(json.dumps(data, indent=2, ensure_ascii=False, default=str))
    else:
        print("\n".join(lines))


def default_mode(feature):
    epic = str(feature.epic or "")
    return "open" if not epic or epic.upper().startswith("IDEA") else "locked"


class Ctx:
    """One v2 feature: its layout, config and triage state."""

    def __init__(self, ws, feature, cfg):
        self.ws, self.feature, self.cfg = ws, feature, cfg
        self.fl = feature.layout
        self.state = t.load(self.fl, default_mode(feature))
        self.title = feature.meta.get("title") or feature.slug.replace("-", " ")

    @property
    def decide(self):
        return self.cfg.questions("factory") == "decide"

    @property
    def findings(self):
        return self.fl.triage_dir / "findings.json"

    @property
    def reports(self):
        return self.fl.triage_dir / "reports"

    def save(self):
        t.save(self.fl, self.feature, self.state)

    def files(self):
        return {"requirement": str(self.fl.requirement), "triage_json": str(self.fl.triage_json),
                "notes": str(self.fl.triage_notes), "scope": str(self.fl.scope), "findings": str(self.findings),
                "reports": str(self.reports), "template": str(t.TEMPLATE),
                "lessons_inbox": str(layout.workspace(self.ws).lessons_inbox)}

    def scope_meta(self):
        return parse_front_matter(self.fl.scope.read_text(encoding="utf-8"))[0] if self.fl.scope.is_file() else {}

    def lesson(self, q):
        return t.write_lesson(self.ws, self.feature, self.state, q, self.cfg.lessons())


def next_step(c):
    """The one next move, from the state and the files."""
    st, fl = c.state, c.fl
    opened = c.state["open"]
    recheck = [s["id"] for s in st["stories"] if s.get("recheck")]
    left = max(0, t.MAX_ROUNDS - int(st.get("rounds", 0)))
    meta = c.scope_meta()
    feedback = [f for f in st["feedback"] if f.get("state") == "open"]
    if not st.get("researched"):
        return ("start one chopchop:groomer per repo (mode triage), each writing to %s/<repo>.json, then "
                "--findings %s" % (c.reports, c.reports))
    if recheck:
        return ("start the groomer again (mode triage) for the changed stories %s, then --findings <the reports>"
                % ", ".join(recheck))
    if opened["dev"] and left:
        return "ask the developer: --questions dev, then save the answers with --answers"
    if opened["dev"]:
        return "no rounds left: hand the open questions to the BA (--ask-ba) or assume them (--answer Qn --assume)"
    if opened["ba"]:
        return "--questions ba, give the list to the user, and wait for the answers"
    if not st["ready"]:
        return "a clash or unclear story has no open question: --add-question --story <id>, or check it again"
    if not fl.scope.is_file():
        return "--scope to start scope.md, then a chopchop:groomer (mode scope) writes it"
    if feedback:
        return "a chopchop:groomer (mode scope) writes scope.md again with the notes, then --scope"
    if meta.get("status") == "approved" and not meta.get("changed_since_approval"):
        return "nothing. The scope is approved. The design comes next."
    return "--scope to check it, then a person approves: --approve \"Name\""


# --------------------------------------------------------------------------- commands


def cmd_prepare(args, c):
    stories, epic, hashes = t.requirement(c.fl)
    diff = t.tracker_changes(c.state, hashes)
    cfg = c.cfg
    repos = {n: str(r.path) for n, r in cfg.repos().items()} if cfg.repos_listed() else {}
    wsl = layout.workspace(c.ws)
    t.recompute(c.state)
    meta = c.scope_meta()
    call = cfg.agent("groomer")
    nxt = next_step(c)
    if any(diff.values()):
        nxt = "the stories changed in the tracker: --changed, then check the changed stories again"
    d = {"feature": c.feature.name, "number": c.feature.number, "layout": 2, "epic": epic or c.feature.epic,
         "title": c.title, "mode": c.state["mode"], "questions_mode": cfg.questions("factory"),
         "status": t.status(c.fl, c.state), "ready": c.state["ready"], "size": c.state.get("size"),
         "has_states": c.state.get("has_states"), "rounds": c.state.get("rounds", 0),
         "rounds_left": max(0, t.MAX_ROUNDS - int(c.state.get("rounds", 0))), "per_round": t.MAX_PER_ROUND,
         "requirement": {"exists": c.fl.requirement.is_file(), "stories": stories},
         "repos": repos, "knowledge": {"project": [str(p) for p in cfg.knowledge()],
                                       "repos": {n: [str(p) for p in cfg.knowledge(n)] for n in repos}},
         "system_map": {"exists": wsl.system_map_md.is_file(), "md": str(wsl.system_map_md)},
         "helpers": {"ask": False, "max": cfg.limit("helpers_at_once"), "calls": {"groomer": call}},
         "researched": c.state.get("researched"), "counts": t.counts(c.state),
         "recheck": [s["id"] for s in c.state["stories"] if s.get("recheck")], "tracker_changes": diff,
         "scope": {"exists": c.fl.scope.is_file(), "status": meta.get("status"),
                   "changed_since_approval": bool(meta.get("changed_since_approval")),
                   "feedback_open": [f["text"] for f in c.state["feedback"] if f.get("state") == "open"]},
         "files": c.files(), "next": nxt}
    cn = d["counts"]
    lines = ["Feature:  %s (triage)" % c.feature.name,
             "Mode:     %s" % ("locked: never change the stories, every idea is a question" if d["mode"] == "locked"
                               else "open: our own idea, suggestions are welcome"),
             "Asking:   %s" % ("decide: nobody is asked, the safest answer is assumed" if c.decide
                               else "ask: questions go to the developer, then the BA"),
             "Stories:  %s" % (", ".join(stories) or "none yet (an idea: check %s itself)" % (epic or "the idea")),
             "Repos:    %s" % (", ".join(repos) or "none in chopchop.yaml"),
             "Map:      %s" % (d["system_map"]["md"] if d["system_map"]["exists"]
                               else "no system map yet: run the learn skill first"),
             "Verdicts: %s" % t.verdict_line(c.state),
             "Ready:    %s" % ("yes" if d["ready"] else "no (%d clash, %d unclear)" % (cn["clash"], cn["unclear"])),
             "Size:     %s%s" % (d["size"] or "not known yet",
                                 "" if d["has_states"] is None else ", states that move: %s"
                                 % ("yes" if d["has_states"] else "no")),
             "Questions: %d open for the developer, %d for the BA, %d answered, %d assumed"
             % (cn["dev"], cn["ba"], cn["answered"], cn["assumed"]),
             "Scope:    %s" % ((meta.get("status") or "draft") + (", changed since the approval"
                                                                    if meta.get("changed_since_approval") else "")
                               if d["scope"]["exists"] else "not written"),
             "Reports:  %s" % c.reports]
    if any(diff.values()):
        lines.append("Changed:  %s" % ", ".join("%s %s" % (k, ", ".join(v)) for k, v in diff.items() if v))
    lines.append("Next:     %s" % nxt)
    emit(args, d, lines)
    return 0


def cmd_mode(args, c):
    if args.mode not in ("locked", "open"):
        raise t.UsageError("--mode must be locked or open")
    c.state["mode"] = args.mode
    c.save()
    emit(args, {"mode": args.mode}, ["Mode:     %s" % args.mode])
    return 0


def cmd_findings(args, c):
    reports = t.read_reports(args.findings)
    merged = t.merge_reports(reports, c.state)
    _, _, hashes = t.requirement(c.fl)
    known = t.known_ids(c.fl, c.feature)
    problems, warnings, stories, questions = t.validate(merged, c.state, known, c.state["mode"], c.decide)
    if problems:
        raise t.Inputs("The findings need fixes:\n  - " + "\n  - ".join(problems))
    c.findings.parent.mkdir(parents=True, exist_ok=True)
    if Path(args.findings).resolve() != c.findings.resolve():
        c.findings.write_text(json.dumps(merged, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    added = t.apply_findings(c.state, merged, stories, questions, hashes)
    assumed = t.decide_all(c.state) if c.decide else []
    c.save()
    cn = t.counts(c.state)
    events.log(c.feature, "scope", "Checked %d stories against the code: %s. %s" % (
        len(stories), t.verdict_line(c.state), "Ready for the scope." if c.state["ready"] else
        "%d question(s) open." % (cn["dev"] + cn["ba"])), size=c.state.get("size"))
    if assumed:
        events.log(c.feature, "answer", "%s assumed: questions are set to decide" % ", ".join(assumed))
    lines = ["Feature:  %s" % c.feature.name,
             "Stories:  %d checked: %s" % (len(stories), t.verdict_line(c.state)),
             "Size:     %s, states that move: %s" % (c.state.get("size"), "yes" if c.state.get("has_states") else "no"),
             "Questions: %d new · %d open for the developer · %d for the BA" % (added, cn["dev"], cn["ba"])]
    if assumed:
        lines.append("Assumed:  %s (questions are set to decide)" % ", ".join(assumed))
    lines.append("Ready:    %s" % ("yes" if c.state["ready"] else "no"))
    lines.append("Wrote:    %s" % c.fl.triage_notes)
    lines += ["Warning:  %s" % w for w in warnings]
    lines.append("Next:     %s" % next_step(c))
    emit(args, {"feature": c.feature.name, "stories": len(stories), "verdicts": cn["verdicts"], "new_questions": added,
                "assumed": assumed, "counts": cn, "ready": c.state["ready"], "warnings": warnings,
                "notes": str(c.fl.triage_notes), "next": next_step(c)}, lines)
    return 0


def cmd_questions(args, c):
    who = (args.questions or "all").lower()
    if who not in ("dev", "ba", "all"):
        raise t.UsageError("--questions takes dev, ba or all")
    want = {"dev": ("open",), "ba": ("to_ba",), "all": ("open", "to_ba")}[who]
    qs = [q for q in c.state["questions"] if q.get("state") in want]
    qs.sort(key=lambda q: t._num(q["id"]))
    left = max(0, t.MAX_ROUNDS - int(c.state.get("rounds", 0)))
    data = {"feature": c.feature.name, "mode": c.state["mode"], "who": who, "questions": qs,
            "this_round": qs[:t.MAX_PER_ROUND] if who == "dev" else qs, "rounds_left": left,
            "decide": c.decide, "paste": t.ba_text(c.state, c.title) if who in ("ba", "all") else ""}
    if who == "ba":
        lines = [data["paste"] or "No open questions for the BA."]
        if data["paste"]:
            lines += ["", "Next:     give this list to the user to send. Answers come back with --answers (\"by\": \"ba\")"]
    else:
        lines = ["Open:     %d question(s)%s" % (len(qs), "" if who == "all" else " for the developer")]
        for q in qs:
            lines.append("  %s [%s, %s] %s" % (q["id"], q["ask"], q.get("story") or "-", q["text"]))
            if q.get("options"):
                lines.append("       answers: %s" % " / ".join(q["options"]))
            if q.get("guess"):
                lines.append("       guess: %s" % q["guess"])
        if who == "dev" and qs:
            lines.append("Rounds:   %d left. Ask at most %d now: %s" % (left, t.MAX_PER_ROUND,
                                                                     ", ".join(q["id"] for q in qs[:t.MAX_PER_ROUND])))
    emit(args, data, lines)
    return 0


def _after_answers(args, c, saved, extra=None):
    c.save()
    cn = t.counts(c.state)
    lines = ["Saved:    %s" % ", ".join(saved),
             "Verdicts: %s" % t.verdict_line(c.state),
             "Open:     %d for the developer, %d for the BA" % (cn["dev"], cn["ba"]),
             "Ready:    %s" % ("yes" if c.state["ready"] else "no"),
             "Next:     %s" % next_step(c)]
    data = {"saved": saved, "counts": cn, "ready": c.state["ready"], "next": next_step(c)}
    data.update(extra or {})
    emit(args, data, lines)
    return 0


def _log_answer(c, q):
    events.log(c.feature, "answer", "%s %s: %s" % (q["id"], q["state"], q["answer"][:120]), story=q.get("story"))
    return c.lesson(q)


def cmd_answer(args, c):
    by = (args.by or "dev").lower()
    if by not in ("dev", "ba"):
        raise t.UsageError("--by must be dev or ba")
    q = t.answer(c.state, args.answer, args.text, by, args.assume, args.verdict)
    lesson = _log_answer(c, q)
    s = t.story(c.state, q.get("story")) or {}
    return _after_answers(args, c, ["%s %s (%s is %s)" % (q["id"], q["state"], q.get("story"), s.get("verdict"))],
                          {"question": q, "lesson": str(lesson) if lesson else None})


def cmd_answers(args, c):
    try:
        rows = json.loads(Path(args.answers).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise t.Inputs("Cannot read %s: %s" % (args.answers, e))
    if isinstance(rows, dict):
        rows = rows.get("answers")
    if not isinstance(rows, list):
        raise t.Inputs('--answers needs a JSON list like [{"id": "Q1", "text": "...", "by": "dev"}, '
                       '{"id": "Q2", "ask": "ba"}]')
    saved, lessons = [], []
    for i, r in enumerate(rows, 1):
        if not isinstance(r, dict) or not r.get("id"):
            raise t.Inputs("answers[%d] needs an id" % i)
        if str(r.get("ask") or "").lower() == "ba":
            saved += ["%s to the BA" % x for x in t.ask_ba(c.state, [str(r["id"])])]
            continue
        by = str(r.get("by") or "dev").lower()
        q = t.answer(c.state, str(r["id"]), r.get("text"), by if by in ("dev", "ba") else "dev",
                     bool(r.get("assume")), r.get("verdict"))
        saved.append("%s %s" % (q["id"], q["state"]))
        lesson = _log_answer(c, q)
        if lesson:
            lessons.append(str(lesson))
    events_ba = [s for s in saved if s.endswith("to the BA")]
    if events_ba:
        events.log(c.feature, "question", "%s handed to the BA" % ", ".join(x.split()[0] for x in events_ba))
    return _after_answers(args, c, saved, {"lessons": lessons})


def cmd_ask_ba(args, c):
    moved = t.ask_ba(c.state, [p for p in re.split(r"[,\s]+", args.ask_ba) if p])
    events.log(c.feature, "question", "%s handed to the BA" % ", ".join(moved))
    return _after_answers(args, c, ["%s to the BA" % m for m in moved], {"moved": moved})


def cmd_add_question(args, c):
    problems = []
    raw = {"text": args.text, "why": args.why, "story": args.story, "ask": args.ask or "dev",
           "options": [o.strip() for o in (args.options or "").split("|") if o.strip()], "guess": None}
    q = t.clean_question(raw, "the question", problems)
    if problems:
        raise t.UsageError("; ".join(problems))
    s = t.story(c.state, q["story"])
    if s is None:
        raise t.UsageError("--story %s is not a story of this triage. Stories: %s"
                           % (q["story"], ", ".join(x["id"] for x in c.state["stories"]) or "none yet"))
    if s["verdict"] not in t.OPEN:  # a new question opens the story again
        s.pop("moved_by", None)
        s["was"] = "unclear"
        s["verdict"] = "unclear"
    q, new = t.add_question(c.state, q)
    t.settle(c.state, s["id"])
    c.save()
    if new:
        events.log(c.feature, "question", "%s added: %s" % (q["id"], q["text"]), story=q["story"])
    emit(args, {"question": q, "new": new, "ready": c.state["ready"]},
         ["%s:    %s %s (%s is now %s)" % ("Added" if new else "Known", q["id"], q["text"], s["id"], s["verdict"]),
          "Next:     %s" % next_step(c)])
    return 0


def cmd_round(args, c):
    c.state["rounds"] = int(c.state.get("rounds", 0)) + 1
    c.save()
    left = max(0, t.MAX_ROUNDS - c.state["rounds"])
    emit(args, {"rounds": c.state["rounds"], "left": left}, ["Rounds:   %d used, %d left" % (c.state["rounds"], left)])
    return 0


STORIES_SCRIPT = Path(__file__).resolve().parents[2] / "stories" / "scripts" / "chopchop_stories.py"


def is_idea(c):
    return bool(c.state.get("idea")) or str(c.feature.epic or "").upper().startswith("IDEA-")


def change_idea(c, text):
    """An idea changed (trial 1, issue 19): the change goes into requirement.md itself, under the idea's
    own words, so a person reading it sees the idea as it is now. Then --changed checks it again."""
    import subprocess
    import sys
    import tempfile
    idea = c.state.get("idea") or {}
    base = idea.get("text") or (c.feature.meta.get("description") if hasattr(c.feature, "meta") else None) or ""
    changes = list(idea.get("changes") or []) + [{"on": date.today().isoformat(), "text": text}]
    desc = "\n\n".join([base] + ["Changed on %s: %s" % (x["on"], x["text"]) for x in changes]).strip()
    title = idea.get("title") or c.title
    data = {"epic": {"id": c.feature.epic, "title": title, "description": desc, "provider": "idea", "type": "Idea"},
            "stories": []}
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False)
        tmp = fh.name
    try:
        out = subprocess.run([sys.executable, str(STORIES_SCRIPT), "--ingest", tmp, "--json", "--workspace", str(c.ws)],
                             capture_output=True, text=True, timeout=60)
    finally:
        Path(tmp).unlink()
    if out.returncode != 0:
        raise t.UsageError("Could not write the change into requirement.md: %s" % (out.stderr.strip() or out.stdout.strip()))
    c.state["idea"] = dict(idea, text=base, title=title, changes=changes)
    c.save()
    events.log(c.feature, "intake", "The idea changed: %s" % text[:160], gate="scope", change=True, note=text)


def cmd_changed(args, c):
    """The story changed: compare requirement.md with what triage checked, and open the changed stories again.

    With --text on an idea: the user's words are the change. They go into requirement.md first."""
    if getattr(args, "text", None):
        if not is_idea(c):
            raise t.UsageError("%s comes from a tracker: the change belongs there. Sync it with the stories skill "
                               "(-rs), then --changed." % c.feature.name)
        change_idea(c, args.text.strip())
    _, _, hashes = t.requirement(c.fl)
    diff = t.tracker_changes(c.state, hashes)
    if not any(diff.values()):
        emit(args, {"changes": diff, "recheck": [], "scope_reopened": False},
             ["Changes:  none. The stories are the same as when triage checked them.",
              "Next:     %s" % next_step(c)])
        return 0
    closed = t.gate_closed(c.fl)
    recheck = t.apply_changes(c.state, diff, hashes)
    c.save()
    t.mark_changed(c.fl)
    reopened = closed and not t.gate_closed(c.fl)
    parts = ["%s %s" % (k, ", ".join(v)) for k, v in diff.items() if v]
    events.log(c.feature, "intake", "The stories changed in the tracker: %s" % "; ".join(parts),
               gate="scope", change=True, note="; ".join(parts))
    if reopened:
        events.log(c.feature, "scope", "The scope must be approved again: the stories changed")
    lines = ["Added:    %s" % ", ".join(diff["added"]) if diff["added"] else None,
             "Changed:  %s" % ", ".join(diff["changed"]) if diff["changed"] else None,
             "Removed:  %s (cut from the scope)" % ", ".join(diff["removed"]) if diff["removed"] else None,
             "Recheck:  %s" % (", ".join(recheck) or "nothing"),
             "Scope:    %s" % ("approved before: it must be approved again" if reopened else
                               "not approved yet" if c.fl.scope.is_file() else "not written yet"),
             "Next:     %s" % next_step(c)]
    emit(args, {"changes": diff, "recheck": recheck, "scope_reopened": reopened, "next": next_step(c)},
         [x for x in lines if x])
    return 0


def cmd_scope(args, c):
    if not c.fl.scope.is_file():
        t.recompute(c.state)
        if not c.state["ready"]:
            still = [s["id"] for s in c.state["stories"] if s.get("verdict") in t.OPEN]
            emit(args, {"scope": str(c.fl.scope), "created": False, "ready": False, "open": still},
                 ["Scope:    not started. Triage is not done: %s" % (", ".join(still) + " still clash or unclear"
                                                                      if still else "the stories are not checked yet"),
                  "Next:     %s" % next_step(c)])
            return 1
        t.start_scope(c.fl, c.feature, c.state)
        t.write_notes(c.fl, c.feature, c.state)
        events.log(c.feature, "scope", "Scope started")
        emit(args, {"scope": str(c.fl.scope), "created": True, "ready": False},
             ["Scope:    %s (started from the template)" % c.fl.scope,
              "Next:     a chopchop:groomer (mode scope) writes each part, then --scope again to check it"])
        return 1
    meta, body, errors, warnings = t.check_scope(c.fl, c.state)
    repos = {n: r.path for n, r in c.cfg.repos().items()} if c.cfg.repos_listed() else {}
    warnings = list(warnings) + plain.made_up_release_names(body, repos)
    body = t.drop_guides(body)
    h = t.body_hash(body)
    if t.changed_since(meta, body):
        meta["changed_since_approval"] = True
    meta.update(size=c.state.get("size"), has_states=c.state.get("has_states"), mode=c.state["mode"],
                updated=date.today().isoformat())
    c.fl.scope.write_text(render_front_matter(meta) + body, encoding="utf-8")
    done = []
    for f in c.state["feedback"]:
        if f.get("state") == "open" and f.get("hash_at") != h:
            f["state"], f["done"] = "done", t.now()
            done.append(f["id"])
    if done:
        c.save()
    ready = not errors
    if ready:
        events.log(c.feature, "scope", "Scope ready for approval" + (" (notes %s worked in)" % ", ".join(done)
                                                                       if done else ""))
    lines = ["Scope:    %s" % c.fl.scope]
    lines += ["Error:    %s" % e for e in errors]
    lines += ["Warning:  %s" % w for w in warnings]
    if done:
        lines.append("Notes:    %s worked in" % ", ".join(done))
    lines.append("Result:   %s" % ("ready for approval" if ready else "%d thing(s) block the approval" % len(errors)))
    if ready and meta.get("status") == "approved" and not meta.get("changed_since_approval"):
        lines.append("Next:     nothing. It is approved. The design comes next.")
    elif ready:
        lines.append("Next:     a person reads it and approves: --approve \"Name\"")
    else:
        lines.append("Next:     a chopchop:groomer (mode scope) fixes the errors, then --scope again")
    emit(args, {"feature": c.feature.name, "scope": str(c.fl.scope), "created": False, "ready": ready,
                "status": meta.get("status"), "errors": errors, "warnings": warnings, "notes_done": done,
                "changed_since_approval": bool(meta.get("changed_since_approval"))}, lines)
    return 0 if ready else 1


def cmd_approve(args, c):
    name = (args.approve or "").strip()
    if not name:
        raise t.UsageError("Who approves? --approve \"Name\"")
    if not c.fl.scope.is_file():
        raise t.UsageError("No scope.md yet. Run --scope first.")
    meta, body, errors, _ = t.check_scope(c.fl, c.state)
    if errors:
        raise t.UsageError("The scope is not ready for approval:\n  - " + "\n  - ".join(errors))
    open_notes = [f["id"] for f in c.state["feedback"] if f.get("state") == "open"]
    if open_notes:
        raise t.UsageError("Notes %s are not worked into the scope yet. Write it again, then --scope."
                           % ", ".join(open_notes))
    if meta.get("status") == "approved" or meta.get("changed_since_approval"):
        meta["version"] = int(meta.get("version") or 1) + (1 if meta.get("changed_since_approval") else 0)
    meta.update(status="approved", approved_by=name, approved_on=date.today().isoformat(),
                changed_since_approval=False, hash=t.words_hash(body), hash_of="words", size=c.state.get("size"),
                has_states=c.state.get("has_states"), notes=list(args.note or []))
    c.fl.scope.write_text(render_front_matter(meta) + body, encoding="utf-8")
    t.write_notes(c.fl, c.feature, c.state)
    events.log(c.feature, "approve", "Scope approved by %s" % name, by=name, gate="scope")
    emit(args, {"status": "approved", "by": name, "on": meta["approved_on"], "version": meta["version"],
                "size": c.state.get("size")},
         ["Scope:    approved by %s on %s (version %s)" % (name, meta["approved_on"], meta["version"]),
          "Next:     the design. /chopchop:factory %d goes on." % c.feature.number])
    return 0


def cmd_feedback(args, c):
    """Notes on the scope from a person. The scope is written again with them, and approved again."""
    text = (args.feedback or "").strip()
    if not text:
        raise t.UsageError("--feedback needs the notes, in the person's own words")
    if not c.fl.scope.is_file():
        raise t.UsageError("No scope.md yet. Notes come after --scope.")
    _, body = parse_front_matter(c.fl.scope.read_text(encoding="utf-8"))
    nid = "N%d" % (max([t._num(f.get("id")) for f in c.state["feedback"]] or [0]) + 1)
    item = {"id": nid, "text": text, "by": args.by or None, "on": t.now(), "state": "open",
            "hash_at": t.body_hash(t.drop_guides(t.fill_scope(body, c.state))), "done": None}
    closed = t.gate_closed(c.fl)
    c.state["feedback"].append(item)
    c.save()
    t.mark_changed(c.fl)
    reopened = closed and not t.gate_closed(c.fl)
    events.log(c.feature, "scope", "Notes on the scope (%s): %s" % (nid, text[:160]), by=args.by or None,
               gate="scope", change=True, note=text)
    emit(args, {"feedback": item, "scope_reopened": reopened, "next": next_step(c)},
         ["Notes:    %s saved" % nid,
          "Scope:    %s" % ("was approved: it must be approved again" if reopened else "not approved yet"),
          "Next:     %s" % next_step(c)])
    return 0


def cmd_status(args, c):
    t.recompute(c.state)
    cn = t.counts(c.state)
    meta = c.scope_meta()
    st = t.status(c.fl, c.state)
    data = {"feature": c.feature.name, "layout": 2, "mode": c.state["mode"], "status": st, "ready": c.state["ready"],
            "size": c.state.get("size"), "has_states": c.state.get("has_states"), "counts": cn,
            "rounds": c.state.get("rounds", 0), "scope": meta.get("status"), "approved_by": meta.get("approved_by"),
            "changed_since_approval": bool(meta.get("changed_since_approval"))}
    scope = "not written"
    if c.fl.scope.is_file():
        scope = "%s%s" % (meta.get("status") or "draft", " by %s on %s" % (meta["approved_by"], meta.get("approved_on"))
                          if meta.get("approved_by") else "")
        if meta.get("changed_since_approval"):
            scope += " · changed since the approval: approve it again"
    emit(args, data,
         ["Feature:  %s · %s mode" % (c.feature.name, c.state["mode"]),
          "Triage:   %s · %s" % (st, t.verdict_line(c.state)),
          "Ready:    %s" % ("yes" if c.state["ready"] else "no"),
          "Questions: %d in all · %d for the developer · %d for the BA · %d answered · %d assumed"
          % (cn["questions"], cn["dev"], cn["ba"], cn["answered"], cn["assumed"]),
          "Scope:    %s" % scope])
    return 0


def start_idea(feature, text, title):
    """A new v2 feature from an idea: open mode, the idea kept word for word."""
    c_state = t.load(feature.layout, "open")
    c_state["mode"] = "open"
    c_state["idea"] = {"text": text, "title": title}
    t.save(feature.layout, feature, c_state)
    events.log(feature, "intake", "Started from an idea: %s" % title)


def agree_rules(feature, rows, source):
    """Rules a person already agreed (a feature list, approved): each one is a story that fits, so triage
    is done for them. Nothing is guessed: the verdict says where the agreement came from."""
    c_state = t.load(feature.layout, "open")
    known = {s["id"]: s for s in c_state["stories"]}
    for r in rows:
        known[r["id"]] = {"id": r["id"], "verdict": "fits", "plain": "Agreed in %s: %s" % (source, r["title"]),
                          "repos": [], "touches": [], "evidence": [source], "reason": None, "added": False}
    c_state["stories"] = list(known.values())
    c_state["researched"] = c_state.get("researched") or t.now()
    if c_state.get("size") is None:
        c_state["size"], c_state["size_why"] = "small", "One item of %s." % source
    if c_state.get("has_states") is None:
        c_state["has_states"], c_state["has_states_why"] = False, "Not checked: agreed in %s." % source
    t.save(feature.layout, feature, c_state)
    events.log(feature, "scope", "%d rule(s) agreed in %s" % (len(rows), source))


def idea_of(feature):
    return t.load(feature.layout, "open").get("idea") or {}


def run(args, ws, feature, cfg):
    """Send one command for a v2 feature. Returns the exit code."""
    c = Ctx(ws, feature, cfg)
    if args.prepare:
        return cmd_prepare(args, c)
    if args.mode:
        return cmd_mode(args, c)
    if args.findings:
        return cmd_findings(args, c)
    if args.changed:
        return cmd_changed(args, c)
    if args.answers:
        return cmd_answers(args, c)
    if args.answer:
        return cmd_answer(args, c)
    if args.ask_ba:
        return cmd_ask_ba(args, c)
    if args.add_question:
        return cmd_add_question(args, c)
    if args.round:
        return cmd_round(args, c)
    if args.questions:
        return cmd_questions(args, c)
    if args.scope or args.brief:
        return cmd_scope(args, c)
    if args.approve is not None:
        return cmd_approve(args, c)
    if args.feedback is not None:
        return cmd_feedback(args, c)
    if args.status:
        return cmd_status(args, c)
    return cmd_prepare(args, c)
