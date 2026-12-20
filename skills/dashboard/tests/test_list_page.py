"""The page side of feature lists: the functions are there, and list text never goes in as HTML."""

import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
PAGE = HERE.parent / "assets" / "dashboard.html"


def page():
    return PAGE.read_text(encoding="utf-8")


def body(text, name):
    """The source of one top-level function: from its line to the next top-level function."""
    m = re.search(r"^(?:async )?function %s\(" % re.escape(name), text, re.M)
    assert m, "function %s( is not in the page" % name
    end = re.compile(r"^(?:async )?function \w+\(", re.M).search(text, m.end())
    return text[m.start():end.start() if end else len(text)]


class ListPage(unittest.TestCase):
    def test_page_has_the_list_view_and_route(self):
        text = page()
        for name in ("function viewList(", "function listCard(", "/api/list/", "/api/lists"):
            self.assertIn(name, text)
        route = body(text, "parseRoute")
        self.assertIn('seg[0] === "l"', route)
        self.assertIn('view: "list"', route)

    def test_list_code_builds_no_html_from_text(self):
        text = page()
        self.assertNotIn("inner" + "HTML", body(text, "viewList"))
        self.assertNotIn("inner" + "HTML", body(text, "listCard"))
        self.assertEqual(text.count("inner" + "HTML"), 3)   # the server's Markdown, highlight.js and Mermaid, as before

    def test_reviewed_label_is_never_called_approved(self):
        gate = body(page(), "gateView")
        line = next((x for x in gate.splitlines() if 'g.state === "agent-reviewed"' in x), None)
        self.assertIsNotNone(line)
        self.assertIn("Reviewed by an agent, not a person", line)
        self.assertNotIn("Approved", line)
        self.assertLess(gate.index("agent-reviewed"), gate.index('g.state === "approved"'))

    def test_agent_reviewed_tab_and_compare_never_say_approved(self):
        text = page()
        tabs = body(text, "tabRow")
        line = next((x for x in tabs.splitlines() if 'g.state === "agent-reviewed"' in x), None)
        self.assertIsNotNone(line)
        self.assertNotIn("(approved)", line)
        self.assertIn("reviewed by an agent, not a person", line)
        self.assertLess(tabs.index("agent-reviewed"), tabs.index("(approved)"))
        cmp = body(text, "compare")
        self.assertIn('gate.state === "agent-reviewed"', cmp)
        self.assertIn("reviewed by an agent", cmp)

    def test_open_list_is_read_again_after_the_link_comes_back(self):
        flush = body(page(), "flush")
        self.assertRegex(flush, r'r\.view === "list" && \(listNums\.has\(r\.n\) \|\| feats\.size \|\| home\)')
        self.assertIn("!loadsList", flush)

    def test_home_has_the_feature_lists_section(self):
        text = page()
        home = body(text, "homeList")
        self.assertIn("Feature lists", home)
        self.assertIn("listCard", home)
        flush = body(text, "flush")
        self.assertIn("pending.lists = new Set()", flush)
        self.assertIn("lists: new Set()", text)


if __name__ == "__main__":
    unittest.main()


class Header(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "needs node to run the page function")
    def test_header_shows_the_config_name_only_when_it_differs_from_the_folder(self):
        code = body(page(), "whereText") + "\nconsole.log(JSON.stringify([" \
            'whereText({project: "pip-walk", name: "pip-walk"}), whereText({project: "pip-walk", name: "Pip-Walk"}), ' \
            'whereText({project: "shop", name: "payments"}), whereText({project: "shop", name: null}), whereText(null)]));'
        out = subprocess.run(["node", "-e", code], capture_output=True, text=True, check=True).stdout
        self.assertEqual(json.loads(out), ["pip-walk", "pip-walk", "shop · payments", "shop", ""])
