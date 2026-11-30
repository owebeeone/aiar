"""Whole-set extraction: one conformance suite for every extractor.

Six rows: the four self-extractors and the Python and Rust `aiar extract`
(which run on bare sets). Each test builds a three-part set, one repository
per part, and checks a row's tree, status and messages against the design's
"Extraction" and the extraction messages in the implementation plan.
"""
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import aiar

REPO = Path(__file__).resolve().parents[1]
SRC = REPO / "src"
EXE = ".exe" if os.name == "nt" else ""
PYTHON_CLI = [sys.executable, "-c", f"import sys; sys.path.insert(0, {str(SRC)!r}); import aiar; aiar._main()"]

# A binary file whose first base64 line ends in "r" (the bash row's `sed` must keep it).
BINARY = b"\x00" * 56 + b"\x2b" + bytes(range(256))
TREE = {
    "alpha/.git/HEAD": None,
    "beta/.git/HEAD": None,
    "gamma/.git/HEAD": None,
    **{f"alpha/src/a{i}.txt": (f"alpha {i} " * 110 + "\n").encode() for i in range(10)},
    **{f"beta/src/b{i}.txt": (f"beta {i} " * 120 + "\n").encode() for i in range(10)},
    "beta/data.bin": BINARY,
    **{f"gamma/g{i}.txt": (f"gamma {i} caf\u00e9 " * 90 + "\n").encode("latin-1") for i in range(10)},
}
SOURCE = {k: v for k, v in TREE.items() if v is not None}


def _rust_bin():
    env = os.environ.get("AIAR_RUST_BIN")
    if env:
        return Path(env)
    for profile in ("release", "debug"):
        candidate = REPO / "rust" / "target" / profile / f"aiar{EXE}"
        if candidate.is_file():
            return candidate
    return None


def _bash():
    if sys.platform == "darwin":
        return "/bin/bash"  # bash 3.2, as the design requires
    if os.name == "nt":
        git_bash = Path(r"C:\Program Files\Git\bin\bash.exe")
        return str(git_bash) if git_bash.exists() else None
    return shutil.which("bash")


def _powershell():
    return shutil.which("pwsh") or (shutil.which("powershell") if os.name == "nt" else None)


# Each row: the set format it runs on, the part suffix, and how to run a part.
ROWS = {
    "aiar-py": ("bare", ".aiar", lambda part: PYTHON_CLI + ["extract", str(part)]),
    "aiar-rs": ("bare", ".aiar", lambda part: [str(_rust_bin()), "extract", str(part)]),
    "bash": ("bash", ".sh", lambda part: [_bash(), Path(part).as_posix()]),
    "python": ("py", ".py", lambda part: [sys.executable, str(part)]),
    "nodejs": ("nodejs", ".js", lambda part: [shutil.which("node") or "node", str(part)]),
    "powershell": ("powershell", ".ps1", lambda part: [_powershell() or "pwsh", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(part)]),
}
# Rows whose extractor supports sets so far (Steps 3.1 to 3.5 and R3.1).
ENABLED = {"aiar-py", "bash", "python", "nodejs", "powershell"}
AVAILABLE = {
    "aiar-py": True,
    "aiar-rs": _rust_bin() is not None,
    "bash": _bash() is not None,
    "python": True,
    "nodejs": shutil.which("node") is not None,
    "powershell": _powershell() is not None,
}
SELF_EXTRACTORS = {"bash", "python", "nodejs", "powershell"}

# A line inserted after the header lines of a part: it creates MARKER if the part is ever run.
MARKERS = {
    "bash": "touch MARKER #\n",
    "py": "open('MARKER', 'w').close()\n",
    "nodejs": "require('fs').writeFileSync('MARKER', '');\n",
    "powershell": "New-Item -ItemType File -Path MARKER | Out-Null\n",
}


