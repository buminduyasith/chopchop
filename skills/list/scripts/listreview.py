"""--reviewed, --answer and --accept: the reviewer's reply, a person's answer to an [ask], and a person's yes to build
an item as it is.

--reviewed reads the reply on stdin and saves it as it is in <child>/work/list-review/round-N.md. Each finding has a
severity: [high] would make the build wrong or fail, [low] is everything else, [ask] needs a person. The old [fix]
reads as [high]. Then it moves the item: asking (an [ask] line), fixing ([high] lines), failed (still [high] lines
after 2 fix rounds, or a reply with no finding lines twice), or reviewed (no [high] and no [ask], and spec --build
ready, with both files marked). Open [low] lines go to open-notes.md and never block. The mark is reviewed_by and
reviewed_on, never approved_by. design.md is marked first and spec --build runs again, so the spec's design_status
is the new one, then spec.md is marked. Standard library only. Python 3.8+.
"""

import sys

from listlib import (NOTES, UsageError, both, build_errors, done, end_item, failed_in_build, find_list, findings_of,
                     item_of, line, open_findings, plural, save_round, settle, spec_ready, unblock, write_notes)
from chopchoplib import events, features, reviewed

MAX_TRIES = 2         # reviewer tries per round: one retry with a fresh agent
MAX_FIX_ROUNDS = 2    # [high] lines in round 3 fail the item


def parse_reply(text):
    """(high lines, low lines, ask lines, passed). Only '- [high|fix|low|ask] ...' lines count; 'No findings.' alone
    passes."""
    lines = [x.strip() for x in text.splitlines() if x.strip()]
    found = findings_of(text)
    return found["high"], found["low"], found["ask"], lines == ["No findings."]


def name(it):
    return "%03d" % it["feature"]


def counts(highs, lows, asks):
    """'1 to fix, 2 low, 1 to ask': only the parts that are there."""
    parts = ["%d to fix" % len(highs)] if highs or not (lows or asks) else []
    parts += ["%d low" % len(lows)] if lows else []
    parts += ["%d to ask" % len(asks)] if asks else []
    return ", ".join(parts)


def notes_name(feature):
    return "%s/work/list-review/%s" % (feature.name, NOTES)


def cmd_reviewed(args, ws):
    fl = find_list(ws, None)
    it, feature = item_of(ws, fl, args.reviewed)
    by = (args.by or "").strip()
    if not by:
        raise UsageError("Say which agent reviewed it: --by chopchop:reviewer. It goes in reviewed_by.")
    if feature is None:
        raise UsageError("Item %d has no feature folder." % it["n"])
    if it["step"] != "reviewing":
        raise UsageError("%s is %s, not reviewing." % (both(it).capitalize(), it["step"]))
    n = int(it.get("round") or 0) or 1
    text = sys.stdin.read()
    save_round(feature, n, text)                              # the reply as it is, one file per round
    highs, lows, asks, passed = parse_reply(text)
    events.log(feature, "review", "Agent review round %d: %d high, %d low, %d to ask." % (n, len(highs), len(lows), len(asks)),
               by=by)
    if asks:                                                  # ask wins; the high lines wait in the round file
        it["step"] = "asking"
        fl.state.update(asking={"item": it["n"], "kind": "review", "why": asks[0]})
        settle(fl)
        events.log(fl.folder, "list", "%s %s asks: %s" % (name(it), it["title"], asks[0]))
        return done(fl, [line("Review", "%s round %d · %s" % (name(it), n, counts(highs, lows, asks))),
                         line("Ask", asks[0])], 1)
    if highs and n > MAX_FIX_ROUNDS:
        why = "%s still open after %s" % (plural(len(highs), "high finding"), plural(n - 1, "fix round"))
        return fail(fl, it, feature, why)
    if highs:
        it.update(step="fixing", tries=0)                     # tries starts again each round
        return done(fl, [line("Review", "%s round %d · %s" % (name(it), n, counts(highs, lows, asks)))], 0)
    if not (passed or lows):                                  # no finding lines and no 'No findings.'
        if int(it.get("review_tries") or 0) >= MAX_TRIES:
            return fail(fl, it, feature, "the review reply had no finding lines")
        return done(fl, [line("Review", "the reply had no finding lines. --next starts a fresh reviewer.")], 1)
    if not spec_ready(ws, feature):                           # no mark: the build errors go to a fixer
        errors = build_errors(ws, feature) or ["- [high] spec --build is not ready. Run it and fix what it says."]
        save_round(feature, n, "\n".join(errors), append=True)
        it.update(step="fixing", tries=0)
        return done(fl, [line("Review", "passed, but spec --build is not ready. A writer fixes it.")], 1)
    mark_both(ws, feature, by)
    it["step"] = "reviewed"
    lows_open = open_findings(feature)["low"]
    notes = write_notes(feature, {"low": lows_open},
                        "The agent review passed. These low findings are still open. They did not block the build.")
    if notes:
        return done(fl, [line("Review", "%s passed with %s open in %s. Design and spec marked reviewed by %s." % (
            name(it), plural(len(lows_open), "low note"), notes_name(feature), by))], 0)
    return done(fl, [line("Review", "%s passed. Design and spec marked reviewed by %s." % (name(it), by))], 0)


