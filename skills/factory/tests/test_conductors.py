"""The conductors (every SKILL.md) name only commands that exist.

Each `python3 ${CLAUDE_SKILL_DIR}/.../chopchop_*.py ...` line in a SKILL.md is what the main chat
runs. This test pulls those lines out, finds the script, asks it for --help, and checks that every
flag the line uses is one the script's argument parser takes. It also checks the factory skill
covers what a person can type, and the safety words every conductor must keep."""

import re
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILLS = HERE.parents[1]
LINE = re.compile(r"python3 \$\{CLAUDE_SKILL_DIR\}/((?:\.\./[\w-]+/)?scripts/chopchop_[\w]+\.py)([^`\n]*)")
FLAG = re.compile(r"(?<![\w-])(--[a-z][\w-]*)")
HELP = {}


def flags_of(script):
    if script not in HELP:
        out = subprocess.run([sys.executable, str(script), "--help"], capture_output=True, text=True, timeout=60)
        HELP[script] = set(FLAG.findall(out.stdout + out.stderr)) if out.returncode == 0 else None
    return HELP[script]


def commands():
    """[(skill, script path, flags used, the line)] from every SKILL.md."""
    found = []
    for md in sorted(SKILLS.glob("*/SKILL.md")):
        for m in LINE.finditer(md.read_text(encoding="utf-8")):
            script = (md.parent / m.group(1)).resolve()
            found.append((md.parent.name, script, FLAG.findall(m.group(2)), m.group(0).strip()))
    return found


class CommandsExistTest(unittest.TestCase):
    def test_every_command_line_names_a_real_script_and_real_flags(self):
        found = commands()
        self.assertGreater(len(found), 40)
        problems = []
        for skill, script, used, line in found:
            if not script.is_file():
                problems.append("%s: %s does not exist (%s)" % (skill, script.name, line))
                continue
            known = flags_of(script)
            if known is None:
                problems.append("%s: %s --help failed" % (skill, script.name))
                continue
            for flag in used:
                if flag not in known:
                    problems.append("%s: %s has no %s (%s)" % (skill, script.name, flag, line))
        self.assertEqual(problems, [], "\n".join(problems))


class FactoryConductorTest(unittest.TestCase):
    def setUp(self):
        self.text = (SKILLS / "factory" / "SKILL.md").read_text(encoding="utf-8")

    def test_it_covers_what_a_person_can_type(self):
        for kind in ("`setup`", "`empty`", "`new epic`", "`new idea`", "`feature`", "`approve`", "`changed`",
                     "`status`", "`drop`", "`stop`"):
            self.assertIn("| %s" % kind, self.text, kind)
        self.assertIn("Notes on a document", self.text)
        self.assertIn("--feedback", self.text)

    def test_every_kind_the_script_prints_has_a_row(self):
        script = (SKILLS / "factory" / "scripts" / "chopchop_factory.py").read_text(encoding="utf-8")
        kinds = set(re.findall(r'"Kind:     ([a-z ]+)"', script)) | {"feature"}
        kinds |= set(re.findall(r'\("([a-z]+)", re\.compile', script))  # the intents
        for kind in kinds:
            self.assertIn("| `%s`" % kind, self.text, kind)

    def test_it_runs_init_by_itself(self):
        self.assertIn("Start the `init` skill now, without asking first", self.text)

    def test_it_routes_every_station_to_its_skill(self):
        for skill in ("groom", "design", "spec", "tasks", "auto", "check", "land", "lessons"):
            self.assertRegex(self.text, r"\| [a-z, ]+ \| `%s`" % skill if skill not in ("tasks", "auto") else
                             r"`tasks`, then `auto`", skill)
        stage = (SKILLS / "tasks" / "scripts" / "chopchoplib" / "stage.py").read_text(encoding="utf-8")
        named = set(re.findall(r'"(groom|design|spec|tasks|auto|check|land|lessons|comments)"', stage))
        for skill in named - {"comments"}:
            self.assertIn("`%s`" % skill, self.text, skill)

    def test_it_never_does_a_station_itself(self):
        self.assertIn("Never do a station's work yourself", self.text)
        self.assertIn("Do not read code", self.text)
        self.assertIn("Never approve on your own", self.text)


SAFETY = {
    "land": ["Never merge, close or reopen a PR", "Never force-push", "Never push to the base branch",
             "Never ask for, store or print a login or a token", "`--yes` only after the user said yes"],
    "auto": ["Never the base branch or main", "Never force-push", "Never merge or close a PR",
             "Never ask for, store or set up logins or tokens"],
    "factory": ["never force-push", "never merge a PR", "never ask for or print a token", "Never push the base branch"],
}


class SafetyWordsTest(unittest.TestCase):
    def test_the_safety_rules_stay_in_the_conductors(self):
        for skill, words in SAFETY.items():
            text = " ".join((SKILLS / skill / "SKILL.md").read_text(encoding="utf-8").split()).lower()
            for w in words:
                self.assertIn(w.lower(), text, "%s: %s" % (skill, w))


if __name__ == "__main__":
    unittest.main()
