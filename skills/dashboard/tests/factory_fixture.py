"""A workspace with one v1 feature and one v2 (factory) feature, in the exact data shapes of
docs/factory/CONTRACTS.md section 5. The other streams may not be merged yet, so the tests make
their files here.
"""

import json
from pathlib import Path

V1 = "001-OLD-7-old-export"
V2 = "002-PAY-120-refund-reason"
V2_BARE = "003-IDEA-4-empty-start"
LESSON = "20261203-120500-002-1"

TRIAGE = {"version": 1, "updated": "2026-12-03T10:00:00", "mode": "locked",
          "size": "small", "has_states": False, "ready": False,
          "stories": [
              {"id": "PAY-121", "verdict": "fits", "plain": "The refund API can take a reason.", "repos": ["payments-api"],
               "touches": ["payments-api/src/refund/RefundService.java"],
               "evidence": ["payments-api/src/refund/RefundService.java:42"], "reason": None, "added": False},
              {"id": "GAP-1", "verdict": "gap", "plain": "The reason needs a column in refunds.", "repos": ["payments-api"],
               "touches": [], "evidence": ["payments-api/db/V12__refunds.sql:3"], "reason": None, "added": True},
              {"id": "PAY-122", "verdict": "extra", "plain": "Refund export exists already.", "repos": [],
               "touches": [], "evidence": [], "reason": "The export job already has the column.", "added": False},
              {"id": "PAY-123", "verdict": "unclear", "plain": "Who may see the reason is not said.", "repos": [],
               "touches": [], "evidence": [], "reason": None, "added": False}],
          "questions": [
              {"id": "Q2", "story": "PAY-121", "text": "Max length?", "why": "The column needs a size.",
               "ask": "dev", "options": ["200", "500"], "blocking": False, "state": "answered", "answer": "200", "by": "you"},
              {"id": "Q1", "story": "PAY-123", "text": "Who may read the refund reason?", "why": "Support and finance both read refunds.",
               "ask": "dev", "options": ["Support only", "Support and finance"], "blocking": True,
               "state": "open", "answer": None, "by": None}],
          "open": {"clash": 0, "unclear": 1, "dev": 1, "ba": 0}}

REVIEW = {"version": 1, "task": "T01", "repo": "payments-api", "rounds": 2, "updated": "2026-12-03T11:00:00",
          "verdict": "fixed",
          "rules": [{"id": "all:R1", "level": "must", "files": ["src/refund/RefundService.java"], "result": "pass", "findings": []},
                    {"id": "payments-api:R1", "level": "must", "files": ["src/refund/RefundService.java"], "result": "broken",
                     "findings": ["F2"]},
                    {"id": "all:R2", "level": "should", "files": ["db/V12__refunds.sql"], "result": "note", "findings": []}],
          "base": [{"id": "B2", "result": "pass", "findings": []}, {"id": "B18", "result": "off", "findings": []}],
          "reviewers": [{"name": "base", "rounds": 2}, {"name": "security", "rounds": 1}],
          "findings": [{"id": "F2", "rule": "payments-api:R1", "reviewer": "base", "group": "fix", "severity": "high",
                        "file": "src/refund/RefundService.java", "line": 42, "text": "reason is not checked for null.",
                        "state": "fixed", "commit": None}],
          "notes": ["all:R2 (should): the migration cannot run twice. Left as a note."]}

LAND = {"version": 1, "updated": "2026-12-03T12:00:00",
        "watch": {"on": True, "since": "2026-12-03T11:30:00", "last": "2026-12-03T12:00:00"},
        "state": "to_you", "waiting_on": "you", "text": "One review comment needs your call.",
        "prs": [{"id": "payments-api#212", "repo": "payments-api", "url": "https://github.com/o/payments-api/pull/212",
                 "number": 212, "branch": "feature/PAY-120-refund-reason", "into": "dev", "order": 1,
                 "state": "draft", "review": "changes-requested", "behind_base": False, "conflicts": False,
                 "checks": [{"name": "build", "state": "fail", "tries": 1, "url": "https://ci.example/1",
                             "cause": "A test needs a reason.", "commit": None, "stopped": False},
                            {"name": "lint", "state": "pass", "tries": 0, "url": "javascript:alert(1)", "cause": None,
                             "commit": None, "stopped": False}]}],
        "comments": [{"id": "payments-api#212:r2001", "pr": "payments-api#212", "author": "asha", "bot": False,
                      "file": "src/refund/RefundService.java", "line": 42, "url": "https://github.com/o/payments-api/pull/212#r2001",
                      "body": "Reason can be empty.",
                      "facts": [{"kind": "code", "ref": "payments-api/src/refund/RefundService.java:42", "says": "No empty check."},
                                {"kind": "spec", "ref": "spec.md#rules R2", "says": "A reason is 3 to 200 letters."}],
                      "verdict": "fix", "why": "R2 in the spec says a reason is never empty.",
                      "reply": "Fixed in 1a2b3c4. RefundService now refuses an empty reason (test refuses_empty_reason).",
                      "commit": "1a2b3c4", "pushed_back": 0, "group": "G1", "follow_up": None, "state": "replied"},
                     {"id": "payments-api#212:r2002", "pr": "payments-api#212", "author": "lee", "bot": False,
                      "file": "src/refund/RefundService.java", "line": 50, "url": "https://github.com/o/payments-api/pull/212#r2002",
                      "body": "Should finance see the reason too? <script>x</script>",
                      "facts": [{"kind": "spec", "ref": "scope.md", "says": "Q1 is still open."}],
                      "verdict": "to_you", "why": "It changes who may read the data.",
                      "reply": "Not in this PR. The scope says support only.", "commit": None, "pushed_back": 0,
                      "group": None, "follow_up": None, "state": "to_you"}],
        "follow_ups": []}

