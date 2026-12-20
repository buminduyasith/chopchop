import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))

from chopchoplib.config import exclude_workspace  # noqa: E402


class ExcludeWorkspaceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name).resolve() / "app"
        self.repo.mkdir()
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True, capture_output=True)
        self.exclude = self.repo / ".git" / "info" / "exclude"

    def tearDown(self):
        self.tmp.cleanup()

    def test_writes_git_exclude_and_leaves_gitignore_alone(self):
        changed, already = exclude_workspace(self.repo / "_chopchop")
        self.assertEqual((changed, already), (str(self.exclude), False))
        self.assertIn("_chopchop/", self.exclude.read_text())
        self.assertFalse((self.repo / ".gitignore").exists())
        status = subprocess.run(["git", "status", "--porcelain"], cwd=str(self.repo), capture_output=True, text=True)
        self.assertEqual(status.stdout.strip(), "")

    def test_twice_adds_the_line_once(self):
        exclude_workspace(self.repo / "_chopchop")
        self.assertEqual(exclude_workspace(self.repo / "_chopchop"), (None, True))
        self.assertEqual(self.exclude.read_text().count("_chopchop/"), 1)

    def test_existing_gitignore_line_is_left_alone(self):
        (self.repo / ".gitignore").write_text("build/\n_chopchop/\n")
        self.assertEqual(exclude_workspace(self.repo / "_chopchop"), (None, True))
        self.assertEqual((self.repo / ".gitignore").read_text(), "build/\n_chopchop/\n")
        self.assertNotIn("_chopchop", self.exclude.read_text() if self.exclude.exists() else "")

    def test_workspace_outside_a_repo_is_not_touched(self):
        folder = Path(self.tmp.name).resolve() / "plain"
        folder.mkdir()
        self.assertEqual(exclude_workspace(folder / "_chopchop"), (None, False))

    def test_workspace_in_a_repo_sub_folder_is_not_touched(self):
        (self.repo / "sub").mkdir()
        self.assertEqual(exclude_workspace(self.repo / "sub" / "_chopchop"), (None, False))


if __name__ == "__main__":
    unittest.main()
