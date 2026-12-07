"""The factory path asks chopchoplib.layout for paths and chopchoplib.config for settings.

A script that joins a feature or workspace path by hand (`folder / "work" / ...`, `ws / "chopchop.yaml"`)
breaks the day the layout moves a file. This test keeps them out of every script but layout.py and
migrate.py (which maps v1 to v2 on purpose). The dashboard and list skills are left out: they have
their own owners and tests."""

import re
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILLS = HERE.parents[1]

ALLOWED = {"tasks/scripts/chopchoplib/layout.py", "tasks/scripts/chopchoplib/migrate.py",
           "stories/scripts/chopchoplib/layout.py"}
SKIPPED = ("dashboard/", "list/")

# A join onto a feature or workspace folder by a name the layout owns.
HAND = re.compile(
    r'/ "(work|requirements|features|rules|notes|lessons|\.worktrees)"'
    r'|/ "(comments|check|grooming|requirement|design|spec|scope|proof|land)\.md" *(?:$|[),])'
    r'|/ "(spec|land|auto|groom|proof-data|numbers)\.json"'
    r'|/ "chopchop\.yaml"')

# Known and written down in CONTRACTS.md: the v1 land report and the v1 proof live in work/.
# (A brief.md is an agent brief inside a work folder: not checked.)
KNOWN = [
    ("land/scripts/chopchop_land.py", 'self.fl.work / "land.md"'),
    ("tasks/scripts/chopchoplib/proof.py", 'fl.work / "proof.md"'),
]


def lines():
    for p in sorted(SKILLS.glob("*/scripts/**/*.py")):
        rel = p.relative_to(SKILLS).as_posix()
        if rel in ALLOWED or rel.startswith(SKIPPED):
            continue
        for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            yield rel, n, line


class LayoutAuditTest(unittest.TestCase):
    def test_no_feature_or_workspace_path_is_built_by_hand(self):
        hits = []
        for rel, n, line in lines():
            if "SKILLS" in line or "HERE" in line or "templates" in line or "_SKILLS" in line:
                continue  # paths inside the plugin, not the workspace
            if HAND.search(line) and not any(rel == k and frag in line for k, frag in KNOWN):
                hits.append("%s:%d: %s" % (rel, n, line.strip()))
        self.assertEqual(hits, [], "\n".join(hits))


class ConfigAuditTest(unittest.TestCase):
    def test_raw_config_is_only_a_fallback(self):
        """`.raw` is read only for the old config shape, and only in the helpers that map it."""
        hits = []
        for rel, n, line in lines():
            if re.search(r"\bcfg\.raw\b|\bconf\.raw\b", line) and "chopchoplib/config.py" not in rel:
                hits.append((rel, n, line.strip()))
        allowed = {("groom/scripts/chopchop_groom.py", 'helpers.settings(cfg.raw)'),
                   ("tasks/scripts/chopchoplib/helpers.py", 'settings(cfg.raw)')}
        bad = ["%s:%d: %s" % h for h in hits if not any(h[0] == r and frag in h[2] for r, frag in allowed)]
        self.assertEqual(bad, [], "\n".join(bad))


if __name__ == "__main__":
    unittest.main()
