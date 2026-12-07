"""Triage for new (v2) features: check every story against the code, ask what the code cannot
answer, and write scope.md for a person to approve. v1 features keep the old groom flow in
chopchop_groom.py, which calls into here only for v2 folders.

Each story gets one verdict:

  fits     the system can do it                   in the scope
  gap      work the story needs, nobody wrote it  added to the scope (GAP-1, GAP-2...)
  extra    not needed, or it exists already       cut, with the reason
  clash    it goes against how the system works   a question for the developer or the BA
  unclear  the code cannot answer it              a question for the developer or the BA

The ready rule: triage is done when no story is clash or unclear. An answer moves its story to
fits (or to extra, when the answer cuts it).

Files, from the layout module:
  work/triage/triage.json     the result as data (CONTRACTS.md 5.1), plus the working fields
  work/triage/reports/        one report per repo, from the groomer agents
  work/triage.md              the details: every story, its proof, every question and answer
  scope.md                    plain English, for a person to approve

Standard library only.
"""

import hashlib
import json
import re
import sys
from datetime import date, datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
_LIB = HERE.parents[1] / "tasks" / "scripts"
if str(_LIB) not in sys.path:
    sys.path.insert(0, str(_LIB))

from chopchoplib import events, layout, plain  # noqa: E402
from chopchoplib.features import parse_front_matter, render_front_matter  # noqa: E402
from chopchoplib.requirements import requirement_items  # noqa: E402

TEMPLATE = HERE.parent / "templates" / "scope.md"

VERDICTS = ["fits", "gap", "extra", "clash", "unclear"]
OPEN = ("clash", "unclear")
# When two repos report on one story, the first in this list wins.
WORST = ["clash", "unclear", "fits", "gap", "extra"]
ANSWER_VERDICTS = ("fits", "extra")
SIZES = ["small", "medium", "large"]
Q_STATES = ["open", "answered", "assumed", "to_ba"]
MAX_ROUNDS = 3
MAX_PER_ROUND = 4
MAX_OPTIONS = 3  # the chat adds "Not sure, ask the BA" as the fourth

VERDICT_TEXT = {"fits": "In", "gap": "Added", "extra": "Out", "clash": "Open, it clashes", "unclear": "Open, not clear"}

SCOPE_HEADINGS = ["Summary", "What you get", "What you see", "How to use it", "In scope", "Out of scope", "Rules",
                  "What we assumed", "Story by story", "Decisions"]
FIRST_PART = ["Summary", "What you get", "What you see", "How to use it"]
SCOPE_MUST_FILL = FIRST_PART + ["In scope", "Out of scope", "Rules"]
SCOPE_BLOCKS = ["assumed", "verdicts", "answers"]
SCOPE_BUDGET = 900

# Words a person who does not write code should not meet in the first part of the scope.
TECH_WORDS = ["api", "apis", "endpoint", "endpoints", "database", "databases", "schema", "sql", "json", "yaml",
              "xml", "http", "https", "payload", "migration", "migrations", "column", "columns", "null", "boolean",
              "enum", "backend", "frontend", "repo", "repos", "repository", "repositories", "microservice",
              "controller", "regex", "webhook", "webhooks", "dto", "uuid", "crud", "orm", "stack trace", "refactor"]
TECH_PATTERNS = [
    (re.compile(r"`[^`]+`"), "code in backticks"),
    (re.compile(r"(?<![\w/])[\w.-]+/[\w./-]*\.\w{1,5}\b"), "a file path"),
    (re.compile(r"\b\w+\.(?:java|js|ts|tsx|py|go|rb|cs|kt|sql|json|yaml|yml)\b"), "a file name"),
    (re.compile(r"\b[a-z]+[A-Z]\w*\b"), "a code name in camelCase"),
    (re.compile(r"\b[a-z]+_[a-z_]+\b"), "a code name in snake_case"),
    (re.compile(r"\b\w+\(\)"), "a function call"),
]


class UsageError(Exception):
    """A wrong command or a state that does not allow it: exit 2."""


class Inputs(Exception):
    """An input file is broken: exit 2."""


def now():
    return datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


def qkey(text):
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


def _num(sid):
    m = re.search(r"(\d+)$", sid or "")
    return int(m.group(1)) if m else 0


def _cell(value):
    return str(value if value not in (None, "") else "-").replace("|", "\\|").replace("\n", " ")


def first_sentence(text):
    text = " ".join(str(text or "").split())
    m = re.match(r"(.+?[.!?])(\s|$)", text)
    return m.group(1) if m else text


# --------------------------------------------------------------------------- the stories in requirement.md


def requirement(fl):
    """(story ids, epic id, {id: hash}). The hash covers the title, the text and the criteria of each story."""
    try:
        items = requirement_items(fl.requirement) if fl.requirement.is_file() else []
    except (OSError, ValueError):
        items = []
    texts, stories, epic = {}, [], None
    for it in items:
        sid = it["id"].split(".AC")[0] if it["kind"] == "ac" else it["id"]
        if it["kind"] == "story":
            stories.append(sid)
        elif it["kind"] == "epic":
            epic = sid
        texts.setdefault(sid, []).append("%s\n%s" % (it.get("title") or "", it.get("text") or ""))
    hashes = {k: hashlib.sha1("\n".join(v).encode("utf-8")).hexdigest()[:12] for k, v in texts.items()}
    return stories, epic, hashes


def known_ids(fl, feature):
    stories, epic, _ = requirement(fl)
    epic = epic or (str(feature.epic) if feature.epic else None)
    return stories + ([epic] if epic and epic not in stories else [])


# --------------------------------------------------------------------------- state


