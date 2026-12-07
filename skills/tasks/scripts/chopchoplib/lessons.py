"""Learning: what goes wrong in one run becomes a small, checked lesson for the next.

  _chopchop/lessons/inbox/<YYYYMMDD-HHMMSS>-<NNN>-<n>.json   one lesson, from candidate to taken or dropped
  _chopchop/lessons/log.md                                  every yes and no, with the why, newest first
  _chopchop/rules/learned.yaml                              rules that were taken (repo, for, rule, from)
  _chopchop/notes/learned.md, notes/<repo>.md               notes that were taken
  <feature>/work/numbers.json                               the feature's numbers, for the trend

A lesson moves: candidate (a run wrote it) -> proposed (the retro agent checked it) -> taken or
dropped (a person said yes or no, or auto mode took it). See CONTRACTS.md 5.5 and 5.7.

Other code calls write_candidate(). Nothing is written when learning.lessons is off.
Standard library only.
"""

import json
import re
from datetime import datetime
from pathlib import Path

from . import events, layout

try:  # the config is optional here: without it lessons default to "ask"
    from . import config as configlib
except ImportError:  # pragma: no cover
    configlib = None

VERSION = 1
SIGNALS = ("review_fix", "decline_accepted", "ci_after_local", "repeat_finding", "gate_change",
           "answered_question",
           "stale_rule")  # stale_rule: G's own, a learned rule put up for removal
STATES = ("candidate", "proposed", "taken", "dropped")
RULES = "rules/learned.yaml"
LEARNED = "notes/learned.md"
SUGGEST = ("config", "team_docs")  # never written, only shown to the user
REPO_NOTES_RE = re.compile(r"^notes/([A-Za-z0-9._-]+)\.md$")
ID_RE = re.compile(r"^\d{8}-\d{6}-\d{3,}-\d+$")

# Words that make a lesson too vague to act on. A lesson says exactly what to check.
VAGUE = re.compile(r"\b(write better|better code|good code|clean code|best practices?|be (more )?careful|"
                   r"pay (more )?attention|code quality|improve the code|think harder|take care)\b", re.I)
MAX_RULE = 200  # letters in one rule
MAX_TEXT = 400  # letters in one note

STALE_WINDOW = 10  # features with review reports that a learned rule must match in
STALE_DECLINED = 2  # declined findings that put a rule up for removal

LEARNED_HEAD = ("# rules/learned.yaml: rules chopchop learned from past work. You said yes to each one.\n"
                "# Change or delete any of them. Each one says where it came from.\n\nrules:\n")
NOTES_HEAD = ("# Learned\n\nFacts chopchop learned from answers, reviews and gates. You said yes to each one.\n"
              "Change or delete any line.\n\n")
LOG_HEAD = "# Lessons log\n\nEvery lesson taken or dropped, and why. Newest first.\n\n"


class LessonError(Exception):
    pass


def now():
    return datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


def _ws(ws):
    return layout.workspace(ws)


# --------------------------------------------------------------------------- the mode


def mode(ws, cfg=None):
    """ask, auto or off. With no config, or a config that cannot be read, "ask"."""
    if cfg is not None:
        return cfg.lessons()
    if configlib is None:
        return "ask"
    try:
        return configlib.load(_ws(ws).root, strict=False).lessons()
    except Exception:  # noqa: BLE001  a broken or missing config never stops a run
        return "ask"


def enabled(ws, cfg=None):
    return mode(ws, cfg) != "off"


# --------------------------------------------------------------------------- features


def _feature_dir(ws, feature):
    """The folder of a feature given as a Feature, FeatureLayout, Path, folder name or number."""
    if feature is None:
        return None
    if hasattr(feature, "folder"):
        return Path(feature.folder)
    if hasattr(feature, "path"):
        return Path(feature.path)
    p = Path(str(feature))
    if p.is_dir():
        return p
    name = str(feature)
    for d in _ws(ws).feature_dirs():
        if d.name == name or (name.isdigit() and int(d.name[:3]) == int(name)):
            return d
    return None


def _feature_name(ws, feature):
    d = _feature_dir(ws, feature)
    if d is not None:
        return d.name
    return str(feature) if feature else None


def _feature_number(name):
    m = layout.FOLDER_RE.match(name or "")
    return m.group(1)[:3] if m else "000"


def _log_event(ws, feature, text, **extra):
    d = _feature_dir(ws, feature)
    if d is not None and d.is_dir():
        events.log(d, "lesson", text, **extra)


# --------------------------------------------------------------------------- inbox files


def _new_id(inbox, number, stamp):
    prefix = "%s-%s" % (stamp, number)
    n = 1
    while (inbox / ("%s-%d.json" % (prefix, n))).exists():
        n += 1
    return "%s-%d" % (prefix, n)


