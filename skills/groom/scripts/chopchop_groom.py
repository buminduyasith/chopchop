#!/usr/bin/env python3
"""Groom: triage a feature's stories, or an idea, against the code, interview the developer, write the scope.

Every story gets a verdict (fits, gap, extra, clash, unclear), and the result is scope.md for a
person to approve. triage.py has the rules, triage_cli.py the commands.

Usage
  chopchop_groom.py --idea "text" [--name short] [--title "..."]   start a feature from an idea
  chopchop_groom.py --prepare [REF] [--json]          everything the run needs, and where it stands
  chopchop_groom.py --mode locked|open [REF]          locked: never change the stories. open: suggest freely
  chopchop_groom.py --findings DIR|FILE [REF]         the groomer reports (a folder of them is merged)
  chopchop_groom.py --questions [dev|ba|all] [REF]    the open questions (ba: ready to paste)
  chopchop_groom.py --answer Q3 --text "..." [--by dev|ba] [--assume] [--verdict fits|extra] [REF]
  chopchop_groom.py --answers FILE [REF]              many answers at once
  chopchop_groom.py --ask-ba Q3,Q4 [REF]              the developer does not know: hand these to the BA
  chopchop_groom.py --add-question --text "...?" --why "..." [--story ID] [--ask ba] [--options "a|b"] [--blocking]
  chopchop_groom.py --round [REF]                     count one interview round
  chopchop_groom.py --rules FILE [REF]                for an idea: write the agreed rules as stories R1, R2...
  chopchop_groom.py --scope [REF] [--json]            start scope.md, or check it
  chopchop_groom.py --approve "Name" [--note "..."] [REF]   a person approves the scope
  chopchop_groom.py --feedback "notes" [--by Name] [REF]   notes on the scope: it is written again
  chopchop_groom.py --changed [REF]                   the stories changed in the tracker: open them again
  chopchop_groom.py --status [REF] [--json]

REF is a feature (number, epic key or part of the name). With one feature it can be left out.

Files, in _chopchop/features/<feature>/:
  requirement.md              the stories as the BA wrote them, or the idea as given (never edited here)
  work/triage.md              every story, its proof, every question and its answer
  work/triage/triage.json     the result as data
  work/triage/reports/        one report per repo, from the groomer agents
  scope.md                    what we build, in simple English. A person approves it.

Needs the tasks and stories skills next to it. Standard library only. Python 3.8+.
"""

import argparse
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILLS = HERE.parents[1]
TASKS = SKILLS / "tasks"
if not (TASKS / "scripts" / "chopchoplib" / "stage.py").is_file():
    sys.exit("Error: groom needs the tasks skill next to it (%s not found)." % TASKS)
sys.path.insert(0, str(TASKS / "scripts"))

from chopchoplib import config as configlib  # noqa: E402
from chopchoplib import events, features  # noqa: E402
from chopchoplib.config import ConfigError, find_workspace  # noqa: E402
from chopchoplib.features import FeatureError  # noqa: E402

sys.path.insert(0, str(HERE))
import triage_cli  # noqa: E402
from triage import Inputs, UsageError  # noqa: E402

STORIES_SCRIPT = SKILLS / "stories" / "scripts" / "chopchop_stories.py"


def emit(args, data, lines):
    if getattr(args, "json", False):
        print(json.dumps(data, indent=2, ensure_ascii=False, default=str))
    else:
        print("\n".join(lines))


# --------------------------------------------------------------------------- commands


def cmd_idea(args, ws):
    text = args.idea.strip()
    if len(text.split()) < 2:
        raise UsageError("Say the idea in a few words, for example: --idea \"let customers ask for a refund\"")
    number = features.next_number(ws)
    title = (args.title or re.split(r"(?<=[.!?])\s", text)[0]).strip().rstrip(".")
    if len(title) > 70:
        title = " ".join(title.split()[:10])
    title = title[:1].upper() + title[1:]
    data = {"epic": {"id": "IDEA-%d" % number, "title": title, "description": text, "provider": "idea", "type": "Idea"},
            "stories": []}
    ws.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False)
        tmp = fh.name
    cmd = [sys.executable, str(STORIES_SCRIPT), "--ingest", tmp, "--json", "--workspace", str(ws)]
    if args.name:
        cmd += ["--name", args.name]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    finally:
        try:
            Path(tmp).unlink()
        except OSError:
            pass
    if out.returncode != 0:
        raise UsageError("Could not create the feature: %s" % (out.stderr.strip() or out.stdout.strip()))
    report = json.loads(out.stdout)
    feature = features.resolve(ws, str(report["number"]))
    triage_cli.start_idea(feature, text, title)
    requirement = feature.layout.requirement
    emit(args, {"feature": feature.name, "number": feature.number, "epic": feature.epic, "file": str(requirement),
                "mode": "open"},
         ["Feature:  %s  (new, from an idea)" % feature.name, "File:     %s" % requirement,
          "Mode:     open. Suggestions are welcome.", "Next:     --prepare %d" % feature.number])
    return 0


