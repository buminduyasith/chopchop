import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))

from chopchoplib.config import find_workspace  # noqa: E402


def git_init(path):
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q", str(path)], check=True, capture_output=True)


def write_config(folder, text):
    ws = folder / "_chopchop"
    ws.mkdir(exist_ok=True)
    (ws / "chopchop.yaml").write_text(text)
    return ws


class FindWorkspaceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        self.cwd = os.getcwd()
        self.home = os.environ.pop("CHOPCHOP_HOME", None)

    def tearDown(self):
        os.chdir(self.cwd)
        os.environ.pop("CHOPCHOP_HOME", None)
        if self.home is not None:
            os.environ["CHOPCHOP_HOME"] = self.home
        self.tmp.cleanup()

    def find(self, folder, **kw):
        os.chdir(str(folder))
        return find_workspace(**kw)

    def test_nested_repo_ignores_an_unrelated_parent_workspace(self):
        write_config(self.root, "project: {name: x}\nrepos:\n  other: ../other\n")
        repo = self.root / "trials" / "walk"
        git_init(repo)
        self.assertEqual(self.find(repo), repo / "_chopchop")
        self.assertEqual(self.find(repo / ".git" / ".." ), repo / "_chopchop")

    def test_works_from_a_sub_folder_of_the_repo(self):
        write_config(self.root, "repos:\n  other: ../other\n")
        repo = self.root / "app"
        git_init(repo)
        (repo / "src" / "deep").mkdir(parents=True)
        self.assertEqual(self.find(repo / "src" / "deep"), repo / "_chopchop")

    def test_parent_workspace_that_lists_the_repo_is_used(self):
        ws = write_config(self.root, "repos:\n  api: ../api\n  web:\n    path: ../web\n    knowledge: [s.md]\n")
        for name in ("api", "web"):
            git_init(self.root / name)
        self.assertEqual(self.find(self.root / "api"), ws)
        self.assertEqual(self.find(self.root / "web"), ws)

    def test_parent_workspace_with_dotted_and_absolute_paths(self):
        repo = self.root / "team" / "api"
        git_init(repo)
        ws = write_config(self.root / "team", "repos:\n  api: ../sub/../api\n")
        self.assertEqual(self.find(repo), ws)
        ws = write_config(self.root / "team", "repos:\n  api: %s\n" % repo)
        self.assertEqual(self.find(repo), ws)

    def test_sibling_repo_not_listed_is_not_served_by_the_parent(self):
        write_config(self.root, "repos:\n  api: ../api\n")
        git_init(self.root / "api")
        git_init(self.root / "other")
        self.assertEqual(self.find(self.root / "other"), self.root / "other" / "_chopchop")

    def test_broken_parent_config_is_skipped(self):
        write_config(self.root, "repos:\n  - [oops\n   bad: : :\n")
        repo = self.root / "app"
        git_init(repo)
        self.assertEqual(self.find(repo), repo / "_chopchop")

    def test_parent_config_with_odd_shapes_is_skipped(self):
        repo = self.root / "app"
        git_init(repo)
        for text in ("just a string\n", "repos: 5\n", "repos:\n  - 12\n  - null\n", ""):
            write_config(self.root, text)
            self.assertEqual(self.find(repo), repo / "_chopchop", repr(text))

    def test_workspace_inside_the_repo_is_used(self):
        repo = self.root / "app"
        git_init(repo)
        ws = write_config(repo, "repos:\n  app: ..\n")
        write_config(self.root, "repos:\n  other: ../other\n")
        self.assertEqual(self.find(repo), ws)
        (repo / "src").mkdir()
        self.assertEqual(self.find(repo / "src"), ws)

    def test_chopchop_home_wins(self):
        write_config(self.root, "repos:\n  other: ../other\n")
        repo = self.root / "app"
        git_init(repo)
        mine = self.root / "elsewhere" / "_chopchop"
        os.environ["CHOPCHOP_HOME"] = str(mine)
        self.assertEqual(self.find(repo), mine)

    def test_explicit_workspace_wins(self):
        repo = self.root / "app"
        git_init(repo)
        mine = self.root / "x" / "_chopchop"
        self.assertEqual(self.find(repo, explicit=str(mine)), mine)

    def test_no_git_repo_keeps_the_old_walk_up(self):
        ws = write_config(self.root, "repos:\n  other: ../other\n")
        folder = self.root / "plain"
        folder.mkdir()
        self.assertEqual(self.find(folder), ws)


if __name__ == "__main__":
    unittest.main()