def new_state(mode):
    return {"version": 1, "updated": now(), "mode": mode, "size": None, "has_states": None, "ready": False,
            "stories": [], "questions": [], "open": {"clash": 0, "unclear": 0, "dev": 0, "ba": 0},
            "size_why": None, "has_states_why": None, "rounds": 0, "researched": None, "summary": [], "risks": [],
            "suggestions": [], "hashes": {}, "feedback": [], "idea": None}


def load(fl, default_mode="locked"):
    try:
        state = json.loads(fl.triage_json.read_text(encoding="utf-8"))
    except OSError:
        state = None
    except ValueError as e:
        raise Inputs("%s is not valid JSON: %s" % (fl.triage_json, e))
    if not isinstance(state, dict):
        state = new_state(default_mode)
    base = new_state(default_mode)
    for key, empty in base.items():
        if key not in state or (isinstance(empty, (list, dict)) and not isinstance(state[key], type(empty))):
            state[key] = empty
    return state


def recompute(state):
    stories = state["stories"]
    qs = state["questions"]
    state["open"] = {"clash": sum(1 for s in stories if s.get("verdict") == "clash"),
                     "unclear": sum(1 for s in stories if s.get("verdict") == "unclear"),
                     "dev": sum(1 for q in qs if q.get("state") == "open"),
                     "ba": sum(1 for q in qs if q.get("state") == "to_ba")}
    # a real choice still open (trial 2, row 6) waits for its answer, like a clash or an unclear story
    state["ready"] = bool(state.get("researched")) and bool(stories) and not any(
        s.get("verdict") in OPEN for s in stories) and not any(
        q.get("choice") and q.get("state") in ("open", "to_ba") for q in qs)
    state["updated"] = now()
    return state


def save(fl, feature, state):
    recompute(state)
    fl.triage_dir.mkdir(parents=True, exist_ok=True)
    tmp = fl.triage_json.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(fl.triage_json)
    write_notes(fl, feature, state)
    touch_scope(fl, state)


def story(state, sid):
    for s in state["stories"]:
        if s["id"] == sid:
            return s
    return None


def status(fl, state):
    if not state.get("researched"):
        return "researching"
    if any(s.get("recheck") for s in state["stories"]):
        return "rechecking"
    if state["open"]["dev"]:
        return "questions"
    if state["open"]["ba"]:
        return "waiting-ba"
    if not state["ready"]:
        return "questions"
    return "scoped" if fl.scope.is_file() else "ready"


def counts(state):
    qs = state["questions"]
    out = dict(state["open"])
    out.update(questions=len(qs), answered=sum(1 for q in qs if q.get("state") == "answered"),
               assumed=sum(1 for q in qs if q.get("state") == "assumed"),
               verdicts={v: sum(1 for s in state["stories"] if s.get("verdict") == v) for v in VERDICTS})
    return out


def verdict_line(state):
    c = counts(state)["verdicts"]
    words = {"fits": "fit", "gap": "added", "extra": "cut", "clash": "clash", "unclear": "unclear"}
    return ", ".join("%d %s" % (c[v], words[v]) for v in VERDICTS if c[v]) or "nothing checked"


# --------------------------------------------------------------------------- reading the checker reports


def read_reports(path):
    """A findings file (one report, or a list of them) or a folder of reports. Returns a list of dicts."""
    p = Path(path)
    files = sorted(p.glob("*.json")) if p.is_dir() else [p]
    if not files:
        raise Inputs("No reports (*.json) in %s." % p)
    out = []
    for f in files:
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            raise Inputs("Cannot read %s: %s" % (f, e))
        for i, d in enumerate(data if isinstance(data, list) else [data], 1):
            if not isinstance(d, dict):
                raise Inputs("%s: report %d must be a JSON object" % (f.name, i))
            out.append(d)
    return out


def merge_reports(reports, state):
    """One findings dict from the reports of several repos.

    A story two repos report on gets the worst verdict (clash, unclear, fits, gap, extra) and both
    lists. New gaps get ids GAP-n after the ones triage already has. A report names a new gap
    NEW-1, NEW-2 (or leaves the id out); its questions use the same local id."""
    existing = {s["id"] for s in state["stories"] if s.get("added")}
    n = max([_num(x) for x in existing] or [0])
    merged, order, questions = {}, [], []
    summary, risks, suggestions = [], [], []
    sizes, states, size_why, states_why = [], [], [], []
    gap_keys = {qkey(s.get("plain")): s["id"] for s in state["stories"] if s.get("added")}
    for r in reports:
        repo = str(r.get("repo") or "").strip() or None
        local = {}
        for s in r.get("stories") or []:
            if not isinstance(s, dict):
                continue
            s = dict(s)
            sid = str(s.get("id") or "").strip()
            if sid not in existing and (not sid or re.match(r"^(NEW|GAP)\b", sid, re.I)):
                key = qkey(s.get("plain"))
                if key and key in gap_keys:  # the same gap from another repo, or found again
                    new = gap_keys[key]
                else:
                    n += 1
                    new = "GAP-%d" % n
                    gap_keys[key] = new
                local[sid or "#%d" % id(s)] = new
                sid = new
            s["id"] = sid
            if repo:
                s["repos"] = list(s.get("repos") or []) + [repo]
            if sid in merged:
                merged[sid] = _join_story(merged[sid], s)
            else:
                merged[sid] = s
                order.append(sid)
        for q in r.get("questions") or []:
            if isinstance(q, dict):
                q = dict(q)
                if q.get("story") in local:
                    q["story"] = local[q["story"]]
                questions.append(q)
        summary += [x for x in r.get("summary") or [] if x]
        risks += [x for x in r.get("risks") or [] if x]
        suggestions += [x for x in r.get("suggestions") or [] if x]
        if r.get("size") is not None:
            sizes.append(str(r.get("size")).lower())
            if r.get("size_why"):
                size_why.append(str(r["size_why"]))
        if r.get("has_states") is not None:
            states.append(r.get("has_states"))
            if r.get("has_states_why"):
                states_why.append((bool(r.get("has_states") is True), str(r["has_states_why"])))
    out = {"stories": [merged[k] for k in order], "questions": questions, "summary": _unique(summary)[:3],
           "risks": _unique(risks), "suggestions": suggestions}
    if sizes:
        known = [s for s in sizes if s in SIZES]
        out["size"] = max(known, key=SIZES.index) if len(known) == len(sizes) else sizes[0]
        out["size_why"] = " ".join(_unique(size_why)) or None
    if states:
        bad = [x for x in states if not isinstance(x, bool)]
        out["has_states"] = bad[0] if bad else any(states)
        why = [w for v, w in states_why if v == out["has_states"]] or [w for _, w in states_why]
        out["has_states_why"] = " ".join(_unique(why)) or None
    return out


