#!/usr/bin/env python3
"""Lessons: turn what went wrong in one run into a small, checked lesson for the next.

Usage
  chopchop_lessons.py [FEATURE]                        the open proposals, one line each, and the next move
  chopchop_lessons.py --retro FEATURE                  write the retro pack for the retro agent
  chopchop_lessons.py --retro FEATURE --write FILE     check the agent's proposals and mark them proposed
  chopchop_lessons.py --take ID [ID ...] [--by NAME] [--why TEXT]
  chopchop_lessons.py --drop ID [ID ...] --why TEXT [--by NAME]
  chopchop_lessons.py --stale                          put learned rules that match nothing up for removal
  chopchop_lessons.py --numbers FEATURE                compute and write the feature's numbers
  chopchop_lessons.py --trend                          the numbers of every feature
  chopchop_lessons.py --log                            the newest lines of lessons/log.md
  chopchop_lessons.py --add FILE                       write a lesson candidate from a JSON file

Every command takes --workspace PATH and --json. Learning follows `learning.lessons` in
chopchop.yaml: ask (a proposal waits for a yes), auto (taken at once) or off (nothing).
Needs the tasks skill next to it. Standard library only.
"""

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
TASKS_SCRIPTS = HERE.parents[1] / "tasks" / "scripts"
if not (TASKS_SCRIPTS / "chopchoplib" / "lessons.py").is_file():
    sys.exit("Error: lessons needs the tasks skill next to it (%s not found)." % TASKS_SCRIPTS)
sys.path.insert(0, str(TASKS_SCRIPTS))

from chopchoplib import config as configlib  # noqa: E402
from chopchoplib import features, lessons  # noqa: E402
from chopchoplib.features import FeatureError  # noqa: E402
from chopchoplib.lessons import LessonError  # noqa: E402


class UsageError(Exception):
    pass


def load_cfg(ws):
    try:
        return configlib.load(ws, strict=False)
    except configlib.ConfigError:
        return None


def emit(args, data, lines):
    if args.json:
        print(json.dumps(data, indent=2, ensure_ascii=False, default=str))
    else:
        print("\n".join(lines))


def one_line(item):
    prop = item.get("proposal") or {}
    text = prop.get("rule") or prop.get("text") or ""
    where = prop.get("lands_in") or "?"
    if prop.get("repo") and where == lessons.RULES:
        where += " [%s]" % prop["repo"]
    if prop.get("for"):
        where += " for %s" % prop["for"]
    if prop.get("remove"):
        return "%s  remove %s: %s  (%s)" % (item["id"], prop.get("rule_id"), text, (item.get("retro") or {}).get("why") or "")
    return "%s  %s -> %s" % (item["id"], text, where)


def feature_of(ws, ref):
    return features.resolve(ws, ref)


# --------------------------------------------------------------------------- commands


def cmd_show(args, ws, cfg):
    mode = lessons.mode(ws, cfg)
    feature = feature_of(ws, args.feature).name if args.feature else None
    props = lessons.open_proposals(ws, feature)
    if feature:  # removal proposals have no feature: show them too
        props += [i for i in lessons.open_proposals(ws) if not i.get("feature")]
    cands = lessons.read_inbox(ws, feature=feature, state="candidate")
    lines = ["Lessons:  %s (learning.lessons)" % mode]
    if mode == "off":
        lines.append("Next:     nothing. Set learning.lessons to ask or auto in chopchop.yaml to learn.")
    lines.append("Open:     %d proposal(s), %d candidate(s) not checked yet" % (len(props), len(cands)))
    lines += ["  %s" % one_line(i) for i in props]
    if props:
        lines.append("Next:     --take ID, or --drop ID --why \"...\"")
    elif cands:
        by = sorted({c.get("feature") for c in cands if c.get("feature")})
        lines.append("Next:     --retro %s" % (by[0] if by else "<feature>"))
    elif mode != "off":
        lines.append("Next:     nothing to decide.")
    emit(args, {"mode": mode, "proposals": props, "candidates": cands}, lines)
    return 0


