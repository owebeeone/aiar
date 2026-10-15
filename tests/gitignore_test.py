"""Tests that `aiar create` respects .gitignore rules the way git does."""
import os
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import aiar


class GitIgnoreTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = Path(tempfile.mkdtemp(prefix="aiar_gi_")).resolve()
        self.repo = self.temp_dir / "repo"
        self.repo.mkdir()
        (self.repo / ".git").mkdir()
        self.old_cwd = os.getcwd()

    def tearDown(self):
        os.chdir(self.old_cwd)
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def _files(self, *paths):
        for rel in paths:
            p = self.repo / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(f"{rel}\n", encoding="utf-8")

    def _gitignore(self, rel_dir, *patterns):
        p = self.repo / rel_dir / ".gitignore"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("\n".join(patterns) + "\n", encoding="utf-8")

    def _archived(self, *args, cwd=None):
        """Run `aiar create ARGS` from cwd and return the archived paths."""
        archive = self.temp_dir / "out.aiar"
        argv = ["aiar", "create", *args, "-o", str(archive)]
        os.chdir(cwd or self.repo)
        try:
            with mock.patch.object(sys, "argv", argv), mock.patch("sys.stdout"):
                aiar._main()
        finally:
            os.chdir(self.old_cwd)
        if not archive.exists():
            return set()
        content = archive.read_text(encoding="utf-8")
        return set(re.findall(r"^\+{10}-{8}:[0-9a-f-]+:[tb]:(.+)$", content, re.MULTILINE))

    def test_anchored_patterns_when_archiving_repo_root(self):
        # Archiving "." puts the repo directory name in archive paths ("...");
        # anchored patterns must still be matched relative to the repo root.
        self._gitignore(".", "/build/", "docs/_build/")
        self._files("keep.txt", "build/out.o", "docs/_build/index.html", "docs/guide.md",
                    "src/build/keep_me.py")
        self.assertEqual(self._archived("."), {
            ".gitignore", "keep.txt", "docs/guide.md", "src/build/keep_me.py",
        })

    def test_anchored_patterns_when_archiving_repo_by_path(self):
        self._gitignore(".", "/build/")
        self._files("keep.txt", "build/out.o")
        self.assertEqual(self._archived(str(self.repo), cwd=self.temp_dir),
                         {"repo/.gitignore", "repo/keep.txt"})

    def test_root_rules_apply_when_archiving_subdirectory(self):
        self._gitignore(".", "src/generated/", "*.log")
        self._files("src/main.py", "src/generated/gen.py", "src/debug.log")
        self.assertEqual(self._archived("src"), {"src/main.py"})
        self.assertEqual(self._archived(".", cwd=self.repo / "src"), {"main.py"})

    def test_nested_gitignore_is_respected(self):
        self._gitignore("src", "local.txt", "/only_here.txt")
        self._files("local.txt", "src/main.py", "src/local.txt", "src/sub/local.txt",
                    "src/only_here.txt", "src/sub/only_here.txt")
        self.assertEqual(self._archived("."), {
            "local.txt", "src/.gitignore", "src/main.py", "src/sub/only_here.txt",
        })

    def test_nested_gitignore_negation_overrides_parent(self):
        self._gitignore(".", "*.log")
        self._gitignore("logs", "!important.log")
        self._files("a.log", "logs/debug.log", "logs/important.log")
        self.assertEqual(self._archived("."), {
            ".gitignore", "logs/.gitignore", "logs/important.log",
        })

    def test_files_in_ignored_directory_cannot_be_reincluded(self):
        # Same as git: once a directory is excluded, "!" can't bring back its files.
        self._gitignore(".", "vendor/", "!vendor/keep.txt")
        self._files("main.py", "vendor/keep.txt", "vendor/lib.py")
        self.assertEqual(self._archived("."), {".gitignore", "main.py"})

    def test_git_info_exclude_is_respected(self):
        (self.repo / ".git" / "info").mkdir()
        (self.repo / ".git" / "info" / "exclude").write_text("scratch/\n", encoding="utf-8")
        self._files("main.py", "scratch/notes.txt")
        self.assertEqual(self._archived("."), {"main.py"})

    def _gwz_workspace(self):
        """Lay out a GWZ workspace: member repos listed in a managed exclude block."""
        (self.repo / ".git" / "info").mkdir()
        (self.repo / ".git" / "info" / "exclude").write_text(
            "# File patterns to ignore; see `git help ignore` for more information.\n"
            "scratch/\n"
            "# BEGIN GWZ managed member repositories\n"
            "/.gwz/\n"
            "/gwz.conf/.tmp/\n"
            "/member-a/\n"
            "/member-b/\n"
            "/not-a-repo/\n"
            "# END GWZ managed member repositories\n",
            encoding="utf-8",
        )
        for member in ("member-a", "member-b"):
            (self.repo / member / ".git").mkdir(parents=True)
            (self.repo / member / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
        self._files("README.md", "gwz.conf/gwz.yml", "gwz.conf/.tmp/x", ".gwz/locks/l",
                    "scratch/notes.txt", "not-a-repo/file.txt",
                    "member-a/src/main.py", "member-b/lib.rs")

    def test_gwz_member_repos_are_not_ignored(self):
        self._gwz_workspace()
        self.assertEqual(self._archived("."), {
            "README.md", "gwz.conf/gwz.yml",
            "member-a/src/main.py", "member-b/lib.rs",
        })

    def test_gwz_member_repo_uses_its_own_ignore_rules(self):
        self._gwz_workspace()
        (self.repo / "member-a" / ".gitignore").write_text("*.log\n", encoding="utf-8")
        (self.repo / "member-b" / ".git" / "info").mkdir()
        (self.repo / "member-b" / ".git" / "info" / "exclude").write_text("/target/\n", encoding="utf-8")
        self._files("member-a/debug.log", "member-b/target/out.o")
        archived = self._archived(".")
        self.assertIn("member-a/.gitignore", archived)
        self.assertNotIn("member-a/debug.log", archived)
        self.assertNotIn("member-b/target/out.o", archived)

    def test_git_directory_is_always_excluded(self):
        (self.repo / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
        self._files("main.py", "sub/.git")
        self.assertEqual(self._archived("."), {"main.py"})

    def test_gitignore_honored_outside_git_repo(self):
        shutil.rmtree(self.repo / ".git")
        self._gitignore(".", "/dist/", "*.tmp")
        self._gitignore("src", "local.txt")
        self._files("main.py", "dist/app.js", "x.tmp", "src/local.txt", "src/ok.py")
        self.assertEqual(self._archived("."), {
            ".gitignore", "main.py", "src/.gitignore", "src/ok.py",
        })

    def test_no_gitignore_flag_includes_everything(self):
        self._gitignore(".", "*.log", "/build/")
        self._files("main.py", "debug.log", "build/out.o")
        self.assertEqual(self._archived(".", "--no-gitignore"), {
            ".gitignore", "main.py", "debug.log", "build/out.o",
        })

    def test_explicit_file_bypasses_gitignore(self):
        self._gitignore(".", "secret.txt")
        self._files("secret.txt", "main.py")
        self.assertEqual(self._archived("secret.txt", "main.py"), {"secret.txt", "main.py"})


if __name__ == "__main__":
    unittest.main()
