"""The list script end to end on the refunds sample: new, save, approve and status."""

import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
PLUGIN = HERE.parents[2]
sys.path.insert(0, str(HERE.parent / "scripts"))
sys.path.insert(0, str(PLUGIN / "skills" / "tasks" / "scripts"))

import chopchop_list  # noqa: E402
import listlib  # noqa: E402
from chopchoplib import features, lists, stage  # noqa: E402
from chopchoplib.config import CONFIG_FILE  # noqa: E402

SETUP = PLUGIN / "evals" / "sample-project" / "setup.py"
MESSAGE = "Add a refund reason and a refund export for support"

LIST_MD = """# Feature list \u00b7 Refund reason and export

## Summary

Support asked for two things: a reason on every refund, and a file of refunds they can open in a spreadsheet.
Two features. The second needs the first.

## Feature 1: Refund reason

**What you get:** every refund keeps the reason the customer gave.
**What you see:** a Reason box on the refund form, and the reason on the refund page.
**How to use it:** pick a reason from the list, or type one, then ask for the refund as today.
**Needs:** none.

## Feature 2: Refund export

**What you get:** support can download all refunds of a month.
**What you see:** an Export button on the refunds page.
**How to use it:** pick a month, press Export, and open the file in a spreadsheet.
**Needs:** 1.
"""


def run(*argv, code=0, ws=None):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        got = chopchop_list.main(list(argv) + ["--workspace", str(ws)])
    text = out.getvalue() + err.getvalue()
    assert got == code, "exit %s, wanted %s:\n%s" % (got, code, text)
    return text


def feature_md(n, title, needs="none."):
    return ("## Feature %d: %s\n\n**What you get:** a plain result %d.\n**What you see:** a plain screen %d.\n"
            "**How to use it:** press the button %d.\n**Needs:** %s\n\n" % (n, title, n, n, n, needs))


def list_md(*blocks):
    return "# Feature list \u00b7 Test\n\n## Summary\n\nTwo plain lines about the list.\nNothing else.\n\n" + "".join(blocks)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        out = subprocess.run([sys.executable, str(SETUP), "--to", str(Path(self.tmp.name) / "s"), "--json"],
                             capture_output=True, text=True)
        assert out.returncode == 0, out.stderr
        self.ws = Path(json.loads(out.stdout)["workspace"])

    def tearDown(self):
        self.tmp.cleanup()

    def new(self, name="refund-extras"):
        return run("--new", MESSAGE, "--name", name, ws=self.ws)

    def folder(self, n=1):
        return lists.find(self.ws, n).folder

    def state(self, n=1):
        return json.loads((self.folder(n) / "list.json").read_text(encoding="utf-8"))

    def write(self, text, n=1):
        (self.folder(n) / "list.md").write_text(text, encoding="utf-8")

    def saved(self, text=LIST_MD):
        self.new()
        self.write(text)
        run("--save", ws=self.ws)

    def approved(self, by="Asha"):
        self.saved()
        return run("--approve", "1", "--by", by, ws=self.ws)

    def feature(self, n):
        return features.resolve(self.ws, str(n))

    def brief(self, n):
        return features.read_front_matter(self.feature(n).path / "requirements" / "brief.md")


class New(Base):
    def test_new_makes_a_draft_list_under_lists(self):
        text = self.new()
        self.assertIn("List:     001-refund-extras (new, draft)", text)
        self.assertIn("Next:     --next", text)
        st = self.state()
        self.assertEqual((st["status"], st["items"], st["message"]), ("draft", [], MESSAGE))
        self.assertTrue((self.ws / "lists" / "001-refund-extras" / "list.json").is_file())

    def test_new_needs_chopchop_yaml(self):
        (self.ws / CONFIG_FILE).unlink()
        text = run("--new", MESSAGE, ws=self.ws, code=2)
        self.assertIn("Run init first", text)
        self.assertFalse((self.ws / "lists").exists())

    def test_new_shows_the_open_list_and_makes_no_second(self):
        self.new()
        text = run("--new", "Add search to the shop", ws=self.ws, code=2)
        self.assertIn("List 001-refund-extras is still open", text)
        self.assertEqual(len(lists.all_lists(self.ws)), 1)

    def test_a_one_word_message_is_refused(self):
        text = run("--new", "search", ws=self.ws, code=2)
        self.assertIn("Say what you want in a few words", text)
        self.assertFalse((self.ws / "lists").exists())

    def test_new_works_after_every_item_is_done_or_dropped(self):
        self.approved()
        st = self.state()
        st["items"][0]["step"], st["items"][1]["step"] = "done", "dropped"
        (self.folder() / "list.json").write_text(json.dumps(st), encoding="utf-8")
        text = run("--new", "Add search to the shop", ws=self.ws)
        self.assertIn("List:     002-add-search-to-the-shop (new, draft)", text)
        self.assertTrue((self.ws / "lists" / "002-add-search-to-the-shop" / "list.json").is_file())

    def test_new_refuses_while_an_approved_list_still_runs(self):
        self.approved()
        st = self.state()
        st["items"][0]["step"] = "done"
        (self.folder() / "list.json").write_text(json.dumps(st), encoding="utf-8")
        text = run("--new", "Add search to the shop", ws=self.ws, code=2)
        self.assertIn("List 001-refund-extras is still open", text)

    def test_later_commands_say_not_built_yet(self):
        self.new()
        err = ModuleNotFoundError("No module named 'liststeps'", name="liststeps")
        with mock.patch.object(chopchop_list.importlib, "import_module", side_effect=err):
            text = run("--next", ws=self.ws, code=2)
        self.assertIn("--next is not built yet.", text)