def _unique(items):
    seen, out = set(), []
    for x in items:
        k = qkey(x if isinstance(x, str) else json.dumps(x, sort_keys=True))
        if k not in seen:
            seen.add(k)
            out.append(x)
    return out


def _join_story(a, b):
    va, vb = str(a.get("verdict") or "").lower(), str(b.get("verdict") or "").lower()
    rank = {v: i for i, v in enumerate(WORST)}
    win = a if rank.get(va, 99) <= rank.get(vb, 99) else b
    out = dict(win)
    out["plain"] = " ".join(_unique([x for x in (a.get("plain"), b.get("plain")) if x]))
    for key in ("touches", "evidence", "repos"):
        out[key] = _unique(list(a.get(key) or []) + list(b.get(key) or []))
    if out.get("verdict") == "extra":
        out["reason"] = a.get("reason") or b.get("reason")
    return out


# --------------------------------------------------------------------------- checking the findings


def clean_options(raw, where, problems):
    """Options are short answers, or {"text", "verdict"} when picking it moves the story (fits or extra)."""
    if raw in (None, ""):
        return [], {}
    if not isinstance(raw, list) or len(raw) > MAX_OPTIONS:
        problems.append("%s: options must be a list of at most %d short answers (the chat adds \"Not sure, ask the "
                        "BA\")" % (where, MAX_OPTIONS))
        return [], {}
    texts, moves = [], {}
    for o in raw:
        if isinstance(o, dict):
            text = str(o.get("text") or "").strip()
            verdict = str(o.get("verdict") or "fits").lower()
            if verdict not in ANSWER_VERDICTS:
                problems.append("%s: an option's verdict must be fits or extra (got %s)" % (where, verdict))
                verdict = "fits"
            if text:
                texts.append(text)
                moves[text] = verdict
        elif str(o).strip():
            texts.append(str(o).strip())
    return texts, moves


def clean_question(raw, where, problems, decide=False):
    if not isinstance(raw, dict):
        problems.append("%s must be an object" % where)
        return None
    text = str(raw.get("text") or "").strip()
    if not text:
        problems.append("%s needs text: the question in one sentence" % where)
        return None
    if not text.endswith("?"):
        problems.append("%s must end with a question mark: %s" % (where, text[:60]))
    why = str(raw.get("why") or "").strip()
    if not why:
        problems.append("%s needs why: what in the code or the story makes this matter" % where)
    ask = str(raw.get("ask") or "dev").lower()
    if ask not in ("dev", "ba"):
        problems.append("%s: ask must be dev or ba (got %s)" % (where, ask))
        ask = "dev"
    options, moves = clean_options(raw.get("options"), where, problems)
    guess = str(raw.get("guess")).strip() if raw.get("guess") else None
    if decide and not guess:
        problems.append("%s needs guess: questions are set to decide, so the safest answer is taken and written "
                        "down as assumed" % where)
    for part in (text, why):
        if plain.DASHES.search(part):
            problems.append("%s has a long dash. Use a comma, a full stop or a colon." % where)
    story_id = str(raw.get("story") or "").strip() or None
    if not story_id:
        problems.append("%s needs story: the id of the clash or unclear story it comes from" % where)
    choice = bool(raw.get("choice"))
    if choice and len(options) < 2:
        problems.append("%s is a choice, so it needs at least two options: the ways to pick from" % where)
    return {"text": text, "why": why, "story": story_id, "ask": ask, "options": options, "moves": moves,
            "guess": guess, "blocking": True, "choice": choice}


