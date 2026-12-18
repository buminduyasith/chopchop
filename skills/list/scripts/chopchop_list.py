#!/usr/bin/env python3
"""List: one message about an existing project, turned into features one at a time.

Usage
  chopchop_list.py --new "message" [--name SLUG]      a draft list in _chopchop/lists/NNN-slug/
  chopchop_list.py --save [LIST]                       check list.md in plain words and save its items
  chopchop_list.py --approve [LIST] --by "Name"         a person's yes: lock the list, make the features
  chopchop_list.py --next [LIST]                       the one next move
  chopchop_list.py --reviewed N --by NAME < reply       the reviewer's findings for item N
  chopchop_list.py --answer N --text "..."             a person's answer to an [ask] finding
  chopchop_list.py --accept N --by "Name"              a person's yes to build item N as it is, open findings and all
  chopchop_list.py --drop N                            a person leaves a blocked or failed item out
  chopchop_list.py --skip N                            save a stopped build on its build branch, skip it
  chopchop_list.py --status [LIST]                     where every item stands

LIST is a list number (1 or 001) or its slug. Left out: the open list, else the newest one.
N is always the ITEM number in the list (the first column of --status), never the feature number.
Exit 0: go on. 1: blocked, or waits for a person. 2: usage error.
Needs the tasks, groom, design, spec, auto and code skills next to it. Standard library only. Python 3.8+.
"""

import argparse
import importlib
import json
import re
import sys
import tempfile
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILLS = HERE.parents[1]
TASKS = SKILLS / "tasks"
if not (TASKS / "scripts" / "chopchoplib" / "stage.py").is_file():
    sys.exit("Error: list needs the tasks skill next to it (%s not found)." % TASKS)
sys.path.insert(0, str(TASKS / "scripts"))
sys.path.insert(0, str(HERE))

from chopchoplib import events, features, layout, lists, plain  # noqa: E402
from chopchoplib import config as configlib  # noqa: E402
from chopchoplib.config import ConfigError, find_workspace  # noqa: E402
from chopchoplib.features import FeatureError, parse_front_matter, render_front_matter  # noqa: E402

from listlib import (GROOM, UsageError, can_accept, emit, find_list, line, list_paths, run_script,  # noqa: E402
                     sync_hand_builds)

PARTS = ["What you get", "What you see", "How to use it"]
ITEM_RE = re.compile(r"(?m)^## Feature (\d+): (.+?)\s*$")
PART_RE = re.compile(r"^\*\*(What you get|What you see|How to use it|Needs):\*\*\s*(.*?)\s*$")
EXT = "py|js|jsx|ts|tsx|json|md|yaml|yml|sql|html|css|java|kt|go|rb|php|sh|csv|txt|xml"
TECH = [
    ("code word", re.compile(r"`[^`\n]*`?")),                                  # a code fence or code word
    ("file name", re.compile(r"\b[\w-]+\.(?:%s)\b" % EXT, re.I)),             # refunds.csv, search.py
    ("path", re.compile(r"(?:^|\s)\.?/[\w.-]")),                              # /search, ./app (and/or, 24/7 pass)
    ("tech word", re.compile(r"\b(?:API|APIs|endpoint|endpoints|database|schema|JSON|SQL|HTTP|backend|frontend|"
                             r"repo|repos|migration|regex|SDK|webhook)\b", re.I)),   # whole words only
]
TITLE_MAX = 60
ACTIONS = ["new", "save", "approve", "next", "reviewed", "answer", "accept", "drop", "skip", "status"]
# liststeps.py is P4, listreview.py is P11, listskip.py is P10
LATER = {"next": "liststeps", "drop": "liststeps", "reviewed": "listreview", "answer": "listreview",
         "accept": "listreview", "skip": "listskip"}


# --------------------------------------------------------------------------- list.md


def blank_comments(text):
    """HTML comments are guides for the writer. Blank them but keep the line count."""
    return re.sub(r"(?s)<!--.*?-->", lambda m: "\n" * m.group(0).count("\n"), text)