class SetExtractionBase:
    row = None

    @classmethod
    def setUpClass(cls):
        if cls.row not in ENABLED:
            raise unittest.SkipTest(f"{cls.row}: not enabled yet")
        if not AVAILABLE[cls.row]:
            raise unittest.SkipTest(f"{cls.row}: not available on this host")
        cls.lang, cls.suffix, _ = ROWS[cls.row]

    def setUp(self):
        self.temp = Path(tempfile.mkdtemp(prefix=f"aiar_setx_{self.row}_")).resolve()
        self.src = self.temp / "src"
        for rel, data in TREE.items():
            p = self.src / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data if data is not None else b"ref: refs/heads/main\n")
        (self.src / "alpha" / ".git" / "HEAD").unlink()
        (self.src / "beta" / ".git" / "HEAD").unlink()
        (self.src / "gamma" / ".git" / "HEAD").unlink()
        self.parts = self.make_set("rel" + self.suffix)
        self.dest = self.temp / "dest"
        self.dest.mkdir()

    def tearDown(self):
        shutil.rmtree(self.temp, ignore_errors=True)

    # --- helpers ---

    def limit(self, lang):
        """A limit that puts exactly one repository in each part for `lang`."""
        from aiar import records

        sep = "++++++++++--------:00000000-0000-4000-8000-000000000000:"
        variant = records.HeaderVariant(binary_supplement=True, latin1=True)
        reserve = len(records.render_header(lang, sep, variant)) + 1024 + 400
        repos = {}
        for rel in SOURCE:
            size = len(records.render_record(self.src / rel, self.src, sep, lang))
            repos[rel.split("/")[0]] = repos.get(rel.split("/")[0], 0) + size
        return str(reserve + max(repos.values()) + 100)

    def make_set(self, name, where=None, lang=None):
        out = (where or self.temp / "out") / name
        out.parent.mkdir(parents=True, exist_ok=True)
        lang = lang or self.lang
        argv = ["aiar", "create", ".", "-o", str(out), "--max-size", self.limit(lang), "--lang", lang]
        cwd = os.getcwd()
        os.chdir(self.src)
        try:
            with mock.patch.object(sys, "argv", argv), mock.patch("sys.stdout", io.StringIO()):
                aiar._main()
        finally:
            os.chdir(cwd)
        parts = sorted(Path(f"{out}.parts").iterdir())
        self.assertEqual(len(parts), 3, [p.name for p in parts])
        return parts

    def run_part(self, part, *args, cwd=None):
        env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
        r = subprocess.run(ROWS[self.row][2](part) + list(args), cwd=cwd or self.dest, capture_output=True, timeout=300, env=env)
        out = r.stdout.decode("utf-8", errors="replace").replace("\r\n", "\n")
        err = r.stderr.decode("utf-8", errors="replace").replace("\r\n", "\n")
        return r.returncode, out, err

    def tree(self, root=None):
        root = root or self.dest
        return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}

    def assert_full_tree(self, root=None, exact=True):
        got = self.tree(root)
        self.assertEqual(sorted(got), sorted(SOURCE))
        if exact:
            for rel, data in SOURCE.items():
                self.assertEqual(got[rel], data, rel)

    def repo_of(self, part):
        """Which repository a part holds (one per part in these fixtures)."""
        text = part.read_bytes()
        for repo in ("alpha", "beta", "gamma"):
            if f"complete: {repo}".encode() in text:
                return repo
        self.fail(f"no repository in {part.name}")

    # --- the tests ---

    def test_any_part_extracts_the_whole_set(self):
        for part in self.parts:
            with self.subTest(part=part.name):
                shutil.rmtree(self.dest)
                self.dest.mkdir()
                code, out, err = self.run_part(part)
                self.assertEqual(code, 0, err)
                self.assertTrue(out.rstrip().endswith("Extraction complete."), out)
                self.assert_full_tree()

    def test_missing_part_writes_nothing(self):
        self.parts[2].unlink()
        code, _, err = self.run_part(self.parts[0])
        self.assertEqual(code, 1)
        self.assertIn(f"Error: missing part 3 of 3 (expected {self.parts[2].name})\n", err)
        self.assertTrue(err.rstrip().endswith("Nothing was extracted."), err)
        self.assertEqual(self.tree(), {})

    def test_partial_extracts_what_is_present(self):
        missing_repo = self.repo_of(self.parts[1])
        self.parts[1].unlink()
        code, out, err = self.run_part(self.parts[0], "--partial")
        self.assertEqual(code, 3, err)
        self.assertIn("Warning: missing part 2 of 3", err)
        self.assertIn("Extraction incomplete: 2 of 3 parts.", out)
        self.assertEqual(sorted(self.tree()), sorted(k for k in SOURCE if not k.startswith(missing_repo + "/")))

    def test_partial_with_complete_set(self):
        code, _, err = self.run_part(self.parts[0], "--partial")
        self.assertEqual(code, 0, err)
        self.assert_full_tree()

    def test_this_part(self):
        code, _, err = self.run_part(self.parts[1], "--this-part")
        self.assertEqual(code, 0, err)
        repo = self.repo_of(self.parts[1])
        self.assertEqual(sorted(self.tree()), sorted(k for k in SOURCE if k.startswith(repo + "/")))

    def test_this_part_with_partial_is_a_usage_error(self):
        code, _, err = self.run_part(self.parts[0], "--this-part", "--partial")
        self.assertEqual(code, 2)
        self.assertEqual(self.tree(), {})

    def test_renamed_part_is_found(self):
        self.parts[2].rename(self.parts[2].with_name(f"rel (1){self.suffix}"))
        code, _, err = self.run_part(self.parts[0])
        self.assertEqual(code, 0, err)
        self.assert_full_tree()

    def test_identical_duplicate_is_accepted(self):
        copy = self.parts[1].with_name("zz-copy" + self.suffix)
        shutil.copyfile(self.parts[1], copy)
        code, _, err = self.run_part(self.parts[0])
        self.assertEqual(code, 0, err)
        self.assertIn(f"{self.parts[1].name} and {copy.name} are identical copies of part 2; using {self.parts[1].name}", err)
        self.assert_full_tree()

    def test_differing_duplicate_is_an_error(self):
        copy = self.parts[1].with_name("zz-copy" + self.suffix)
        copy.write_bytes(self.parts[1].read_bytes() + (b"\n" if self.lang in ("bash", "bare") else b"# x\n"))
        for args in ((), ("--partial",)):
            with self.subTest(args=args):
                code, _, err = self.run_part(self.parts[0], *args)
                self.assertEqual(code, 1)
                self.assertIn(f"Error: {self.parts[1].name} and {copy.name} are different files for part 2", err)
                self.assertEqual(self.tree(), {})

    def test_other_sets_are_counted_and_ignored(self):
        other = self.make_set("other" + self.suffix, where=self.temp / "o2")
        for p in other:
            shutil.copyfile(p, self.parts[0].parent / p.name)
        code, _, err = self.run_part(self.parts[0])
        self.assertEqual(code, 0, err)
        self.assertIn("ignored 3 parts of 1 other set\n", err)
        self.assert_full_tree()

    def test_part_in_another_format_is_an_error(self):
        data = self.parts[1].read_bytes().split(b"\n")
        set_id = re.search(rb"aiar-set: ([0-9a-f-]{36})", data[1]).group(1)
        if self.lang == "nodejs":
            fake = b"#!/bin/bash\n# aiar-set: " + set_id + b" part 2 of 3 #\n"
        else:
            fake = b"#!/usr/bin/env node\n// aiar-set: " + set_id + b" part 2 of 3\n"
        (self.parts[0].parent / "fake.txt").write_bytes(fake)
        code, _, err = self.run_part(self.parts[0])
        self.assertEqual(code, 1)
        self.assertIn("Error: fake.txt is a part of this set in another format\n", err)
        self.assertEqual(self.tree(), {})

    def test_crlf_and_bom_copies(self):
        for name, convert in (("crlf", lambda d: d.replace(b"\n", b"\r\n")),
                              ("bom", lambda d: b"\xef\xbb\xbf" + d.replace(b"\n", b"\r\n"))):
            with self.subTest(name):
                if name == "bom" and self.lang == "nodejs":
                    continue  # Node.js rejects a hashbang line after a BOM, before any code runs
                parts = self.parts
                if name == "bom" and self.lang == "py":
                    # Python refuses a source file with a BOM and a latin-1 coding line,
                    # which a set with non-UTF-8 text needs; a UTF-8 set is tested instead.
                    for rel in SOURCE:
                        if rel.startswith("gamma/"):
                            (self.src / rel).write_bytes(SOURCE[rel].decode("latin-1").encode("utf-8"))
                    parts = self.make_set("utf8" + self.suffix, where=self.temp / "utf8")
                folder = self.temp / name
                folder.mkdir()
                copies = []
                for p in parts:
                    copy = folder / p.name
                    copy.write_bytes(convert(p.read_bytes()))
                    copies.append(copy)
                dest = self.temp / f"dest-{name}"
                dest.mkdir()
                code, _, err = self.run_part(copies[1], cwd=dest)
                self.assertEqual(code, 0, err)
                self.assertEqual(sorted(self.tree(dest)), sorted(SOURCE))

    def test_utf16_sibling(self):
        text = self.parts[2].read_bytes().decode("latin-1")
        self.parts[2].write_bytes(text.encode("utf-16"))
        code, _, err = self.run_part(self.parts[0])
        if self.row in SELF_EXTRACTORS:
            self.assertEqual(code, 1)
            self.assertIn(f"{self.parts[2].name}: UTF-16, re-save as UTF-8 or use aiar extract\n", err)
            self.assertIn("Error: missing part 3 of 3", err)
            self.assertEqual(self.tree(), {})
        else:
            self.assertEqual(code, 0, err)
            self.assertEqual(sorted(self.tree()), sorted(SOURCE))

    def test_malformed_sibling_is_noted(self):
        (self.parts[0].parent / "bad.txt").write_bytes(b"\n# aiar-set: nonsense\n")
        code, _, err = self.run_part(self.parts[0])
        self.assertEqual(code, 0, err)
        self.assertIn("bad.txt: malformed set line, ignored\n", err)
        self.assert_full_tree()

    def test_malformed_run_part_is_an_error(self):
        data = self.parts[0].read_bytes().split(b"\n", 2)
        data[1] = data[1].replace(b" part 1 of 3", b" part one of 3")
        self.parts[0].write_bytes(b"\n".join(data))
        code, _, err = self.run_part(self.parts[0])
        self.assertEqual(code, 1)
        self.assertIn(f"Error: {self.parts[0].name}: malformed set line", err)
        self.assertEqual(self.tree(), {})

    def test_single_archive_holding_a_parts_directory(self):
        holder = self.temp / ("holder" + self.suffix)
        cwd = os.getcwd()
        os.chdir(self.temp / "out")
        try:
            argv = ["aiar", "create", self.parts[0].parent.name, "-o", str(holder), "--max-size", "unlimited",
                    "--lang", self.lang]
            with mock.patch.object(sys, "argv", argv), mock.patch("sys.stdout", io.StringIO()):
                aiar._main()
        finally:
            os.chdir(cwd)
        for place in (self.parts[0].parent.parent, self.temp / "elsewhere"):
            with self.subTest(place=place.name):
                place.mkdir(exist_ok=True)
                beside = place / holder.name
                shutil.copyfile(holder, beside)
                dest = self.temp / f"d-{place.name}"
                dest.mkdir()
                code, _, err = self.run_part(beside, cwd=dest)
                self.assertEqual(code, 0, err)
                self.assertEqual(sorted(self.tree(dest)), sorted(f"{self.parts[0].parent.name}/{p.name}" for p in self.parts))

    def test_other_parts_are_never_run(self):
        if self.lang not in MARKERS:
            self.skipTest("bare parts have no extractor code")
        lines = self.parts[1].read_bytes().split(b"\n")
        lines.insert(3, MARKERS[self.lang].rstrip("\n").encode())
        self.parts[1].write_bytes(b"\n".join(lines))
        code, _, err = self.run_part(self.parts[0])
        self.assertEqual(code, 0, err)
        self.assertFalse((self.dest / "MARKER").exists())
        self.assert_full_tree()

    def test_large_file_fifo_and_symlink_beside_the_set(self):
        folder = self.parts[0].parent
        with open(folder / "huge.bin", "wb") as f:
            f.truncate(1 << 30)  # sparse, no newlines
        if hasattr(os, "mkfifo"):
            os.mkfifo(folder / "fifo")
        try:
            os.symlink(self.parts[1], folder / f"link{self.suffix}")
        except (OSError, NotImplementedError):
            pass  # symbolic links need privileges on Windows
        code, _, err = self.run_part(self.parts[0])
        self.assertEqual(code, 0, err)
        self.assertNotIn("identical", err)
        self.assert_full_tree()

    def test_extraction_writes_under_the_current_directory(self):
        elsewhere = self.temp / "elsewhere"
        elsewhere.mkdir()
        code, _, err = self.run_part(self.parts[2], cwd=elsewhere)
        self.assertEqual(code, 0, err)
        self.assert_full_tree(elsewhere)
        self.assertEqual(sorted(p.name for p in self.parts[0].parent.iterdir()), [p.name for p in self.parts])

    def test_second_run_changes_nothing(self):
        self.assertEqual(self.run_part(self.parts[0])[0], 0)
        before = self.tree()
        code, _, err = self.run_part(self.parts[1])
        self.assertEqual(code, 0, err)
        self.assertEqual(self.tree(), before)

    def test_self_extractor_arguments(self):
        if self.row not in SELF_EXTRACTORS:
            self.skipTest("self-extractor arguments")
        for flag in ("--help", "-h"):
            code, out, _ = self.run_part(self.parts[0], flag)
            self.assertEqual(code, 0)
            self.assertIn("usage:", out)
        code, _, err = self.run_part(self.parts[0], "--bogus")
        self.assertEqual(code, 2)
        self.assertIn("Error: unknown argument '--bogus'", err)
        self.assertEqual(self.tree(), {})

    def test_listing(self):
        if self.row in SELF_EXTRACTORS:
            self.skipTest("-t is aiar extract only")
        code, out, err = self.run_part(self.parts[0], "-t")
        self.assertEqual(code, 0, err)
        for n, part in enumerate(self.parts, 1):
            self.assertIn(f"part {n} of 3: {part.name}\n", out)
        self.assertIn("alpha/src/a0.txt", out)
        self.assertEqual(self.tree(), {})
        self.parts[1].unlink()
        code, _, err = self.run_part(self.parts[0], "-t")
        self.assertEqual(code, 1)
        self.assertIn("missing part 2 of 3", err)

    def test_include_exclude_and_directory(self):
        if self.row in SELF_EXTRACTORS:
            self.skipTest("aiar extract options")
        target = self.temp / "target"
        code, _, err = self.run_part(self.parts[0], "-C", str(target), "--include", "beta/*,gamma/*", "--exclude", "*.bin")
        self.assertEqual(code, 0, err)
        self.assertEqual(sorted(self.tree(target)), sorted(k for k in SOURCE if k.startswith(("beta/", "gamma/")) and not k.endswith(".bin")))
        self.assertEqual(self.tree(), {})


def _make_row_class(row):
    name = "SetExtraction_" + row.replace("-", "_")
    return type(name, (SetExtractionBase, unittest.TestCase), {"row": row})


for _row in ROWS:
    globals()["SetExtraction_" + _row.replace("-", "_")] = _make_row_class(_row)
del _row

if __name__ == "__main__":
    unittest.main()