PROOF = {"version": 1, "updated": "2026-12-03T11:40:00", "state": "done",
         "tests": {"new": 12, "total": 340, "passed": 340, "failed": 0,
                   "repos": {"payments-api": {"new": 12, "total": 340, "passed": 340, "failed": 0}}},
         "rules": {"checked": 14, "broken": 0, "notes": 1},
         "spec_match": {"built": 9, "partly": 1, "missing": 0, "rounds": 1,
                        "items": [{"id": "R2", "kind": "rule", "result": "built",
                                   "where": "payments-api/src/refund/RefundService.java:42", "note": None},
                                  {"id": "J1", "kind": "journey", "result": "partly", "where": None,
                                   "note": "The email step has no test."}]},
         "not_proved": ["The refund email was not sent in a test."],
         "pr_section": "### Proof\n- Tests: 12 new, 340 in all, all pass.\n"}

NUMBERS = {"version": 1, "feature": V2, "updated": "2026-12-04T09:00:00",
           "started": "2026-12-03T09:00:00", "ready": "2026-12-03T15:30:00", "hours_to_ready": 6.5,
           "questions_asked": 4,
           "review_comments": {"total": 8, "real": 3, "prs": 2, "per_pr": 4.0},
           "fix_rounds": {"tasks": 5, "total": 7, "per_task": 1.4},
           "ci_failed_after_local": 1,
           "gate_changes": {"scope": 0, "design": 1, "spec": 0}}


def lesson(lid=LESSON, state="proposed", feature=V2):
    return {"version": 1, "id": lid, "created": "2026-12-03T12:05:00",
            "feature": feature, "signal": "review_fix",
            "source": {"kind": "comment", "ref": "payments-api#212:r2001", "url": "https://github.com/o/payments-api/pull/212#r2001",
                       "text": "Reason can be empty."},
            "proposal": {"lands_in": "rules/learned.yaml", "repo": "payments-api", "for": "src/**/refund/**",
                         "rule": "A refund reason is checked for empty text.", "text": None},
            "state": state, "why": None, "decided_by": None, "decided": None}


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text if isinstance(text, str) else json.dumps(text, indent=2), encoding="utf-8")


def doc(title, status=None, extra=""):
    meta = "---\ntitle: %s\n%s%s---\n" % (title, "status: %s\n" % status if status else "", extra)
    return meta + "\n# %s\n\n## Summary\n\n- %s in short.\n" % (title, title)


def task(tid, status="todo"):
    return ("---\nid: %s\ntitle: Refund reason column\nrepo: payments-api\nstatus: %s\nwave: 1\n---\n\n"
            "# %s\n\n## Summary\n\n- Add the column.\n\n## Goal\n\nAdd the reason column.\n" % (tid, status, tid))


def build(root, lessons_mode="ask", full=True):
    """Make _chopchop/ under root. Returns the workspace path."""
    ws = Path(root) / "_chopchop"
    write(ws / "chopchop.yaml", "project:\n  name: payments\n  base_branch: dev\nrepos:\n  payments-api:\n"
                                "    path: ../payments-api\nlearning:\n  lessons: %s\n" % lessons_mode)
    # v1: right in _chopchop/, waits for the brief
    old = ws / V1
    write(old / "requirements" / "requirement.md", "---\nepic: OLD-7\ntitle: Old export\n---\n\n# Old export\n")
    write(old / "requirements" / "grooming.md", "---\nopen_dev: 0\nopen_ba: 0\n---\n\n# Grooming\n")
    write(old / "requirements" / "brief.md", doc("Old export brief", "draft"))
    # v2: in features/, built, proved and landing
    new = ws / "features" / V2
    write(new / "requirement.md", "---\nepic: PAY-120\ntitle: Refund reason\n---\n\n# Refund reason\n")
    write(new / "scope.md", doc("Refund reason scope", "approved", "approved_by: Ann\napproved_on: 2026-12-03\n"))
    write(new / "design.md", doc("Refund reason design", "approved", "approved_by: Lee\n"))
    write(new / "spec.md", doc("Refund reason spec", "approved", "approved_by: Ann\n"))
    write(new / "tasks" / "T01-reason-column.md", task("T01", "in-review"))
    if full:
        write(new / "proof.md", doc("Proof"))
        write(new / "land.md", doc("Land"))
        write(new / "work" / "triage" / "triage.json", TRIAGE)
        write(new / "work" / "reviews" / "T01.json", REVIEW)
        write(new / "work" / "land.json", LAND)
        write(new / "work" / "proof-data.json", PROOF)
        write(new / "work" / "numbers.json", NUMBERS)
        write(ws / "lessons" / "inbox" / ("%s.json" % LESSON), lesson())
        write(ws / "lessons" / "inbox" / "20261203-120600-002-2.json", lesson("20261203-120600-002-2", "candidate"))
        write(ws / "lessons" / "log.md", "# Lessons log\n\n- 2026-12-02 taken: a rule. Why: it was right.\n")
    # v2 with nothing but the requirement: every station is still to come
    write(ws / "features" / V2_BARE / "requirement.md", "---\nepic: IDEA-4\ntitle: Empty start\n---\n\n# Empty start\n")
    return ws