def parse_items(text):
    """Items from list.md. Each '## Feature N: Name' starts one; the bold label lines fill its parts.
    'Needs: none.' gives [], 'Needs: 1, 2.' gives [1, 2]. Other lines are kept in more and go to the brief."""
    text = blank_comments(text)
    heads = list(ITEM_RE.finditer(text))
    items = []
    for i, m in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
        it = {"n": int(m.group(1)), "title": m.group(2).strip(), "parts": {}, "needs": [], "more": []}
        for raw in text[m.end():end].split("\n"):
            p = PART_RE.match(raw.strip())
            if p and p.group(1) == "Needs":
                it["needs"] = [int(x) for x in re.findall(r"\d+", p.group(2))]
            elif p:
                it["parts"][p.group(1)] = p.group(2)
            elif raw.strip():
                it["more"].append(raw.strip())
        items.append(it)
    return items


def check_words(text):
    """(items, errors, warnings) for list.md. The brief's plain words check first, then the list's own."""
    errors, warnings = plain.lint(text, need_summary=True, name="list.md")
    items = parse_items(text)
    if not items:
        errors.append('list.md has no feature. Write each one as "## Feature 1: Name".')
    seen = set()
    for it in items:
        if it["n"] in seen:
            errors.append("feature %d is there twice" % it["n"])
        seen.add(it["n"])
    for n in range(1, max(seen or {0}) + 1):
        if n not in seen:
            errors.append("feature %d is missing. Number the features 1, 2, 3 with no gap." % n)
    numbers = [it["n"] for it in items]
    if not [e for e in errors if "is there twice" in e or "is missing" in e] and numbers != sorted(numbers):
        errors.append("the features are not in order. Write them as 1, 2, 3.")
    for it in items:
        if len(it["title"]) > TITLE_MAX:
            errors.append('feature %d "%s" has a title over %d characters. Say it shorter.' % (it["n"], it["title"], TITLE_MAX))
        for part in PARTS:
            if part not in it["parts"]:
                errors.append('feature %d "%s" has no "**%s:**" line' % (it["n"], it["title"], part))
            elif not it["parts"][part]:
                errors.append('feature %d "%s" has an empty "**%s:**" line' % (it["n"], it["title"], part))
        for need in it["needs"]:
            if need >= it["n"]:
                errors.append("feature %d needs %d, which is not earlier in the list" % (it["n"], need))
            elif need < 1 or need not in seen:
                errors.append("feature %d needs %d, which is not in the list" % (it["n"], need))
    for i, raw in enumerate(blank_comments(plain.strip_front_matter(text)).split("\n"), 1):
        for kind, pat in TECH:
            m = pat.search(raw)
            if m:
                errors.append('line %d: "%s" is a %s. Say what the user sees instead.' % (i, m.group(0).strip(), kind))
                break
    return items, errors, warnings


def build_items(items):
    """The list.json items (C-1) from the parsed ones. Two titles with the same slug get -2, -3."""
    out, used = [], set()
    for it in items:
        slug = features.slugify(it["title"]) or "feature-%d" % it["n"]
        k = 2
        base = slug
        while slug in used:
            slug = "%s-%d" % (base, k)
            k += 1
        used.add(slug)
        out.append({"n": it["n"], "title": it["title"], "slug": slug, "needs": list(it["needs"]), "feature": None,
                    "step": "queued", "tries": 0, "round": 0, "review_tries": 0, "result": None, "reason": None})
    return out


def store(fl, text, items):
    """Save the items and a copy of list.md in versions/. The same words again add no copy."""
    saved = int(fl.state.get("saved") or 0)
    paths = list_paths(fl)
    last = paths.version(saved)
    if not (saved and last.is_file() and last.read_text(encoding="utf-8") == text):
        saved += 1
        paths.versions.mkdir(parents=True, exist_ok=True)
        paths.version(saved).write_text(text, encoding="utf-8")
    fl.state["saved"] = saved
    fl.state["items"] = build_items(items)
    fl.save()


