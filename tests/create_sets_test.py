"""`aiar create` with a size limit: messages, statuses, sets and replacement."""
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
from aiar.naming import part_name
from aiar.sets import SetLine, read_set_line

SEP_RE = re.compile(rb"\+{10}-{8}:[0-9a-f-]{36}:")
ENTRY_RE = re.compile(r"^(?:// |# )?\+{10}-{8}:[0-9a-f-]{36}:[tb]:(.+)$", re.MULTILINE)


class CreateSetTests(unittest.TestCase):
    def setUp(self):
        self.temp = Path(tempfile.mkdtemp(prefix="aiar_sets_")).resolve()
        self.proj = self.temp / "proj"
        for repo in ("alpha", "beta", "gamma"):
            (self.proj / repo / ".git").mkdir(parents=True)
            for i in range(3):
                f = self.proj / repo / "src" / f"m{i}.txt"
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_bytes((f"{repo} {i} " * 500 + "\n").encode())
        self.old_cwd = os.getcwd()

    def tearDown(self):
        os.chdir(self.old_cwd)
        shutil.rmtree(self.temp, ignore_errors=True)

    def run_aiar(self, *args, cwd=None):
        stdout, stderr = io.StringIO(), io.StringIO()
        os.chdir(cwd or self.proj)
        code = 0
        try:
            with mock.patch.object(sys, "argv", ["aiar", *args]), \
                    mock.patch("sys.stdout", stdout), mock.patch("sys.stderr", stderr):
                aiar._main()
        except SystemExit as e:
            code = e.code
        finally:
            os.chdir(self.old_cwd)
        return code, stdout.getvalue(), stderr.getvalue()

    def all_files(self):
        return sorted(p.relative_to(self.proj).as_posix() for p in self.proj.rglob("*.txt"))

    def entries(self, data: bytes):
        return ENTRY_RE.findall(data.decode("utf-8", errors="replace"))

    def test_fitting_archive_is_one_file_like_unlimited(self):
        out = self.temp / "one.sh"
        unlimited = self.temp / "unlimited.sh"
        self.assertEqual(self.run_aiar("create", ".", "-o", str(out))[0], 0)
        code, stdout, _ = self.run_aiar("create", ".", "-o", str(unlimited), "--max-size", "unlimited")
        self.assertEqual(code, 0)
        self.assertEqual(stdout, f"aiar script created at '{unlimited}'\n")
        a, b = out.read_bytes(), unlimited.read_bytes()
        self.assertEqual(SEP_RE.sub(b"S", a), SEP_RE.sub(b"S", b))
        self.assertEqual(read_set_line(a[:4096]), "none")

    def test_zero_and_unlimited_give_one_file(self):
        for value in ("0", "0k", "unlimited"):
            with self.subTest(value):
                out = self.temp / f"z{value}.sh"
                code, _, _ = self.run_aiar("create", ".", "-o", str(out), "--max-size", value)
                self.assertEqual(code, 0)
                self.assertTrue(out.is_file())

    def test_bad_sizes_are_usage_errors(self):
        for value in ("KB", "1.5M", "-1", "x", "512KB"):
            with self.subTest(value):
                code, _, stderr = self.run_aiar("create", ".", "-o", str(self.temp / "x.sh"), "--max-size", value)
                self.assertEqual(code, 2)
                self.assertIn("--max-size", stderr)

    def make_set(self, lang_suffix=".sh", limit="24000", extra=()):
        out = self.temp / f"rel{lang_suffix}"
        code, stdout, stderr = self.run_aiar("create", ".", "-o", str(out), "--max-size", limit, *extra)
        self.assertEqual(code, 0, stderr)
        return out, stdout, stderr

    def test_set_is_written_within_the_limit_and_each_part_extracts(self):
        for suffix in (".sh", ".py", ".js", ".ps1", ".aiar"):
            with self.subTest(suffix):
                out, stdout, _ = self.make_set(suffix)
                directory = Path(f"{out}.parts")
                names = sorted(os.listdir(directory))
                total = len(names)
                self.assertGreater(total, 1)
                self.assertEqual(stdout, f"aiar set created at '{out}.parts' ({total} parts)\n")
                self.assertEqual(names, sorted(part_name(out, n, total) for n in range(1, total + 1)))
                seen = []
                ids = set()
                for name in names:
                    data = (directory / name).read_bytes()
                    self.assertLessEqual(len(data), 24000, name)
                    found = read_set_line(data[:4096])
                    self.assertIsInstance(found, SetLine)
                    ids.add(found.set_id)
                    dest = self.temp / "x" / suffix / name
                    dest.mkdir(parents=True)
                    with mock.patch("sys.stdout", io.StringIO()):
                        extract_aiar(str(directory / name), output_dir=str(dest))
                    seen += sorted(p.relative_to(dest).as_posix() for p in dest.rglob("*.txt"))
                self.assertEqual(len(ids), 1)
                self.assertEqual(sorted(seen), self.all_files())

    def test_stdout_fails_when_a_set_is_needed(self):
        for extra in ((), ("--max-size", "7000")):
            big = self.proj / "big.txt"
            big.write_bytes(b"x" * 600000 + b"\n") if not extra else None
            with self.subTest(extra=extra):
                code, stdout, stderr = self.run_aiar("create", ".", *extra)
                self.assertEqual(code, 1)
                self.assertEqual(stdout, "")
                self.assertIn("-o", stderr)
                self.assertIn("--max-size unlimited", stderr)
            if big.exists():
                big.unlink()
        code, stdout, _ = self.run_aiar("create", ".", "--max-size", "unlimited")
        self.assertEqual(code, 0)
        self.assertTrue(stdout.startswith("#!/bin/bash\n"))

    def test_lone_over_limit_file_is_one_file(self):
        big = self.temp / "solo" / "big.txt"
        big.parent.mkdir()
        big.write_bytes(b"y" * 20000 + b"\n")
        code, stdout, stderr = self.run_aiar("create", "big.txt", "--max-size", "7000", cwd=big.parent)
        self.assertEqual(code, 0)
        self.assertTrue(stdout.startswith("#!/bin/bash\n# aiar: "))
        self.assertIn("'big.txt' needs", stderr)
        self.assertIn("standard output", stderr)

    def test_over_limit_file_in_a_set(self):
        (self.proj / "beta" / "src" / "huge.txt").write_bytes(b"z" * 60000 + b"\n")
        out, _, stderr = self.make_set()
        self.assertRegex(stderr, r"'beta/src/huge\.txt' needs [0-9]+ bytes, more than the limit of 24000 bytes; "
                                 r"it is written whole in part rel\.aiar\.[0-9]+of[0-9]+\.sh on its own\.")
        directory = Path(f"{out}.parts")
        holders = [n for n in os.listdir(directory) if b"over limit: beta/src/huge.txt" in (directory / n).read_bytes()]
        self.assertEqual(len(holders), 1)
        self.assertEqual(self.entries((directory / holders[0]).read_bytes()), ["beta/src/huge.txt"])

    def test_verbose_summary(self):
        _, _, stderr = self.make_set(extra=("-v",))
        summary = [l for l in stderr.splitlines() if re.match(r"rel\.aiar\.[0-9]+of[0-9]+\.sh: ", l)]
        self.assertGreater(len(summary), 1)
        for line in summary:
            self.assertRegex(line, r": [0-9]+ bytes, [0-9]+ files")

    def test_rerun_inside_the_tree_archives_none_of_its_output(self):
        out = self.proj / "rel.sh"
        _, _, err1 = self.run_aiar("create", ".", "-o", "rel.sh", "--max-size", "24000", "-v")
        (self.proj / f"rel.sh.old-{'0' * 8}-0000-4000-8000-{'0' * 12}").write_bytes(b"#!/bin/bash\n")
        _, _, err2 = self.run_aiar("create", ".", "-o", "rel.sh", "--max-size", "24000", "-v")
        added1 = [l for l in err1.splitlines() if l.startswith("Adding: ")]
        added2 = [l for l in err2.splitlines() if l.startswith("Adding: ")]
        self.assertEqual(added1, added2)
        self.assertFalse(any("rel.sh" in l for l in added2))
        self.assertTrue(Path(f"{out}.parts").is_dir())

    def test_rerun_replaces_set_with_file_and_back(self):
        out, _, _ = self.make_set()
        self.assertEqual(self.run_aiar("create", "alpha", "-o", str(out))[0], 0)
        self.assertTrue(out.is_file())
        self.assertFalse(Path(f"{out}.parts").exists())
        self.make_set()
        self.assertFalse(out.exists())
        self.assertTrue(Path(f"{out}.parts").is_dir())
        self.assertEqual(sorted(os.listdir(self.temp)), ["proj", "rel.sh.parts"])

    def test_refused_replacement_is_status_1(self):
        out = self.temp / "rel.sh"
        out.write_bytes(b"not an archive\n")
        code, stdout, stderr = self.run_aiar("create", ".", "-o", str(out), "--max-size", "7000")
        self.assertEqual(code, 1)
        self.assertEqual(stdout, "")
        self.assertIn("not an aiar archive", stderr)
        self.assertEqual(out.read_bytes(), b"not an archive\n")


if __name__ == "__main__":
    unittest.main()
