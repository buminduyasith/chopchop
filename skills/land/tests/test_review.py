"""Land step 3: review comments. Verdicts, the rules the script enforces, the reply checker, posting modes."""

import json
import unittest

from helpers import Base, check, git, inline
from landlib import replies

FIX = "Fixed in {commit}. refund() now refuses an empty reason (test `refuses_empty_reason`)."
DECLINE = "Not changing this. src/refund.py:2 already returns the reason as given, and spec.md R2 allows it."
ANSWER = "The reason is kept as typed, see src/refund.py:2."
PART = "Fixed in part. The empty check is in {commit}, and the length limit is a follow-up (spec.md R2)."


def fact():
    return [{"kind": "code", "ref": "app/src/refund.py:2", "says": "The reason is returned as given."}]


def item(verdict, reply=None, group=None, **extra):
    out = {"verdict": verdict, "why": "Read the code.", "facts": fact() if verdict != "none" else [], "reply": reply,
           "group": group, "risk": None, "changes_design": False, "follow_up": None}
    out.update(extra)
    return out


class ReplyCheckerTest(unittest.TestCase):
    def test_good_replies_pass(self):
        self.assertEqual(replies.check_reply("fix", FIX), [])
        self.assertEqual(replies.check_reply("fix", "Fixed in 1a2b3c4. The check now refuses 0 (test `refuses_zero`)."), [])
        self.assertEqual(replies.check_reply("decline", DECLINE), [])
        self.assertEqual(replies.check_reply("answer", ANSWER), [])
        self.assertEqual(replies.check_reply("part", PART), [])
        self.assertEqual(replies.check_reply("none", ""), [])

    def test_bad_replies_fail(self):
        def bad(verdict, text, word):
            found = replies.check_reply(verdict, text)
            self.assertTrue(any(word in p for p in found), "%r: %s" % (text, found))
        bad("fix", "Good catch! Fixed in {commit}. See src/refund.py:2.", "starts with")
        bad("fix", "Fixed in {commit}.", "one reason")
        bad("fix", "Fixed in {commit}. Great catch, see src/refund.py:2.", "Leave out")
        bad("decline", "We will not change this. src/refund.py:2 handles it.", "starts with")
        bad("decline", "Not changing this. It is fine as it is.", "proof")
        bad("answer", "Not changing this. See src/refund.py:2.", "answer starts")
        bad("answer", "Thanks for asking, it is at src/refund.py:2.", "Leave out")
        bad("answer", "Sorry, it is at src/refund.py:2.", "Leave out")
        bad("answer", "It is at src/refund.py:2 \u2014 the second line.", "long dash")
        bad("answer", "One at src/a.py:1. Two. Three. Four.", "three sentences")
        bad("none", "Thanks.", "no reply")
        bad("decline", "", "empty")

    def test_risk_words(self):
        self.assertEqual(replies.risk_of("This leaks the auth token in the log."), "security")
        self.assertEqual(replies.risk_of("The refund amount can go negative."), "money")
        self.assertEqual(replies.risk_of("This migration drops the old column."), "data")
        self.assertIsNone(replies.risk_of("Rename this variable."))


