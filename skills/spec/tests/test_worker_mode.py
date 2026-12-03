"""spec SKILL.md: worker mode turns off what a subagent cannot do."""

import re
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent / "SKILL.md"


def section(text, head):
    m = re.search(r"(?ms)^## %s\n(.*?)(?=^## )" % re.escape(head), text)
    assert m, "## %s is not in SKILL.md" % head
    return m.group(1)


class WorkerMode(unittest.TestCase):
    def test_spec_worker_mode_turns_off_helpers_and_approval(self):
        text = SKILL.read_text(encoding="utf-8")
        part = section(text, "--worker")
        for words in ("/chopchop:list", "Helpers are 0", "cold read", "Never approve", "--build",
                      "unit and integration tests only", "No journeys, no manual checks",
                      "journeys: []", "checks: []"):
            self.assertIn(words, part)
        self.assertIn("--worker", text.split("---")[1])   # argument-hint


if __name__ == "__main__":
    unittest.main()
