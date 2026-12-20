"""The list flow and the feature layout: feature folders in _chopchop/features/, the documents on top
(requirement.md, scope.md, design.md, spec.md) and the machine files under work/ (spec.json, auto.json).

The tests check that every file the list reads or writes is in its place.
"""

import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "scripts"))
sys.path.insert(0, str(HERE.parents[2] / "skills" / "tasks" / "scripts"))

import listlib  # noqa: E402
import liststeps  # noqa: E402
import test_list  # noqa: E402
import test_list_review as review  # noqa: E402
import test_list_steps as steps  # noqa: E402
from chopchoplib import features, layout, lists, stage  # noqa: E402

OLD_DIRS = ("requirements", "design", "spec")


class Places(object):
    """Mixed in before a test class: checks that no folder of the old layout shows up."""

    def assertNoOldFolders(self, n):
        folder = self.feature(n).path
        self.assertEqual(folder.parent.name, "features")
        for name in OLD_DIRS:
            self.assertFalse((folder / name).exists(), "%s/%s should not exist" % (folder.name, name))


# --------------------------------------------------------------------------- places


class PlacesTest(Places, review.ReviewBase):
    def test_whole_item_reads_and_writes_its_places(self):
        self.make_list("queued")
        f = self.feature(2).layout
        self.assertEqual(f.folder.parent.name, "features")
        self.assertIn("writing (try 1 of 2)", self.nxt())
        self.docs(2, mark=False)                                    # design.md, spec.md, work/spec.json
        self.assertIn("reviewing, round 1", self.nxt())
        self.reviewed("No findings.\n")
        self.assertEqual(self.item(1)["step"], "reviewed")
        for doc in (f.design, f.spec):                              # the marks are on the top documents
            self.assertEqual(doc.parent, f.folder)
            self.assertEqual(features.read_front_matter(doc)["reviewed_by"], review.BY)
            self.assertTrue(stage.reviewed(features.read_front_matter(doc), doc))
        self.assertEqual(self.meta(2, "spec.md")["design_status"], "agent-reviewed")
        self.assertTrue((f.work / "list-review" / "round-1.md").is_file())
        self.assertIn("tasks (try 1 of 2)", self.nxt())
        self.cut(2)
        self.assertIn("run the auto skill 2 here", self.nxt())
        self.auto(2, finished="2026-11-28T10:00:00", prs={"app": steps.PR})
        self.assertTrue(f.auto.is_file())
        self.nxt()
        self.assertEqual((self.item(1)["step"], self.item(1)["result"]), ("done", steps.PR))
        self.assertNoOldFolders(2)

    def test_the_brief_values_name_the_documents(self):
        self.make_list("queued")
        fl = lists.find(self.ws, 1)
        it = fl.state["items"][0]
        values = liststeps.common(self.ws, fl, it, self.feature(2))
        f = self.feature(2).layout
        self.assertEqual(values["scope"], f.folder / "scope.md")
        self.assertEqual(values["design"], f.folder / "design.md")
        self.assertEqual(values["spec"], f.folder / "spec.md")
        self.assertEqual(values["spec_json"], f.folder / "work" / "spec.json")
        self.assertEqual(values["flow"], f.folder / "work" / "design" / "flow.json")

    def test_size_is_read_from_the_top_design(self):
        self.make_list("queued")
        self.docs(2, size="large", mark=False)
        self.assertEqual(liststeps.lenses_of(self.feature(2)), ["mock-lead", "cold-read", "test-gaps", "risk"])

    def test_repos_are_counted_from_work_spec_json(self):
        self.make_list("writing")
        self.edit(1, tries=1)
        self.docs(2, repos=("app", "web", "notify", "ledger"), mark=False)
        self.assertEqual(liststeps.repo_count(self.feature(2)), 4)
        out = self.nxt(code=1)
        self.assertIn("touches 4 repos", out)
        self.assertNoOldFolders(2)

    def test_accept_marks_the_top_documents_and_names_the_notes(self):
        self.make_list("reviewing")
        self.edit(1, round=3, review_tries=1)
        self.docs(2, mark=False)
        self.reviewed("- [high] P1 has no tests.\n- [low] A word is long.\n", code=1)
        out = steps.run("--accept", "1", "--by", "Asha", ws=self.ws)
        self.assertIn("002-IDEA-2-refund-reason/work/list-review/open-notes.md", out)
        f = self.feature(2).layout
        self.assertTrue((f.work / "list-review" / "open-notes.md").is_file())
        for doc in (f.design, f.spec):
            self.assertEqual(features.read_front_matter(doc)["reviewed_by"], "accepted by Asha")
        self.assertNoOldFolders(2)

    def test_task_repos_come_from_the_config(self):
        self.make_list("tasks")
        self.cut(2, repos=("app", "web"))
        self.assertEqual(liststeps.task_repos(self.ws, self.feature(2)),
                         {"app": self.repos["app"], "web": self.repos["web"]})


