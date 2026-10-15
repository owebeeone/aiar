"""Round-trip tests: archive a tree, extract it, and compare byte-for-byte.

Each format is extracted with `aiar extract` and, where the interpreter is
available, with the archive's own self-extractor.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import aiar
from aiar import extract_aiar

# Text files end with a newline because aiar documents that one is appended otherwise.
FIXTURE_FILES = {
    "proj/indent.py": "def f():\n    return 1   \n\tif x:\n\t\tpass\n",
    "proj/echo_flags.txt": "-n\n-e\n-E\n\\n not a newline\n  leading spaces\n",
    "proj/zebra.txt": "Zebra Zone\nAfter Z line\nlast\n",
    "proj/special.sh": "echo \"$PATH\" '$HOME' `whoami` $(date) # not a comment\n",
    "proj/unicode.md": "caf\u00e9 \u2014 \u65e5\u672c\u8a9e \U0001f600\n",
    "proj/nested/deep/file.txt": "deep\n\n\nblank lines above\n",
    "proj/empty.txt": "",
}
# Text in any ASCII-compatible encoding, with any line endings, is kept as text
# and must come back byte-for-byte.
FIXTURE_BYTES = {
    "proj/latin1.txt": "caf\u00e9 na\u00efve latin-1\n".encode("latin-1"),
    "proj/cp1252.txt": "\u201csmart quotes\u201d \u20ac5\n".encode("cp1252"),
    "proj/shift_jis.txt": "\u65e5\u672c\u8a9e\u306e\u30c6\u30ad\u30b9\u30c8\n".encode("shift_jis"),
    "proj/crlf.txt": b"windows\r\nline endings\r\n",
    "proj/lone_cr.txt": b"old mac\rline\r\n",
    "proj/formfeed.txt": b"page one\n\x0cpage two\n",
    "proj/na\u00efve-\u65e5\u672c.txt": "non-ascii file name\n".encode("utf-8"),
}
# Files with NUL or other control bytes (BEL, ESC, ...) and UTF-16 must go to base64.
BINARY_BYTES = {
    "proj/data.bin": bytes(range(256)) * 3,
    "proj/bell.txt": b"ding\x07\n",
    "proj/ansi.txt": b"\x1b[31mred\x1b[0m\n",
    "proj/utf16.txt": "utf-16 text\n".encode("utf-16"),
}
# Text without a trailing newline gets one appended (documented limitation).
NO_TRAILING_NEWLINE = ("proj/no_newline.txt", b"no newline at end", b"no newline at end\n")

LANG_EXT = {"bash": ".sh", "py": ".py", "nodejs": ".js", "powershell": ".ps1", "bare": ".aiar"}


def _find_bash():
    path = shutil.which("bash")
    # On Windows, System32\bash.exe is the WSL launcher and can't see Windows paths.
    if path and "system32" in path.lower():
        return None
    return path


def _self_extract_cmd(lang, archive_name):
    if lang == "bash":
        bash = _find_bash()
        return [bash, archive_name] if bash else None
    if lang == "py":
        return [sys.executable, archive_name]
    if lang == "nodejs":
        node = shutil.which("node")
        return [node, archive_name] if node else None
    if lang == "powershell":
        ps = shutil.which("pwsh") or shutil.which("powershell")
        if not ps:
            return None
        return [ps, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", archive_name]
    return None


def _read_tree(root):
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in Path(root).rglob("*")
        if p.is_file()
    }


class RoundTripTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = Path(tempfile.mkdtemp(prefix="aiar_rt_"))
        self.src = self.temp_dir / "src"
        for rel, text in FIXTURE_FILES.items():
            p = self.src / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(text.encode("utf-8"))
        for rel, data in {**FIXTURE_BYTES, **BINARY_BYTES}.items():
            p = self.src / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)
        rel, original, extracted = NO_TRAILING_NEWLINE
        (self.src / rel).write_bytes(original)
        self.expected = _read_tree(self.src)
        self.expected[rel] = extracted
        self.archive_dir = self.temp_dir / "archives"
        self.archive_dir.mkdir()

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def _create(self, lang):
        """Create an archive through the CLI so the real output-file path is exercised."""
        archive = self.archive_dir / f"arc{LANG_EXT[lang]}"
        argv = ["aiar", "create", str(self.src / "proj"), "--no-gitignore",
                "--lang", lang, "-o", str(archive)]
        with mock.patch.object(sys, "argv", argv), mock.patch("sys.stdout"):
            aiar._main()
        return archive

    def _assert_tree(self, out_dir):
        self.assertEqual(sorted(_read_tree(out_dir)), sorted(self.expected))
        for rel, data in self.expected.items():
            self.assertEqual((Path(out_dir) / rel).read_bytes(), data, rel)

    def _roundtrip(self, lang):
        archive = self._create(lang)
        content = archive.read_bytes()
        # The archive itself uses LF; the only CRLFs are those inside text payloads.
        payload_crlf = sum(data.count(b"\r\n") for data in FIXTURE_BYTES.values())
        self.assertEqual(content.count(b"\r\n"), payload_crlf, "archive must use LF line endings")
        for rel in FIXTURE_BYTES:
            self.assertIn(b":t:" + rel.encode("utf-8"), content)
        for rel in BINARY_BYTES:
            self.assertIn(b":b:" + rel.encode("utf-8"), content)

        with self.subTest(extractor="aiar extract"):
            out = self.temp_dir / f"out_{lang}_py"
            with mock.patch("sys.stdout"):
                extract_aiar(archive, output_dir=str(out))
            self._assert_tree(out)

        cmd = _self_extract_cmd(lang, os.path.join("..", "archives", archive.name))
        if lang != "bare":
            with self.subTest(extractor="self-extract"):
                if cmd is None:
                    self.skipTest(f"no interpreter available for {lang}")
                out = self.temp_dir / f"out_{lang}_self"
                out.mkdir()
                result = subprocess.run(cmd, cwd=out, capture_output=True, text=True, timeout=120)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self._assert_tree(out)

    def test_roundtrip_bash(self):
        self._roundtrip("bash")

    def test_roundtrip_python(self):
        self._roundtrip("py")

    def test_roundtrip_nodejs(self):
        self._roundtrip("nodejs")

    def test_roundtrip_powershell(self):
        self._roundtrip("powershell")

    def test_roundtrip_bare(self):
        self._roundtrip("bare")


if __name__ == "__main__":
    unittest.main()
