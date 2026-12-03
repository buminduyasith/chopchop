"""land.md: what land.json says, for people. Written again after every change."""

STATE_WORDS = {"opening": "Opening the PRs", "working": "chopchop is working", "waiting": "Waiting for the reviewers",
               "to_you": "Waiting for you", "ready": "Ready to merge", "merged": "Merged", "stopped": "Stopped"}


def one_line(text, limit=160):
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[:limit - 3].rstrip() + "..."


def render(land, title):
    out = ["# Land: %s" % title, "",
           "**%s.** %s" % (STATE_WORDS.get(land.get("state"), land.get("state")), land.get("text") or ""), ""]
    nxt = land.get("next") or {}
    if nxt.get("cmd") or nxt.get("who"):
        out += ["Next: %s%s" % ("`%s`. " % nxt["cmd"] if nxt.get("cmd") else "", "Waits on %s." % nxt["who"]
                                if nxt.get("who") else ""), ""]
    watch = land.get("watch") or {}
    out += ["Watching: %s. Last look: %s." % ("on" if watch.get("on") else "off", watch.get("last") or "never"), ""]

    out += ["## Pull requests", ""]
    if not land["prs"]:
        out += ["None yet.", ""]
    for p in sorted(land["prs"], key=lambda x: x.get("order") or 0):
        flags = [w for w, on in (("behind its base", p.get("behind_base")), ("conflicts", p.get("conflicts")),
                                 ("commits from someone else", p.get("foreign"))) if on]
        out.append("- **%s** (%d. to merge) %s, review %s, `%s` into `%s`%s. %s" % (
            p["id"], p.get("order") or 0, p["state"], p.get("review") or "none", p.get("branch") or "?",
            p.get("into") or "?", ", " + ", ".join(flags) if flags else "", p["url"]))
        for c in p["checks"]:
            extra = []
            if c.get("tries"):
                extra.append("tries %d" % c["tries"])
            if c.get("cause"):
                extra.append("cause: %s" % one_line(c["cause"], 100))
            if c.get("commit"):
                extra.append("fixed in %s" % c["commit"])
            if c.get("stopped"):
                extra.append("stopped")
            out.append("  - check `%s`: %s%s" % (c["name"], c["state"], " (%s)" % "; ".join(extra) if extra else ""))
    out.append("")

    out += ["## Review comments", ""]
    if not land["comments"]:
        out += ["None yet.", ""]
    for c in land["comments"]:
        where = "%s:%s" % (c["file"], c["line"]) if c.get("file") else c.get("kind") or "general"
        out += ["### %s" % c["id"], "",
                "- From %s%s, on %s. State: %s. Verdict: %s." % (c["author"], " (bot)" if c.get("bot") else "", where,
                                                                 c["state"], c.get("verdict") or "not yet"),
                "- Says: %s" % one_line(c["body"], 300)]
        if c.get("why"):
            out.append("- Why: %s" % one_line(c["why"], 300))
        for f in c.get("facts") or []:
            out.append("- Fact (%s) %s: %s" % (f.get("kind"), f.get("ref"), one_line(f.get("says"), 200)))
        if c.get("reply"):
            out.append("- Reply%s: %s" % (" (suggested, not posted)" if c["state"] == "to_you" else
                                          " (posted)" if c["state"] == "replied" else "", one_line(c["reply"], 400)))
        if c.get("follow_up"):
            out.append("- Follow-up: %s" % one_line(c["follow_up"], 200))
        out.append("")

    if land.get("follow_ups"):
        out += ["## Follow-ups", ""] + ["- %s (from %s)" % (f["text"], f["comment"]) for f in land["follow_ups"]] + [""]
    return "\n".join(out).rstrip() + "\n"


def pr_block(land, p):
    """The part of a PR's text that land owns: flaky checks and follow-ups. Empty when there is nothing."""
    lines = []
    flaky = [c["name"] for c in p["checks"] if c["state"] == "flaky"]
    if flaky:
        lines += ["### Checks", ""] + ["- `%s` failed once with no code cause and passed when run again." % n
                                       for n in flaky] + [""]
    ups = [f for f in land.get("follow_ups") or [] if f.get("pr") == p["id"]]
    if ups:
        lines += ["### Follow-ups", ""] + ["- %s (review comment %s)" % (f["text"], f["url"] or f["comment"])
                                           for f in ups] + [""]
    return "\n".join(lines).strip()


START, END = "<!-- chopchop:land -->", "<!-- /chopchop:land -->"


def with_block(body, block):
    """The PR text with land's part put in (or taken out when block is empty). The rest stays as it is."""
    body = str(body or "")
    if START in body and END in body:
        head, _, rest = body.partition(START)
        _, _, tail = rest.partition(END)
        body = head.rstrip() + ("\n\n" + tail.lstrip() if tail.strip() else "")
    body = body.rstrip()
    if block:
        body = (body + "\n\n" if body else "") + "%s\n%s\n%s" % (START, block, END)
    return body + "\n"
