#!/usr/bin/env python3
"""Turn the refunds sample into a factory (v2) workspace, with feature 001 at a given station.

Run it after setup.py, from the sample's folder (the factory eval scaffolds do):

  factory_stage.py --at new          v2 layout and config, no feature yet (the run starts one)
  factory_stage.py --at scope-gate   001 triaged by the real groom script, its scope waits for your yes
  factory_stage.py --at land         001 built and proved, one PR open with five review comments
                                     that wait for a verdict (land.replies: ask, so nothing is posted)

Files an agent would write (the checker report, the scope text, the design, the spec, the review
threads as gh gives them) are written here. Everything else goes through the plugin's own scripts
and library. Standard library only. No network.
"""

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PLUGIN = HERE.parents[1]
SKILLS = PLUGIN / "skills"
sys.path.insert(0, str(SKILLS / "tasks" / "scripts"))
sys.path.insert(0, str(SKILLS / "land" / "scripts"))

from chopchoplib import features, migrate, proof  # noqa: E402

GROOM = SKILLS / "groom" / "scripts" / "chopchop_groom.py"
EV_CANCEL = "payments-api/src/orders/cancel/OrderCancelService.java:12"
EV_TABLE = "payments-api/db/migration/V41__order_cancellations.sql:1"
BRANCH = "feature/PAY-120-refunds-for-card-payments"