class ListLib(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ws = Path(self.tmp.name) / "_chopchop"
        (self.ws / "features").mkdir(parents=True)

    def tearDown(self):
        self.tmp.cleanup()

    def folder(self):
        folder = features.new_folder(self.ws, 4, "IDEA-4", "Refund export")
        folder.mkdir(parents=True)
        layout.feature(folder).requirement.write_text(features.render_front_matter({"title": "x"}))
        return folder

    def test_review_files_are_under_work(self):
        folder = self.folder()
        feature = features.Feature(folder)
        self.assertEqual(listlib.review_folder(feature), folder / "work" / "list-review")
        self.assertEqual(listlib.review_folder(folder), folder / "work" / "list-review")
        self.assertEqual(listlib.review_name(feature, "open-notes.md"),
                         "004-IDEA-4-refund-export/work/list-review/open-notes.md")
        path = listlib.save_round(feature, 1, "- [high] x")
        self.assertEqual(path, folder / "work" / "list-review" / "round-1.md")

    def test_list_paths_stay_in_the_list_folder(self):
        fl = lists.create(self.ws, "Add a refund reason please", "refunds")
        paths = listlib.list_paths(fl)
        self.assertEqual(paths.briefs, fl.folder / "briefs")
        self.assertEqual(paths.brief("002-write-1.md"), fl.folder / "briefs" / "002-write-1.md")
        self.assertEqual(paths.version(2), fl.folder / "versions" / "list-v2.md")
        self.assertEqual(fl.folder.parent.name, "lists")


# --------------------------------------------------------------------------- the whole list on the sample project


class ApproveTest(test_list.Base):
    """The sample project, then new, save and approve with the real groom script."""

    def test_new_save_approve_status(self):
        text = self.approved()
        self.assertIn("Approved: by Asha. The list is locked.", text)
        st = self.state()
        self.assertEqual([x["feature"] for x in st["items"]], [2, 3])
        self.assertTrue((self.folder() / "versions" / "list-v1.md").is_file())
        for n in (2, 3):
            child = self.feature(n)
            scope = child.layout.scope                              # where the list wrote the brief sections
            self.assertEqual(child.path.parent, self.ws / "features")
            self.assertEqual(child.layout.folder.parent.name, "features")
            self.assertEqual(scope, child.path / "scope.md")
            self.assertEqual(child.layout.requirement, child.path / "requirement.md")
            meta, body = features.parse_front_matter(scope.read_text(encoding="utf-8"))
            self.assertEqual((meta["status"], meta["approved_by"], meta["via"]), ("approved", "Asha", "list 001"))
            self.assertIn("Part of feature list 001", body)
            self.assertTrue(child.layout.requirement.is_file())
        self.assertIn("1  002", test_list.run("--status", ws=self.ws))
        self.assertTrue((self.ws / "features" / "001-PAY-120-refunds-for-card-payments" / "requirement.md").is_file())


if __name__ == "__main__":
    unittest.main()