def validate(findings, state, known, mode, decide=False):
    """Returns (problems, warnings, stories, questions). Problems block (exit 2)."""
    problems, warnings = [], []
    if not isinstance(findings, dict):
        return ["the findings must be a JSON object"], warnings, [], []
    stories, seen = [], set()
    for i, s in enumerate(findings.get("stories") or [], 1):
        where = "stories[%d]" % i
        if not isinstance(s, dict) or not s.get("id"):
            problems.append("%s needs an id" % where)
            continue
        sid = str(s["id"])
        where = "story %s" % sid
        added = bool(re.match(r"^GAP-\d+$", sid))
        verdict = str(s.get("verdict") or "").lower()
        if verdict not in VERDICTS:
            problems.append("%s: verdict must be one of %s (got %r)" % (where, ", ".join(VERDICTS), s.get("verdict")))
            continue
        if sid in seen:
            problems.append("%s is listed twice." % where)
        seen.add(sid)
        if not added and sid not in known:
            problems.append("%s is not in requirement.md (known: %s). Work nobody wrote down is a gap with id NEW-1, "
                            "NEW-2..." % (where, ", ".join(known) or "none"))
        if added and verdict != "gap":
            problems.append("%s is added by triage, so its verdict is gap (got %s)" % (where, verdict))
        if not added and verdict == "gap":
            problems.append("%s: gap is only for work nobody wrote down. Add it as a new story with id NEW-1, and "
                            "give %s its own verdict" % (where, sid))
        reason = str(s.get("reason") or "").strip() or None
        if verdict == "extra" and not reason:
            problems.append("%s is extra, so it needs reason: why it is not needed, or where it exists already" % where)
        if verdict == "extra" and mode == "locked" and not added:
            problems.append("%s: in locked mode the stories belong to the BA, so a checker cannot cut one. Make it "
                            "unclear, with a question for the BA and an option {\"text\": \"...\", \"verdict\": "
                            "\"extra\"} that cuts it" % where)
        text = str(s.get("plain") or "").strip()
        if not text:
            problems.append("%s needs plain: what the code says about it, in one to three short sentences" % where)
        for part in (text, reason or ""):
            if plain.DASHES.search(part):
                problems.append("%s has a long dash. Use a comma, a full stop or a colon." % where)
        evidence = [str(x) for x in s.get("evidence") or []]
        if verdict != "unclear" and not evidence:
            problems.append("%s is %s, so it needs evidence: repo/path:line for each claim about the code"
                            % (where, verdict))
        stories.append({"id": sid, "verdict": verdict, "plain": text,
                        "repos": _unique([str(x) for x in s.get("repos") or []]),
                        "touches": [str(x) for x in s.get("touches") or []], "evidence": evidence,
                        "reason": reason if verdict == "extra" else None, "added": added})
    after = {s["id"]: s for s in state["stories"]}
    after.update({s["id"]: s for s in stories})
    questions = []
    for i, q in enumerate(findings.get("questions") or [], 1):
        clean = clean_question(q, "questions[%d]" % i, problems, decide)
        if not clean:
            continue
        target = after.get(clean["story"]) if clean["story"] else None
        if clean["story"] and target is None:
            problems.append("questions[%d]: story %s is not a story of this triage" % (i, clean["story"]))
        elif target is not None and target["verdict"] not in OPEN and not clean["choice"]:
            problems.append("questions[%d]: story %s is %s. Questions come from clash and unclear stories, or are a "
                            "real choice between two valid ways (\"choice\": true)." % (i, clean["story"], target["verdict"]))
        questions.append(clean)
        for w in plain.lint_text(clean["text"])[1]:
            warnings.append("question %d: %s" % (i, w))
    asked = {q["story"] for q in questions} | {q.get("story") for q in state["questions"]
                                                if q.get("state") in ("open", "to_ba")}
    for s in stories:
        if s["verdict"] in OPEN and s["id"] not in asked:
            problems.append("story %s is %s but has no question. Every clash and unclear story needs one, with "
                            "answers to pick." % (s["id"], s["verdict"]))
    if not stories and not state["stories"]:
        problems.append("no stories: give every story a verdict")
    size = findings.get("size")
    if size is None and state.get("size") is None:
        problems.append("size is missing: small, medium or large, with size_why")
    elif size is not None and str(size).lower() not in SIZES:
        problems.append("size must be small, medium or large (got %r)" % size)
    elif size is not None and not str(findings.get("size_why") or "").strip():
        problems.append("size_why is missing: one line on why it is %s" % size)
    hs = findings.get("has_states")
    if hs is None and state.get("has_states") is None:
        problems.append("has_states is missing: true or false, with has_states_why")
    elif hs is not None and not isinstance(hs, bool):
        problems.append("has_states must be true or false (got %r)" % hs)
    elif hs is not None and not str(findings.get("has_states_why") or "").strip():
        problems.append("has_states_why is missing: one line on why")
    for key in ("suggestions", "risks", "summary"):
        if findings.get(key) is not None and not isinstance(findings.get(key), list):
            problems.append("%s must be a list" % key)
    missing = [k for k in known if k not in after]
    if missing:
        warnings.append("no verdict for %s. Every story should be checked against the code." % ", ".join(missing))
    return problems, warnings, stories, questions


def next_qid(state):
    return "Q%d" % (max([_num(q.get("id")) for q in state["questions"]] or [0]) + 1)


def add_question(state, q):
    """Add a question, or return the one already there with the same words."""
    key = qkey(q["text"])
    for old in state["questions"]:
        if qkey(old["text"]) == key:
            if old.get("state") in ("open", "to_ba"):
                for field in ("why", "story", "options", "moves", "guess"):
                    if q.get(field) not in (None, "", [], {}):
                        old[field] = q[field]
            return old, False
    new = {"id": next_qid(state), "story": q["story"], "text": q["text"], "why": q["why"], "ask": q["ask"],
           "options": q["options"], "blocking": True, "state": "to_ba" if q["ask"] == "ba" else "open",
           "answer": None, "by": None, "on": None, "guess": q.get("guess"), "moves": q.get("moves") or {},
           "moves_to": None, "choice": bool(q.get("choice"))}
    state["questions"].append(new)
    return new, True


