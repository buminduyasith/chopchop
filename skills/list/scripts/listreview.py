"""--reviewed and --answer: the reviewer's reply, and a person's answer to an [ask].

--reviewed reads the reply on stdin and saves it as it is in <child>/work/list-review/round-N.md. Then it moves the
item: asking (an [ask] line), fixing (only [fix] lines), failed (still [fix] lines after 2 fix rounds, or a reply with
no finding lines twice), or reviewed (No findings. and spec --build ready, with both files marked). The mark is
reviewed_by and reviewed_on, never approved_by. Standard library only. Python 3.8+.
"""

import re
import sys

from listlib import UsageError, build_errors, done, find_list, item_of, line, save_round, spec_ready
from chopchoplib import events, lists, reviewed

MAX_TRIES = 2         # reviewer tries per round: one retry with a fresh agent
MAX_FIX_ROUNDS = 2    # [fix] lines in round 3 fail the item
FINDING = re.compile(r"^- \[(fix|ask)\] (.+)$")


def parse_reply(text):
    """(fix lines, ask lines, passed). Only '- [fix] ...' and '- [ask] ...' lines count; 'No findings.' alone passes."""
    lines = [x.strip() for x in text.splitlines() if x.strip()]
    found = [m for m in map(FINDING.match, lines) if m]
    fixes = [m.group(2) for m in found if m.group(1) == "fix"]
    asks = [m.group(2) for m in found if m.group(1) == "ask"]
    return fixes, asks, lines == ["No findings."]


def name(it):
    return "%03d" % it["feature"]


def cmd_reviewed(args, ws):
    fl = find_list(ws, None)
    it, feature = item_of(ws, fl, args.reviewed)
    by = (args.by or "").strip()
    if not by:
        raise UsageError("Say which agent reviewed it: --by chopchop:reviewer. It goes in reviewed_by.")
    if feature is None:
        raise UsageError("Item %d has no feature folder." % it["n"])
    if it["step"] != "reviewing":
        raise UsageError("%s is %s, not reviewing." % (name(it), it["step"]))
    n = int(it.get("round") or 0) or 1
    text = sys.stdin.read()
    save_round(feature, n, text)                              # the reply as it is, one file per round
    fixes, asks, passed = parse_reply(text)
    events.log(feature, "review", "Agent review round %d: %d to fix, %d to ask." % (n, len(fixes), len(asks)), by=by)
    if asks:                                                  # ask wins; the fix lines wait in the round file
        it["step"] = "asking"
        fl.state.update(status="stopped", asking={"item": it["n"], "kind": "review", "why": asks[0]})
        events.log(fl.folder, "list", "%s %s asks: %s" % (name(it), it["title"], asks[0]))
        return done(fl, [line("Review", "%s round %d · %d to fix, %d to ask" % (name(it), n, len(fixes), len(asks))),
                         line("Ask", asks[0])], 1)
    if fixes and n > MAX_FIX_ROUNDS:
        why = "findings still open after %d fix rounds" % MAX_FIX_ROUNDS
        return fail(fl, it, why)
    if fixes:
        it.update(step="fixing", tries=0)                     # tries starts again each round
        return done(fl, [line("Review", "%s round %d · %d to fix" % (name(it), n, len(fixes)))], 0)
    if not passed:                                            # no finding lines and no 'No findings.'
        if int(it.get("review_tries") or 0) >= MAX_TRIES:
            return fail(fl, it, "the review reply had no finding lines")
        return done(fl, [line("Review", "the reply had no finding lines. --next starts a fresh reviewer.")], 1)
    if not spec_ready(ws, feature):                           # no mark: the build errors go to a fixer
        errors = build_errors(ws, feature) or ["- [fix] spec --build is not ready. Run it and fix what it says."]
        save_round(feature, n, "\n".join(errors), append=True)
        it.update(step="fixing", tries=0)
        return done(fl, [line("Review", "passed, but spec --build is not ready. A writer fixes it.")], 1)
    for doc in (feature.path / "design" / "design.md", feature.path / "spec" / "spec.md"):
        reviewed.mark(doc, by)                                # both files, each safe to mark again
    it["step"] = "reviewed"
    return done(fl, [line("Review", "%s passed. Design and spec marked reviewed by %s." % (name(it), by))], 0)


def fail(fl, it, why):
    """lists.end(failed): later items that need it are blocked. Exit 1."""
    hit = lists.end(fl, it, "failed", why)
    events.log(fl.folder, "list", "%s %s failed: %s." % (name(it), it["title"], why))
    lines = [line("Failed", "%s %s" % (name(it), why))]
    return done(fl, lines + [line("Blocked", "%s %s" % (name(x), x["reason"])) for x in hit], 1)


def cmd_answer(args, ws):
    """A person's answer. A review ask: to fixing, the answer added to the round file. A repos ask: 'go on' to reviewing."""
    fl = find_list(ws, None)
    it, feature = item_of(ws, fl, args.answer)
    ask = fl.state.get("asking") or {}
    if feature is None:
        raise UsageError("Item %d has no feature folder." % it["n"])
    if it["step"] != "asking" or ask.get("item") != it["n"]:
        raise UsageError("%s is not waiting for an answer." % name(it))
    text = (args.text or "").strip()
    if not text:
        raise UsageError('Give the answer: --answer %d --text "the person\'s answer".' % it["feature"])
    if ask.get("kind") == "repos":                            # the writer is done: the reviewer starts (round 1, try 1)
        it.update(step="reviewing", round=int(it.get("round") or 0) + 1, review_tries=0, tries=0)
    else:
        save_round(feature, int(it.get("round") or 0) or 1, "- [answer] %s" % text, append=True)
        it.update(step="fixing", tries=0)
    events.log(fl.folder, "list", "%s %s: a person answered: %s" % (name(it), it["title"], text))
    waiting = any(x["step"] == "blocked" for x in fl.state["items"])
    fl.state.update(asking=None, status="stopped" if waiting else "running")
    return done(fl, [line("Answer", "saved for %s" % name(it)), line("Next", "--next")], 0)
