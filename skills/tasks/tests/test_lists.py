"""Feature lists: numbers, folders, atomic save, one open list, lock, end."""

import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

from chopchoplib import features, lists  # noqa: E402


def item(n, needs=(), step="queued", feature=None):
    return {"n": n, "title": "Item %d" % n, "slug": "item-%d" % n, "needs": list(needs), "feature": feature,
            "step": step, "tries": 0, "round": 0, "review_tries": 0, "result": None, "reason": None}


class Lists(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ws = Path(self.tmp.name)

    def test_numbers_follow_existing_lists_and_never_a_feature_folder(self):
        (self.ws / "features" / "007-IDEA-7-some-feature").mkdir(parents=True)
        first = lists.create(self.ws, "Add a refund reason")
        first.state.update(status="done", items=[item(1, step="done")])
        first.save()
        second = lists.create(self.ws, "Add search to the shop")
        self.assertEqual((first.folder.name, second.folder.name),
                         ("001-add-a-refund-reason", "002-add-search-to-the-shop"))
        self.assertEqual(second.folder.parent, self.ws / "lists")
        self.assertEqual([f.name for f in features.all_features(self.ws)], ["007-IDEA-7-some-feature"])

    def test_features_stay_empty_when_only_lists_exist(self):
        lists.create(self.ws, "Add a refund reason")
        self.assertEqual(features.all_features(self.ws), [])

    def test_save_is_atomic_and_leaves_no_tmp(self):
        fl = lists.create(self.ws, "Add a refund reason")
        fl.state["items"] = [item(1)]
        fl.save()
        self.assertTrue((fl.folder / "list.json").is_file())
        self.assertFalse((fl.folder / "list.tmp").exists())
        self.assertEqual(lists.FeatureList(fl.folder).state, fl.state)

    def test_open_list_is_found_and_a_second_is_refused(self):
        first = lists.create(self.ws, "Add a refund reason")
        self.assertEqual(lists.open_list(self.ws).folder, first.folder)
        with self.assertRaises(lists.ListError) as cm:
            lists.create(self.ws, "Add search")
        self.assertIn("List 001-add-a-refund-reason is still open", str(cm.exception))
        self.assertEqual(len(list((self.ws / "lists").iterdir())), 1)

    def test_find_gets_a_list_by_number(self):
        fl = lists.create(self.ws, "Add a refund reason")
        self.assertEqual(lists.find(self.ws, 1).folder, fl.folder)
        with self.assertRaises(lists.ListError):
            lists.find(self.ws, 9)

    def test_lock_is_one_write_and_twice_does_nothing(self):
        fl = lists.create(self.ws, "Add a refund reason")
        start = time.time()
        self.assertTrue(lists.lock(fl, "Asha", "2026-11-28"))
        self.assertLess(time.time() - start, 1)
        self.assertFalse(lists.lock(fl, "Ben", "2026-11-29"))
        again = lists.FeatureList(fl.folder)
        self.assertEqual((again.state["approved_by"], again.state["approved_on"], again.state["status"]),
                         ("Asha", "2026-11-28", "approved"))

    def test_a_broken_list_json_raises_list_error(self):
        folder = self.ws / "lists" / "001-broken"
        folder.mkdir(parents=True)
        (folder / "list.json").write_text('{"items": [', encoding="utf-8")
        with self.assertRaises(lists.ListError):
            lists.FeatureList(folder)
        with self.assertRaises(lists.ListError):
            lists.all_lists(self.ws)

    def test_end_blocks_later_items_that_need_it(self):
        fl = lists.create(self.ws, "Add refunds")
        fl.state["status"] = "running"
        fl.state["items"] = [item(1, step="building", feature=2), item(2, needs=[1], step="writing"), item(3)]
        fl.save()
        hit = lists.end(fl, fl.item(1), "failed", "the build stopped")
        self.assertEqual([x["n"] for x in hit], [2])
        saved = lists.FeatureList(fl.folder).state
        steps = [x["step"] for x in saved["items"]]
        self.assertEqual(steps, ["failed", "blocked", "queued"])
        self.assertEqual(saved["items"][1]["reason"], "needs 002, which failed")
        self.assertEqual(saved["items"][0]["reason"], "the build stopped")
        self.assertEqual(saved["status"], "stopped")

    def test_end_keeps_the_status_when_nothing_needs_the_item(self):
        fl = lists.create(self.ws, "Add refunds")
        fl.state["status"] = "running"
        fl.state["items"] = [item(1, step="building"), item(2)]
        fl.save()
        self.assertEqual(lists.end(fl, fl.item(1), "dropped", "not needed"), [])
        self.assertEqual(lists.FeatureList(fl.folder).state["status"], "running")

    def test_end_refuses_a_done_item(self):
        fl = lists.create(self.ws, "Add refunds")
        fl.state["status"] = "running"
        fl.state["items"] = [item(1, step="done", feature=2), item(2, needs=[1])]
        fl.save()
        with self.assertRaises(lists.ListError):
            lists.end(fl, fl.item(1), "dropped", "not needed")
        saved = lists.FeatureList(fl.folder).state
        self.assertEqual([x["step"] for x in saved["items"]], ["done", "queued"])

    def test_open_list_rule(self):
        draft = lists.create(self.ws, "Add refunds")
        self.assertTrue(lists.is_open(draft))
        draft.state["status"] = "approved"
        draft.state["items"] = [item(1, step="done"), item(2, needs=[1], step="blocked")]
        self.assertTrue(lists.is_open(draft))
        draft.state["items"] = [item(1, step="done"), item(2, step="failed"), item(3, step="dropped")]
        self.assertFalse(lists.is_open(draft))
        draft.save()
        self.assertIsNone(lists.open_list(self.ws))

    def test_json_on_disk_is_readable(self):
        fl = lists.create(self.ws, "Add refunds")
        data = json.loads((fl.folder / "list.json").read_text(encoding="utf-8"))
        self.assertEqual((data["version"], data["number"], data["status"], data["items"]), (1, 1, "draft", []))


if __name__ == "__main__":
    unittest.main()