def mark_both(ws, feature, by):
    """Mark design.md, then copy its new status into the spec's design_status and run spec --build again, then mark
    spec.md. So the spec never says design_status: draft after a pass, and the spec mark is on the words --build wrote.
    Each mark is safe to write again."""
    design, spec = feature.path / "design" / "design.md", feature.path / "spec" / "spec.md"
    reviewed.mark(design, by)
    status = features.read_front_matter(design).get("status")
    meta, body = features.parse_front_matter(spec.read_text(encoding="utf-8"))
    if status and meta.get("design_status") != status:
        meta["design_status"] = status
        spec.write_text(features.render_front_matter(meta) + body.lstrip("\n"), encoding="utf-8")
    spec_ready(ws, feature)                                   # spec --build again: it keeps the new design_status
    reviewed.mark(spec, by)


def fail(fl, it, feature, why):
    """The item fails. Later items that need it are blocked; the others go on. Exit 1: a person may --accept it."""
    hit = end_item(fl, it, "failed", why)
    write_notes(feature, open_findings(feature), "The agent review failed: %s." % why)
    events.log(fl.folder, "list", "%s %s failed: %s." % (name(it), it["title"], why))
    lines = [line("Failed", "%s %s" % (name(it), why))]
    lines += [line("Blocked", "%s %s" % (name(x), x["reason"])) for x in hit]
    then = '--next. A person may say --accept %d --by "<name>" to build it as it is.' % it["n"]
    return done(fl, lines + [line("Then", then)], 1)


def cmd_answer(args, ws):
    """A person's answer. A review ask: to fixing, the answer added to the round file. A repos ask: 'go on' to reviewing."""
    fl = find_list(ws, None)
    it, feature = item_of(ws, fl, args.answer)
    ask = fl.state.get("asking") or {}
    if feature is None:
        raise UsageError("Item %d has no feature folder." % it["n"])
    if it["step"] != "asking" or ask.get("item") != it["n"]:
        raise UsageError("%s is not waiting for an answer." % both(it).capitalize())
    text = (args.text or "").strip()
    if not text:
        raise UsageError('Give the answer: --answer %d --text "the person\'s answer".' % it["n"])
    if ask.get("kind") == "repos":                            # the writer is done: the reviewer starts (round 1, try 1)
        it.update(step="reviewing", round=int(it.get("round") or 0) + 1, review_tries=0, tries=0)
    else:
        save_round(feature, int(it.get("round") or 0) or 1, "- [answer] %s" % text, append=True)
        it.update(step="fixing", tries=0)
    events.log(fl.folder, "list", "%s %s: a person answered: %s" % (name(it), it["title"], text))
    fl.state["asking"] = None
    settle(fl)
    return done(fl, [line("Answer", "saved for %s" % name(it)), line("Next", "--next")], 0)


def cmd_accept(args, ws):
    """A person's yes to build an item that failed its review, or that asks, as it is. Both files get the mark
    'accepted by NAME', the open findings go to open-notes.md, and the item goes on to tasks."""
    fl = find_list(ws, None)
    it, feature = item_of(ws, fl, args.accept)
    by = (args.by or "").strip()
    if not by:
        raise UsageError('Who accepts it? Add --by "Name". A person decides, never chopchop.')
    if feature is None:
        raise UsageError("Item %d has no feature folder." % it["n"])
    ask = fl.state.get("asking") or {}
    asking = it["step"] == "asking" and ask.get("item") == it["n"]
    if (asking and ask.get("kind") == "skip") or (it["step"] == "failed" and failed_in_build(it)):
        raise UsageError("%s failed in its build, not in its review. --accept is only for a review. Build it by hand "
                         "with /chopchop:run %d, or --drop %d." % (both(it).capitalize(), it["feature"], it["n"]))
    if not (asking or it["step"] == "failed"):
        raise UsageError("%s is %s. --accept is only for an item that failed its review or asks a question."
                         % (both(it).capitalize(), it["step"]))
    docs = [feature.path / "design" / "design.md", feature.path / "spec" / "spec.md"]
    if not all(p.is_file() for p in docs):
        raise UsageError("%s has no design.md or spec.md yet. There is nothing to accept: --drop %d, or build it by "
                         "hand with /chopchop:run %d." % (both(it).capitalize(), it["n"], it["feature"]))
    if not spec_ready(ws, feature):
        errors = build_errors(ws, feature)
        why = errors[0][len("- [high] "):] if errors else "it says it is not ready"
        raise UsageError("%s cannot be built as it is. spec --build is not ready: %s" % (both(it).capitalize(), why))
    found = open_findings(feature)
    if asking and ask.get("kind") == "repos":
        found["ask"] = [ask.get("why") or "it touches more than 3 repos"]
    mark = "accepted by %s" % by
    mark_both(ws, feature, mark)
    notes = write_notes(feature, found, "%s accepted the design and the spec as they are, with these findings open." % by)
    if asking:
        fl.state["asking"] = None
    it.update(step="reviewed", reason=None, failed_at=None, accepted_by=by)
    back = unblock(fl)
    settle(fl)
    total = sum(len(found[k]) for k in ("high", "ask", "low"))
    events.log(fl.folder, "list", "%s %s accepted as it is by %s, %s open." % (
        name(it), it["title"], by, plural(total, "finding")), by=by)
    lines = [line("Accepted", "item %d, %s %s, by %s. Design and spec marked %s." % (it["n"], name(it), it["title"], by, mark))]
    if notes:
        lines.append(line("Notes", "%s open in %s" % (plural(total, "finding"), notes_name(feature))))
    if back:
        lines.append(line("Queued", ", ".join("%s %s" % (name(x), x["title"]) for x in back)))
    return done(fl, lines + [line("Next", "--next")], 0)