def apply_findings(state, findings, stories, questions, hashes):
    """Merge checked stories (by id) and new questions into the state. Returns the number of new questions."""
    by_id = {s["id"]: i for i, s in enumerate(state["stories"])}
    for s in stories:
        s["recheck"] = False
        if s["id"] in by_id:
            state["stories"][by_id[s["id"]]] = s
        else:
            state["stories"].append(s)
            by_id[s["id"]] = len(state["stories"]) - 1
        if not s["added"] and s["id"] in hashes:
            state["hashes"][s["id"]] = hashes[s["id"]]
    for sid, h in hashes.items():  # stories with no verdict yet are not "changed" later
        state["hashes"].setdefault(sid, h)
    state["stories"].sort(key=lambda s: (s.get("added", False), _story_order(s, hashes)))
    added = 0
    for q in questions:
        _, new = add_question(state, q)
        added += 1 if new else 0
    for s in state["stories"]:
        settle(state, s["id"])
    for key in ("summary", "risks"):
        if findings.get(key):
            state[key] = [str(x).strip() for x in findings[key] if str(x).strip()]
    if findings.get("suggestions"):
        sug = []
        for s in findings["suggestions"]:
            if isinstance(s, dict) and s.get("text"):
                sug.append({"text": str(s["text"]).strip(), "why": str(s.get("why") or "").strip() or None,
                            "story": s.get("story") or None})
            elif isinstance(s, str) and s.strip():
                sug.append({"text": s.strip(), "why": None, "story": None})
        state["suggestions"] = sug
    if findings.get("size") is not None:
        state["size"] = str(findings["size"]).lower()
        state["size_why"] = str(findings.get("size_why") or "").strip() or None
    if findings.get("has_states") is not None:
        state["has_states"] = bool(findings["has_states"])
        state["has_states_why"] = str(findings.get("has_states_why") or "").strip() or None
    state["researched"] = now()
    return added


def _story_order(s, hashes):
    keys = list(hashes)
    return (keys.index(s["id"]) if s["id"] in keys else len(keys) + _num(s["id"]))


# --------------------------------------------------------------------------- answers move stories


def settle(state, sid):
    """Set a story's verdict from its questions. While one is open the story stays clash or unclear.
    When all are answered it moves: extra when an answer cuts it, else fits."""
    s = story(state, sid)
    if s is None:
        return
    base = s.get("was") or s["verdict"]
    if base not in OPEN:
        return
    qs = [q for q in state["questions"] if q.get("story") == sid]
    if not qs:
        return
    if any(q.get("state") in ("open", "to_ba") for q in qs):
        s["verdict"] = base
        s.pop("moved_by", None)
        return
    done = [q for q in qs if q.get("state") in ("answered", "assumed")]
    cut = [q for q in done if q.get("moves_to") == "extra"]
    s["was"] = base
    s["verdict"] = "extra" if cut else "fits"
    s["reason"] = cut[-1]["answer"] if cut else None
    s["moved_by"] = [q["id"] for q in done]


def find_question(state, qid):
    qid = str(qid).strip().upper()
    for q in state["questions"]:
        if q["id"].upper() == qid:
            return q
    raise UsageError("No question %s. Questions: %s" % (qid, ", ".join(q["id"] for q in state["questions"])
                                                        or "none yet"))


def answer(state, qid, text, by, assume=False, verdict=None):
    q = find_question(state, qid)
    text = (text or "").strip()
    if not text:
        raise UsageError("%s needs --text: the answer in the person's own words" % q["id"])
    if verdict is not None:
        verdict = str(verdict).lower()
        if verdict not in ANSWER_VERDICTS:
            raise UsageError("--verdict must be fits or extra (an answer keeps the story, or cuts it)")
    else:
        moves = {qkey(k): v for k, v in (q.get("moves") or {}).items()}
        verdict = moves.get(qkey(text), "fits")
    q.update(answer=text, by="chopchop" if assume else by, on=now(), state="assumed" if assume else "answered",
             moves_to=verdict)
    settle(state, q.get("story"))
    return q


def ask_ba(state, ids):
    moved = []
    for qid in ids:
        q = find_question(state, qid)
        if q.get("state") not in ("open", "to_ba"):
            raise UsageError("%s is already %s." % (q["id"], q.get("state")))
        q["ask"], q["state"] = "ba", "to_ba"
        moved.append(q["id"])
    return moved


def decide_all(state):
    """questions: decide. Nobody is asked: take each guess (the safest answer) as an assumption."""
    done = []
    for q in list(state["questions"]):
        if q.get("state") in ("open", "to_ba") and q.get("guess"):
            answer(state, q["id"], q["guess"], "chopchop", assume=True)
            done.append(q["id"])
    return done


# --------------------------------------------------------------------------- the story changed


def tracker_changes(state, hashes):
    """{"added", "changed", "removed"}: stories that differ from what triage checked."""
    old = state.get("hashes") or {}
    if not old:
        return {"added": [], "changed": [], "removed": []}
    return {"added": [s for s in hashes if s not in old],
            "changed": [s for s in hashes if s in old and old[s] != hashes[s]],
            "removed": [s for s in old if s not in hashes]}


def apply_changes(state, diff, hashes):
    """Open the changed stories again: they are unclear until the checkers read them again."""
    for sid in diff["added"] + diff["changed"]:
        s = story(state, sid)
        note = ("The story is new in the tracker. It is checked again." if sid in diff["added"]
                else "The story changed in the tracker. It is checked again.")
        fresh = {"id": sid, "verdict": "unclear", "plain": note, "repos": (s or {}).get("repos") or [],
                 "touches": [], "evidence": [], "reason": None, "added": False, "recheck": True}
        if s is None:
            state["stories"].append(fresh)
        else:
            s.clear()
            s.update(fresh)
    for sid in diff["removed"]:
        s = story(state, sid)
        if s is not None:
            s.update(verdict="extra", reason="It is no longer in the tracker.", removed=True, recheck=False)
            s.pop("was", None)
            s.pop("moved_by", None)
        state["questions"] = [q for q in state["questions"]
                              if not (q.get("story") == sid and q.get("state") in ("open", "to_ba"))]
    state["hashes"] = dict(hashes)
    return [s for s in diff["added"] + diff["changed"]]


# --------------------------------------------------------------------------- lesson candidates


