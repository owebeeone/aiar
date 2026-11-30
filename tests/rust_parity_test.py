"""Parity tests: the Rust CLI must behave like the Python one.

Archives must match byte for byte (after normalizing the random separator UUID),
exit codes must match, and both extractors must produce identical trees.

The Rust binary is taken from $AIAR_RUST_BIN, else rust/target/{release,debug}/aiar;
build it with `cargo build --release --manifest-path rust/Cargo.toml`. The tests
are skipped when no binary is found.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SRC = REPO / "src"
EXE = ".exe" if os.name == "nt" else ""


def _find_rust_bin():
    env = os.environ.get("AIAR_RUST_BIN")
    if env:
        return Path(env)
    for profile in ("release", "debug"):
        candidate = REPO / "rust" / "target" / profile / f"aiar{EXE}"
        if candidate.is_file():
            return candidate
    return None


RUST_BIN = _find_rust_bin()
PYTHON_CMD = [sys.executable, "-c", f"import sys; sys.path.insert(0, {str(SRC)!r}); import aiar; aiar._main()"]
UUID_RE = re.compile(rb"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
LANGS = ["bash", "py", "nodejs", "powershell", "bare"]

TEXT = {
    "README.md": b"# readme\n",
    "src/main.py": b"def f():\n    return 1   \n\tpass\n",
    "src/util.py": b"-n\n-e\n",
    "src/pkg/a.py": b"a\n",
    "src/pkg/b.txt": b"b\n",
    "src/a-b/x.txt": b"sorts after src/a/ like Python Path ordering\n",
    "src/a/y.txt": b"y\n",
    "src/Upper.txt": b"case\n",
    "src/zebra.txt": b"Zebra Zone\n",
    "src/latin1.txt": "café\n".encode("latin-1"),
    "src/cp1252.txt": "“q” €\n".encode("cp1252"),
    "src/shift_jis.txt": "日本語\n".encode("shift_jis"),
    "src/crlf.txt": b"a\r\nb\r\n",
    "src/lone_cr.txt": b"a\rb\n",
    "src/formfeed.txt": b"p1\n\x0cp2\n",
    "src/no_newline.txt": b"no newline",
    "src/empty.txt": b"",
    "src/naïve-日本.txt".encode("utf-8").decode("utf-8"): b"unicode name\n",
    "tests/test_main.py": b"t\n",
    "docs/guide.md": b"g\n",
}
BINARY = {
    "src/data.bin": bytes(range(256)),
    "src/bell.txt": b"ding\x07\n",
    "src/utf16.txt": "hi\n".encode("utf-16"),
}


@unittest.skipIf(RUST_BIN is None, "Rust aiar binary not built (cargo build --release --manifest-path rust/Cargo.toml)")
class RustParityTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = Path(tempfile.mkdtemp(prefix="aiar_parity_")).resolve()
        self.proj = self.temp_dir / "proj"
        (self.proj / ".git").mkdir(parents=True)
        for rel, data in {**TEXT, **BINARY}.items():
            p = self.proj / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)
        self.out_dir = self.temp_dir / "out"
        self.out_dir.mkdir()

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def _run(self, impl, args, cwd):
        cmd = (PYTHON_CMD if impl == "py" else [str(RUST_BIN)]) + list(args)
        # UTF-8 output for Python too; on Windows a pipe would otherwise get cp1252
        # with "?" for unencodable file names, while Rust always prints UTF-8.
        env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
        return subprocess.run(cmd, cwd=cwd, capture_output=True, timeout=120, env=env)

    def _create_both(self, args, cwd=None, output=True):
        """Run `create ARGS` with both implementations; return their results."""
        cwd = cwd or self.proj
        results = {}
        for impl in ("py", "rs"):
            out = self.out_dir / f"{impl}.archive"
            out.unlink(missing_ok=True)
            full = ["create", *args] + (["-o", str(out)] if output else [])
            r = self._run(impl, full, cwd)
            data = out.read_bytes() if output and out.exists() else r.stdout
            results[impl] = (r.returncode, UUID_RE.sub(b"UUID", data), r)
        return results

    def assertSameCreate(self, args, cwd=None, output=True):
        res = self._create_both(args, cwd, output)
        (py_code, py_data, py_r), (rs_code, rs_data, rs_r) = res["py"], res["rs"]
        self.assertEqual(rs_code, py_code, f"exit codes differ for {args}\npy: {py_r.stderr!r}\nrs: {rs_r.stderr!r}")
        if py_code == 0:
            self.assertGreater(len(py_data), 0)
            self.assertEqual(rs_data, py_data, f"archives differ for {args} (cwd={cwd})")
        return res

    # --- archive output ---

    def test_every_format_matches(self):
        for lang in LANGS:
            for extra in ([], ["--binary-all"]):
                with self.subTest(lang=lang, extra=extra):
                    self.assertSameCreate([".", "--lang", lang, *extra])

    def test_format_detected_from_extension(self):
        for ext in (".sh", ".py", ".js", ".ps1", ".aiar", ".txt"):
            with self.subTest(ext=ext):
                res = {}
                for impl in ("py", "rs"):
                    out = self.out_dir / f"{impl}{ext}"
                    r = self._run(impl, ["create", "src/pkg", "-o", str(out)], self.proj)
                    self.assertEqual(r.returncode, 0, r.stderr)
                    res[impl] = UUID_RE.sub(b"UUID", out.read_bytes())
                self.assertEqual(res["rs"], res["py"])

    def test_stdout_output_matches(self):
        self.assertSameCreate(["src", "--lang", "bare"], output=False)
        self.assertSameCreate(["src", "--lang", "py", "-v"], output=False)

    def test_path_forms_match(self):
        cases = [
            (["src"], None),
            (["src/pkg"], None),
            (["src/main.py"], None),
            (["src/main.py", "src/util.py"], None),
            (["src/pkg", "src/a"], None),
            (["src/pkg", "docs/guide.md"], None),
            (["./src/pkg/"], None),
            (["src/pkg", "src/pkg/a.py"], None),
            ([str(self.proj / "src" / "pkg")], None),
            ([str(self.proj / "src" / "pkg")], self.proj / "docs"),
            (["../docs", "."], self.proj / "src"),
            ([str(self.proj)], self.temp_dir),
            (["."], self.proj / "src"),
        ]
        for args, cwd in cases:
            with self.subTest(args=args, cwd=cwd):
                self.assertSameCreate(args + ["--lang", "bare"], cwd=cwd)

    def test_wildcards_and_filters_match(self):
        for args in (["src/*.py"], ["src/**/*.py"], [".", "--include", "src/*"],
                     [".", "--exclude", "src/*,tests/*"], ["src", "--include", "*.txt", "--include", "*.md"],
                     [".", "--include", "*.TXT"]):
            with self.subTest(args=args):
                self.assertSameCreate(args + ["--lang", "bare"])

    def test_errors_match(self):
        for args in (["src/typo"], ["src/*.rs"], ["src", "--include", "*.rs"]):
            with self.subTest(args=args):
                self.assertSameCreate(args)

    def test_gitignore_rules_match(self):
        (self.proj / ".gitignore").write_text("/build/\n*.log\nvendor/\n!vendor/keep.txt\n", encoding="utf-8")
        (self.proj / "src" / ".gitignore").write_text("local.txt\n/only_here.txt\n", encoding="utf-8")
        (self.proj / "logs").mkdir()
        (self.proj / "logs" / ".gitignore").write_text("!important.log\n", encoding="utf-8")
        for rel in ("build/out.o", "src/build/keep.py", "a.log", "logs/x.log", "logs/important.log",
                    "vendor/keep.txt", "vendor/lib.py", "src/local.txt", "src/pkg/local.txt",
                    "src/only_here.txt", "src/pkg/only_here.txt", "scratch/n.txt", ".gwz/locks/l",
                    "member/src/m.py", "member/debug.log", "member/target/t.o", "not-a-repo/f.txt"):
            p = self.proj / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(rel + "\n", encoding="utf-8")
        (self.proj / ".git" / "info").mkdir()
        (self.proj / ".git" / "info" / "exclude").write_text(
            "scratch/\n# BEGIN GWZ managed member repositories\n/.gwz/\n/member/\n/not-a-repo/\n"
            "# END GWZ managed member repositories\n", encoding="utf-8")
        (self.proj / "member" / ".git" / "info").mkdir(parents=True)
        (self.proj / "member" / ".git" / "info" / "exclude").write_text("/target/\n", encoding="utf-8")
        for args, cwd in ((["."], None), (["src"], None), (["."], self.proj / "src"),
                          (["src/*.txt"], None), (["src/local.txt"], None), ([".", "--no-gitignore"], None)):
            with self.subTest(args=args, cwd=cwd):
                self.assertSameCreate(args + ["--lang", "bare"], cwd=cwd)

    def test_gitignore_outside_repo_matches(self):
        shutil.rmtree(self.proj / ".git")
        (self.proj / ".gitignore").write_text("/docs/\n*.bin\n", encoding="utf-8")
        self.assertSameCreate([".", "--lang", "bare"])

    def test_output_file_inside_tree_is_skipped(self):
        for impl in ("py", "rs"):
            for _ in range(2):
                r = self._run(impl, ["create", "src", "-o", "src/out.aiar"], self.proj)
                self.assertEqual(r.returncode, 0, r.stderr)
            self.assertNotIn(b":t:src/out.aiar", (self.proj / "src" / "out.aiar").read_bytes())
            (self.proj / "src" / "out.aiar").unlink()

    # --- size-limited sets ---

    def _add_repositories(self):
        """Three more repositories with enough text to need several parts."""
        for repo in ("alpha", "beta", "gamma"):
            (self.proj / repo / ".git").mkdir(parents=True)
            for i in range(4):
                f = self.proj / repo / "src" / f"m{i}.txt"
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_bytes((f"{repo} {i} " * 120 + "\n").encode())
        (self.proj / "beta" / "huge.txt").write_bytes(b"h" * 30000 + b"\n")
        (self.proj / "gamma" / "50%.txt").write_bytes(b"percent\n")
        try:
            (self.proj / os.fsdecode(b"gamma/lone\x85byte.txt")).write_bytes(b"lone 0x85\n")
        except (OSError, UnicodeError):
            pass  # macOS and Windows file systems refuse names that are not valid UTF-8

    def _set_both(self, name, args):
        """Write a set named `name` with each implementation; return their results."""
        results = {}
        for impl in ("py", "rs"):
            where = self.out_dir / impl
            shutil.rmtree(where, ignore_errors=True)
            where.mkdir()
            r = self._run(impl, ["create", *args, "-o", str(where / name)], self.proj)
            directory = where / f"{name}.parts"
            parts = {}
            if directory.is_dir():
                parts = {p.name: UUID_RE.sub(b"UUID", p.read_bytes()) for p in sorted(directory.iterdir())}
            # Python's console output on Windows ends lines with CRLF; Rust's with LF.
            text = lambda b: b.decode("utf-8", errors="replace").replace("\r\n", "\n").replace(str(where), "OUT")
            results[impl] = (r.returncode, parts, text(r.stdout), text(r.stderr))
        return results

    def test_sets_match(self):
        self._add_repositories()
        for name in ("rel.sh", "rel.py", "rel.js", "rel.ps1", "rel.aiar", "rel.sh.txt"):
            with self.subTest(name=name):
                res = self._set_both(name, [".", "--max-size", "8000", "-v"])
                py, rs = res["py"], res["rs"]
                self.assertEqual(py[0], 0, py[3])
                self.assertGreater(len(py[1]), 1)
                self.assertEqual(rs[0], py[0], rs[3])
                self.assertEqual(sorted(rs[1]), sorted(py[1]))
                for part in py[1]:
                    self.assertEqual(rs[1][part], py[1][part], part)
                self.assertEqual(rs[2], py[2])
                # Known difference outside this feature: for a name that is not valid
                # UTF-8, Python's stderr shows \udcXX and Rust shows U+FFFD.
                self.assertEqual(rs[3], re.sub(r"\\udc[89a-f][0-9a-f]", "\ufffd", py[3]))

    def test_set_errors_and_messages_match(self):
        self._add_repositories()
        for args in ([".", "--max-size", "8000"], [".", "--max-size", "unlimited"], ["beta/huge.txt", "--max-size", "1k"]):
            with self.subTest(args=args):
                outs = {impl: self._run(impl, ["create", *args], self.proj) for impl in ("py", "rs")}
                self.assertEqual(outs["rs"].returncode, outs["py"].returncode)
                lf = {impl: r.stderr.replace(b"\r\n", b"\n") for impl, r in outs.items()}
                self.assertEqual(lf["rs"], lf["py"])
                self.assertEqual(UUID_RE.sub(b"U", outs["rs"].stdout), UUID_RE.sub(b"U", outs["py"].stdout))
        for value in ("KB", "1.5M", "-1", "x"):
            with self.subTest(max_size=value):
                codes = {impl: self._run(impl, ["create", ".", "--max-size", value], self.proj).returncode
                         for impl in ("py", "rs")}
                self.assertEqual(codes, {"py": 2, "rs": 2})

    def test_set_replacement_matches(self):
        self._add_repositories()
        for impl in ("py", "rs"):
            where = self.out_dir / impl
            where.mkdir(exist_ok=True)
            out = where / "rel.sh"
            for args in ([".", "--max-size", "8000"], ["alpha"], [".", "--max-size", "6000"]):
                r = self._run(impl, ["create", *args, "-o", str(out)], self.proj)
                self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(sorted(p.name for p in where.iterdir()), ["rel.sh.parts"])
            (where / "rel.sh.parts" / "stray.txt").write_bytes(b"mine\n")
            r = self._run(impl, ["create", ".", "-o", str(out)], self.proj)
            self.assertEqual(r.returncode, 1, impl)
            self.assertIn(b"stray.txt: no set line", r.stderr)

    # --- extraction ---

    def _tree(self, root):
        return {p.relative_to(root).as_posix(): p.read_bytes() for p in Path(root).rglob("*") if p.is_file()}

    def test_extract_matches(self):
        for lang in LANGS:
            with self.subTest(lang=lang):
                archive = self.out_dir / f"arc_{lang}"
                r = self._run("py", ["create", ".", "--lang", lang, "-o", str(archive)], self.proj)
                self.assertEqual(r.returncode, 0, r.stderr)
                trees = {}
                for impl in ("py", "rs"):
                    dest = self.temp_dir / f"x_{lang}_{impl}"
                    r = self._run(impl, ["extract", str(archive), "-C", str(dest)], self.temp_dir)
                    self.assertEqual(r.returncode, 0, r.stderr)
                    trees[impl] = self._tree(dest)
                self.assertEqual(trees["rs"], trees["py"])
                # Text without a trailing newline gets one; binary files are exact.
                expected = {k: (v if v.endswith(b"\n") or not v else v + b"\n") for k, v in TEXT.items()}
                expected.update(BINARY)
                self.assertEqual(trees["rs"], expected)

    def test_extract_listing_and_filters_match(self):
        archive = self.out_dir / "arc.aiar"
        self._run("py", ["create", ".", "-o", str(archive)], self.proj)
        for args in (["-t"], ["-t", "--include", "src/pkg/*"], ["-t", "--exclude", "*.txt,*.bin"]):
            with self.subTest(args=args):
                outs = {impl: self._run(impl, ["extract", str(archive), *args], self.temp_dir) for impl in ("py", "rs")}
                self.assertEqual(outs["rs"].returncode, outs["py"].returncode)
                self.assertEqual(outs["rs"].stdout.splitlines(), outs["py"].stdout.splitlines())

    def test_extract_bom_and_utf16_archives(self):
        archive = self.out_dir / "arc.aiar"
        self._run("py", ["create", "src/pkg", "-o", str(archive)], self.proj)
        text = archive.read_text(encoding="utf-8")
        for name, data in (("bom", b"\xef\xbb\xbf" + text.encode("utf-8")), ("utf16", text.encode("utf-16"))):
            with self.subTest(encoding=name):
                src = self.out_dir / f"{name}.aiar"
                src.write_bytes(data)
                dest = self.temp_dir / f"x_{name}"
                r = self._run("rs", ["extract", str(src), "-C", str(dest)], self.temp_dir)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual((dest / "src/pkg/a.py").read_bytes(), b"a\n")

    def test_extract_errors_match(self):
        bad = self.out_dir / "bad.aiar"
        bad.write_text("no separator here\n", encoding="utf-8")
        codes = {impl: self._run(impl, ["extract", str(bad)], self.temp_dir).returncode for impl in ("py", "rs")}
        self.assertEqual(codes["rs"], codes["py"])
        self.assertEqual(codes["rs"], 1)


if __name__ == "__main__":
    unittest.main()
