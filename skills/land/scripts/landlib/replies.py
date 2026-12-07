"""The rules for review verdicts and replies (PLAN section 9). The script enforces them, not the model.

A reply: the decision first, then one reason with proof, at most three sentences, simple English,
no thanks, no praise, no sorry, no long dash.
"""

import re

from .state import VERDICTS

FACT_KINDS = ["code", "spec", "test", "rule", "history", "task", "other"]
RISKS = ["security", "money", "data"]
DECISIONS = {
    "fix": (re.compile(r"^Fixed in (\{commit\}|[0-9a-f]{7,40})\."), "Fixed in <commit>."),
    "part": (re.compile(r"^Fixed in part\."), "Fixed in part."),
    "decline": (re.compile(r"^Not changing this\."), "Not changing this."),
}
OPENERS = re.compile(r"^(Fixed in|Not changing this)", re.I)
BANNED = [r"\bthanks?\b", r"\bthank you\b", r"\bgreat\b", r"\bgood catch\b", r"\bnice catch\b", r"\bgood point\b",
          r"\bfair point\b", r"\bwell spotted\b", r"\bawesome\b", r"\bexcellent\b", r"\bnice\b", r"\bsorry\b",
          r"\bapolog", r"\bdone!", r"!"]
LONG_DASHES = ("\u2014", "\u2013")
PROOF = re.compile(r"\{commit\}|\b[0-9a-f]{7,40}\b|[\w./-]+\.\w+:\d+|`[^`]+`|\btest[_ ]\w+|\b\w+_test\b|"
                   r"\bspec(\.md)?\b|\b(?:R|B)\d+\b|\b\w+:R\d+\b|\bline \d+\b", re.I)
RISK_WORDS = {
    "security": r"secur|\bauth|permission|\brole|token|secret|password|credential|inject|\bxss\b|csrf|vulnerab|"
                r"encrypt|leak|exploit|sanitiz|escap",
    "money": r"money|payment|\bpay\b|refund|charge|price|amount|currency|invoice|billing|balance|\bfee",
    "data": r"data loss|lose data|lost data|losing data|\bdelet|drop table|\bdrop\b|migration|overwrit|corrupt|"
            r"backup|truncat|\bwipe",
}


def sentences(text):
    """Sentences of a reply. A dot inside a name (refund.py, 1.2) does not end one."""
    parts = re.split(r"(?<=[.?!])\s+", " ".join(str(text or "").split()))
    return [p for p in parts if p.strip()]


def risk_of(text):
    """security, money or data when the comment is about that, else None. Words only: careful, not clever."""
    low = str(text or "").lower()
    for name, pattern in RISK_WORDS.items():
        if re.search(pattern, low):
            return name
    return None


def check_reply(verdict, reply):
    """Problems with a reply, as plain lines. [] means it can be posted."""
    reply = str(reply or "").strip()
    if verdict == "none":
        return [] if not reply else ["A 'none' comment gets no reply. Leave reply empty."]
    if not reply:
        return ["The reply is empty."]
    out = []
    if verdict in DECISIONS:
        pattern, words = DECISIONS[verdict]
        if not pattern.match(reply):
            out.append("A '%s' reply starts with \"%s\"." % (verdict, words))
        elif len(sentences(reply)) < 2:
            out.append("After \"%s\" give one reason with proof." % words)
    elif verdict == "answer" and OPENERS.match(reply):
        out.append("An answer starts with the answer, not with \"Fixed in\" or \"Not changing this\".")
    if len(sentences(reply)) > 3:
        out.append("At most three sentences (it has %d)." % len(sentences(reply)))
    if not PROOF.search(reply):
        out.append("Give proof: a commit, a file and line (path:line), a test name in backticks, or a part of the spec.")
    low = reply.lower()
    for pattern in BANNED:
        m = re.search(pattern, low)
        if m:
            out.append("Leave out \"%s\": no thanks, praise, sorry or cheer." % m.group(0))
            break
    if any(d in reply for d in LONG_DASHES):
        out.append("No long dash. Use a comma, a full stop or brackets.")
    return out


def check_item(tid, item, comment):
    """Problems with one triager item for land, as plain lines."""
    out = []
    if not isinstance(item, dict):
        return ["%s: the answer is not an object." % tid]
    verdict = item.get("verdict")
    if verdict not in VERDICTS:
        return ["%s: verdict '%s' is not one of %s." % (tid, verdict, ", ".join(VERDICTS))]
    if verdict != "none" and not str(item.get("why") or "").strip():
        out.append("%s: say why." % tid)
    facts = item.get("facts")
    if not isinstance(facts, list) or any(not isinstance(f, dict) or f.get("kind") not in FACT_KINDS or
                                          not f.get("ref") or not f.get("says") for f in facts or []):
        out.append("%s: facts is a list of {kind (%s), ref, says}." % (tid, ", ".join(FACT_KINDS)))
    elif verdict != "none" and not facts:
        out.append("%s: a %s verdict needs at least one fact." % (tid, verdict))
    if verdict in ("fix", "part") and not re.match(r"^G\d+$", str(item.get("group") or "")):
        out.append("%s: a %s verdict needs a group (G1, G2...)." % (tid, verdict))
    if verdict == "part" and not str(item.get("follow_up") or "").strip():
        out.append("%s: a part verdict says what is left in follow_up." % tid)
    if item.get("risk") not in (None, "") and item.get("risk") not in RISKS:
        out.append("%s: risk is null or one of %s." % (tid, ", ".join(RISKS)))
    if verdict != "to_you":
        out += ["%s: %s" % (tid, p) for p in check_reply(verdict, item.get("reply"))]
    elif item.get("reply") and len(sentences(item["reply"])) > 3:  # the draft the user may post as it is
        out.append("%s: the suggested reply has %d sentences. At most three." % (tid, len(sentences(item["reply"]))))
    return out


def enforce(comment, item, push_back):
    """The verdict the script lets stand, and why it changed (or None). The rules no model may bend."""
    verdict = item["verdict"]
    if item.get("changes_design") and verdict != "none":
        return "to_you", "It changes the plan, the design or the spec. A person decides."
    risk = item.get("risk") or risk_of(comment.get("body"))
    if verdict in ("decline", "part") and risk:
        return "to_you", "It is about %s. chopchop never declines that by itself." % (
            {"security": "security", "money": "money", "data": "lost data"}[risk])
    if verdict == "decline" and int(comment.get("pushed_back") or 0) >= push_back:
        return "to_you", "chopchop pushed back %d time(s) on this comment already. A person decides." % int(
            comment.get("pushed_back") or 0)
    return verdict, None