def write_lesson(ws, feature, state, q, mode):
    """A person answered a triage question: keep it as a lesson candidate (CONTRACTS.md 5.5).
    Nothing is written when learning.lessons is off. Returns the file, or None."""
    if mode == "off" or q.get("state") != "answered":
        return None
    try:
        inbox = layout.workspace(ws).lessons_inbox
        inbox.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        n = 1
        while (inbox / ("%s-%03d-%d.json" % (stamp, feature.number, n))).exists():
            n += 1
        lid = "%s-%03d-%d" % (stamp, feature.number, n)
        s = story(state, q.get("story")) or {}
        repos = s.get("repos") or []
        who = {"dev": "the developer", "ba": "the BA"}.get(q.get("by"), q.get("by"))
        data = {"version": 1, "id": lid, "created": now(), "feature": feature.name, "signal": "answered_question",
                "source": {"kind": "question", "ref": "%s:%s" % (feature.name, q["id"]), "url": None,
                           "text": q["text"]},
                "proposal": {"lands_in": "notes/learned.md", "repo": repos[0] if len(repos) == 1 else None,
                             "for": None, "rule": None,
                             "text": "%s %s answered: %s" % (q["text"], (who or "A person").capitalize(),
                                                             q["answer"])},
                "state": "candidate", "why": None, "decided_by": None, "decided": None}
        path = inbox / ("%s.json" % lid)
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return path
    except OSError:
        return None


# --------------------------------------------------------------------------- work/triage.md


def ba_text(state, title):
    """The questions for the BA as plain text a person can paste into chat or mail."""
    qs = [q for q in state["questions"] if q.get("state") == "to_ba"]
    if not qs:
        return ""
    lines = ["Questions about: %s" % title, ""]
    for n, q in enumerate(qs, 1):
        head = "%d. %s" % (n, q["text"])
        if q.get("story"):
            head += " (%s)" % q["story"]
        lines.append(head)
        if q.get("why"):
            lines.append("   Why we ask: %s" % q["why"])
        if q.get("options"):
            lines.append("   Possible answers: %s" % " / ".join(q["options"]))
        lines.append("   Ref: %s" % q["id"])
    return "\n".join(lines)


def question_lines(q):
    lines = ["### %s %s" % (q["id"], q["text"]), ""]
    if q.get("story"):
        lines += ["_About %s_" % q["story"], ""]
    if q.get("why"):
        lines.append("Why it matters: %s" % q["why"])
    if q.get("options"):
        lines += ["", "Possible answers: %s" % " / ".join(q["options"])]
    if q.get("guess") and q.get("state") in ("open", "to_ba"):
        lines += ["", "Our guess: %s" % q["guess"]]
    if q.get("answer"):
        who = {"dev": "the developer", "ba": "the BA", "chopchop": "chopchop (an assumption)"}.get(q.get("by"),
                                                                                              q.get("by") or "")
        lines += ["", "**Answer:** %s" % q["answer"], "", "_By %s on %s._" % (who, (q.get("on") or "")[:10])]
    lines.append("")
    return lines


def write_notes(fl, feature, state):
    title = feature.meta.get("title") or feature.slug.replace("-", " ")
    recompute(state)
    c = counts(state)
    st = status(fl, state)
    meta = {"title": title, "mode": state["mode"], "status": st, "ready": state["ready"], "size": state.get("size"),
            "has_states": state.get("has_states"), "clash": c["clash"], "unclear": c["unclear"],
            "questions": c["questions"], "open_dev": c["dev"], "open_ba": c["ba"], "rounds": state.get("rounds", 0),
            "updated": now()}
    nxt = {"researching": "The agents read the code.", "rechecking": "The changed stories are checked again.",
           "questions": "Answer the questions below.", "waiting-ba": "Send the BA questions and paste the answers back.",
           "ready": "Write the scope.", "scoped": "The scope is written. See scope.md."}[st]
    points = [("What", state["summary"][0] if state["summary"] else title),
              ("Stories", "%d checked: %s." % (len(state["stories"]), verdict_line(state))),
              ("Ready", "yes, nothing is clash or unclear." if state["ready"] else
               "no, %d clash and %d unclear." % (c["clash"], c["unclear"])),
              ("Questions", "%d in all: %d wait for you, %d wait for the BA, %d answered, %d assumed."
               % (c["questions"], c["dev"], c["ba"], c["answered"], c["assumed"])),
              ("Next", nxt)]
    lines = ["# Triage · %s" % title, "", "_Written by chopchop. Do not edit. Answers go in through the groom script._",
             "", plain.summary_block(points)]
    lines += ["## Size", ""]
    if state.get("size"):
        lines.append("- **Size:** %s. %s" % (state["size"], state.get("size_why") or ""))
    if state.get("has_states") is not None:
        lines.append("- **States that move:** %s. %s" % ("yes" if state["has_states"] else "no",
                                                         state.get("has_states_why") or ""))
    if not state.get("size") and state.get("has_states") is None:
        lines.append("_Not checked yet._")
    lines.append("")
    lines += ["## Stories against the code", ""]
    if state["stories"]:
        lines += ["| Story | Verdict | Why | Repos |", "| --- | --- | --- | --- |"]
        for s in state["stories"]:
            lines.append("| %s | %s | %s | %s |" % (_cell(s["id"]), s["verdict"], _cell(why_line(s)),
                                                   _cell(", ".join(s.get("repos") or []))))
        lines.append("")
        for s in state["stories"]:
            lines += ["### %s · %s%s" % (s["id"], s["verdict"], " (added by triage)" if s.get("added") else ""), "",
                      s.get("plain") or "", ""]
            if s.get("reason"):
                lines += ["Reason: %s" % s["reason"], ""]
            if s.get("was"):
                lines += ["Was %s. Moved by %s." % (s["was"], ", ".join(s.get("moved_by") or [])), ""]
            if s.get("touches"):
                lines += ["Touches: %s" % "; ".join(s["touches"]), ""]
            if s.get("evidence"):
                lines += ["Proof: %s" % ", ".join("`%s`" % e for e in s["evidence"]), ""]
    else:
        lines += ["_Not checked yet._", ""]
    for head, st_ in (("Questions for you", "open"), ("Questions for the BA", "to_ba")):
        qs = [q for q in state["questions"] if q.get("state") == st_]
        lines += ["## %s" % head, ""]
        if st_ == "to_ba" and qs:
            lines += ["Send these to the BA. The groom script prints them ready to paste, and takes the answers back.", ""]
        for q in qs:
            lines += question_lines(q)
        if not qs:
            lines += ["_None open._", ""]
    done = [q for q in state["questions"] if q.get("state") in ("answered", "assumed")]
    lines += ["## Answered", ""]
    for q in done:
        lines += question_lines(q)
    if not done:
        lines += ["_Nothing yet._", ""]
    lines += ["## %s" % ("Ideas to raise with the BA" if state["mode"] == "locked" else "Suggestions"), ""]
    if state["suggestions"]:
        lines += ["- %s%s" % (s["text"], " Why: %s" % s["why"] if s.get("why") else "") for s in state["suggestions"]]
        lines.append("")
    else:
        lines += ["_None._", ""]
    lines += ["## Risks", ""]
    lines += (["- %s" % r for r in state["risks"]] + [""]) if state["risks"] else ["_None found._", ""]
    fl.triage_notes.parent.mkdir(parents=True, exist_ok=True)
    text = render_front_matter(meta) + "\n".join(lines).rstrip("\n") + "\n"
    old = fl.triage_notes.read_text(encoding="utf-8") if fl.triage_notes.is_file() else ""
    if re.sub(r"(?m)^updated: .*$", "", old) != re.sub(r"(?m)^updated: .*$", "", text):
        fl.triage_notes.write_text(text, encoding="utf-8")