def _write(path, item):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(item, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def path_of(ws, lid):
    return _ws(ws).lessons_inbox / ("%s.json" % lid)


def save(ws, item):
    clean = {k: v for k, v in item.items() if not k.startswith("_")}
    _write(path_of(ws, clean["id"]), clean)
    return clean


def read_inbox(ws, feature=None, state=None):
    """Every lesson file, oldest first. feature: only this feature's (a name or folder).
    state: one state or a list of states. A broken file is skipped."""
    inbox = _ws(ws).lessons_inbox
    if not inbox.is_dir():
        return []
    want_feature = _feature_name(ws, feature) if feature is not None else None
    states = (state,) if isinstance(state, str) else tuple(state or ())
    out = []
    for p in sorted(inbox.glob("*.json")):
        try:
            item = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(item, dict) or not item.get("id"):
            continue
        if want_feature is not None and item.get("feature") != want_feature:
            continue
        if states and item.get("state") not in states:
            continue
        out.append(item)
    return out


def find(ws, ref):
    """One lesson by its id, or by a unique end of its id (like 001-1)."""
    ref = str(ref or "").strip()
    if not ref:
        raise LessonError("Give a lesson id.")
    exact = path_of(ws, ref)
    if exact.is_file():
        return json.loads(exact.read_text(encoding="utf-8"))
    hits = [i for i in read_inbox(ws) if i["id"].endswith(ref)]
    if len(hits) == 1:
        return hits[0]
    if not hits:
        raise LessonError("No lesson %s. Open ones: %s" % (
            ref, ", ".join(i["id"] for i in read_inbox(ws, state="proposed")) or "none"))
    raise LessonError("%s matches %d lessons: %s. Give more of the id." % (
        ref, len(hits), ", ".join(i["id"] for i in hits)))


def open_proposals(ws, feature=None):
    """Proposals that wait for a yes or a no. The stage reader (CONTRACTS 6.3) asks this."""
    return read_inbox(ws, feature=feature, state="proposed")


# --------------------------------------------------------------------------- write a candidate


def check_candidate(item):
    """Problems with the shape of a candidate (CONTRACTS 5.5), one string each."""
    errs = []
    if item.get("signal") not in SIGNALS:
        errs.append("signal is %r. Use one of: %s." % (item.get("signal"), ", ".join(SIGNALS)))
    src = item.get("source")
    if not isinstance(src, dict) or not src.get("kind"):
        errs.append("source needs a kind, like comment, finding, check, gate or question.")
    prop = item.get("proposal")
    if not isinstance(prop, dict):
        errs.append("proposal must be a map with lands_in.")
    elif not _lands_ok(prop.get("lands_in")):
        errs.append("proposal.lands_in is %r. Use %s, %s, notes/<repo>.md, config or team_docs."
                    % (prop.get("lands_in"), RULES, LEARNED))
    if item.get("state") not in STATES:
        errs.append("state is %r. Use one of: %s." % (item.get("state"), ", ".join(STATES)))
    return errs


def _lands_ok(where):
    where = str(where or "")
    return where in (RULES, LEARNED) + SUGGEST or _repo_of(where) is not None


def _repo_of(where):
    """The repo of notes/<repo>.md, or None for any other place (learned.md and the map are not repos)."""
    m = REPO_NOTES_RE.match(str(where or ""))
    return m.group(1) if m and m.group(1) not in ("learned", "system-map") else None


def write_candidate(ws, feature, signal, source, proposal, cfg=None, when=None):
    """Write one lesson candidate to lessons/inbox/. Returns the item, or None when lessons are off.

    feature: a Feature, FeatureLayout, folder or folder name (None for a lesson with no feature).
    source: {"kind", "ref", "url", "text"}. proposal: {"lands_in", "repo", "for", "rule", "text"}.
    A bad shape raises LessonError."""
    if not enabled(ws, cfg):
        return None
    w = _ws(ws)
    name = _feature_name(ws, feature)
    stamp = datetime.strptime(when, "%Y-%m-%dT%H:%M:%S") if when else datetime.now()
    created = stamp.strftime("%Y-%m-%dT%H:%M:%S")
    src = {"kind": None, "ref": None, "url": None, "text": None}
    src.update(source or {})
    prop = {"lands_in": None, "repo": None, "for": None, "rule": None, "text": None}
    prop.update(proposal or {})
    w.lessons_inbox.mkdir(parents=True, exist_ok=True)
    item = {"version": VERSION, "id": _new_id(w.lessons_inbox, _feature_number(name), stamp.strftime("%Y%m%d-%H%M%S")),
            "created": created, "feature": name, "signal": signal, "source": src, "proposal": prop,
            "state": "candidate", "why": None, "decided_by": None, "decided": None}
    errs = check_candidate(item)
    if errs:
        raise LessonError("Lesson candidate refused:\n  - " + "\n  - ".join(errs))
    save(ws, item)
    _log_event(ws, feature, "Lesson candidate %s (%s): %s" % (item["id"], signal, _one_line(prop)), lesson=item["id"])
    return item


def _one_line(prop):
    text = prop.get("rule") or prop.get("text") or ""
    where = prop.get("lands_in") or "?"
    if prop.get("for"):
        where += " for %s" % prop["for"]
    if prop.get("remove"):
        return "remove %s from %s: %s" % (prop.get("rule_id"), where, text)
    return "%s -> %s" % (text, where)


# --------------------------------------------------------------------------- the retro


RETRO_DIR = "retro"
PACK = "pack.md"
PROPOSALS = "proposals.json"


def retro_dir(ws, feature):
    d = _feature_dir(ws, feature)
    if d is None:
        raise LessonError("No feature %s." % feature)
    return layout.feature(d).work / RETRO_DIR


def learned_rules(ws):
    """The rules in rules/learned.yaml, each with its id (learned:R<n>). [] when there is none."""
    path = _ws(ws).rules_learned
    if not path.is_file():
        return []
    data = _parse_yaml(path.read_text(encoding="utf-8"))
    rules = (data or {}).get("rules") if isinstance(data, dict) else None
    out = []
    for n, r in enumerate(rules or [], 1):
        if not isinstance(r, dict):
            continue
        rid = str(r.get("id") or "R%d" % n)
        out.append({"id": "learned:%s" % rid, "local_id": rid, "repo": r.get("repo"), "for": r.get("for"),
                    "rule": r.get("rule"), "from": r.get("from"), "level": r.get("level")})
    return out


def _parse_yaml(text):
    if configlib is not None:
        return configlib.parse_yaml(text)
    raise LessonError("The config module is missing. It reads learned.yaml.")  # pragma: no cover


def retro_pack(ws, feature, cfg=None):
    """Write the retro pack of one feature. Returns {"pack", "proposals", "candidates"}.

    The pack lists every candidate of the feature with its source, the repos, the rules already
    learned, the proposals that already wait (to drop duplicates), and the rules for a good
    proposal. One retro agent reads it. Proposed lessons are not decided again."""
    d = _feature_dir(ws, feature)
    if d is None:
        raise LessonError("No feature %s." % feature)
    w = _ws(ws)
    items = read_inbox(ws, feature=d.name, state="candidate")
    waiting = read_inbox(ws, state="proposed")
    out = retro_dir(ws, d)
    out.mkdir(parents=True, exist_ok=True)
    repos = {}
    if cfg is not None:
        try:
            repos = {n: str(r.path) for n, r in cfg.repos().items()}
        except Exception:  # noqa: BLE001
            repos = {}
    lines = ["# Retro pack: %s" % d.name, "",
             "You are the retro agent. Turn the lesson candidates below into proposals.", "",
             "- Feature folder: `%s`" % d,
             "- Write your answer to: `%s`" % (out / PROPOSALS),
             "- Notes folder (read only): `%s`" % w.notes_dir,
             "- Learned rules (read only): `%s`" % w.rules_learned, ""]
    lines += ["## Repos", ""]
    lines += ["- `%s`: `%s`" % (n, p) for n, p in repos.items()] or ["- (not listed: use the paths in the sources)"]
    lines += ["", "## Rules already learned", ""]
    known = learned_rules(ws)
    lines += ["- %s (%s, `%s`): %s" % (r["id"], r.get("repo") or "all repos", r.get("for"), r.get("rule")) for r in known] \
        or ["- none"]
    lines += ["", "## Proposals that already wait for a yes", ""]
    lines += ["- %s: %s" % (i["id"], _one_line(i.get("proposal") or {})) for i in waiting] or ["- none"]
    lines += ["", "## Candidates (%d)" % len(items), ""]
    for i in items:
        src, prop = i.get("source") or {}, i.get("proposal") or {}
        lines += ["### %s" % i["id"], "",
                  "- signal: `%s`, state: `%s`" % (i.get("signal"), i.get("state")),
                  "- source: %s `%s`%s" % (src.get("kind"), src.get("ref"), " (%s)" % src["url"] if src.get("url") else ""),
                  "- source text: %s" % _quote(src.get("text")),
                  "- draft: lands in `%s`%s%s" % (prop.get("lands_in"), ", repo `%s`" % prop["repo"] if prop.get("repo") else "",
                                                  ", for `%s`" % prop["for"] if prop.get("for") else ""),
                  "- draft rule or text: %s" % _quote(prop.get("rule") or prop.get("text")), ""]
    lines += ["## What to write", "",
              "`%s`:" % PROPOSALS, "", "```json", json.dumps(PROPOSALS_EXAMPLE, indent=2), "```", "",
              "- Every candidate id appears once: in one proposal's `candidates`, or in `dropped` with a why",
              "  (a duplicate of a learned rule or of a waiting proposal is dropped, naming it).",
              "- One proposal is one small, exact lesson. A rule is one sentence about the files in `for`.",
              "- `lands_in`: `%s` (needs `for` and `rule`), `%s` or `notes/<repo>.md` (needs `text`)," % (RULES, LEARNED),
              "  `config` or `team_docs` (needs `text`: chopchop only shows it, it never edits them).",
              "- `evidence`: where you checked it in the code, `repo/path:line`. Needed for rules and repo notes.",
              "- Never a vague lesson like \"write better code\" or \"be careful\". Say what to check.", ""]
    pack = out / PACK
    pack.write_text("\n".join(lines), encoding="utf-8")
    _log_event(ws, d, "Retro pack written: %d lesson candidate(s)." % len(items))
    return {"pack": str(pack), "proposals": str(out / PROPOSALS), "candidates": [i["id"] for i in items]}


PROPOSALS_EXAMPLE = {
    "version": 1,
    "proposals": [{"candidates": ["20261203-120500-001-1", "20261203-121000-001-2"],
                   "lands_in": RULES, "repo": "payments-api", "for": "src/**/refund/**",
                   "rule": "A refund reason is checked for empty text.", "text": None,
                   "evidence": ["payments-api/src/refund/RefundService.java:42"],
                   "why": "Two review comments asked for the same check."}],
    "dropped": [{"candidate": "20261203-122000-001-3", "why": "Already a rule: learned:R2."}]}


def _quote(text):
    text = " ".join(str(text or "").split())
    return "\"%s\"" % (text[:300] + ("..." if len(text) > 300 else "")) if text else "(none)"


def check_proposal(p):
    """Problems with one proposal of the retro agent, one string each."""
    errs = []
    where = p.get("lands_in")
    if not _lands_ok(where):
        return ["lands_in is %r. Use %s, %s, notes/<repo>.md, config or team_docs." % (where, RULES, LEARNED)]
    rule, text = (p.get("rule") or "").strip(), (p.get("text") or "").strip()
    if where == RULES:
        if not (p.get("for") or "").strip():
            errs.append("a rule needs `for`: the files it is about, as a glob like src/**/refund/**.")
        if not rule:
            errs.append("a rule needs `rule`: one sentence.")
        if text:
            errs.append("a rule has no `text`. Put it all in `rule`.")
        if "\n" in rule or len(re.findall(r"[.!?](\s|$)", rule)) > 1:
            errs.append("`rule` is one sentence. Make one proposal per rule.")
        if len(rule) > MAX_RULE:
            errs.append("`rule` is %d letters. Keep it under %d." % (len(rule), MAX_RULE))
    else:
        if not text:
            errs.append("%s needs `text`." % where)
        if "\n\n" in text:
            errs.append("`text` is one short paragraph.")
        if len(text) > MAX_TEXT:
            errs.append("`text` is %d letters. Keep it under %d." % (len(text), MAX_TEXT))
    if VAGUE.search(rule + " " + text):
        errs.append("too vague (%r). Say exactly what to check, in which files." % VAGUE.search(rule + " " + text).group(0))
    needs_evidence = where == RULES or _repo_of(where) is not None
    ev = p.get("evidence")
    if ev is not None and not (isinstance(ev, list) and all(isinstance(e, str) and e.strip() for e in ev)):
        errs.append("`evidence` is a list of `repo/path:line`.")
    elif needs_evidence and not ev:
        errs.append("`evidence` is needed: where you checked it in the code, as `repo/path:line`.")
    return errs


def check_retro(ws, feature, data):
    """Check the retro agent's answer against the open candidates of the feature. Returns errors."""
    if not isinstance(data, dict) or not isinstance(data.get("proposals"), list):
        return ["The file must be a map with a `proposals` list (and a `dropped` list)."]
    name = _feature_name(ws, feature)
    open_ids = {i["id"] for i in read_inbox(ws, feature=name, state="candidate")}
    errs, seen = [], {}
    for n, p in enumerate(data["proposals"], 1):
        if not isinstance(p, dict):
            errs.append("proposal %d: must be a map." % n)
            continue
        ids = p.get("candidates")
        if not isinstance(ids, list) or not ids:
            errs.append("proposal %d: `candidates` lists the candidate ids it comes from (its source)." % n)
            ids = []
        for e in check_proposal(p):
            errs.append("proposal %d: %s" % (n, e))
        for cid in ids:
            seen.setdefault(cid, []).append("proposal %d" % n)
    for n, d in enumerate(data.get("dropped") or [], 1):
        if not isinstance(d, dict) or not d.get("candidate") or not (d.get("why") or "").strip():
            errs.append("dropped %d: needs `candidate` and `why`." % n)
            continue
        seen.setdefault(d["candidate"], []).append("dropped %d" % n)
    for cid, where in sorted(seen.items()):
        if cid not in open_ids:
            errs.append("%s is not an open candidate of %s." % (cid, name))
        if len(where) > 1:
            errs.append("%s is used more than once: %s." % (cid, ", ".join(where)))
    for cid in sorted(open_ids - set(seen)):
        errs.append("%s is missing. Put it in a proposal or in `dropped` with a why." % cid)
    return errs


def apply_retro(ws, feature, data, cfg=None, by="retro"):
    """Check the retro answer, then mark the lessons. Returns {"proposed": [...], "dropped": [...],
    "taken": [...]} (taken only in auto mode). A bad shape raises LessonError and changes nothing."""
    errs = check_retro(ws, feature, data)
    if errs:
        raise LessonError("The retro answer is refused. Fix it and run again:\n  - " + "\n  - ".join(errs))
    name = _feature_name(ws, feature)
    t = now()
    proposed, dropped = [], []
    for p in data["proposals"]:
        ids = p["candidates"]
        head = find(ws, ids[0])
        sources = [head.get("source")]
        for cid in ids[1:]:
            other = find(ws, cid)
            sources.append(other.get("source"))
            other.update(state="dropped", why="Same lesson as %s." % head["id"], decided_by=by, decided=t)
            save(ws, other)
            log_decision(ws, other, "dropped", other["why"], by)
            dropped.append(other)
        prop = {k: p.get(k) for k in ("lands_in", "repo", "for", "rule", "text")}
        if _repo_of(prop["lands_in"]) and not prop.get("repo"):
            prop["repo"] = _repo_of(prop["lands_in"])
        for k in ("remove", "rule_id"):
            if (head.get("proposal") or {}).get(k):
                prop[k] = head["proposal"][k]
        prop["evidence"] = p.get("evidence") or []
        head.update(proposal=prop, state="proposed", merged=ids[1:], sources=sources,
                    retro={"why": p.get("why"), "on": t})
        save(ws, head)
        proposed.append(head)
    for d in data.get("dropped") or []:
        item = find(ws, d["candidate"])
        item.update(state="dropped", why=d["why"].strip(), decided_by=by, decided=t)
        save(ws, item)
        log_decision(ws, item, "dropped", item["why"], by)
        dropped.append(item)
    _log_event(ws, name, "Retro: %d proposal(s), %d dropped." % (len(proposed), len(dropped)))
    taken = []
    if mode(ws, cfg) == "auto":
        for p in proposed:
            taken.append(take(ws, p["id"], by="auto", why="learning.lessons is auto.", cfg=cfg))
    return {"proposed": proposed, "dropped": dropped, "taken": taken}


# --------------------------------------------------------------------------- deciding


def _from_text(item):
    src = item.get("source") or {}
    bits = [item.get("feature") or "no feature", (item.get("signal") or "").replace("_", " ")]
    if src.get("ref"):
        bits.append("%s %s" % (src.get("kind") or "source", src["ref"]))
    # a lesson the retro made from several candidates names every source, not only the first one
    for other in (item.get("sources") or [])[1:]:
        if isinstance(other, dict) and other.get("ref"):
            bits.append("also %s %s" % (other.get("kind") or "source", other["ref"]))
    bits.append((item.get("created") or now())[:10])
    return ", ".join(b for b in bits if b)


def take(ws, ref, by=None, why=None, cfg=None):
    """Say yes to a proposal: write it where it lands and log it.

    Returns {"id", "lands_in", "written" (a path or None), "rule_id", "suggestion" (text or None)}.
    config and team_docs lessons are never written: they come back as a suggestion."""
    item = find(ws, ref)
    if item.get("state") != "proposed":
        raise LessonError("%s is %s. Only a proposed lesson can be taken. Run the retro first."
                          % (item["id"], item.get("state")))
    prop = item.get("proposal") or {}
    errs = check_proposal(prop) if not prop.get("remove") else []
    if errs:
        raise LessonError("%s cannot be taken:\n  - %s" % (item["id"], "\n  - ".join(errs)))
    where = prop["lands_in"]
    out = {"id": item["id"], "lands_in": where, "written": None, "rule_id": None, "suggestion": None}
    if prop.get("remove"):
        out["written"], out["rule_id"] = str(_remove_rule(ws, prop.get("rule_id"))), prop.get("rule_id")
    elif where == RULES:
        rid = _add_rule(ws, prop, _from_text(item))
        out["written"], out["rule_id"] = str(_ws(ws).rules_learned), "learned:%s" % rid
    elif where == LEARNED:
        out["written"] = str(_add_note(_ws(ws).learned_notes, prop["text"], _from_text(item), NOTES_HEAD))
    elif where in SUGGEST:
        out["suggestion"] = prop.get("text")
    else:
        repo = _repo_of(where)
        out["written"] = str(_add_note(_ws(ws).repo_notes(repo), prop["text"], _from_text(item), None))
    item.update(state="taken", why=(why or "").strip() or None, decided_by=by, decided=now(),
                written={"file": out["written"], "rule_id": out["rule_id"]})
    save(ws, item)
    log_decision(ws, item, "taken", item["why"], by, out)
    _log_event(ws, item.get("feature"), "Lesson %s taken: %s" % (item["id"], _one_line(prop)), lesson=item["id"])
    return out


def drop(ws, ref, why, by=None):
    """Say no to a proposal (or a candidate). The why is needed and goes in the log."""
    why = (why or "").strip()
    if not why:
        raise LessonError("Say why it is dropped: --why \"...\".")
    item = find(ws, ref)
    if item.get("state") in ("taken", "dropped"):
        raise LessonError("%s is already %s." % (item["id"], item["state"]))
    item.update(state="dropped", why=why, decided_by=by, decided=now())
    save(ws, item)
    log_decision(ws, item, "dropped", why, by)
    _log_event(ws, item.get("feature"), "Lesson %s dropped: %s" % (item["id"], why), lesson=item["id"])
    return item


# --------------------------------------------------------------------------- where lessons land


def _yaml_str(text):
    return json.dumps(str(text), ensure_ascii=False)


def _next_rule_id(ws, rules):
    """One more than any id in the file or ever written by a lesson, so a removed rule's id
    (and the findings that name it) is never given to a new rule."""
    ids = [r["local_id"] for r in rules]
    ids += [str((i.get("written") or {}).get("rule_id") or "").replace("learned:", "") for i in read_inbox(ws, state="taken")]
    nums = [int(x[1:]) for x in ids if re.match(r"^R\d+$", x)]
    return "R%d" % ((max(nums) if nums else 0) + 1)


def _add_rule(ws, prop, origin):
    """Append one rule to rules/learned.yaml. Each new rule gets a fixed id, so removing an
    older rule never moves the ids of the others. Returns the id (R<n>)."""
    path = _ws(ws).rules_learned
    rid = _next_rule_id(ws, learned_rules(ws))
    lines = ["  - id: %s" % rid]
    if prop.get("repo"):
        lines.append("    repo: %s" % _yaml_str(prop["repo"]))
    lines += ["    for: %s" % _yaml_str(prop["for"]), "    rule: %s" % _yaml_str(prop["rule"].strip()),
              "    from: %s" % _yaml_str(origin)]
    if path.is_file():
        text = path.read_text(encoding="utf-8")
        if not re.search(r"(?m)^rules:", text):
            text = text.rstrip("\n") + "\n\nrules:\n"
        text = re.sub(r"(?m)^rules:\s*\[\]\s*$", "rules:", text)
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        text = LEARNED_HEAD
    if not text.endswith("\n"):
        text += "\n"
    path.write_text(text + "\n".join(lines) + "\n", encoding="utf-8")
    return rid


def _remove_rule(ws, rule_id):
    """Take one rule out of rules/learned.yaml. The header comment stays; the rules are written again."""
    path = _ws(ws).rules_learned
    rules = learned_rules(ws)
    keep = [r for r in rules if r["id"] != rule_id]
    if len(keep) == len(rules):
        raise LessonError("%s is not in %s any more." % (rule_id, path))
    text = path.read_text(encoding="utf-8")
    head = "" if text.startswith("rules:") else text.split("\nrules:", 1)[0]
    body = ["rules:"] if keep else ["rules: []"]
    for r in keep:
        body.append("  - id: %s" % r["local_id"])
        for k in ("repo", "for", "rule", "level", "from"):
            if r.get(k):
                body.append("    %s: %s" % (k, _yaml_str(r[k])))
    path.write_text((head.rstrip("\n") + "\n\n" if head.strip() else "") + "\n".join(body) + "\n", encoding="utf-8")
    return path


def _add_note(path, text, origin, head):
    """Add one line to a notes file. A repo's notes get a `## Learned` part at the end."""
    line = "- %s (from: %s)" % (" ".join(text.split()), origin)
    path.parent.mkdir(parents=True, exist_ok=True)
    if head is not None:
        current = path.read_text(encoding="utf-8") if path.is_file() else head
        path.write_text(current.rstrip("\n") + "\n" + line + "\n", encoding="utf-8")
        return path
    lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
    try:
        start = next(i for i, l in enumerate(lines) if l.strip().lower() == "## learned")
    except StopIteration:
        while lines and not lines[-1].strip():
            lines.pop()
        lines += ([""] if lines else []) + ["## Learned", "", "Lessons you said yes to.", "", line]
    else:
        end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
        while end > start + 1 and not lines[end - 1].strip():
            end -= 1
        lines.insert(end, line)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


# --------------------------------------------------------------------------- the log


def log_decision(ws, item, verdict, why, by, out=None):
    """Add one line on top of lessons/log.md (newest first)."""
    path = _ws(ws).lessons_log
    path.parent.mkdir(parents=True, exist_ok=True)
    prop = item.get("proposal") or {}
    where = prop.get("lands_in") or "?"
    if out and out.get("rule_id"):
        where += " (%s)" % out["rule_id"]
    if out and out.get("suggestion") is not None:
        where += " (shown as a suggestion, not written)"
    stamp = now().replace("T", " ")[:16]
    line = "- %s · %s · `%s` · %s · by %s · why: %s · %s · from %s" % (
        stamp, verdict, item["id"], where, by or "someone", (why or "no reason given").strip(),
        _quote(prop.get("rule") or prop.get("text")), _from_text(item))
    text = path.read_text(encoding="utf-8") if path.is_file() else LOG_HEAD
    if text.startswith(LOG_HEAD):
        text = LOG_HEAD + line + "\n" + text[len(LOG_HEAD):]
    else:
        text = LOG_HEAD + line + "\n" + text
    path.write_text(text, encoding="utf-8")
    return line


def read_log(ws, limit=50):
    """The newest lines of the log, newest first, as text."""
    path = _ws(ws).lessons_log
    if not path.is_file():
        return []
    return [l[2:] for l in path.read_text(encoding="utf-8").splitlines() if l.startswith("- ")][:limit]


# --------------------------------------------------------------------------- forgetting


def _reports(fl):
    d = fl.reviews_dir
    if not d.is_dir():
        return []
    out = []
    for p in sorted(d.glob("*.json")):
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict):
            out.append(data)
    return out