def read_words(fl):
    if not fl.words.is_file():
        raise UsageError("No list.md yet in lists/%s. The writer writes it first." % fl.folder.name)
    return fl.words.read_text(encoding="utf-8")


def approved_words(fl):
    """The words a person approved: the copy saved at the lock, never a list.md edited since."""
    last = list_paths(fl).version(int(fl.state.get("saved") or 0))
    if last.is_file():
        return last.read_text(encoding="utf-8")
    return read_words(fl)


def list_title(fl, text):
    """The title in the first line of the list, else the start of the message."""
    m = re.search(r"(?m)^# (?:Feature list\s*[\u00b7:|-]\s*)?(.+?)\s*$", text)
    if m:
        return m.group(1)
    words = clean_message(fl.state.get("message")).split()
    return " ".join(words[:8]) or fl.slug


PLACEHOLDER_WORDS = {"tbd": "to be decided", "todo": "to do", "xxx": "", "lorem ipsum": "sample text",
                     "{{": "{ {", "<fill": "< fill"}


def clean_message(message):
    """The person's message, safe for the brief check: long dashes become commas, placeholder words plain words."""
    text = str(message or "").strip()
    text = re.sub(r"\s*[\u2013\u2014]\s*", ", ", text)
    text = plain.PLACEHOLDER.sub(lambda m: PLACEHOLDER_WORDS.get(m.group(0).lower(), ""), text)
    return re.sub(r"[ \t]{2,}", " ", text).strip(" ,")


# --------------------------------------------------------------------------- --new


def cmd_new(args, ws):
    configlib.load(ws)                                                 # no chopchop.yaml: "Run init first"
    message = (args.new or "").strip()
    if len(message.split()) < 2:
        raise UsageError('Say what you want in a few words, for example: --new "add a refund reason to the order page"')
    try:
        fl = lists.create(ws, message, args.name)
    except lists.ListError as e:
        raise UsageError(str(e))
    events.log(fl.folder, "list", "List %03d started: %s" % (fl.number, message[:80]))
    emit(args, fl.state, [line("List", "%s (new, draft)" % fl.folder.name), line("Next", "--next")])
    return 0


# --------------------------------------------------------------------------- --save


def cmd_save(args, ws):
    fl = find_list(ws, args.save)
    if fl.locked:
        raise UsageError("The list is approved and locked. A change needs a new list.")
    if not fl.words.is_file():
        msg = "No list.md yet in lists/%s. The writer writes it first." % fl.folder.name
        emit(args, {"saved": False, "errors": [msg]}, [line("Error", msg)])
        return 1
    text = fl.words.read_text(encoding="utf-8")
    items, errors, warnings = check_words(text)
    if errors:
        emit(args, {"saved": False, "errors": errors, "warnings": warnings},
             [line("Error", e) for e in errors] + [line("Warning", w) for w in warnings]
             + [line("Next", "the writer fixes list.md, then --save again")])
        return 1
    store(fl, text, items)
    events.log(fl.folder, "list", "List %03d saved: %d features." % (fl.number, len(items)))
    shown = ", ".join("%d %s%s" % (it["n"], it["title"], " (needs %s)" % ", ".join(str(x) for x in it["needs"])
                                   if it["needs"] else "") for it in items)
    emit(args, {"saved": True, "features": len(items), "warnings": warnings},
         ["Saved:    %d feature%s: %s" % (len(items), "" if len(items) == 1 else "s", shown)]
         + [line("Warning", w) for w in warnings])
    return 0


# --------------------------------------------------------------------------- --approve