def why_line(s):
    if s.get("verdict") == "extra" and s.get("reason"):
        return first_sentence(s["reason"])
    return first_sentence(s.get("plain"))


# --------------------------------------------------------------------------- scope.md


def block_re(name):
    return re.compile(r"(<!-- chopchop:%s -->)(.*?)(<!-- /chopchop:%s -->)" % (name, name), re.S)


def sections(body):
    heads = list(re.finditer(r"(?m)^## (.+?)\s*$", body))
    out = {}
    for i, m in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(body)
        out[m.group(1).strip()] = body[m.end():end].strip("\n")
    return out


def scope_blocks(state):
    assumed = [q for q in state["questions"] if q.get("state") == "assumed"]
    done = [q for q in state["questions"] if q.get("state") == "answered"]
    rows = ["| Story | Verdict | Why |", "| --- | --- | --- |"]
    for s in state["stories"]:
        why = why_line(s)
        if s.get("moved_by"):
            why += " Settled by %s." % ", ".join(s["moved_by"])
        if s.get("added"):
            why = "Added by triage. " + why
        rows.append("| %s | %s | %s |" % (_cell(s["id"]), VERDICT_TEXT.get(s["verdict"], s["verdict"]), _cell(why)))
    answers = ["| Question | Answer | Who |", "| --- | --- | --- |"] + [
        "| %s %s | %s | %s |" % (q["id"], _cell(q["text"]), _cell(q["answer"]),
                                {"dev": "developer", "ba": "BA"}.get(q.get("by"), _cell(q.get("by")))) for q in done]
    return {"assumed": "\n".join(["- %s %s We assume: %s" % (q["id"], q["text"], q["answer"]) for q in assumed]
                                 or ["Nothing. Every question was answered by a person." if state["questions"]
                                     else "Nothing."]),
            "verdicts": "\n".join(rows if state["stories"] else ["Not checked yet."]),
            "answers": "\n".join(answers if done else ["None."])}


def fill_scope(body, state):
    for name, content in scope_blocks(state).items():
        content = plain.DASHES.sub(",", content)  # a person's answer may hold a long dash: the scope never does
        pat = block_re(name)
        if pat.search(body):
            body = pat.sub(lambda m, c=content: m.group(1) + "\n" + c + "\n" + m.group(3), body, count=1)
    return body


def drop_guides(body):
    """Remove the template's hints once a section has words of its own. The chopchop marks stay."""
    secs = sections(body)

    def keep(m):
        if re.match(r"<!-- /?chopchop:", m.group(0)):
            return m.group(0)
        start = body.rfind("\n## ", 0, m.start())
        head = body[start + 4:body.find("\n", start + 1)].strip() if start >= 0 else None
        text = re.sub(r"(?s)<!--.*?-->", "", secs.get(head, "") if head else body[:m.start()]).strip()
        filled = bool(text) if head else bool(secs)
        return "" if filled else m.group(0)
    out = re.sub(r"(?s)<!--.*?-->[ \t]*\n?", keep, body)
    return re.sub(r"\n{3,}", "\n\n", out)


def body_hash(body):
    return hashlib.sha1(re.sub(r"\s+", " ", body).strip().encode("utf-8")).hexdigest()[:12]


def words_hash(body):
    """The hash an approval covers: the scope without its story-by-story verdict table and without the
    template hints. A re-check that only relabels stories never asks for a second yes. A change to
    the scope's words, a new answer or a new assumption does."""
    body = block_re("verdicts").sub(lambda m: m.group(1) + m.group(3), body)
    return body_hash(drop_guides(body))


def approval_hash(meta):
    """The function the stored approval hash was made with (older approvals hashed the whole body)."""
    return words_hash if meta.get("hash_of") == "words" else body_hash


def changed_since(meta, body):
    """True when an approved scope's words are not the ones that were approved."""
    return str(meta.get("status") or "") == "approved" and bool(meta.get("hash")) and \
        meta["hash"] != approval_hash(meta)(body)