class Save(Base):
    def test_save_names_tech_words_and_missing_parts(self):
        self.new()
        bad = LIST_MD.replace("pick a reason from the list, or type one", "uses `search.py`, or type one")
        bad = bad.replace("**How to use it:** pick a month, press Export, and open the file in a spreadsheet.\n", "")
        self.write(bad)
        text = run("--save", ws=self.ws, code=1)
        self.assertIn('is a code word. Say what the user sees instead.', text)
        self.assertIn('feature 2 "Refund export" has no "**How to use it:**" line', text)
        self.assertEqual(self.state()["items"], [])

    def test_save_twice_keeps_one_list_and_a_backup(self):
        self.new()
        self.write(LIST_MD)
        self.assertIn("Saved:    2 features: 1 Refund reason, 2 Refund export (needs 1)", run("--save", ws=self.ws))
        self.write(list_md(feature_md(1, "Only one")))
        run("--save", ws=self.ws)
        folder = self.folder()
        self.assertEqual((folder / "versions" / "list-v1.md").read_text(encoding="utf-8"), LIST_MD)
        st = self.state()
        self.assertEqual((st["saved"], [x["title"] for x in st["items"]]), (2, ["Only one"]))
        self.assertEqual(len(list(folder.glob("list*.md"))), 1)
        run("--save", ws=self.ws)                                   # the same words again add no copy
        self.assertEqual(self.state()["saved"], 2)

    def test_save_and_needs_must_point_back(self):
        self.new()
        self.write(list_md(feature_md(1, "First", "2.")))
        text = run("--save", ws=self.ws, code=1)
        self.assertIn("feature 1 needs 2, which is not earlier in the list", text)

    def test_save_with_no_list_md(self):
        self.new()
        text = run("--save", ws=self.ws, code=1)
        self.assertIn("No list.md yet in lists/001-refund-extras. The writer writes it first.", text)

    def test_save_refuses_an_empty_list(self):
        self.new()
        self.write(list_md())
        self.assertIn("list.md has no feature", run("--save", ws=self.ws, code=1))

    def test_save_refuses_duplicate_or_gapped_feature_numbers(self):
        self.new()
        self.write(list_md(feature_md(1, "First"), feature_md(1, "Again")))
        self.assertIn("feature 1 is there twice", run("--save", ws=self.ws, code=1))
        self.write(list_md(feature_md(1, "First"), feature_md(3, "Third")))
        self.assertIn("feature 2 is missing", run("--save", ws=self.ws, code=1))

    def test_save_refuses_a_feature_that_needs_itself(self):
        self.new()
        self.write(list_md(feature_md(1, "First"), feature_md(2, "Second", "2.")))
        self.assertIn("feature 2 needs 2, which is not earlier in the list", run("--save", ws=self.ws, code=1))

    def test_two_titles_with_the_same_slug_get_a_number(self):
        self.new()
        self.write(list_md(feature_md(1, "Refund page"), feature_md(2, "Refund Page")))
        run("--save", ws=self.ws)
        self.assertEqual([x["slug"] for x in self.state()["items"]], ["refund-page", "refund-page-2"])

    def test_parse_items_reads_parts_needs_and_extra_lines(self):
        text = list_md(feature_md(1, "First"), feature_md(2, "Second", "1, 2.").replace(
            "**Needs:**", "It also keeps a short history.\n**Needs:**"))
        one, two = chopchop_list.parse_items(text)
        self.assertEqual(one["needs"], [])
        self.assertEqual(two["needs"], [1, 2])
        self.assertEqual(sorted(two["parts"]), ["How to use it", "What you get", "What you see"])
        self.assertEqual(two["parts"]["What you get"], "a plain result 2.")
        self.assertEqual(two["more"], ["It also keeps a short history."])
        self.assertEqual((one["n"], one["title"]), (1, "First"))

    def test_save_does_not_flag_plain_words_that_contain_a_tech_word(self):
        good = ["Use and/or.", "It runs 24/7.", "It has 3.5 stars.", "Version 2.0 is out.", "Open the apiary page.",
                "A repository of photos.", "Ask Mr. Smith.", "Download a CSV file.", "Send an e-mail.",
                "It shows a plain word list."]
        bad = ["Say `search`.", "Open search.py.", "Get refunds.csv.", "Go to /search.", "Open ./app.", "Use the API.",
               "Add a new endpoint.", "Change the repo."]
        for sentence in good:
            _, errors, _ = chopchop_list.check_words(list_md(feature_md(1, "Plain")) + sentence + "\n")
            self.assertEqual(errors, [], sentence)
        for sentence in bad:
            _, errors, _ = chopchop_list.check_words(list_md(feature_md(1, "Plain")) + sentence + "\n")
            self.assertEqual(len(errors), 1, sentence)
            self.assertIn("Say what the user sees instead.", errors[0])