def cmd_rules(args, ws):
    """An idea has no stories. Once the rules are agreed, write them as stories R1, R2... so later steps have ids."""
    feature = features.resolve(ws, args.ref or "")
    epic = str(feature.epic or "")
    if not epic.upper().startswith("IDEA"):
        raise UsageError("%s comes from the tracker (%s). Its stories are the BA's: --rules is only for ideas."
                         % (feature.name, epic or "no epic"))
    try:
        rows = json.loads(Path(args.rules).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise Inputs("Cannot read %s: %s" % (args.rules, e))
    if isinstance(rows, dict):
        rows = rows.get("rules")
    if not isinstance(rows, list) or not rows:
        raise Inputs('--rules needs a JSON list like [{"id": "R1", "title": "...", "acceptance_criteria": "- ...\\n- ..."}]')
    stories, seen = [], set()
    for i, r in enumerate(rows, 1):
        if not isinstance(r, dict) or not str(r.get("title") or "").strip():
            raise Inputs("rules[%d] needs a title: the rule in one short sentence" % i)
        rid = str(r.get("id") or "R%d" % i).strip().upper()
        if not re.match(r"^R\d+$", rid) or rid in seen:
            raise Inputs("rules[%d]: the id must be R1, R2 and so on, each used once (got %s)" % (i, rid))
        seen.add(rid)
        ac = r.get("acceptance_criteria")
        if isinstance(ac, list):
            ac = "\n".join("- %s" % a for a in ac)
        stories.append({"id": rid, "title": str(r["title"]).strip(), "type": "Rule", "provider": "idea", "parent": epic,
                        "description": str(r.get("description") or "").strip(), "acceptance_criteria": ac or None})
    idea = triage_cli.idea_of(feature)
    data = {"epic": {"id": epic, "title": idea.get("title") or feature.meta.get("title") or feature.slug,
                     "description": idea.get("text") or "", "provider": "idea", "type": "Idea"}, "stories": stories}
    if not data["epic"]["description"]:
        raise UsageError("The idea text is not saved for %s, so the rules cannot be added safely." % feature.name)
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False)
        tmp = fh.name
    try:
        out = subprocess.run([sys.executable, str(STORIES_SCRIPT), "--ingest", tmp, "--json", "--workspace", str(ws)],
                             capture_output=True, text=True, timeout=60)
    finally:
        try:
            Path(tmp).unlink()
        except OSError:
            pass
    if out.returncode != 0:
        raise UsageError("Could not write the rules: %s" % (out.stderr.strip() or out.stdout.strip()))
    triage_cli.agree_rules(feature, stories, args.source or "the agreed rules")
    events.log(feature, "groom", "%d rule(s) written as stories: %s" % (len(stories), ", ".join(s["id"] for s in stories)))
    requirement = feature.layout.requirement
    emit(args, {"feature": feature.name, "rules": [s["id"] for s in stories], "file": str(requirement)},
         ["Rules:    %s written to %s" % (", ".join(s["id"] for s in stories), requirement),
          "Next:     use these ids in the scope (In scope, Rules), then --scope"])
    return 0


# --------------------------------------------------------------------------- main


def build_parser():
    p = argparse.ArgumentParser(prog="chopchop_groom.py", description=__doc__.split("\n")[0],
                                formatter_class=argparse.RawDescriptionHelpFormatter,
                                epilog="\n".join(__doc__.split("\n")[2:]))
    p.add_argument("ref", nargs="?", default=None, help="the feature: number, epic key or part of the name")
    p.add_argument("--idea", metavar="TEXT", help="start a feature from an idea")
    p.add_argument("--name", help="with --idea: a short folder name")
    p.add_argument("--title", help="with --idea: the feature's title (default: the first sentence)")
    p.add_argument("--prepare", action="store_true")
    p.add_argument("--mode", metavar="MODE", help="locked or open")
    p.add_argument("--findings", metavar="FILE", help="the merged research, as JSON")
    p.add_argument("--rules", metavar="FILE", help="for an idea: the agreed rules, written as stories R1, R2...")
    p.add_argument("--source", help="with --rules: where the rules were agreed, like 'feature list 001'")
    p.add_argument("--questions", nargs="?", const="all", metavar="WHO", help="dev, ba or all")
    p.add_argument("--answer", metavar="ID", help="a question id, with --text")
    p.add_argument("--text", help="the answer, or the question with --add-question")
    p.add_argument("--by", help="dev or ba")
    p.add_argument("--assume", action="store_true", help="with --answer: nobody answered, this is our assumption")
    p.add_argument("--answers", metavar="FILE", help="many answers, as JSON")
    p.add_argument("--ask-ba", dest="ask_ba", metavar="IDS", help="hand questions to the BA: Q3,Q4")
    p.add_argument("--add-question", dest="add_question", action="store_true")
    p.add_argument("--why", help="with --add-question: why it matters")
    p.add_argument("--story", help="with --add-question: the story it is about")
    p.add_argument("--ask", help="with --add-question: dev or ba")
    p.add_argument("--options", help='with --add-question: possible answers, "a|b|c"')
    p.add_argument("--blocking", action="store_true", help="with --add-question: must be answered before the scope")
    p.add_argument("--round", action="store_true", help="count one interview round")
    p.add_argument("--scope", action="store_true", help="start scope.md, or check it")
    p.add_argument("--verdict", help="with --answer: fits (keep the story) or extra (the answer cuts it)")
    p.add_argument("--feedback", metavar="NOTES", help="a person's notes on the scope")
    p.add_argument("--changed", action="store_true",
                   help="the stories changed in the tracker; for an idea, give the change with --text")
    p.add_argument("--approve", metavar="NAME")
    p.add_argument("--note", action="append", help="with --approve: a note; can repeat")
    p.add_argument("--status", action="store_true")
    p.add_argument("--workspace", help="the _chopchop folder (default: found from here)")
    p.add_argument("--json", action="store_true")
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    ws = find_workspace(args.workspace)
    try:
        if args.idea:
            return cmd_idea(args, ws)
        if args.rules:
            return cmd_rules(args, ws)
        feature = features.resolve(ws, args.ref or "")
        return triage_cli.run(args, ws, feature, configlib.load(ws))
    except Inputs as e:
        print("Error: %s" % e, file=sys.stderr)
        return 2
    except (UsageError, FeatureError, ConfigError) as e:
        print("Error: %s" % e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