def _origin_number(ws, rule):
    """The feature number a learned rule came from, from the lesson that wrote it. None if unknown."""
    for i in read_inbox(ws, state="taken"):
        w = i.get("written") or {}
        if w.get("rule_id") == rule["id"] and i.get("feature"):
            m = layout.FOLDER_RE.match(i["feature"])
            if m:
                return int(m.group(1))
    m = layout.FOLDER_RE.match(str(rule.get("from") or "").split(",")[0].strip())
    return int(m.group(1)) if m else None


def stale_rules(ws, window=STALE_WINDOW):
    """Learned rules that should go: no file matched in the last `window` features with review
    reports, or at least STALE_DECLINED declined (parked) findings and fewer fixed ones.
    Returns [{"rule", "why"}]. Nothing is written."""
    w = _ws(ws)
    rules = learned_rules(ws)
    if not rules:
        return []
    with_reports = []
    for d in w.feature_dirs():
        reps = _reports(layout.feature(d))
        if reps:
            with_reports.append((int(layout.FOLDER_RE.match(d.name).group(1)), reps))
    last = with_reports[-window:]
    matched, declined, fixed = set(), {}, {}
    for _, reps in with_reports:
        for rep in reps:
            for f in rep.get("findings") or []:
                rid = f.get("rule")
                if not str(rid or "").startswith("learned:"):
                    continue
                if f.get("state") == "parked" or f.get("group") == "park":
                    declined[rid] = declined.get(rid, 0) + 1
                elif f.get("state") == "fixed":
                    fixed[rid] = fixed.get(rid, 0) + 1
    for _, reps in last:
        for rep in reps:
            for r in rep.get("rules") or []:
                if str(r.get("id", "")).startswith("learned:") and r.get("files"):
                    matched.add(r["id"])
    out = []
    for rule in rules:
        rid = rule["id"]
        if declined.get(rid, 0) >= STALE_DECLINED and declined[rid] > fixed.get(rid, 0):
            out.append({"rule": rule, "why": "%d of its findings were declined (parked), %d fixed."
                        % (declined[rid], fixed.get(rid, 0))})
            continue
        if len(last) < window:
            continue
        origin = _origin_number(ws, rule)
        if origin is not None and origin >= last[0][0]:
            continue  # the rule is younger than the window
        if rid not in matched:
            out.append({"rule": rule, "why": "It matched no file in the last %d features." % window})
    return out