class Approve(Base):
    def test_approve_needs_a_name(self):
        self.saved()
        text = run("--approve", "1", "--by", "", ws=self.ws, code=2)
        self.assertIn("A person decides, never chopchop", text)
        self.assertEqual(self.state()["status"], "draft")

    def test_approve_refuses_a_list_that_fails_the_check(self):
        self.saved()
        self.write(LIST_MD.replace("an Export button", "an endpoint"))
        text = run("--approve", "1", "--by", "Asha", ws=self.ws, code=2)
        self.assertIn('"endpoint" is a tech word', text)
        self.assertIsNone(self.state()["approved_by"])
        self.assertEqual([f.number for f in features.all_features(self.ws)], [1])

    def test_approve_makes_children_in_order_with_approved_briefs(self):
        text = self.approved()
        self.assertIn("Approved: by Asha. The list is locked.", text)
        self.assertIn("Feature:  002-IDEA-2-refund-reason (brief approved by Asha, via list 001)", text)
        self.assertIn("Feature:  003-IDEA-3-refund-export (brief approved by Asha, via list 001)", text)
        st = self.state()
        self.assertEqual((st["status"], st["approved_by"], [x["feature"] for x in st["items"]]), ("running", "Asha", [2, 3]))
        for n in (2, 3):
            meta = self.brief(n)
            self.assertEqual((meta["status"], meta["approved_by"], meta["via"]), ("approved", "Asha", "list 001"))
        self.assertEqual(stage.read(self.feature(2))["stage"], "design")
        text = run("--save", ws=self.ws, code=2)
        self.assertIn("The list is approved and locked", text)

    def test_a_message_with_a_long_dash_or_placeholder_still_makes_the_children(self):
        run("--new", "Add a refund reason \u2014 and a refund export for support, TODO decide the TBD limit",
            "--name", "refund-extras", ws=self.ws)
        self.write(LIST_MD)
        run("--save", ws=self.ws)
        text = run("--approve", "1", "--by", "Asha", ws=self.ws)
        self.assertIn("Approved: by Asha. The list is locked.", text)
        self.assertEqual([x["feature"] for x in self.state()["items"]], [2, 3])
        brief = (self.feature(2).path / "requirements" / "brief.md").read_text(encoding="utf-8")
        self.assertIn("> Add a refund reason, and a refund export for support, to do decide the to be decided limit", brief)
        self.assertNotIn("\u2014", brief)
        self.assertEqual(self.brief(2)["status"], "approved")

    def test_second_approve_on_a_locked_list_does_nothing(self):
        self.approved()
        before = (self.folder() / "list.json").read_text(encoding="utf-8")
        run("--approve", "--by", "Ben", ws=self.ws)
        self.assertEqual((self.folder() / "list.json").read_text(encoding="utf-8"), before)
        self.assertEqual(self.state()["approved_by"], "Asha")
        self.assertEqual([f.number for f in features.all_features(self.ws)], [1, 2, 3])

    def test_approve_stops_at_the_first_child_that_fails_and_a_rerun_makes_the_rest(self):
        wrapper = Path(self.tmp.name) / "groom_fails.py"
        counter = Path(self.tmp.name) / "idea-calls"
        wrapper.write_text(
            "import subprocess, sys\nfrom pathlib import Path\n"
            "c = Path(%r)\nn = int(c.read_text()) if c.is_file() else 0\n"
            "if '--idea' in sys.argv:\n    c.write_text(str(n + 1))\n"
            "    if n == 1:\n        sys.exit('the second feature cannot be made')\n"
            "sys.exit(subprocess.run([sys.executable, %r] + sys.argv[1:]).returncode)\n"
            % (str(counter), str(listlib.GROOM)), encoding="utf-8")
        self.saved()
        with mock.patch.object(chopchop_list, "GROOM", wrapper):
            text = run("--approve", "1", "--by", "Asha", ws=self.ws, code=2)
        self.assertIn("cannot be made", text)
        st = self.state()
        self.assertEqual([x["feature"] for x in st["items"]], [2, None])
        self.assertEqual((st["status"], st["approved_by"]), ("approved", "Asha"))
        run("--approve", "1", "--by", "Asha", ws=self.ws)
        st = self.state()
        self.assertEqual([x["feature"] for x in st["items"]], [2, 3])
        self.assertEqual([f.number for f in features.all_features(self.ws)], [1, 2, 3])

    def test_a_rerun_uses_the_approved_words_not_an_edited_list_md(self):
        wrapper = Path(self.tmp.name) / "groom_fails.py"
        counter = Path(self.tmp.name) / "idea-calls"
        wrapper.write_text(
            "import subprocess, sys\nfrom pathlib import Path\n"
            "c = Path(%r)\nn = int(c.read_text()) if c.is_file() else 0\n"
            "if '--idea' in sys.argv:\n    c.write_text(str(n + 1))\n"
            "    if n == 1:\n        sys.exit('the second feature cannot be made')\n"
            "sys.exit(subprocess.run([sys.executable, %r] + sys.argv[1:]).returncode)\n"
            % (str(counter), str(listlib.GROOM)), encoding="utf-8")
        self.saved()
        with mock.patch.object(chopchop_list, "GROOM", wrapper):
            run("--approve", "1", "--by", "Asha", ws=self.ws, code=2)
        self.write(LIST_MD.replace("an Export button on the refunds page", "an endpoint nobody approved"))
        run("--approve", "1", "--by", "Asha", ws=self.ws)
        brief = (self.feature(3).path / "requirements" / "brief.md").read_text(encoding="utf-8")
        self.assertIn("an Export button on the refunds page", brief)
        self.assertNotIn("nobody approved", brief)
        self.assertEqual(self.brief(3)["approved_by"], "Asha")

    def test_via_survives_groom_approve(self):
        self.approved()
        meta = self.brief(2)
        self.assertEqual((meta["via"], meta["status"], meta["approved_by"]), ("list 001", "approved", "Asha"))
        req = self.feature(2).file.read_text(encoding="utf-8")
        self.assertIn("R1", req)
        for part in ("every refund keeps the reason the customer gave.", "a Reason box on the refund form",
                     "pick a reason from the list"):
            self.assertIn(part, req)

    def test_a_rerun_finds_a_half_made_child(self):
        self.saved()
        fl = lists.find(self.ws, 1)
        fl.state["first_feature"] = 2
        lists.lock(fl, "Asha", "2026-11-28")
        out = subprocess.run([sys.executable, str(listlib.GROOM), "--idea", "Refund reason. every refund keeps the reason.",
                              "--name", "refund-reason", "--title", "Refund reason", "--json", "--workspace", str(self.ws)],
                             capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(json.loads(out.stdout)["number"], 2)
        run("--approve", "1", "--by", "Asha", ws=self.ws)
        self.assertEqual([x["feature"] for x in self.state()["items"]], [2, 3])
        self.assertEqual([f.number for f in features.all_features(self.ws)], [1, 2, 3])


class Status(Base):
    def test_status_lists_each_feature_and_its_step(self):
        self.approved()
        text = run("--status", ws=self.ws)
        self.assertIn("List:     001-refund-extras \u00b7 running \u00b7 approved by Asha on ", text)
        self.assertIn("  1  002 Refund reason   queued", text)
        self.assertIn("  2  003 Refund export   queued", text)
        self.assertIn("Next:     --next", text)

    def test_status_of_a_stopped_list_says_what_to_drop(self):
        self.approved()
        fl = lists.find(self.ws, 1)
        lists.end(fl, fl.item(1), "failed", "T02 stopped: the tests fail")
        text = run("--status", "1", ws=self.ws)
        self.assertIn("  1  002 Refund reason   failed    T02 stopped: the tests fail", text)
        self.assertIn("  2  003 Refund export   blocked   needs 002, which failed", text)
        self.assertIn("Next:     --drop 2, or build 002 by hand with /chopchop:factory 2", text)


class Helpers(Base):
    def test_find_list_takes_a_number_a_slug_or_nothing(self):
        self.new()
        for ref in (None, "", "1", "001", "refund-extras", "001-refund-extras"):
            self.assertEqual(listlib.find_list(self.ws, ref).number, 1)
        with self.assertRaises(listlib.UsageError):
            listlib.find_list(self.ws, "nope")

    def test_save_round_writes_and_adds(self):
        feature = features.resolve(self.ws, "1")
        path = listlib.save_round(feature, 1, "- [fix] one")
        listlib.save_round(feature, 1, "- [fix] two", append=True)
        self.assertEqual(path.read_text(encoding="utf-8"), "- [fix] one\n- [fix] two\n")


if __name__ == "__main__":
    unittest.main()
