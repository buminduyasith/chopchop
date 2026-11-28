"""--skip N: save a stopped build on its own build branch, never push, go back, close the run, fail the item.

The step is saving while it runs, so a rerun carries on from where a stop left it: a clean tree is not
committed again, a closed run says so, and the item is failed once. Nothing is reset, cleaned or deleted.
Standard library only. Python 3.8+.
"""

import sys
from pathlib import Path

from listlib import AUTO, UsageError, emit, find_list, item_of, line, read_json, run_script
from chopchoplib import events, gitops, lists

if str(AUTO.parent) not in sys.path:
    sys.path.insert(0, str(AUTO.parent))          # auto's own path block then puts the code and tasks scripts on it

import chopchop_auto  # noqa: E402  (own_pending)
import chopchop_code  # noqa: E402  (git, current_branch)

WIP = "wip: feature %d failed, saved by chopchop"


def cmd_skip(args, ws):
    fl = find_list(ws, None)
    it, feature = item_of(ws, fl, args.skip)
    if feature is None:
        raise UsageError("Only a feature whose build stopped is saved and skipped.")
    run = read_json(feature.path / "work" / "auto.json")
    stopped = isinstance(run, dict) and any(t.get("state") == "stopped" for t in (run.get("tasks") or {}).values())
    if not (it["step"] == "saving" or (it["step"] == "building" and stopped)):
        raise UsageError("Only a feature whose build stopped is saved and skipped.")
    why = it.get("reason") or "the build stopped"          # set by --next from auto.json: 'T02 stopped: <why>'
    it["step"] = "saving"
    fl.save()
    lines = []
    for name, r in ((run or {}).get("repos") or {}).items():
        path, branch, back = Path(r["path"]), r["build_branch"], r.get("was_on")
        if not gitops.local_branch_exists(path, branch):
            lines.append(line("Saved", "%s: no build branch, nothing saved" % name))   # never a commit on base
            continue
        pending = chopchop_auto.own_pending(path, ws)       # leaves the workspace out
        on = chopchop_code.current_branch(path)
        if not pending:                                      # a rerun: the commit is made, maybe not the way back
            if on == branch and back and back != branch and chopchop_code.git(path, "checkout", "-q", back)[0] == 0:
                lines.append(line("Saved", "%s: nothing left to save, back on %s." % (name, back)))
            continue
        if on != branch:
            return stop_and_ask(args, fl, it, "%s is not on %s. Nothing was changed." % (name, branch))
        git = chopchop_code.git                              # never push here
        code, out, err = git(path, "add", "-A", "--", *[p["path"] for p in pending])
        if code == 0:
            code, out, err = git(path, "commit", "-q", "-m", WIP % it["feature"])
        if code != 0:
            return stop_and_ask(args, fl, it, "the commit failed in %s: %s" % (name, (err or out).strip()[-300:]))
        if back and back != branch and not chopchop_auto.own_pending(path, ws):
            git(path, "checkout", "-q", back)
        lines.append(line("Saved", "%s: %d files on %s, back on %s. Not pushed."
                          % (name, len(pending), branch, chopchop_code.current_branch(path))))
    if run and not run.get("closed"):
        run_script(AUTO, "--close", "failed", "--feature", str(it["feature"]), "--why", why, ws=ws)
        lines.append(line("Closed", "the auto run of %03d as failed" % it["feature"]))
    if (fl.state.get("asking") or {}).get("item") == it["n"]:
        fl.state["asking"] = None                            # a stop of an earlier --skip is answered now
    blocked = lists.end(fl, it, "failed", why)               # blocks later items that need it
    events.log(fl.folder, "list", "%03d %s failed: %s." % (it["feature"], it["title"], str(why).strip().rstrip(".")))
    waiting = fl.state.get("asking") or any(x["step"] == "blocked" for x in fl.state["items"])
    fl.state["status"] = "stopped" if waiting else "running"
    fl.save()
    lines += [line("Blocked", "%03d needs %03d" % (x["feature"], it["feature"])) for x in blocked]
    emit(args, fl.state, lines + [line("Next", "--next")])
    return 0


def stop_and_ask(args, fl, it, why):
    """The step stays saving, so a rerun of --skip carries on. Nothing is reset or deleted."""
    fl.state.update(status="stopped", asking={"item": it["n"], "kind": "skip", "why": why})
    fl.save()
    emit(args, fl.state, [line("Ask", why), line("Then", "fix it by hand, then --skip %d again" % it["feature"])])
    return 1
