"""A realistic factory workspace (v2) for the dashboard tests.

Two repos, the new config shape, the example rules, and seven features, one at each place a
person can meet on the line:

  001 PAY-120  triage, one open question for you
  002 IDEA-2   triage done, waiting at the scope gate for you
  003 PAY-130  waiting for the lead at the design gate
  004 PAY-140  build, one task stopped
  005 PAY-150  land, a failing check and a review comment for you
  006 PAY-160  land, ready to merge
  007 PAY-170  merged, two lessons wait for a yes or a no

The files are made the way the factory makes them: the real scripts and library functions where
they exist (stories ingest, groom triage and scope, rules and review reports, proof data, the land
state, lesson candidates and the retro). Only what an agent writes (checker reports, the scope
and design text, the spec, the triager's verdicts) is written here, in the CONTRACTS section 5
shapes. No network, no git, no gh.
"""

import json
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PLUGIN = HERE.parents[2]
SKILLS = PLUGIN / "skills"
for p in (SKILLS / "tasks" / "scripts", SKILLS / "land" / "scripts"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from chopchoplib import features, layout, lessons, proof, review, rules  # noqa: E402
from landlib import state as landstate  # noqa: E402

STORIES = SKILLS / "stories" / "scripts" / "chopchop_stories.py"
GROOM = SKILLS / "groom" / "scripts" / "chopchop_groom.py"
EXAMPLE = PLUGIN / "docs" / "factory" / "examples" / "platform" / "_chopchop.example"

CONFIG = """project:
  name: payments
  base_branch: dev
repos:
  payments-api:
    path: ../payments-api
  payments-web:
    path: ../payments-web
lines:
  factory:
    gates: { scope: you, design: lead, spec: you }
learning:
  lessons: ask
"""

REPO_FILES = {
    "payments-api": {"README.md": "# payments-api\n",
                     "src/refund/RefundService.java": "class RefundService {\n" + "  // line\n" * 60 + "}\n",
                     "src/export/ExportJob.java": "class ExportJob {\n" + "  // line\n" * 20 + "}\n"},
    "payments-web": {"README.md": "# payments-web\n",
                     "src/orders/OrderPage.tsx": "export function OrderPage() {\n" + "  // line\n" * 30 + "}\n"},
}
REPOS = ("payments-api", "payments-web")
EV_API = "payments-api/src/refund/RefundService.java:12"
EV_WEB = "payments-web/src/orders/OrderPage.tsx:8"

SCOPE_BODY = """# Scope

## Summary

- Support can add a short reason to every refund.
- The reason shows on the order page.
- Done means every new refund has a reason.

## What you get

Support writes why a refund was made, so the next person does not have to ask.

## What you see

A reason box on the refund form, and the reason on the order page.

## How to use it

1. Open the order.
2. Start a refund and write the reason.
3. Check the order page shows it.

## In scope

%s

## Out of scope

None.

## Rules

- A reason has 3 to 200 letters (PAY-121.AC1). For example: "ok" is refused.

## What we assumed

<!-- chopchop:assumed -->
<!-- /chopchop:assumed -->

## Story by story

<!-- chopchop:verdicts -->
<!-- /chopchop:verdicts -->

## Decisions

<!-- chopchop:answers -->
<!-- /chopchop:answers -->
"""

DESIGN = """# Design

## Summary

- One new column and one field on the refund form.

## 1. Summary and the ask

The lead approves one choice: the reason lives on the refund row.
"""

SPEC = """# Spec

## Summary

- Two work packages, one per repo.

## 4. Rules

<!-- chopchop:rules -->
R1 A reason has 3 to 200 letters.
<!-- /chopchop:rules -->
"""

FEATURES = {
    1: ("PAY-120", "Refund reason"),
    2: ("IDEA-2", "Let support export refunds as a file"),
    3: ("PAY-130", "Partial refunds"),
    4: ("PAY-140", "Refund limits"),
    5: ("PAY-150", "Refund notes for finance"),
    6: ("PAY-160", "Refund receipts"),
    7: ("PAY-170", "Refund search"),
}


def write(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text if isinstance(text, str) else json.dumps(text, indent=2), encoding="utf-8")
    return path


def run(script, *argv, ok=(0,)):
    out = subprocess.run([sys.executable, str(script)] + [str(a) for a in argv], capture_output=True, text=True,
                         stdin=subprocess.DEVNULL)
    if out.returncode not in ok:
        raise AssertionError("%s %s exit %s:\n%s%s" % (Path(script).name, " ".join(map(str, argv)), out.returncode,
                                                      out.stdout, out.stderr))
    return out.stdout


class Builder:
    def __init__(self, root):
        self.root = Path(root)
        self.ws = self.root / "_chopchop"
        self.tmp = self.root / "tmp"
        self.tmp.mkdir(parents=True, exist_ok=True)

    # ---------------------------------------------------------------- workspace

    def workspace(self):
        for repo, files in REPO_FILES.items():
            for rel, text in files.items():
                write(self.root / repo / rel, text)
        write(self.ws / "chopchop.yaml", CONFIG)
        for name in ("all.yaml", "payments-api.yaml"):
            shutil.copy(str(EXAMPLE / "rules" / name), str(write(self.ws / "rules" / name, "")))
        write(self.ws / "rules" / "learned.yaml", "rules: []\n")
        for d in ("notes", "lessons/inbox", "features"):
            (self.ws / d).mkdir(parents=True, exist_ok=True)

    def groom(self, n, *argv, ok=(0,)):
        return run(GROOM, n, *argv, "--workspace", self.ws, ok=ok)

    def feature(self, n):
        return features.resolve(self.ws, str(n))

    # ---------------------------------------------------------------- intake and triage

    def intake(self, n):
        key, title = FEATURES[n]
        if key.startswith("IDEA"):
            run(GROOM, "--idea", title + ". Finance asks for it every month.", "--title", title,
                "--workspace", self.ws)
            return self.feature(n)
        stories = [{"id": "%s-%d" % (key.split("-")[0], int(key.split("-")[1]) + i), "title": t, "type": "Story",
                    "status": "To Do", "description": d,
                    "acceptance_criteria": "- It works for support.\n- It shows on the order page."}
                   for i, (t, d) in enumerate([("Support adds a reason", "Support writes why a refund was made."),
                                               ("Show the reason", "The order page shows the reason."),
                                               ("Who may see it", "Some people may read the reason.")], 1)]
        data = {"epic": {"id": key, "title": title, "description": "Refunds need a reason.", "type": "Epic"},
                "stories": stories}
        run(STORIES, "--ingest", write(self.tmp / ("epic-%d.json" % n), data), "--workspace", self.ws)
        return self.feature(n)

    def report(self, f, unclear=False):
        """What a groomer agent writes for one repo (the checker report)."""
        ids = self.story_ids(f)
        stories = []
        for i, sid in enumerate(ids):
            if unclear and i == len(ids) - 1:
                stories.append({"id": sid, "verdict": "unclear", "plain": "Who may read the reason is not said.",
                                "touches": [], "evidence": []})
            else:
                stories.append({"id": sid, "verdict": "fits", "plain": "The refund service can take this.",
                                "touches": ["refund service"], "evidence": [EV_API]})
        stories.append({"id": "NEW-1", "verdict": "gap", "plain": "Refunds need a reason column.", "evidence": [EV_API]})
        questions = []
        if unclear:
            questions.append({"story": ids[-1], "text": "Who may read the refund reason?",
                              "why": "Support and finance both read refunds.", "ask": "dev",
                              "options": ["Support only", "Support and finance"]})
        return {"repo": "payments-api", "size": "medium", "size_why": "Two stories and one data change.",
                "has_states": False, "has_states_why": "Nothing moves between states.",
                "stories": stories, "questions": questions, "summary": ["It fits the refund service."], "risks": []}

    def story_ids(self, f):
        """The tracker stories of the feature. An idea has none: the checker only adds gaps."""
        key = FEATURES[f.number][0]
        if key.startswith("IDEA"):
            return []
        prefix, base = key.split("-")
        return ["%s-%d" % (prefix, int(base) + i) for i in (1, 2, 3)]

    def triage(self, f, unclear=False):
        self.groom(f.number, "--findings", write(self.tmp / ("report-%d.json" % f.number), self.report(f, unclear)))

    def scope(self, f, approve=None):
        """Start scope.md from the template, write its body as the groomer agent does, check it, approve it."""
        self.groom(f.number, "--scope", ok=(1,))
        fl = f.layout
        meta, _ = features.parse_front_matter(fl.scope.read_text(encoding="utf-8"))
        state = json.loads(fl.triage_json.read_text(encoding="utf-8"))
        ins = "\n".join("- %s %s" % (s["id"], s.get("plain") or "") for s in state["stories"]
                        if s.get("verdict") in ("fits", "gap"))
        fl.scope.write_text(features.render_front_matter(meta) + SCOPE_BODY % ins, encoding="utf-8")
        self.groom(f.number, "--scope")
        if approve:
            self.groom(f.number, "--approve", approve)

    # ---------------------------------------------------------------- design, spec, build

    def put(self, path, meta, body):
        write(path, features.render_front_matter(meta) + "\n" + body)

    def design(self, f, approved_by=None):
        meta = {"title": FEATURES[f.number][1] + " design", "status": "draft", "size": "medium"}
        if approved_by:
            meta.update(status="approved", approved_by=approved_by, approved_on="2026-12-03")
        self.put(f.layout.design, meta, DESIGN)

    def spec(self, f):
        fl = f.layout
        self.put(fl.spec, {"title": FEATURES[f.number][1] + " spec", "status": "approved", "approved_by": "Asha",
                           "approved_on": "2026-12-03"}, SPEC)
        write(fl.spec_json, {"status": "approved", "rules": [{"id": "R1", "text": "A reason has 3 to 200 letters."}]})

    def tasks(self, f, states):
        """Task files as the tasks skill writes them. states: {tid: status}."""
        for tid, status in states.items():
            repo = "payments-api" if tid == "T01" else "payments-web"
            self.put(f.layout.tasks_dir / ("%s-part.md" % tid),
                     {"id": tid, "title": "Part %s" % tid, "repo": repo, "status": status, "wave": 1},
                     "# %s\n\n## Summary\n\n- One part.\n\n## Goal\n\nBuild one part.\n" % tid)

    def auto(self, f, task_states, stopped_why=None, prs=False):
        """work/auto.json of the build loop. prs: the branches are pushed and one PR per repo is open."""
        tasks = {tid: {"state": st, "repo": "payments-api" if tid == "T01" else "payments-web", "round": 2}
                 for tid, st in task_states.items()}
        for tid, t in tasks.items():
            if t["state"] == "stopped":
                t["why"] = stopped_why
        write(f.layout.auto, {"version": 1, "started": "2026-12-03T09:00:00", "current": None, "queue": [],
                              "finished": None, "tasks": tasks,
                              "repos": {repo: ({"pushed": "2026-12-03T11:20:00", "pr": self.pr_url(f, repo, i)} if prs
                                               else {"pushed": False}) for i, repo in enumerate(REPOS, 1)},
                              "options": {"pr": "draft"}})

    def review_report(self, f, tid="T01", broken=True):
        """The review report of one task, made by the review library from two sorted rounds."""
        files = ["src/refund/RefundService.java", "db/migrations/V12__reason.sql"]
        match = rules.match(self.ws, "payments-api", files)
        first = {"fix": [{"what": "reason is not checked for null.", "rule": "payments-api:R1",
                          "file": files[0], "line": 42, "severity": "high"}]} if broken else {}
        first["note"] = [{"what": "The migration cannot run twice.", "rule": "all:R2", "file": files[1], "line": 1}]
        rep = review.build_report(tid, "payments-api", [first, {}], match)
        review.write_report(f.layout.review_report(tid), rep)
        return rep

    def proof(self, f):
        """Proof data as the check skill saves it: the rules numbers come from the review reports."""
        numbers = proof.rules_numbers(proof.review_reports(f))
        data = {"version": 1, "updated": "2026-12-03T11:40:00", "state": "done",
                "tests": {"new": 6, "total": 120, "passed": 120, "failed": 0,
                          "repos": {"payments-api": {"new": 6, "total": 120, "passed": 120, "failed": 0}}},
                "rules": {k: numbers.get(k) for k in ("checked", "broken", "notes")},
                "spec_match": {"built": 3, "partly": 1, "missing": 0, "rounds": 1,
                               "items": [{"id": "R1", "kind": "rule", "result": "built", "where": EV_API, "note": None},
                                         {"id": "J1", "kind": "journey", "result": "partly", "where": None,
                                          "note": "The order page step has no test."}]},
                "not_proved": ["The order page was not opened in a browser."]}
        data["pr_section"] = proof.section(data)
        proof.save(f, data)
        write(proof.human_path(f), "# Proof\n\n## Summary\n\n- 6 new tests, all pass.\n")

    # ---------------------------------------------------------------- land

    def pr_url(self, f, repo, order):
        return "https://github.com/acme/%s/pull/%d" % (repo, 200 + f.number * 10 + order)

    def land(self, f, kind):
        """land.json through the land library: PRs, checks and threads as gh gives them, the triager's
        verdicts as the land script stores them, then decide() picks the state and the next move."""
        key = FEATURES[f.number][0]
        branch = "feature/%s-%s" % (key, f.slug.split("-", 2)[-1] if f.slug else "x")
        land = landstate.new_land(f.name)
        land["me"] = "chopchop-bot"
        land["watch"] = {"on": True, "since": "2026-12-03T11:30:00", "last": "2026-12-03T12:00:00"}
        prs = []
        for order, repo in enumerate(REPOS, 1):
            num = 200 + f.number * 10 + order
            p = landstate.new_pr("%s#%d" % (repo, num), repo, self.pr_url(f, repo, order), num, branch, "dev", order)
            prs.append(p)
            land["prs"].append(p)
        if kind == "trouble":
            landstate.merge_checks(prs[0], [{"name": "build", "state": "fail", "url": "https://github.com/acme/r/1"},
                                            {"name": "lint", "state": "pass", "url": "https://github.com/acme/r/2"}])
            landstate.merge_checks(prs[1], [{"name": "build", "state": "pass", "url": "https://github.com/acme/r/3"}])
            prs[0]["checks"][0].update(tries=1, cause="RefundServiceTest needs a reason in its fixture.")
            prs[0]["review"] = "changes-requested"
            threads = [
                {"id": "%s:r1" % prs[0]["id"], "kind": "inline", "author": "asha", "file": "src/refund/RefundService.java",
                 "line": 42, "url": prs[0]["url"] + "#r1", "body": "Reason can be empty here.", "hash": "h1",
                 "created": "2026-12-03T11:40:00", "updated": "2026-12-03T11:40:00", "replies": []},
                {"id": "%s:r2" % prs[0]["id"], "kind": "inline", "author": "lee", "file": "src/refund/RefundService.java",
                 "line": 50, "url": prs[0]["url"] + "#r2", "body": "Should finance read the reason too?", "hash": "h2",
                 "created": "2026-12-03T11:41:00", "updated": "2026-12-03T11:41:00", "replies": []}]
            landstate.merge_threads(land, prs[0]["id"], threads, land["me"])
            fixed, ask = land["comments"]
            fixed.update(verdict="fix", why="R1 in the spec says a reason is never empty.",
                         facts=[{"kind": "spec", "ref": "spec.md#rules R1", "says": "A reason has 3 to 200 letters."}],
                         reply="Fixed in 1a2b3c4. RefundService now refuses an empty reason (test refusesEmptyReason).",
                         commit="1a2b3c4", group="G1", state="replied")
            ask.update(verdict="to_you", why="It changes who may read the data.", risk="data",
                       facts=[{"kind": "spec", "ref": "scope.md", "says": "Only support reads the reason."}],
                       reply="Not in this PR. The scope says only support reads the reason.", state="to_you")
        else:
            for p in prs:
                landstate.merge_checks(p, [{"name": "build", "state": "pass", "url": "https://github.com/acme/r/9"}])
                p.update(review="approved", merge_state="clean")
                if kind == "merged":
                    p["state"] = "merged"
        opts = {"check_tries": 3, "fix_checks": True, "fix_reviews": True, "replies": "all", "open_as": "draft"}
        landstate.decide(land, opts)
        landstate.save(f.layout.land_json, land)
        write(f.layout.land, "# Land\n\n## Summary\n\n- %s\n" % land["text"])
        return land

    # ---------------------------------------------------------------- lessons

    def lessons(self, f):
        """Two candidates from the land station, then the retro agent's answer applied by the library."""
        cands = [
            lessons.write_candidate(self.ws, f, "review_fix",
                                    {"kind": "comment", "ref": "payments-api#271:r1", "url": "https://github.com/acme/payments-api/pull/271#r1",
                                     "text": "Reason can be empty."},
                                    {"lands_in": "rules/learned.yaml", "repo": "payments-api", "for": "src/**/refund/**",
                                     "rule": "A refund reason is checked for empty text.", "text": None},
                                    when="2026-12-03T12:05:00"),
            lessons.write_candidate(self.ws, f, "decline_accepted",
                                    {"kind": "comment", "ref": "payments-api#271:r3", "url": None,
                                     "text": "Why not a new table?"},
                                    {"lands_in": "notes/learned.md", "repo": None, "for": None, "rule": None,
                                     "text": "Refund data stays on the refund row. A new table was declined in PR 271."},
                                    when="2026-12-03T12:06:00")]
        answer = {"proposals": [
            {"candidates": [cands[0]["id"]], "lands_in": "rules/learned.yaml", "repo": "payments-api",
             "for": "src/**/refund/**", "rule": "A refund reason is checked for empty text.", "text": None,
             "evidence": [EV_API], "why": "A reviewer had to ask for it."},
            {"candidates": [cands[1]["id"]], "lands_in": "notes/learned.md", "repo": None, "for": None, "rule": None,
             "text": "Refund data stays on the refund row. A new table was declined in PR 271.",
             "evidence": [], "why": "The reviewer accepted the reason."}], "dropped": []}
        lessons.apply_retro(self.ws, f, answer)
        return [c["id"] for c in cands]

    # ---------------------------------------------------------------- all of it

    def build(self):
        self.workspace()
        # 001: triage with an open question
        f1 = self.intake(1)
        self.triage(f1, unclear=True)
        # 002: an idea, triage done, the scope waits for you
        f2 = self.intake(2)
        self.triage(f2)
        self.scope(f2)
        # 003 to 007: the scope approved by a person
        done = {}
        for n in range(3, 8):
            f = self.intake(n)
            self.triage(f)
            self.scope(f, approve="Asha")
            done[n] = f
        # 003: the design waits for the lead
        self.design(done[3])
        # 004 to 007: the design approved by the lead, the spec by you
        for n in range(4, 8):
            self.design(done[n], approved_by="Lee")
            self.spec(done[n])
        # 004: build, T02 stopped
        self.tasks(done[4], {"T01": "done", "T02": "in-progress"})
        self.auto(done[4], {"T01": "committed", "T02": "stopped"}, "The checks failed 3 times: OrderPage.test.tsx.")
        self.review_report(done[4])
        # 005 to 007: built and proved, then land
        for n in range(5, 8):
            status = "done" if n == 7 else "in-review"     # land sets the tasks of a merged PR to done
            self.tasks(done[n], {"T01": status, "T02": status})
            self.auto(done[n], {"T01": "committed", "T02": "committed"}, prs=True)
            self.review_report(done[n])
            self.proof(done[n])
        self.land(done[5], "trouble")
        self.land(done[6], "ready")
        self.land(done[7], "merged")
        self.lesson_ids = self.lessons(done[7])
        for n in (6, 7):   # after the merge the factory writes the feature's numbers (lessons --numbers)
            lessons.write_numbers(self.ws, done[n])
        return self.ws


def build(root):
    """Make the workspace under root. Returns the Builder (its .ws is the _chopchop folder)."""
    b = Builder(root)
    b.build()
    return b
