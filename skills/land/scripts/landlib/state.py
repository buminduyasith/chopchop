"""land.json (CONTRACTS 5.4): what chopchop knows about a feature's PRs, and the one next move.

The script keeps all of the state here. The skill only runs the move this file says is next.
"""

import json
import re
from datetime import datetime, timedelta
from pathlib import Path

VERSION = 1
FEATURE_STATES = ["opening", "working", "waiting", "to_you", "ready", "merged", "stopped"]
PR_STATES = ["draft", "open", "merged", "closed"]
CHECK_STATES = ["pass", "fail", "running", "flaky"]
VERDICTS = ["fix", "part", "decline", "answer", "to_you", "none"]
COMMENT_STATES = ["new", "checking", "fixing", "reply_ready", "to_you", "replied", "done"]
OPEN_COMMENT = {"new", "checking", "fixing", "reply_ready", "to_you"}
SETTLE = 120  # seconds a general comment must stay quiet before chopchop acts on it


def now():
    return datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


def later(stamp, seconds):
    try:
        d = datetime.strptime(str(stamp)[:19], "%Y-%m-%dT%H:%M:%S")
    except ValueError:
        return stamp
    return (d + timedelta(seconds=seconds)).strftime("%Y-%m-%dT%H:%M:%S")


def new_land(feature_name):
    return {"version": VERSION, "feature": feature_name, "updated": now(), "me": None,
            "watch": {"on": False, "since": None, "last": None},
            "state": "opening", "waiting_on": "chopchop", "text": "Reading the PRs.",
            "next": None, "prs": [], "comments": [], "groups": [], "follow_ups": [], "lessons_written": False}


def load(path, feature_name):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = None
    land = new_land(feature_name)
    if isinstance(data, dict):
        land.update(data)
    for key in ("prs", "comments", "groups", "follow_ups"):
        if not isinstance(land.get(key), list):
            land[key] = []
    if not isinstance(land.get("watch"), dict):
        land["watch"] = {"on": False, "since": None, "last": None}
    return land