def cmd_approve(args, ws):
    name = (args.by or "").strip()
    if not name:
        raise UsageError('Who approves? Add --by "Name". A person decides, never chopchop.')
    configlib.load(ws)
    fl = find_list(ws, args.approve)
    text = approved_words(fl) if fl.locked else read_words(fl)       # a locked list uses the approved copy
    items, errors, _ = check_words(text)
    if not fl.locked:
        if errors:                                                      # nothing is locked
            raise UsageError("The list is not ready to approve:\n  - " + "\n  - ".join(errors))
        store(fl, text, items)                                          # what is approved is what list.md says now
        fl.state["first_feature"] = features.next_number(ws)            # a rerun finds half made children above it
        lists.lock(fl, name, date.today().isoformat())
        events.log(fl.folder, "list", "List %03d approved by %s: %d features." % (fl.number, name, len(items)), by=name)
    by = fl.state["approved_by"]
    fl.state.setdefault("first_feature", features.next_number(ws))
    title = list_title(fl, text)
    parts = {it["n"]: dict(it, list_title=title) for it in items}
    lines = [line("Approved", "by %s. The list is locked." % by)]
    for it in fl.state["items"]:
        if it.get("feature"):
            continue                                                    # an item keeps its number
        if it["n"] not in parts:
            raise UsageError("list.md has no feature %d any more, and it was approved. Put it back." % it["n"])
        it["feature"] = make_child(ws, fl, it, parts[it["n"]], by)     # a failure raises, a rerun goes on
        fl.save()                                                       # saved after each child
        lines.append(line("Feature", "%s (brief approved by %s, via list %03d)" % (feature_name(ws, it["feature"]), by, fl.number)))
    if fl.state["status"] == "approved":
        fl.state["status"] = "running"
    fl.save()
    emit(args, fl.state, lines + [line("Next", "--next")])
    return 0


def feature_name(ws, number):
    found = [f.name for f in features.all_features(ws) if f.number == number]
    return found[0] if found else "%03d" % number


def idea_text(fl, it):
    """What groom --idea gets: 'Title. What you get.' Always 2 words or more, the title already under 60 characters."""
    return "%s. %s" % (it["title"].rstrip("."), it["parts"]["What you get"])


def find_child(ws, fl, it):
    """A child a half run made: number at or above first_feature (saved at lock time), folder ending in -<slug>."""
    taken = {x.get("feature") for x in fl.state["items"] if x is not it}
    pat = re.compile(r"^\d+-IDEA-\d+-%s$" % re.escape(it["slug"]))
    for f in features.all_features(ws):
        if f.number >= int(fl.state.get("first_feature") or 0) and f.number not in taken and pat.match(f.name):
            return f.number
    return None


def brief_path(ws, number):
    """The child's scope document: requirements/brief.md (v1) or scope.md (v2)."""
    return features.resolve(ws, str(number)).layout.scope


def replace_section(body, heading, text):
    """The words under '## heading', swapped for text. The headings stay."""
    m = re.search(r"(?m)^## %s[ \t]*$" % re.escape(heading), body)
    if not m:
        return body
    nxt = re.search(r"(?m)^## ", body[m.end():])
    end = m.end() + nxt.start() if nxt else len(body)
    return body[:m.end()] + "\n\n" + text.strip("\n") + "\n\n" + body[end:]


def write_brief_sections(ws, number, fl, it):
    """Fill the brief from the item (the table in spec section 8). The generated blocks are left for groom --brief."""
    path = brief_path(ws, number)
    meta, body = parse_front_matter(path.read_text(encoding="utf-8"))
    parts, num = it["parts"], "%03d" % fl.number
    others = [x["title"] for x in fl.state["items"] if x["n"] != it["n"]]
    message = clean_message(fl.state.get("message"))
    if layout.feature(features.resolve(ws, str(number))).is_v2:   # the v2 scope has the list's own three parts
        sections = {
            "Summary": "- %s\n- Part of feature list %s: %s." % (parts["What you get"], num,
                                                              it["list_title"].rstrip(".")),
            "What you get": parts["What you get"], "What you see": parts["What you see"],
            "How to use it": "\n\n".join([parts["How to use it"]] + list(it.get("more") or [])),
            "In scope": "- R1 %s: %s" % (it["title"], parts["What you get"]),
            "Out of scope": ("- The other features of list %s: %s." % (num, ", ".join(others))) if others else "None.",
            "Rules": "- R1: %s" % parts["How to use it"],
        }
        for heading, text in sections.items():
            body = replace_section(body, heading, text)
        path.write_text(render_front_matter(meta) + body, encoding="utf-8")
        return
    sections = {
        "Summary": "- %s\n- Part of feature list %s: %s." % (parts["What you get"], num, it["list_title"].rstrip(".")),
        "What we build": "\n\n".join([parts["What you see"], parts["How to use it"]] + list(it.get("more") or [])),
        "Who it is for and why": "\n".join("> " + x for x in message.split("\n")),
        "In scope": "- R1 %s: %s" % (it["title"], parts["What you get"]),
        "Out of scope": ("- The other features of list %s: %s." % (num, ", ".join(others))) if others else "None.",
        "Rules": "- %s\n- %s" % (parts["What you see"], parts["How to use it"]),
    }
    for heading, text in sections.items():
        body = replace_section(body, heading, text)
    path.write_text(render_front_matter(meta) + body, encoding="utf-8")