def cmd_retro(args, ws, cfg):
    feature = feature_of(ws, args.retro)
    if not lessons.enabled(ws, cfg):
        emit(args, {"mode": "off"}, ["Lessons are off (learning.lessons: off). Nothing to do."])
        return 0
    if args.write:
        try:
            data = json.loads(Path(args.write).read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            raise UsageError("Cannot read %s: %s" % (args.write, e))
        result = lessons.apply_retro(ws, feature, data, cfg=cfg)
        lines = ["Retro:    %s, %d proposal(s), %d dropped" % (feature.name, len(result["proposed"]), len(result["dropped"]))]
        lines += ["  %s" % one_line(i) for i in result["proposed"]]
        if result["taken"]:
            lines.append("Taken:    %d at once (learning.lessons: auto)" % len(result["taken"]))
            lines += ["  %s" % taken_line(t) for t in result["taken"]]
            lines.append("Next:     nothing to decide.")
        elif result["proposed"]:
            lines.append("Next:     ask yes or no for each one, then --take ID or --drop ID --why \"...\"")
        else:
            lines.append("Next:     nothing to decide.")
        emit(args, result, lines)
        return 0
    pack = lessons.retro_pack(ws, feature, cfg)
    if not pack["candidates"]:
        emit(args, pack, ["Retro:    %s has no lesson candidates. Nothing to do." % feature.name])
        return 0
    agent = cfg.agent("analyst") if cfg is not None else None
    lines = ["Retro:    %s, %d candidate(s)" % (feature.name, len(pack["candidates"])),
             "Pack:     %s" % pack["pack"],
             "Agent:    retro%s" % (" (model %s, effort %s)" % (agent.get("model"), agent.get("effort")) if agent else ""),
             "Next:     start one retro agent with the pack, then --retro %s --write %s" % (feature.number, pack["proposals"])]
    pack["agent"] = agent
    emit(args, pack, lines)
    return 0


def taken_line(t):
    if t.get("suggestion") is not None:
        return "%s  not written. Suggest to the user (%s): %s" % (t["id"], t["lands_in"], t["suggestion"])
    return "%s  written to %s%s" % (t["id"], t["written"], " as %s" % t["rule_id"] if t.get("rule_id") else "")


def cmd_take(args, ws, cfg):
    out = [lessons.take(ws, ref, by=args.by, why=args.why, cfg=cfg) for ref in args.take]
    lines = ["Taken:    %s" % taken_line(t) for t in out]
    if any(t.get("suggestion") is not None for t in out):
        lines.append("Note:     chopchop never edits the config or the team's documents. Show the suggestion.")
    emit(args, {"taken": out}, lines)
    return 0


def cmd_drop(args, ws, cfg):
    out = [lessons.drop(ws, ref, args.why, by=args.by) for ref in args.drop]
    emit(args, {"dropped": out}, ["Dropped:  %s (%s)" % (i["id"], i["why"]) for i in out]
         + ["Logged:   %s" % lessons.layout.workspace(ws).lessons_log])
    return 0


def cmd_stale(args, ws, cfg):
    made = lessons.propose_stale(ws, cfg)
    lines = ["Stale:    %d learned rule(s) put up for removal" % len(made)]
    lines += ["  %s" % one_line(i) for i in made]
    if made and lessons.mode(ws, cfg) == "ask":
        lines.append("Next:     ask yes or no, then --take ID (removes the rule) or --drop ID --why \"...\" (keeps it)")
    emit(args, {"proposals": made}, lines)
    return 0


def cmd_numbers(args, ws, cfg):
    feature = feature_of(ws, args.numbers)
    data = lessons.write_numbers(ws, feature)
    lines = ["Numbers:  %s" % feature.name]
    for key in ("hours_to_ready", "questions_asked", "review_comments", "fix_rounds", "ci_failed_after_local",
                "gate_changes"):
        lines.append("  %-22s %s" % (key, "none" if data.get(key) is None else json.dumps(data[key])))
    lines.append("Saved:    %s" % lessons.layout.feature(feature).numbers)
    emit(args, data, lines)
    return 0


def cmd_trend(args, ws, cfg):
    data = lessons.trend(ws)
    lines = ["Trend:    %d feature(s)" % len(data["features"])]
    for r in data["features"]:
        rc, fr = r.get("review_comments") or {}, r.get("fix_rounds") or {}
        lines.append("  %-40s ready %s h · comments/PR %s · fix rounds/task %s · CI fails %s" % (
            r["feature"], dash(r.get("hours_to_ready")), dash(rc.get("per_pr")), dash(fr.get("per_task")),
            dash(r.get("ci_failed_after_local"))))
    lines.append("Average:  %s" % ", ".join("%s %s" % (k, dash(v)) for k, v in data["average"].items()))
    emit(args, data, lines)
    return 0


def dash(v):
    return "-" if v is None else v


def cmd_log(args, ws, cfg):
    rows = lessons.read_log(ws)
    emit(args, {"log": rows}, ["Log:      %d line(s)" % len(rows)] + ["  %s" % r for r in rows])
    return 0


def cmd_add(args, ws, cfg):
    try:
        data = json.loads(Path(args.add).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise UsageError("Cannot read %s: %s" % (args.add, e))
    feature = data.get("feature")
    if feature:
        feature = feature_of(ws, feature).path
    item = lessons.write_candidate(ws, feature, data.get("signal"), data.get("source"), data.get("proposal"), cfg=cfg)
    if item is None:
        emit(args, {"written": None}, ["Lessons are off (learning.lessons: off). Nothing written."])
        return 0
    emit(args, item, ["Candidate: %s" % one_line(item)])
    return 0


# --------------------------------------------------------------------------- main


def build_parser():
    p = argparse.ArgumentParser(prog="chopchop_lessons.py", description="Small, checked lessons from each run.")
    p.add_argument("feature", nargs="?", help="a feature: number, epic key or part of the name")
    p.add_argument("--retro", metavar="FEATURE", help="write the retro pack of a feature")
    p.add_argument("--write", metavar="FILE", help="with --retro: the retro agent's proposals.json")
    p.add_argument("--take", nargs="+", metavar="ID", help="say yes to one or more proposals")
    p.add_argument("--drop", nargs="+", metavar="ID", help="say no to one or more proposals (needs --why)")
    p.add_argument("--why", help="why a lesson is taken or dropped")
    p.add_argument("--by", help="who decided")
    p.add_argument("--stale", action="store_true", help="put learned rules that match nothing up for removal")
    p.add_argument("--numbers", metavar="FEATURE", help="compute and write a feature's numbers")
    p.add_argument("--trend", action="store_true", help="the numbers of every feature")
    p.add_argument("--log", action="store_true", help="the newest lines of the log")
    p.add_argument("--add", metavar="FILE", help="write a lesson candidate from a JSON file")
    p.add_argument("--workspace", help="the _chopchop folder (default: found from here)")
    p.add_argument("--json", action="store_true", help="print JSON")
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    ws = configlib.find_workspace(args.workspace)
    cfg = load_cfg(ws)
    try:
        if args.write and not args.retro:
            raise UsageError("--write goes with --retro FEATURE.")
        if args.drop and not (args.why or "").strip():
            raise UsageError("Say why it is dropped: --drop ID --why \"...\".")
        if args.retro:
            return cmd_retro(args, ws, cfg)
        if args.take:
            return cmd_take(args, ws, cfg)
        if args.drop:
            return cmd_drop(args, ws, cfg)
        if args.stale:
            return cmd_stale(args, ws, cfg)
        if args.numbers:
            return cmd_numbers(args, ws, cfg)
        if args.trend:
            return cmd_trend(args, ws, cfg)
        if args.log:
            return cmd_log(args, ws, cfg)
        if args.add:
            return cmd_add(args, ws, cfg)
        return cmd_show(args, ws, cfg)
    except (UsageError, LessonError, FeatureError) as e:
        print("Error: %s" % e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
