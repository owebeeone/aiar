"""Tests for how `aiar create` turns command-line paths into archive entries."""
import io
import os
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import aiar
from aiar import extract_aiar

TREE = [
    "README.md",
    "src/main.py",
    "src/util.py",
    "src/pkg/a.py",
    "src/pkg/b.txt",
    "src/other/c.py",
    "tests/test_main.py",
    "docs/guide.md",
]
ENTRY_RE = re.compile(r"^\+{10}-{8}:[0-9a-f-]{36}:[tb]:(.+)$", re.MULTILINE)


class CreateCliTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = Path(tempfile.mkdtemp(prefix="aiar_cli_")).resolve()
        self.proj = self.temp_dir / "proj"
        (self.proj / ".git").mkdir(parents=True)
        for rel in TREE:
            p = self.proj / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(f"{rel}\n", encoding="utf-8")
        self.archive = self.temp_dir / "out.aiar"
        self.old_cwd = os.getcwd()

    def tearDown(self):
        os.chdir(self.old_cwd)
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def _run(self, *args, cwd=None, output=True):
        """Run `aiar ARGS` in cwd; returns (exit code, stdout, stderr)."""
        argv = ["aiar", *args] + (["-o", str(self.archive)] if output else [])
        stdout, stderr = io.StringIO(), io.StringIO()
        os.chdir(cwd or self.proj)
        code = 0
        try:
            with mock.patch.object(sys, "argv", argv), \
                    mock.patch("sys.stdout", stdout), mock.patch("sys.stderr", stderr):
                aiar._main()
        except SystemExit as e:
            code = e.code
        finally:
            os.chdir(self.old_cwd)
        return code, stdout.getvalue(), stderr.getvalue()

    def _entries(self, *args, cwd=None):
        code, _, err = self._run("create", *args, cwd=cwd)
        self.assertEqual(code, 0, err)
        return sorted(ENTRY_RE.findall(self.archive.read_text(encoding="utf-8")))

    # --- archive paths are relative to the current directory, as typed ---

    def test_directory(self):
        self.assertEqual(self._entries("src/pkg"), ["src/pkg/a.py", "src/pkg/b.txt"])

    def test_directory_recurses(self):
        self.assertEqual(self._entries("src"), [
            "src/main.py", "src/other/c.py", "src/pkg/a.py", "src/pkg/b.txt", "src/util.py",
        ])

    def test_single_file(self):
        self.assertEqual(self._entries("src/main.py"), ["src/main.py"])

    def test_files_in_same_directory_keep_their_directory(self):
        self.assertEqual(self._entries("src/main.py", "src/util.py"), ["src/main.py", "src/util.py"])

    def test_sibling_directories_keep_their_parent(self):
        self.assertEqual(self._entries("src/pkg", "src/other"),
                         ["src/other/c.py", "src/pkg/a.py", "src/pkg/b.txt"])

    def test_mixed_files_and_directories(self):
        self.assertEqual(self._entries("src/pkg", "docs/guide.md"),
                         ["docs/guide.md", "src/pkg/a.py", "src/pkg/b.txt"])

    def test_current_directory(self):
        self.assertEqual(self._entries("."), sorted(TREE))

    def test_dot_slash_and_trailing_slash_are_normalized(self):
        self.assertEqual(self._entries("./src/pkg/"), ["src/pkg/a.py", "src/pkg/b.txt"])

    def test_absolute_path_inside_cwd(self):
        self.assertEqual(self._entries(str(self.proj / "src" / "pkg")), ["src/pkg/a.py", "src/pkg/b.txt"])

    def test_overlapping_paths_are_deduplicated(self):
        self.assertEqual(self._entries("src/pkg", "src/pkg/a.py"), ["src/pkg/a.py", "src/pkg/b.txt"])

    def test_paths_outside_cwd_keep_last_component(self):
        self.assertEqual(self._entries(str(self.proj / "src" / "pkg"), cwd=self.proj / "docs"),
                         ["pkg/a.py", "pkg/b.txt"])
        self.assertEqual(self._entries("../docs", ".", cwd=self.proj / "src"), [
            "docs/guide.md", "src/main.py", "src/other/c.py", "src/pkg/a.py", "src/pkg/b.txt",
            "src/util.py",
        ])

    def test_archive_extracts_back_into_place(self):
        self._entries("src/pkg", "docs")
        out = self.temp_dir / "restore"
        with mock.patch("sys.stdout"):
            extract_aiar(self.archive, output_dir=str(out))
        for rel in ("src/pkg/a.py", "src/pkg/b.txt", "docs/guide.md"):
            self.assertEqual((out / rel).read_bytes(), (self.proj / rel).read_bytes())

    # --- wildcards, filters, and errors ---

    def test_wildcards_are_expanded(self):
        # PowerShell and cmd pass wildcards through unexpanded.
        self.assertEqual(self._entries("src/*.py"), ["src/main.py", "src/util.py"])
        self.assertEqual(self._entries("src/**/*.py"),
                         ["src/main.py", "src/other/c.py", "src/pkg/a.py", "src/util.py"])

    def test_wildcard_matches_respect_gitignore(self):
        (self.proj / ".gitignore").write_text("util.py\n", encoding="utf-8")
        self.assertEqual(self._entries("src/*.py"), ["src/main.py"])
        # A file named explicitly is still included.
        self.assertEqual(self._entries("src/util.py"), ["src/util.py"])

    def test_include_and_exclude_match_paths_as_typed(self):
        self.assertEqual(self._entries(".", "--include", "src/pkg/*"), ["src/pkg/a.py", "src/pkg/b.txt"])
        self.assertEqual(self._entries(".", "--exclude", "src/*,tests/*"), ["README.md", "docs/guide.md"])
        self.assertEqual(self._entries("src", "--include", "*.txt"), ["src/pkg/b.txt"])

    def test_missing_path_is_an_error(self):
        code, _, err = self._run("create", "src/typo", "src/main.py")
        self.assertEqual(code, 2)
        self.assertIn("path not found: 'src/typo'", err)
        self.assertFalse(self.archive.exists())

    def test_unmatched_wildcard_is_an_error(self):
        code, _, err = self._run("create", "src/*.rs")
        self.assertEqual(code, 2)
        self.assertIn("no files match 'src/*.rs'", err)

    def test_nothing_to_archive_is_an_error(self):
        code, _, err = self._run("create", "src", "--include", "*.rs")
        self.assertEqual(code, 1)
        self.assertIn("No files found to archive.", err)

    # --- output handling ---

    def test_output_file_inside_tree_is_not_archived_on_rerun(self):
        out = self.proj / "src" / "out.aiar"
        for _ in range(2):
            code, _, err = self._run("create", "src", "-o", str(out), output=False)
            self.assertEqual(code, 0, err)
        entries = ENTRY_RE.findall(out.read_text(encoding="utf-8"))
        self.assertNotIn("src/out.aiar", entries)

    def test_verbose_to_stdout_keeps_archive_clean(self):
        code, out, err = self._run("create", "src/pkg", "--lang", "bare", "-v", output=False)
        self.assertEqual(code, 0, err)
        self.assertNotIn("Adding:", out)
        self.assertIn("Adding: src/pkg/a.py", err)
        self.assertTrue(out.startswith('SEPARATOR="'))

    def test_extract_handles_bom_and_utf16_archives(self):
        # e.g. an archive saved with PowerShell's `>` redirection
        self._entries("src/pkg")
        text = self.archive.read_text(encoding="utf-8")
        for name, data in (("bom", b"\xef\xbb\xbf" + text.encode("utf-8")),
                           ("utf16", text.encode("utf-16"))):
            with self.subTest(encoding=name):
                archive = self.temp_dir / f"{name}.aiar"
                archive.write_bytes(data)
                out = self.temp_dir / f"out_{name}"
                with mock.patch("sys.stdout"):
                    extract_aiar(archive, output_dir=str(out))
                self.assertEqual((out / "src/pkg/a.py").read_text(encoding="utf-8"), "src/pkg/a.py\n")


if __name__ == "__main__":
    unittest.main()