def set_via(ws, number, via):
    """An extra front matter key. groom --brief and --approve use meta.update, so it stays."""
    path = brief_path(ws, number)
    meta, body = parse_front_matter(path.read_text(encoding="utf-8"))
    if meta.get("via") != via:
        meta["via"] = via
        path.write_text(render_front_matter(meta) + body, encoding="utf-8")


def make_child(ws, fl, it, parsed, by):
    """One child, the way groom makes an idea. Every step is safe to run again."""
    full = dict(it, parts=parsed["parts"], more=parsed["more"], list_title=parsed["list_title"])       # the words from list.md, the slug from list.json
    number = find_child(ws, fl, it)
    if number is None:
        out = run_script(GROOM, "--idea", idea_text(fl, full), "--name", full["slug"], "--title", full["title"], "--json", ws=ws)
        number = json.loads(out)["number"]
    via = "list %03d" % fl.number
    meta = features.read_front_matter(brief_path(ws, number))
    if str(meta.get("status")) == "approved" and meta.get("approved_by") == by and not meta.get("changed_since_approval"):
        set_via(ws, number, via)
        return number
    rules = [{"id": "R1", "title": full["title"], "acceptance_criteria": [full["parts"][p] for p in PARTS]}]
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as fh:
        json.dump(rules, fh, ensure_ascii=False)
        tmp = fh.name
    try:
        run_script(GROOM, str(number), "--rules", tmp, "--source", via, ws=ws)   # story R1, so the spec has ids
    finally:
        try:
            Path(tmp).unlink()
        except OSError:
            pass
    run_script(GROOM, str(number), "--brief", ws=ws, ok=(0, 1))           # starts brief.md from the template
    write_brief_sections(ws, number, fl, full)
    run_script(GROOM, str(number), "--brief", ws=ws)                      # the brief check must pass (exit 0)
    set_via(ws, number, via)
    run_script(GROOM, str(number), "--approve", by, ws=ws)
    return number


# --------------------------------------------------------------------------- --status


def result_text(result):
    if not result:
        return ""
    if isinstance(result, str):
        return result
    return json.dumps(result, ensure_ascii=False)