def propose_stale(ws, cfg=None, window=STALE_WINDOW):
    """Put each stale learned rule up for removal, as a proposal. A rule that already has an open
    removal proposal is skipped. Returns the new proposals. Nothing happens when lessons are off."""
    if not enabled(ws, cfg):
        return []
    have = {(i.get("proposal") or {}).get("rule_id") for i in read_inbox(ws, state=("candidate", "proposed"))
            if (i.get("proposal") or {}).get("remove")}
    made = []
    for s in stale_rules(ws, window):
        rule = s["rule"]
        if rule["id"] in have:
            continue
        item = write_candidate(ws, None, "stale_rule",
                               {"kind": "rule", "ref": rule["id"], "url": None, "text": s["why"]},
                               {"lands_in": RULES, "repo": rule.get("repo"), "for": rule.get("for"),
                                "rule": rule.get("rule"), "text": None, "remove": True, "rule_id": rule["id"]},
                               cfg=cfg)
        item.update(state="proposed", retro={"why": s["why"], "on": now()})
        save(ws, item)
        made.append(item)
    if made and mode(ws, cfg) == "auto":
        for item in made:
            take(ws, item["id"], by="auto", why="learning.lessons is auto. " + item["retro"]["why"], cfg=cfg)
    return made


# --------------------------------------------------------------------------- numbers


