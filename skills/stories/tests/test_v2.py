"""Stories --ingest in a v2 workspace: a new feature goes in features/<name>/requirement.md."""

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))

import chopchop_stories  # noqa: E402
from chopchoplib import features  # noqa: E402

STORIES = {"epic": {"id": "PAY-120", "title": "Refunds for customers", "status": "In Progress"},
           "stories": [{"id": "PAY-121", "title": "Ask for a refund", "status": "To Do",
                        "description": "A customer asks for a refund."}]}


class V2IngestTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.ws = self.root / "_chopchop"
        self.file = self.root / "stories.json"
        self.file.write_text(json.dumps(STORIES))

    def tearDown(self):
        self.tmp.cleanup()

    def ingest(self, *extra):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = chopchop_stories.main(["--ingest", str(self.file), "--workspace", str(self.ws)] + list(extra))
        self.assertEqual(code, 0, out.getvalue())
        return out.getvalue()

    def test_v2_workspace_puts_the_feature_in_features(self):
        (self.ws / "features").mkdir(parents=True)
        out = self.ingest()
        folder = self.ws / "features" / "001-PAY-120-refunds-for-customers"
        self.assertTrue((folder / "requirement.md").is_file())
        self.assertFalse((folder / "requirements").exists())
        self.assertFalse((self.ws / "001-PAY-120-refunds-for-customers").exists())
        self.assertIn("features/001-PAY-120-refunds-for-customers/requirement.md", out)
        f = features.resolve(self.ws, "PAY-120")
        self.assertEqual((f.path, f.layout.version), (folder, 2))
        self.assertIn("PAY-121", f.file.read_text())

    def test_resync_keeps_the_v2_feature_in_place(self):
        (self.ws / "features").mkdir(parents=True)
        self.ingest()
        more = dict(STORIES, stories=STORIES["stories"] + [{"id": "PAY-122", "title": "See the refund",
                                                                  "status": "To Do"}])
        self.file.write_text(json.dumps(more))
        out = self.ingest()
        self.assertIn("Added:    PAY-122", out)
        self.assertEqual([p.name for p in (self.ws / "features").iterdir()], ["001-PAY-120-refunds-for-customers"])

    def test_new_workspace_is_v2(self):
        self.ingest()
        self.assertTrue((self.ws / "features" / "001-PAY-120-refunds-for-customers" / "requirement.md").is_file())

    def test_v1_workspace_stays_v1(self):
        self.ws.mkdir()
        self.ingest()
        self.assertTrue((self.ws / "001-PAY-120-refunds-for-customers" / "requirements" / "requirement.md").is_file())
        self.assertFalse((self.ws / "features").exists())


if __name__ == "__main__":
    unittest.main()