class ReviewTest(Base):
    def start(self, *threads, extra=None):
        self.set_pr(draft=False, checks=[check("build")], threads=threads)
        self.run_land("--start", "1")
        out = self.run_land("--pack")
        self.assertIn("Next:     start one chopchop:triager", out)
        return out

    def triage(self, items, groups=(), code=0):
        path = self.root / "triage.json"
        path.write_text(json.dumps({"mode": "land", "items": items, "groups": list(groups)}))
        return self.run_land("--triage", str(path), code=code)

    def comment(self, cid="app#12:r2001"):
        return next(c for c in self.land()["comments"] if c["id"] == cid)

    def test_pack_lists_the_comment_with_code_and_docs(self):
        self.start(inline(2001, "asha", "Reason can be empty.", line=2))
        with open(self.fpath / "work" / "land" / "pack.md") as fh:
            pack = fh.read()
        self.assertIn("### app#12:r2001", pack)
        self.assertIn("Reason can be empty.", pack)
        self.assertIn(">   2      return reason", pack)
        self.assertIn("spec.md", pack)
        self.assertIn("Mode: land", pack)
        self.assertEqual(self.comment()["state"], "checking")

    def test_fix_verdict_is_fixed_committed_pushed_and_replied(self):
        self.start(inline(2001, "asha", "Reason can be empty."), inline(2002, "lee", "Empty reason is let through.", line=1))
        self.triage({"app#12:r2001": item("fix", FIX, "G1"), "app#12:r2002": item("fix", FIX, "G1")},
                    [{"id": "G1", "title": "Empty reason", "fix": "Refuse it.", "files": ["app/src/refund.py"]}])
        land = self.land()
        self.assertEqual({c["state"] for c in land["comments"]}, {"fixing"})
        self.assertEqual(land["next"]["cmd"], "--fix-group G1")
        out = self.run_land("--fix-group", "G1")
        with open(self.fpath / "work" / "land" / "fix" / "G1.md") as fh:
            brief = fh.read()
        self.assertIn("app#12:r2001", brief)
        self.assertIn("app#12:r2002", brief)
        self.assertIn("--commit-group G1", out)
        (self.repo / "src" / "refund.py").write_text("def refund(reason):\n    assert reason\n    return reason\n")
        self.run_land("--commit-group", "G1", "--message", "fix: refuse an empty reason")
        sha = git(self.repo, "rev-parse", "--short", "HEAD")
        self.assertEqual(git(self.root / "app.git", "rev-parse", "--short", "feature/PAY-120-refund-reason"), sha)
        self.assertEqual(len(git(self.repo, "log", "--format=%h", "dev..HEAD").splitlines()), 2)  # one fix commit
        c = self.comment()
        # land.replies all: the replies go out with the commit, nobody can hold them (trial 2, row 8)
        self.assertEqual((c["state"], c["commit"]), ("replied", sha))
        self.assertTrue(c["reply"].startswith("Fixed in %s." % sha))
        out = self.run_land("--post")
        self.assertEqual(len(self.posts()), 2)  # one reply each, posted once
        self.assertIn("replies", self.posts()[0][1])
        self.assertEqual(self.comment()["state"], "replied")
        self.assertIn("reply", [e["kind"] for e in self.events()])

    def test_decline_answer_none(self):
        self.start(inline(2001, "asha", "This name is odd."), inline(2002, "lee", "Why keep it as typed?", line=1),
                   inline(2003, "bot", "Looks fine.", line=1))
        self.triage({"app#12:r2001": item("decline", DECLINE), "app#12:r2002": item("answer", ANSWER),
                     "app#12:r2003": item("none", "")})
        states = {c["id"]: c["state"] for c in self.land()["comments"]}
        self.assertEqual(states, {"app#12:r2001": "replied", "app#12:r2002": "replied", "app#12:r2003": "done"})
        self.run_land("--post")                       # nothing left to post
        self.assertEqual(len(self.posts()), 2)
        self.assertEqual(self.comment()["pushed_back"], 1)

    def test_part_adds_a_follow_up_to_the_pr_text(self):
        self.start(inline(2001, "asha", "Check the reason is not empty and not too long."))
        self.triage({"app#12:r2001": item("part", PART, "G1", follow_up="Limit the reason to 200 letters.")},
                    [{"id": "G1", "title": "Empty reason"}])
        self.run_land("--fix-group", "G1")
        (self.repo / "src" / "refund.py").write_text("def refund(reason):\n    assert reason\n    return reason\n")
        self.run_land("--commit-group", "G1", "--message", "fix: refuse an empty reason")
        self.run_land("--post")
        body = self.load_world()["prs"]["acme/app#12"]["body"]
        self.assertIn("### Follow-ups", body)
        self.assertIn("Limit the reason to 200 letters.", body)
        self.assertEqual(self.land()["follow_ups"][0]["comment"], "app#12:r2001")

    def test_to_you_posts_nothing_and_waits_for_the_user(self):
        self.start(inline(2001, "asha", "Should this be a new service instead?"))
        self.triage({"app#12:r2001": item("to_you", "Not changing this. The design in spec.md keeps it here.",
                                          changes_design=True)})
        land = self.land()
        self.assertEqual((land["state"], land["waiting_on"]), ("to_you", "you"))
        self.run_land("--post")
        self.assertEqual(self.posts(), [])
        out = self.run_land("--decide", "app#12:r2001", "post")
        self.assertIn("Posted:", out)
        self.assertEqual(len(self.posts()), 1)

    def test_the_user_can_say_fix_it_or_give_own_words(self):
        self.start(inline(2001, "asha", "Should this be a new service instead?"),
                   inline(2002, "lee", "Is this the right place?", line=1))
        self.triage({"app#12:r2001": item("to_you", None, changes_design=True),
                     "app#12:r2002": item("to_you", None, changes_design=True)})
        self.run_land("--decide", "app#12:r2001", "fix", "--text", "Move the check into a helper.")
        c = self.comment()
        self.assertEqual((c["state"], c["verdict"]), ("fixing", "fix"))
        self.run_land("--decide", "app#12:r2002", "reply", "--text", "Yes, we keep it here for now!")
        self.assertIn("body=Yes, we keep it here for now!", self.posts()[0])

    def test_a_fix_the_user_decided_replies_with_proof(self):
        # trial 2, row 12: "Fixed in 4842dc99. The change does what the comment asks." gave no proof
        self.start(inline(2001, "asha", "Should this be a new service instead?"))
        self.triage({"app#12:r2001": item("to_you", None, changes_design=True)})
        self.run_land("--decide", "app#12:r2001", "fix", "--text", "Move the check into a helper.")
        self.run_land("--fix-group", self.comment()["group"])
        (self.repo / "src" / "refund.py").write_text("def refund(reason):\n    return check(reason)\n")
        self.run_land("--commit-group", self.comment()["group"], "--message", "refactor: a helper for the check")
        c = self.comment()
        self.assertEqual(c["state"], "replied")
        self.assertRegex(c["reply"], r"^Fixed in [0-9a-f]{7,}\. It changes `src/refund.py`\.$")
        self.assertNotIn("does what the comment asks", c["reply"])

    def test_the_waiting_text_names_the_author_not_an_id(self):
        self.start(inline(2001, "asha", "Should this be a new service instead?"))
        self.triage({"app#12:r2001": item("to_you", None, changes_design=True)})
        text = self.land()["text"]
        self.assertIn('A comment from asha on app#12 needs your call: "Should this be a new service instead?"', text)
        self.assertNotIn("app#12:r2001 from", text)

    def test_a_drafted_reply_for_the_user_has_three_sentences_at_most(self):
        self.start(inline(2001, "asha", "Why keep it?"))
        long = "Not changing this. One. Two. Three."
        out = self.triage({"app#12:r2001": item("to_you", long, changes_design=True)}, code=2)
        self.assertIn("the suggested reply has 4 sentences", out)

    def test_security_comment_is_never_declined_by_itself(self):
        self.start(inline(2001, "asha", "This logs the auth token."))
        self.triage({"app#12:r2001": item("decline", DECLINE)})
        c = self.comment()
        self.assertEqual((c["verdict"], c["state"], c["suggested"]), ("to_you", "to_you", "decline"))
        self.assertIn("security", c["why"])

    def test_a_flagged_risk_goes_to_the_user_too(self):
        self.start(inline(2001, "asha", "Is this ok?"))
        self.triage({"app#12:r2001": item("decline", DECLINE, risk="data")})
        self.assertEqual(self.comment()["state"], "to_you")

    def test_push_back_limit(self):
        self.start(inline(2001, "asha", "This name is odd."))
        self.triage({"app#12:r2001": item("decline", DECLINE)})
        self.run_land("--post")
        self.assertEqual(self.comment()["pushed_back"], 1)
        # our reply shows up, then the reviewer says no again
        ours = ("bumindu", DECLINE)
        self.set_pr(draft=False, checks=[check("build")],
                    threads=[inline(2001, "asha", "This name is odd.", replies=[ours, ("asha", "I still think so.")])])
        self.run_land("--refresh")
        self.assertEqual(self.comment()["state"], "new")
        self.run_land("--pack")
        with open(self.fpath / "work" / "land" / "pack.md") as fh:
            self.assertIn("Pushed back so far: 1 of 1.", fh.read())
        self.triage({"app#12:r2001": item("decline", DECLINE)})
        c = self.comment()
        self.assertEqual(c["state"], "to_you")
        self.assertIn("pushed back 1 time", c["why"])

    def test_a_solo_developer_reviews_their_own_pr(self):
        # trial 1, issue 13: the PR author, chopchop and the reviewer are one login (bumindu)
        self.start(inline(2001, "bumindu", "Why keep it?"), inline(2002, "bumindu", "Say 1 KiB here.", line=1))
        self.assertEqual({c["id"] for c in self.land()["comments"]}, {"app#12:r2001", "app#12:r2002"})
        self.triage({"app#12:r2001": item("answer", ANSWER), "app#12:r2002": item("none", "")})
        self.run_land("--post")
        self.assertEqual(len(self.posts()), 1)
        self.assertIn("20010", self.land()["posted_ids"])
        # our reply shows up in the thread: it is ours by id, so nothing opens again
        self.set_pr(draft=False, checks=[check("build")],
                    threads=[inline(2001, "bumindu", "Why keep it?", replies=[("bumindu", ANSWER)]),
                             inline(2002, "bumindu", "Say 1 KiB here.", line=1)])
        self.run_land("--refresh")
        self.assertEqual(self.comment()["state"], "replied")
        # the same login answers after our reply: that is the reviewer speaking, so it opens again
        self.set_pr(draft=False, checks=[check("build")],
                    threads=[inline(2001, "bumindu", "Why keep it?", replies=[("bumindu", ANSWER),
                                                                               ("bumindu", "Still not sure.")])])
        self.run_land("--refresh")
        self.assertEqual(self.comment()["state"], "new")

    def test_our_own_general_reply_is_never_a_comment(self):
        self.start(inline(2001, "asha", "Why keep it?"))
        land_json = self.fpath / "work" / "land.json"
        land = json.loads(land_json.read_text())
        land["posted_ids"] = ["555"]
        land_json.write_text(json.dumps(land))
        at = "2026-12-03T09:00:00Z"
        self.set_pr(draft=False, checks=[check("build")], threads=[inline(2001, "asha", "Why keep it?")],
                    comments=[{"databaseId": 555, "author": {"login": "bumindu", "__typename": "User"},
                               "body": "Fixed in abc1234. See src/refund.py:2.", "createdAt": at, "updatedAt": at,
                               "url": "https://github.com/acme/app/pull/12#issuecomment-555"},
                              {"databaseId": 556, "author": {"login": "bumindu", "__typename": "User"},
                               "body": "Please also log the reason.", "createdAt": at, "updatedAt": at,
                               "url": "https://github.com/acme/app/pull/12#issuecomment-556"}])
        self.run_land("--refresh")
        ids = {c["id"] for c in self.land()["comments"]}
        self.assertNotIn("app#12:c555", ids)
        self.assertIn("app#12:c556", ids)

    def test_land_ignore_still_drops_a_login(self):
        cfg = self.ws / "chopchop.yaml"
        cfg.write_text(cfg.read_text() + "land:\n  ignore: [bumindu]\n")
        self.start(inline(2001, "bumindu", "Why keep it?"), inline(2002, "asha", "Why?", line=1))
        self.assertEqual([c["id"] for c in self.land()["comments"]], ["app#12:r2002"])

    def test_a_fix_the_user_asks_for_goes_through_land(self):
        # trial 1, issue 23: the chat wrote and pushed the CHANGES fix itself. Now land takes it.
        self.set_pr(draft=False, checks=[check("build")])
        self.run_land("--start", "1")
        out = self.run_land("--fix-request", "app#12", "--text", "Add the PR number to the CHANGES line.")
        self.assertIn("Next:     --fix-group G1", out)
        out = self.run_land("--fix-group", "G1")
        with open(self.fpath / "work" / "land" / "fix" / "G1.md") as fh:
            brief = fh.read()
        self.assertIn("Add the PR number to the CHANGES line.", brief)
        self.assertIn("No review comment goes with this fix.", brief)
        self.assertNotIn("the user asked", " ".join(e["text"] for e in self.events()))  # trial 2, row 12
        self.assertIn("--commit-group G1", out)
        (self.repo / "CHANGES.md").write_text("- A refund keeps its reason (#12).\n")
        self.run_land("--commit-group", "G1", "--message", "docs: add the PR number to the changelog")
        sha = git(self.repo, "rev-parse", "--short", "HEAD")
        self.assertEqual(git(self.root / "app.git", "rev-parse", "--short", "feature/PAY-120-refund-reason"), sha)
        self.assertEqual(self.land()["groups"][0]["commit"], sha)
        self.assertEqual(self.posts(), [])                       # nothing to reply to
        self.run_land("--commit-group", "G1", "--message", "again", code=2)   # done once
        self.run_land("--fix-request", "app#12", code=2)                       # needs the words

    def test_our_own_reply_does_not_reopen_the_comment(self):
        self.start(inline(2001, "asha", "Why keep it?"))
        self.triage({"app#12:r2001": item("answer", ANSWER)})
        self.run_land("--post")
        self.set_pr(draft=False, checks=[check("build")],
                    threads=[inline(2001, "asha", "Why keep it?", replies=[("bumindu", ANSWER)])])
        self.run_land("--refresh")
        self.assertEqual(self.comment()["state"], "replied")

    def test_a_bad_reply_goes_back_to_the_triager_once_then_to_the_user(self):
        self.start(inline(2001, "asha", "Why keep it?"))
        out = self.triage({"app#12:r2001": item("answer", "Great question! It is kept.")}, code=2)
        self.assertIn("Problem:", out)
        self.assertIn("send these problems to the same triager once", out)
        self.assertEqual(self.comment()["state"], "checking")
        self.triage({"app#12:r2001": item("answer", "Thanks, it is kept.")})
        c = self.comment()
        self.assertEqual(c["state"], "to_you")
        self.assertIn("could not write a reply", c["why"])

    def test_reply_modes(self):
        threads = (inline(2001, "asha", "Reason can be empty."), inline(2002, "lee", "Why keep it?", line=1))
        answers = {"app#12:r2001": item("fix", FIX, "G1"), "app#12:r2002": item("answer", ANSWER)}

        def run(mode):
            self.posts_before = len(self.posts())
            cfg = (self.ws / "chopchop.yaml").read_text().split("land:")[0]
            (self.ws / "chopchop.yaml").write_text(cfg + "land:\n  replies: %s\n" % mode)
            land_json = self.fpath / "work" / "land.json"
            if land_json.exists():
                land_json.unlink()
            self.start(*threads)
            self.triage(answers, [{"id": "G1", "title": "Empty"}])
            self.run_land("--fix-group", "G1")
            src = self.repo / "src" / "refund.py"
            src.write_text(src.read_text() + "# %s\n" % mode)
            self.run_land("--commit-group", "G1", "--message", "fix: %s" % mode)
            return self.run_land("--post")

        out = run("ask")
        self.assertEqual(len(self.posts()), 0)
        self.assertIn("Only after a yes: --post app#12:r2001,app#12:r2002 --yes", out)
        self.assertEqual(self.land()["waiting_on"], "you")
        self.run_land("--post", "app#12:r2002", "--yes")
        self.assertEqual(len(self.posts()), 1)

        out = run("fixed")
        self.assertEqual(len(self.posts()) - self.posts_before, 1)
        self.assertIn("Waiting:  app#12:r2002", out)

        run("all")
        self.assertEqual(len(self.posts()) - self.posts_before, 2)

    def test_fix_reviews_off_leaves_comments_to_the_user(self):
        cfg = (self.ws / "chopchop.yaml").read_text() + "land:\n  fix_reviews: false\n"
        (self.ws / "chopchop.yaml").write_text(cfg)
        self.set_pr(draft=False, checks=[check("build")], threads=[inline(2001, "asha", "Reason can be empty.")])
        self.run_land("--start", "1")
        self.assertEqual(self.land()["waiting_on"], "you")
        self.assertIn("the comments skill", self.land()["text"])

    def test_all_three_kinds_are_read_and_packed_together(self):
        # trial 2, row 2: a PR conversation comment that changed the design was not triaged
        at = "2099-01-01T00:00:00Z"   # the conversation comment is brand new: still settling
        general = {"databaseId": 701, "author": {"login": "lee", "__typename": "User"},
                   "body": "Drop the new flag, use the config.", "isMinimized": False, "createdAt": at,
                   "updatedAt": at, "url": "https://github.com/acme/app/pull/12#issuecomment-701"}
        review = {"databaseId": 801, "author": {"login": "asha", "__typename": "User"}, "state": "COMMENTED",
                  "body": "The flag name is odd.", "submittedAt": "2026-12-03T09:00:00Z",
                  "updatedAt": "2026-12-03T09:00:00Z", "url": "https://github.com/acme/app/pull/12#pullrequestreview-801"}
        self.set_pr(draft=False, checks=[check("build")], threads=[inline(2001, "asha", "Reason can be empty.")],
                    reviews=[review], comments=[general])
        self.run_land("--start", "1")
        kinds = {c["id"]: c["kind"] for c in self.land()["comments"]}
        self.assertEqual(kinds, {"app#12:r2001": "inline", "app#12:v801": "review", "app#12:c701": "general"})
        self.run_land("--pack")
        with open(self.fpath / "work" / "land" / "pack.md") as fh:
            pack = fh.read()
        for cid in kinds:
            self.assertIn("### %s" % cid, pack)
        self.assertIn("Drop the new flag", pack)

    def test_a_general_comment_waits_until_it_is_quiet(self):
        general = {"databaseId": 700, "author": {"login": "asha", "__typename": "User"}, "body": "Add a changelog line?",
                   "isMinimized": False, "createdAt": "2099-01-01T00:00:00Z", "updatedAt": "2099-01-01T00:00:00Z",
                   "url": "https://github.com/acme/app/pull/12#issuecomment-700"}
        self.set_pr(draft=False, checks=[check("build")], comments=[general])
        self.run_land("--start", "1")
        out = self.run_land("--pack")
        self.assertIn("no comment waits", out)


if __name__ == "__main__":
    unittest.main()