def _read_json(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _ts(text):
    try:
        return datetime.strptime(str(text)[:19], "%Y-%m-%dT%H:%M:%S")
    except (TypeError, ValueError):
        return None


GATE_OF = {"brief": "scope", "scope": "scope", "groom": "scope", "design": "design", "spec": "spec"}
CHANGE_RE = re.compile(r"asked for changes|changes needed|changes-needed|change asked at the|notes on the scope", re.I)


def numbers(ws, feature):
    """The numbers of one feature (CONTRACTS 5.7). A source that is missing gives null, never an error.

    started: the first event. ready: the first event that says the PRs are ready (or merged), else
    land.json's time when its state is ready or merged. questions_asked: the triage questions.
    review_comments: land.json comments; real = verdict fix or part. fix_rounds: per task, review
    rounds after the first (review reports, else auto.json). ci_failed_after_local: land.json checks
    that failed. gate_changes: events that asked for changes at a gate."""
    d = _feature_dir(ws, feature)
    if d is None:
        raise LessonError("No feature %s." % feature)
    fl = layout.feature(d)
    evs = events.read(d, limit=100000)
    land = _read_json(fl.land_json)
    auto = _read_json(fl.auto)
    triage = _read_json(fl.triage_json)
    reports = _reports(fl)

    started = evs[0]["ts"] if evs else (auto or {}).get("started")
    ready = None
    for e in evs:
        if e.get("kind") in ("land", "merge", "done") and (e.get("state") in ("ready", "merged") or e.get("kind") == "merge"):
            ready = e["ts"]
            break
    if ready is None and land and land.get("state") in ("ready", "merged"):
        ready = land.get("updated")
    hours = None
    if _ts(started) and _ts(ready):
        hours = round((_ts(ready) - _ts(started)).total_seconds() / 3600.0, 1)

    questions = None
    if triage and isinstance(triage.get("questions"), list):
        questions = len(triage["questions"])

    comments = None
    if land is not None:
        cs = [c for c in land.get("comments") or [] if isinstance(c, dict)]
        prs = len([p for p in land.get("prs") or [] if isinstance(p, dict)])
        real = len([c for c in cs if c.get("verdict") in ("fix", "part")])
        comments = {"total": len(cs), "real": real, "prs": prs,
                    "per_pr": round(len(cs) / float(prs), 2) if prs else None}

    rounds = {}
    for rep in reports:
        if rep.get("task") and isinstance(rep.get("rounds"), int):
            rounds[str(rep["task"]).upper()] = max(0, rep["rounds"] - 1)
    for tid, t in ((auto or {}).get("tasks") or {}).items():
        if tid.upper() not in rounds and isinstance(t, dict) and isinstance(t.get("round"), int) and t["round"] > 0:
            rounds[tid.upper()] = max(0, t["round"] - 1)
    fix_rounds = None
    if rounds:
        total = sum(rounds.values())
        fix_rounds = {"tasks": len(rounds), "total": total, "per_task": round(total / float(len(rounds)), 2)}

    ci = None
    if land is not None:
        ci = 0
        for p in land.get("prs") or []:
            for c in (p or {}).get("checks") or []:
                if isinstance(c, dict) and c.get("state") != "flaky" and (
                        c.get("state") == "fail" or (c.get("tries") or 0) > 0 or (c.get("fails") or 0) > 0):
                    ci += 1

    gates = None
    if evs:
        gates = {"scope": 0, "design": 0, "spec": 0}
        seen = set()
        for e in evs:
            if e.get("kind") == "approve" or not (e.get("change") or CHANGE_RE.search(e.get("text") or "")):
                continue
            gate = GATE_OF.get(e.get("gate") or e.get("kind"))
            # one note is logged by the factory and by the document's skill: count it once
            note = re.sub(r"\s+", " ", str(e.get("note") or re.split(r": ", e.get("text") or "", 1)[-1])).strip().lower()
            if gate and (gate, note) not in seen:
                seen.add((gate, note))
                gates[gate] += 1

    return {"version": VERSION, "feature": d.name, "updated": now(), "started": started, "ready": ready,
            "hours_to_ready": hours, "questions_asked": questions, "review_comments": comments,
            "fix_rounds": fix_rounds, "ci_failed_after_local": ci, "gate_changes": gates}


def write_numbers(ws, feature):
    """Compute the numbers and write them to work/numbers.json. Returns the numbers."""
    data = numbers(ws, feature)
    d = _feature_dir(ws, feature)
    _write(layout.feature(d).numbers, data)
    _log_event(ws, d, "Numbers: %s." % _numbers_line(data))
    return data


def _numbers_line(n):
    bits = []
    if n.get("hours_to_ready") is not None:
        bits.append("%s h to ready" % n["hours_to_ready"])
    rc = n.get("review_comments")
    if rc:
        bits.append("%d review comments, %d real" % (rc["total"], rc["real"]))
    fr = n.get("fix_rounds")
    if fr:
        bits.append("%s fix rounds per task" % fr["per_task"])
    if n.get("ci_failed_after_local") is not None:
        bits.append("%d CI failures after local checks" % n["ci_failed_after_local"])
    if n.get("questions_asked") is not None:
        bits.append("%d questions" % n["questions_asked"])
    return ", ".join(bits) or "no sources yet"


def trend(ws):
    """The numbers of every feature, oldest first, for the dashboard. A feature with a numbers.json
    gives that file; others are computed and not written. Plus the average of each number over the
    features that have it: {"features": [...], "average": {...}}."""
    rows = []
    for d in _ws(ws).feature_dirs():
        data = _read_json(layout.feature(d).numbers)
        if data is None:
            try:
                data = numbers(ws, d)
            except Exception:  # noqa: BLE001  one broken feature never breaks the trend
                continue
        rows.append(data)

    def avg(values):
        values = [v for v in values if isinstance(v, (int, float))]
        return round(sum(values) / float(len(values)), 2) if values else None

    average = {
        "hours_to_ready": avg([r.get("hours_to_ready") for r in rows]),
        "questions_asked": avg([r.get("questions_asked") for r in rows]),
        "review_comments_per_pr": avg([(r.get("review_comments") or {}).get("per_pr") for r in rows]),
        "real_comment_share": avg([(r["review_comments"]["real"] / float(r["review_comments"]["total"]))
                                   for r in rows if (r.get("review_comments") or {}).get("total")]),
        "fix_rounds_per_task": avg([(r.get("fix_rounds") or {}).get("per_task") for r in rows]),
        "ci_failed_after_local": avg([r.get("ci_failed_after_local") for r in rows]),
    }
    return {"features": rows, "average": average}