def cmd_status(args, ws):
    fl = find_list(ws, args.status)
    if fl.locked:
        sync_hand_builds(ws, fl)                                        # a failed item built by hand is done
    st = fl.state
    items = st.get("items") or []
    who = "approved by %s on %s" % (st["approved_by"], st.get("approved_on")) if fl.locked else (
        "%d feature%s" % (len(items), "" if len(items) == 1 else "s"))
    lines = [line("List", "%s · %s · %s" % (fl.folder.name, st.get("status"), who))]
    width = max([len(it["title"]) for it in items] or [0])
    for it in items:
        feature = "%03d" % it["feature"] if it.get("feature") else "---"
        row = "  %d  %s %s   %-10s%s" % (it["n"], feature, it["title"].ljust(width), it.get("step"),
                                         it.get("reason") or result_text(it.get("result")))
        lines.append(row.rstrip())
    if not items:
        lines.append("  No features saved yet.")
    blocked = [it for it in items if it.get("step") == "blocked"]
    left = [it for it in items if it.get("step") not in lists.ENDED and it.get("step") != "blocked"]
    accept = [it for it in items if can_accept(it)]
    if left or not items:
        nxt = "--next"
        if blocked:
            nxt += " (the items that do not need a failed one go on)"
    elif blocked:
        first = blocked[0]
        gone = next((x for x in items if x["n"] in first["needs"] and x.get("step") in ("failed", "blocked", "dropped")), None)
        nxt = "--drop %d" % first["n"]
        if gone and gone.get("step") == "failed" and gone.get("feature"):
            if can_accept(gone):
                nxt = '--accept %d --by "<name>" to build %03d as it is, %s' % (gone["n"], gone["feature"], nxt)
            nxt += ", or build %03d by hand with /chopchop:factory %d" % (gone["feature"], gone["feature"])
    else:
        nxt = "nothing. Every feature has its PRs or a reason."
        if accept:
            nxt += ' %s failed its review: a person may say --accept %d --by "<name>" to build it as it is.' % (
                " and ".join("%03d" % x["feature"] for x in accept), accept[0]["n"])
    lines.append(line("Next", nxt))
    emit(args, {"list": fl.folder.name, "status": st.get("status"), "approved_by": st.get("approved_by"),
                "approved_on": st.get("approved_on"), "items": items}, lines)
    return 0


# --------------------------------------------------------------------------- main


def dispatch(action, args, ws):
    if action not in LATER:
        return globals()["cmd_" + action](args, ws)
    try:
        mod = importlib.import_module(LATER[action])
    except ImportError as e:
        if getattr(e, "name", None) != LATER[action]:
            raise                                                       # a real bug inside the module
        raise UsageError("--%s is not built yet." % action)
    return getattr(mod, "cmd_" + action)(args, ws)


def build_parser():
    p = argparse.ArgumentParser(prog="chopchop_list.py", description=__doc__.split("\n")[0], allow_abbrev=False,
                                formatter_class=argparse.RawDescriptionHelpFormatter,
                                epilog="\n".join(__doc__.split("\n")[2:]))
    p.add_argument("--new", metavar="TEXT", help="start a list from one message")
    p.add_argument("--name", help="with --new: a short folder name")
    for action, text in (("save", "check list.md and save its items"), ("approve", "a person's yes, with --by"),
                         ("next", "the one next move"), ("status", "where every item stands")):
        p.add_argument("--" + action, nargs="?", const="", default=None, metavar="LIST", help=text)
    p.add_argument("--reviewed", metavar="N", help="the reviewer's findings for item N, on stdin")
    p.add_argument("--answer", metavar="N", help="a person's answer to an [ask] finding of item N, with --text")
    p.add_argument("--accept", metavar="N", help="a person's yes to build item N as it is, with --by")
    p.add_argument("--drop", metavar="N", help="leave blocked or failed item N out")
    p.add_argument("--skip", metavar="N", help="save the stopped build of item N on its build branch, skip it")
    p.add_argument("--by", help="with --approve or --accept: the person. With --reviewed: the reviewer's name")
    p.add_argument("--text", help="with --answer: the answer")
    p.add_argument("--workspace", help="the _chopchop folder (default: found from here)")
    p.add_argument("--json", action="store_true")
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    ws = find_workspace(args.workspace)
    try:
        chosen = [a for a in ACTIONS if getattr(args, a) is not None]
        if not chosen:
            raise UsageError("Say what to do: --new, --save, --approve, --next, --reviewed, --answer, --accept, --drop, "
                             "--skip or --status.")
        if len(chosen) > 1:
            raise UsageError("One command at a time. Got: %s." % ", ".join("--" + a for a in chosen))
        return dispatch(chosen[0], args, ws)
    except (UsageError, FeatureError, ConfigError, lists.ListError) as e:
        print("Error: %s" % e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