def save(path, land):
    land["updated"] = now()
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(land, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def pr(land, pr_id):
    return next((p for p in land["prs"] if p["id"] == pr_id), None)


def pr_of_repo(land, repo):
    return next((p for p in land["prs"] if p["repo"] == repo and p["state"] in ("draft", "open")), None) or \
        next((p for p in land["prs"] if p["repo"] == repo), None)


def comment(land, cid):
    return next((c for c in land["comments"] if c["id"] == cid), None)


def group(land, gid):
    return next((g for g in land["groups"] if g["id"] == gid), None)


def new_pr(pid, repo, url, number, branch=None, into=None, order=1):
    return {"id": pid, "repo": repo, "url": url, "number": number, "branch": branch, "into": into, "order": order,
            "state": "open", "review": "none", "behind_base": False, "conflicts": False, "merge_state": None,
            "head_sha": None, "foreign": [], "merging": False, "checks": []}


# --------------------------------------------------------------------------- checks


def merge_checks(p, fresh):
    """Put fresh check results into a PR. Returns event lines: a check that finished, or failed again."""
    events = []
    have = {c["name"]: c for c in p["checks"]}
    for f in fresh:
        c = have.get(f["name"])
        if c is None:
            c = {"name": f["name"], "state": "running", "tries": 0, "url": None, "cause": None, "commit": None,
                 "stopped": False, "rerun": False, "acted": None}
            p["checks"].append(c)
            have[f["name"]] = c
        was = c["state"]
        state = f["state"]
        if state == "fail" and c.get("acted") and c.get("acted") == f.get("url"):
            state = "running"  # the run we acted on is still the one gh shows: the new run has not started yet
        if state == "pass" and c.get("rerun") and not c.get("commit"):
            state = "flaky"
        if state == "fail" and was != "fail":
            c["fails"] = int(c.get("fails") or 0) + 1  # every red run seen, for the numbers and the lessons
        c["state"], c["url"] = state, f.get("url") or c.get("url")
        if state != was and state in ("pass", "fail", "flaky"):
            events.append("%s: check %s %s." % (p["id"], c["name"], {"pass": "passed", "fail": "failed",
                                                                     "flaky": "passed when run again"}[state]))
    return events


# --------------------------------------------------------------------------- comments


POSTED_ID = re.compile(r"(?:discussion_r|issuecomment-|/comments/)(\d+)")


def posted_id(link):
    """The GitHub id of a comment from its link, or None."""
    m = POSTED_ID.search(str(link or ""))
    return m.group(1) if m else None


def posted_ids(land):
    """Every comment id chopchop posted on the feature's PRs: the ones it kept, and the ones in old links."""
    ids = {str(x) for x in land.get("posted_ids") or []}
    ids |= {i for i in (posted_id(c.get("posted")) for c in land.get("comments") or []) if i}
    return ids


def last_voice(thread):
    return str((thread.get("replies") or [{}])[-1].get("author") if thread.get("replies") else thread.get("author"))


def merge_threads(land, pr_id, threads, me, settle=SETTLE):
    """Put fresh review threads into land.json. Returns event lines for what is new.

    A reviewer who answers after our reply opens the comment again (it is checked again, and the
    push-back count stays). A thread someone resolved is done.
    """
    events = []
    have = {c["id"]: c for c in land["comments"]}
    me = str(me or "").lower()
    for t in threads:
        c = have.get(t["id"])
        voice = last_voice(t).lower()
        replies = len(t.get("replies") or [])
        last = (t.get("replies") or [None])[-1]
        # ours: known by the ids chopchop posted when the thread says so, else by login (older data)
        ours_last = bool(last.get("ours")) if isinstance(last, dict) and "ours" in last else bool(me and voice == me)
        if c is None:
            if t.get("resolved"):
                continue
            c = {"id": t["id"], "pr": pr_id, "kind": t.get("kind"), "author": t.get("author"), "bot": bool(t.get("bot")),
                 "file": t.get("file"), "line": t.get("line"), "url": t.get("url"), "body": t.get("body") or "",
                 "thread": [{"author": r.get("author"), "body": r.get("body")} for r in t.get("replies") or []],
                 "hash": t.get("hash"), "created": t.get("created"), "updated": t.get("updated"),
                 "ready_at": later(t.get("updated") or now(), settle) if t.get("kind") == "general" else t.get("created"),
                 "facts": [], "verdict": None, "why": None, "reply": None, "commit": None, "pushed_back": 0,
                 "group": None, "follow_up": None, "risk": None, "tries": 0, "seen_replies": replies,
                 "posted": None, "state": "new"}
            land["comments"].append(c)
            have[c["id"]] = c
            events.append("%s: new comment from %s." % (c["id"], c["author"]))
            continue
        changed = t.get("hash") != c.get("hash")
        c.update(body=t.get("body") or c["body"], url=t.get("url") or c.get("url"), updated=t.get("updated"),
                 thread=[{"author": r.get("author"), "body": r.get("body")} for r in t.get("replies") or []])
        c["hash"] = t.get("hash")
        if t.get("resolved"):
            if c["state"] in ("new", "checking", "reply_ready"):
                c["state"] = "done"
                events.append("%s: resolved by a person." % c["id"])
            continue
        if not changed or ours_last:
            continue
        if c["state"] in ("replied", "done") and replies > int(c.get("seen_replies") or 0):
            c["was"] = c.get("verdict")
            c.update(state="new", verdict=None, tries=0,
                     ready_at=later(t.get("updated") or now(), settle) if c.get("kind") == "general" else t.get("updated"))
            events.append("%s: %s answered again." % (c["id"], voice))
        elif c["state"] in ("new", "checking", "reply_ready", "to_you"):
            c.update(state="new", tries=0)
            events.append("%s: the comment changed." % c["id"])
    return events


def settled(c, at):
    return c.get("bot") or not c.get("ready_at") or str(c["ready_at"]) <= at


# --------------------------------------------------------------------------- the one next move


def may_post(c, mode):
    """True when land.replies lets chopchop post this reply without a person's yes."""
    return mode == "all" or (mode == "fixed" and c.get("verdict") in ("fix", "part"))


def decide(land, opts, at=None):
    """Set state, waiting_on, text and next on land. opts: the land config plus limits.

    next is {"who": chopchop|you|reviewers|None, "cmd": a script argument or None, "say": one line}.
    """
    at = at or now()
    prs = land["prs"]
    acts, yours = [], []

    def finish(state, waiting_on, text, who=None, cmd=None):
        land.update(state=state, waiting_on=waiting_on, text=text, next={"who": who, "cmd": cmd, "say": text})
        return land["next"]

    if not prs:
        return finish("opening", "chopchop", "No PR is open yet. The build loop opens them.", "chopchop",
                      "The auto skill with `--finish --feature %s` (it pushes and opens one draft PR per repo), then --start"
                      % (land.get("number") or ""))
    if all(p["state"] == "merged" for p in prs):
        return finish("merged", None, "Every PR is merged.", "you", None)
    live = [p for p in prs if p["state"] in ("draft", "open")]
    if not live:
        return finish("stopped", "you", "A PR was closed without a merge. chopchop never opens it again.", "you", None)

    for p in live:
        if p.get("foreign"):
            acts.append(("--sync %s" % p["repo"], "%s has new commits from someone else. Pull them in first." % p["id"]))
    for p in live:
        if p.get("merging"):
            acts.append(("--merge-done %s" % p["repo"],
                         "The merge of %s into %s waits for the conflict fix." % (p["into"], p["id"])))
        elif p.get("conflicts") or p.get("merge_state") == "behind":
            acts.append(("--merge-base %s" % p["repo"], "%s %s. Merge %s in." % (
                p["id"], "has conflicts with its base" if p.get("conflicts") else "is behind its base", p["into"])))
    for p in live:
        for c in p["checks"]:
            if c["state"] != "fail":
                continue
            if c.get("stopped") or (c["tries"] >= int(opts.get("check_tries") or 3) and not c.get("brief")):
                yours.append(("stopped", "%s: check %s failed after %d tries. Found: %s" % (
                    p["id"], c["name"], c["tries"], c.get("cause") or "no cause yet.")))
            elif not opts.get("fix_checks", True):
                yours.append(("to_you", "%s: check %s failed. land.fix_checks is off." % (p["id"], c["name"])))
            elif c.get("brief"):
                acts.append(("--check-done %s %s" % (p["id"], q(c["name"])),
                             "A builder looks at check %s of %s." % (c["name"], p["id"])))
            else:
                acts.append(("--fix-check %s %s" % (p["id"], q(c["name"])),
                             "Check %s of %s failed. Find the cause." % (c["name"], p["id"])))
    comments = [c for c in land["comments"] if any(c["pr"] == p["id"] for p in live)]
    fresh = [c for c in comments if c["state"] in ("new", "checking") and settled(c, at)]
    if fresh:
        if opts.get("fix_reviews", True):
            acts.append(("--pack", "%d review comment(s) to check." % len(fresh)))
        else:
            yours.append(("to_you", "%d review comment(s). land.fix_reviews is off: use the comments skill." % len(fresh)))
    for g in land["groups"]:
        if any(c.get("group") == g["id"] and c["state"] == "fixing" for c in comments):
            acts.append(("--fix-group %s" % g["id"], "Fix group %s: %s" % (g["id"], g.get("title") or "")))
    ready_replies = [c for c in comments if c["state"] == "reply_ready"]
    mode = opts.get("replies", "all")
    if any(may_post(c, mode) for c in ready_replies):
        acts.append(("--post", "%d reply(ies) to post." % sum(1 for c in ready_replies if may_post(c, mode))))
    waiting_yes = [c for c in ready_replies if not may_post(c, mode)]
    if waiting_yes:
        yours.append(("to_you", "%d reply(ies) wait for your yes (land.replies is %s)." % (len(waiting_yes), mode)))
    for c in comments:
        if c["state"] == "to_you":
            body = " ".join(str(c.get("body") or "").split())
            yours.append(("to_you", "A comment from %s on %s needs your call: \"%s\"" % (
                c["author"], c["pr"], body[:80] + ("..." if len(body) > 80 else ""))))
    def checks_known(p):
        """The checks land holds are the head commit's, and there are some once the PR ever had checks."""
        fresh = not p.get("head_sha") or p.get("checks_sha") == p.get("head_sha")
        return fresh and (bool(p["checks"]) or not p.get("had_checks"))

    for p in live:
        states = {c["state"] for c in p["checks"]}
        if p["state"] == "draft" and opts.get("open_as", "draft") == "draft" and p["checks"] and \
                checks_known(p) and states <= {"pass", "flaky"}:
            acts.append(("--ready %s" % p["id"], "Every check of %s passes. Mark it ready for review." % p["id"]))

    if acts:
        cmd, say = acts[0]
        return finish("working", "chopchop", say, "chopchop", cmd)
    if yours:
        kind = "stopped" if any(k == "stopped" for k, _ in yours) else "to_you"
        return finish(kind, "you", " ".join(t for _, t in yours[:3]), "you", None)
    unknown = [p["id"] for p in live if not checks_known(p)]
    if unknown:
        return finish("waiting", "reviewers", "The checks of the newest commit of %s are not in yet." % ", ".join(unknown),
                      "reviewers", "--watch")
    running = [c["name"] for p in live for c in p["checks"] if c["state"] == "running"]
    if running:
        return finish("waiting", "reviewers", "Checks are running: %s." % ", ".join(running[:4]), "reviewers", "--watch")
    open_comments = [c for c in comments if c["state"] in OPEN_COMMENT]
    blocked = [p for p in live if p["state"] == "draft" or p["review"] == "changes-requested" or p.get("conflicts")
               or (p["review"] != "approved" and p.get("merge_state") not in ("clean", "has_hooks", "unstable"))]
    if not open_comments and not blocked:
        return finish("ready", "you", "Ready to merge: every check passes, the review allows it, nothing is open. "
                      "A person merges.", "you", None)
    if open_comments:
        return finish("waiting", "reviewers", "Waiting for the reviewers to answer %d comment(s)." % len(open_comments),
                      "reviewers", "--watch")
    return finish("waiting", "reviewers", "Waiting for a review of %s." % ", ".join(p["id"] for p in blocked),
                  "reviewers", "--watch")


def q(text):
    text = str(text)
    return text if text and all(ch.isalnum() or ch in "-_./#:" for ch in text) else '"%s"' % text.replace('"', '\\"')
