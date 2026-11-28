import shutil
import tempfile
import unittest
from pathlib import Path

from aiar.grouping import group_files, relative_name


def _touch(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("x\n", encoding="utf-8")
    return path


class GroupingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="aiar_group_")).resolve()

    def tearDown(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)

    def _names(self, groups):
        return {g.name: sorted(f.relative_to(self.root).as_posix() for f in g.files) for g in groups}

    def test_nested_repositories_give_one_group_each(self):
        ws = self.root / "ws"
        (ws / ".git").mkdir(parents=True)
        (ws / "member-a" / ".git").mkdir(parents=True)
        _touch(ws / "member-b" / ".git")  # a .git file, as in a linked worktree
        files = [
            _touch(ws / "README.md"),
            _touch(ws / "docs" / "a.md"),
            _touch(ws / "member-a" / "src" / "a.c"),
            _touch(ws / "member-a" / "b.c"),
            _touch(ws / "member-b" / "c.c"),
        ]
        groups = group_files(files, [ws], self.root)
        self.assertEqual(
            self._names(groups),
            {
                "ws": ["ws/README.md", "ws/docs/a.md"],
                "ws/member-a": ["ws/member-a/b.c", "ws/member-a/src/a.c"],
                "ws/member-b": ["ws/member-b/c.c"],
            },
        )

    def test_files_outside_repositories_group_by_operand(self):
        a = self.root / "a"
        b = self.root / "b"
        files = [_touch(a / "x"), _touch(a / "sub" / "y"), _touch(b / "z")]
        groups = group_files(files, [a, b], self.root)
        self.assertEqual(self._names(groups), {"a": ["a/sub/y", "a/x"], "b": ["b/z"]})

    def test_overlapping_operands_use_the_first(self):
        a = self.root / "a"
        files = [_touch(a / "sub" / "y")]
        groups = group_files(files, [a / "sub", a], self.root)
        self.assertEqual(self._names(groups), {"a/sub": ["a/sub/y"]})

    def test_repository_at_or_above_base_is_dot(self):
        (self.root / ".git").mkdir()
        base = self.root / "src"
        files = [_touch(base / "m.c")]
        groups = group_files(files, [base], base)
        self.assertEqual([g.name for g in groups], ["."])
        self.assertEqual(groups[0].root, self.root)

    def test_file_operand_outside_repository(self):
        f = _touch(self.root / "loose.txt")
        groups = group_files([f], [f], self.root)
        self.assertEqual(self._names(groups), {"loose.txt": ["loose.txt"]})

    def test_deterministic_order(self):
        files = [_touch(self.root / n / "f") for n in ("c", "a", "b")]
        operands = [self.root / n for n in ("c", "a", "b")]
        first = group_files(files, operands, self.root)
        second = group_files(list(reversed(files)), operands, self.root)
        self.assertEqual(first, second)
        self.assertEqual([g.name for g in first], ["a", "b", "c"])

    def test_relative_name(self):
        self.assertEqual(relative_name(self.root, self.root), ".")
        self.assertEqual(relative_name(self.root.parent, self.root), ".")
        self.assertEqual(relative_name(self.root / "a" / "b", self.root), "a/b")


if __name__ == "__main__":
    unittest.main()