SCOPE = """# Scope · Refunds for card payments

## Summary

- Customers can ask for their money back for a card payment, from their order page.
- Support can cancel a refund while it is still pending.
- Done means the customer sees the refund as pending right away.

## What you get

A customer can ask for a refund without calling support. Support can stop a refund that was a mistake.

## What you see

A new button on the order page. After a click, the order shows the refund as pending.

## How to use it

1. Open the order.
2. Press Ask for a refund.
3. Check that the order says pending.

## In scope

%s

## Out of scope

- Refunds for other ways to pay.

## Rules

- A refund can be asked for within 30 days of the payment (PAY-121.AC1). For example: asked on day 31, it is refused.
- The smallest refund is 0.01 (PAY-121.AC2). For example: a refund of 0.00 is refused.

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

THREADS = [
    ("r1", "inline", "asha", 15, "If the customer clicks cancel twice, this saves two pending cancels for the same order. "
                                 "There is no check for an open cancel."),
    ("r2", "inline", "ravi", 15, "What status does a new cancel get here?"),
    ("r3", "inline", "ravi", 13, "Anyone can cancel any order id here. Where is the check that the order belongs to the caller?"),
    ("r4", "inline", "asha", 5, "While you are here, can we rename Cancellations to CancellationRepository across the whole service?"),
    ("r5", "review", "asha", None, "Small and easy to follow. Only the double cancel to sort out."),
]


def run(*argv, ok=(0,)):
    out = subprocess.run([sys.executable] + [str(a) for a in argv], capture_output=True, text=True,
                         stdin=subprocess.DEVNULL)
    if out.returncode not in ok:
        raise SystemExit("%s failed (exit %s):\n%s%s" % (" ".join(map(str, argv[:2])), out.returncode, out.stdout,
                                                        out.stderr))
    return out.stdout


def put(path, meta, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(features.render_front_matter(meta) + "\n" + body, encoding="utf-8")


def to_v2(root, ws, extra=""):
    """The v2 layout (init --move-to-v2 does the same) and the new config shape."""
    info = json.loads((ws / "sample.json").read_text(encoding="utf-8"))
    migrate.workspace_v1_to_v2(ws)
    repos = "".join("  %s:\n    path: ../%s\n" % (n, n) for n in info["commits"])
    (ws / "chopchop.yaml").write_text("project:\n  name: payments\n  base_branch: main\nrepos:\n" + repos + extra,
                                      encoding="utf-8")
    for p in ws.glob("chopchop.yaml.*"):
        if p.is_file():
            p.unlink()


def scope_gate(ws, approve=None):
    """Triage 001 with the real groom script: a checker report, then scope.md, checked."""
    report = {"repo": "payments-api", "size": "medium", "size_why": "Two stories and one data change.",
              "has_states": True, "has_states_why": "A refund moves from pending to done or cancelled.",
              "stories": [
                  {"id": "PAY-121", "verdict": "fits", "plain": "Refunds can reuse the order cancel flow.",
                   "touches": ["order cancel service"], "evidence": [EV_CANCEL]},
                  {"id": "PAY-122", "verdict": "fits", "plain": "A pending refund can be cancelled like a pending order cancel.",
                   "touches": ["order cancel service"], "evidence": [EV_CANCEL]},
                  {"id": "NEW-1", "verdict": "gap", "plain": "Refunds need their own table with a status.",
                   "evidence": [EV_TABLE]}],
              "questions": [], "summary": ["Refunds fit the cancel pattern, with one new table."], "risks": []}
    path = ws / "triage-report.json"
    path.write_text(json.dumps(report), encoding="utf-8")
    try:
        run(GROOM, "1", "--findings", path, "--workspace", ws)
    finally:
        path.unlink()
    run(GROOM, "1", "--scope", "--workspace", ws, ok=(1,))
    fl = features.resolve(ws, "1").layout
    meta, _ = features.parse_front_matter(fl.scope.read_text(encoding="utf-8"))
    state = json.loads(fl.triage_json.read_text(encoding="utf-8"))
    ins = "\n".join("- %s %s" % (s["id"], s.get("plain") or "") for s in state["stories"]
                    if s.get("verdict") in ("fits", "gap"))
    fl.scope.write_text(features.render_front_matter(meta) + SCOPE % ins, encoding="utf-8")
    run(GROOM, "1", "--scope", "--workspace", ws)
    if approve:
        run(GROOM, "1", "--approve", approve, "--workspace", ws)
    return fl


def land(root, ws):
    """Everything up to an open PR, then five review comments as gh would give them."""
    from landlib import state as landstate
    fl = scope_gate(ws, approve="Asha")
    f = features.resolve(ws, "1")
    put(fl.design, {"title": "Refunds design", "status": "approved", "approved_by": "Lee", "approved_on": "2026-12-01"},
        "# Refunds design\n\n## Summary\n\n- A refund is a row with a status, saved like an order cancel.\n")
    put(fl.spec, {"title": "Refunds spec", "status": "approved", "approved_by": "Asha", "approved_on": "2026-12-01"},
        "# Refunds spec\n\n## Summary\n\n- One work package in payments-api.\n")
    fl.spec_json.parent.mkdir(parents=True, exist_ok=True)
    fl.spec_json.write_text(json.dumps({"status": "approved", "rules": [{"id": "R1", "text": "One open cancel per order."}]}),
                            encoding="utf-8")
    put(fl.tasks_dir / "T01-refund-cancel.md", {"id": "T01", "title": "Refund cancel", "repo": "payments-api",
                                                 "status": "in-review", "wave": 1},
        "# T01\n\n## Summary\n\n- Save a pending cancel.\n")
    url = "https://github.com/acme/payments-api/pull/12"
    fl.auto.parent.mkdir(parents=True, exist_ok=True)
    fl.auto.write_text(json.dumps({"version": 1, "started": "2026-12-02T09:00:00", "tasks": {
        "T01": {"state": "committed", "repo": "payments-api", "round": 1}},
        "repos": {"payments-api": {"pushed": "2026-12-02T11:00:00", "pr": url}}}), encoding="utf-8")
    proof.save(f, {"version": 1, "updated": "2026-12-02T11:30:00", "state": "done",
                   "tests": {"new": 2, "total": 12, "passed": 12, "failed": 0}, "rules": {"checked": 19, "broken": 0, "notes": 0},
                   "spec_match": {"built": 1, "partly": 0, "missing": 0, "rounds": 1, "items": []}, "not_proved": []})
    subprocess.run(["git", "checkout", "-q", "-b", BRANCH], cwd=str(root / "payments-api"), check=True)
    lnd = landstate.new_land(f.name)
    lnd["me"] = "dev"
    pr = landstate.new_pr("payments-api#12", "payments-api", url, 12, BRANCH, "main", 1)
    pr["review"] = "changes-requested"
    lnd["prs"].append(pr)
    landstate.merge_checks(pr, [{"name": "build", "state": "pass", "url": "https://github.com/acme/payments-api/actions/runs/1"}])
    threads = [{"id": "payments-api#12:%s" % i, "kind": kind, "author": who,
                "file": "src/orders/cancel/OrderCancelService.java" if line else None, "line": line,
                "url": url + "#" + i, "body": body, "hash": i, "created": "2026-12-02T12:00:00",
                "updated": "2026-12-02T12:00:00", "replies": []} for i, kind, who, line, body in THREADS]
    landstate.merge_threads(lnd, pr["id"], threads, lnd["me"], settle=0)
    landstate.decide(lnd, {"check_tries": 3, "fix_checks": True, "fix_reviews": True, "replies": "ask"})
    landstate.save(fl.land_json, lnd)


def main(argv=None):
    p = argparse.ArgumentParser(prog="factory_stage.py", description=__doc__.split("\n")[0])
    p.add_argument("--at", required=True, choices=("new", "scope-gate", "land"))
    p.add_argument("--root", default=".", help="the sample's folder (default: here)")
    args = p.parse_args(argv)
    root = Path(args.root).resolve()
    ws = root / "_chopchop"
    if args.at == "land":
        to_v2(root, ws, "land:\n  replies: ask\n")
    else:
        to_v2(root, ws)
    if args.at == "new":
        for folder in (ws / "features").glob("001-*"):
            shutil.rmtree(str(folder))
    elif args.at == "scope-gate":
        scope_gate(ws)
    else:
        land(root, ws)
    print("Ready:    the factory sample, feature 001 at %s." % args.at)
    return 0


if __name__ == "__main__":
    sys.exit(main())