def tech_words(text):
    """The technical words and code names in a piece of text a person reads."""
    text = re.sub(r"(?s)<!--.*?-->", " ", text)
    found = []
    for pat, what in TECH_PATTERNS:
        for m in pat.finditer(text):
            found.append("%s (%s)" % (m.group(0), what))
    low = text.lower()
    for w in TECH_WORDS:
        if re.search(r"(?<![\w-])%s(?![\w-])" % re.escape(w), low):
            found.append('"%s"' % w)
    return _unique(found)


def start_scope(fl, feature, state):
    title = feature.meta.get("title") or feature.slug.replace("-", " ")
    meta = {"title": title, "status": "draft", "size": state.get("size"), "has_states": state.get("has_states"),
            "mode": state["mode"], "version": 1, "created": date.today().isoformat(), "approved_by": None,
            "approved_on": None, "changed_since_approval": False, "hash": None}
    _, body = parse_front_matter(TEMPLATE.read_text(encoding="utf-8"))
    body = fill_scope(body.replace("{{title}}", title), state)
    fl.scope.parent.mkdir(parents=True, exist_ok=True)
    fl.scope.write_text(render_front_matter(meta) + body, encoding="utf-8")


def touch_scope(fl, state):
    """Refill the generated parts after the triage changed. Marks an approved scope as changed."""
    if not fl.scope.is_file():
        return
    meta, body = parse_front_matter(fl.scope.read_text(encoding="utf-8"))
    new = fill_scope(body, state)
    meta2 = dict(meta, size=state.get("size"), has_states=state.get("has_states"))
    if new == body and meta2 == meta:
        return
    if changed_since(meta, new):
        meta2["changed_since_approval"] = True
    fl.scope.write_text(render_front_matter(meta2) + new, encoding="utf-8")


def gate_closed(fl):
    """True when scope.md is approved and not changed since."""
    if not fl.scope.is_file():
        return False
    meta = parse_front_matter(fl.scope.read_text(encoding="utf-8"))[0]
    return str(meta.get("status") or "") == "approved" and not meta.get("changed_since_approval")


def mark_changed(fl):
    """The gate opens again: an approved scope is marked changed_since_approval."""
    if not gate_closed(fl):
        return False
    meta, body = parse_front_matter(fl.scope.read_text(encoding="utf-8"))
    meta["changed_since_approval"] = True
    fl.scope.write_text(render_front_matter(meta) + body, encoding="utf-8")
    return True


def check_scope(fl, state):
    """(meta, body, errors, warnings). Fills the generated blocks first."""
    meta, body = parse_front_matter(fl.scope.read_text(encoding="utf-8"))
    body = fill_scope(body, state)
    errors, warnings = plain.lint(body, need_summary=True, name="scope.md")
    secs = sections(body)
    missing = [h for h in SCOPE_HEADINGS if h not in secs]
    if missing:
        errors.append("scope.md is missing the heading(s): %s" % ", ".join("## " + h for h in missing))
    for h in SCOPE_MUST_FILL:
        text = re.sub(r"(?s)<!--.*?-->", "", secs.get(h, "")).strip()
        if h in secs and not text:
            errors.append('"## %s" is empty. Write it, or "None." when there is nothing to say.' % h)
    for name in SCOPE_BLOCKS:
        if not block_re(name).search(body):
            errors.append("the generated block chopchop:%s is missing. Put back:\n<!-- chopchop:%s -->\n"
                          "<!-- /chopchop:%s -->" % (name, name, name))
    first = "\n".join(secs.get(h, "") for h in FIRST_PART)
    # Trial 2, row 1: never a block. A word the requirement or the user's own notes use is allowed
    # ("database" for a database tool); what is left is a warning for the writer.
    said = " ".join([fl.requirement.read_text(encoding="utf-8") if fl.requirement.is_file() else ""] +
                    [str(f.get("text") or "") for f in state.get("feedback") or []] +
                    [str((state.get("idea") or {}).get("text") or "")]).lower()

    def theirs(hit):
        word = hit.split(" (")[0].strip('"').lower()
        return bool(word) and re.search(r"(?<![\w-])%s(?![\w-])" % re.escape(word), said) is not None

    tech = [w for w in tech_words(first) if not theirs(w)]
    if tech:
        warnings.append("the first part (Summary to How to use it) is for anyone: use everyday words where you "
                        "can: %s" % ", ".join(tech[:8]))
    ins, outs = secs.get("In scope", ""), secs.get("Out of scope", "")
    for s in state["stories"]:
        pat = r"(?<![\w-])%s(?!\d)" % re.escape(s["id"])
        if s["verdict"] in ("fits", "gap") and not re.search(pat, ins):
            errors.append("%s is %s, so it goes under In scope, with its id" % (s["id"], s["verdict"]))
        if s["verdict"] == "extra" and not re.search(pat, outs):
            errors.append("%s is extra, so it goes under Out of scope, with its id and the reason" % s["id"])
    still = [s["id"] for s in state["stories"] if s.get("verdict") in OPEN]
    if still:
        errors.append("triage is not done: %s still clash or unclear. Answer their questions first." % ", ".join(still))
    elif not state.get("researched"):
        errors.append("triage is not done: the stories are not checked against the code yet.")
    rules = re.sub(r"(?s)<!--.*?-->", "", secs.get("Rules", ""))
    if re.search(r"(?m)^\s*[-*\d]", rules) and not re.search(r"(?i)\bexample\b", rules):
        warnings.append("the Rules have no example. Give one per rule: \"For example: a refund asked 15 days after "
                        "delivery is refused.\"")
    n = plain.words(body)
    if n > SCOPE_BUDGET:
        warnings.append("%d words. Keep the scope under %d: detail belongs in the design and the spec."
                        % (n, SCOPE_BUDGET))
    return meta, body, errors, warnings
