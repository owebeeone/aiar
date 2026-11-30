import itertools
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from aiar import records
from aiar.naming import part_name, parts_directory
from aiar.output import (
    FileOps,
    NewOutput,
    OutputFailed,
    ReplacementRefused,
    classify,
    recover,
    replace_output,
)
from aiar.sets import encode_header_name, set_line

SEP = "++++++++++--------:11111111-2222-4333-8444-555555555555:"
IDS = [f"{i:08x}-0000-4000-8000-{i:012x}" for i in range(1, 50)]


def single_archive(tag: str, lang: str = "bash") -> bytes:
    return records.render_header(lang, SEP, records.HeaderVariant()) + f"{SEP}t:{tag}.txt\n{tag}\n".encode()


def part(output_name: str, set_id: str, n: int, total: int, tag: str, lang: str = "bash") -> bytes:
    tail = " #" if lang == "bash" else ""
    width = len(str(total))
    header = set_line(set_id, n, total, lang) + (
        f"# aiar part {n:0{width}d} of {total} of {encode_header_name(output_name)}, limit 1000 bytes{tail}\n"
    )
    return records.render_header(lang, SEP, records.HeaderVariant(), header) + f"{SEP}t:{tag}{n}\n{tag}\n".encode()


def new_set(output: Path, set_id: str, total: int, tag: str) -> NewOutput:
    return NewOutput(
        parts=[(part_name(output, n, total), part(output.name, set_id, n, total, tag)) for n in range(1, total + 1)]
    )


class Fault(Exception):
    pass


class Crash(BaseException):
    """A crash: no rollback runs."""


class FaultOps(FileOps):
    """Fails (OSError) or crashes at the operation numbered `at`, counting from 0."""

    def __init__(self, at=None, crash=False, only=None):
        self.at, self.crash, self.only, self.count = at, crash, only, 0

    def _tick(self, kind, path):
        if self.only is not None and kind != self.only:
            return
        n = self.count
        self.count += 1
        if n == self.at:
            if self.crash:
                raise Crash()
            raise OSError(13, "injected fault", str(path))

    def rename(self, src, dst):
        self._tick("rename", src)
        super().rename(src, dst)

    def mkdir(self, path):
        self._tick("write", path)
        super().mkdir(path)

    def write(self, path, data):
        self._tick("write", path)
        super().write(path, data)

    def remove(self, path):
        self._tick("remove", path)
        super().remove(path)


class Case(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="aiar_output_")).resolve()
        self.output = self.dir / "release.aiar.sh.txt"
        self.parts = parts_directory(self.output)
        self.warnings = []
        self.ids = (f"{i:08x}-0000-4000-8000-{i:012x}" for i in itertools.count(100))

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def snapshot(self):
        tree = {}
        for root, dirs, files in os.walk(self.dir):
            for d in dirs:
                tree[Path(root, d).relative_to(self.dir).as_posix() + "/"] = None
            for f in files:
                p = Path(root, f)
                tree[p.relative_to(self.dir).as_posix()] = p.read_bytes()
        return tree

    def write_old(self, kind):
        """Earlier output: 'O', 'D', 'both' or 'none'. Returns the outputs written."""
        written = []
        if kind in ("O", "both"):
            data = single_archive("old-o")
            self.output.write_bytes(data)
            written.append(("file", data))
        if kind in ("D", "both"):
            new = new_set(self.output, next(self.ids), 3, "old-d")
            self.parts.mkdir()
            for name, data in new.parts:
                (self.parts / name).write_bytes(data)
            written.append(("set", tuple(sorted(d for _, d in new.parts))))
        return written

    def run_replace(self, new, ops=None):
        return replace_output(self.output, next(self.ids), new, ops=ops, warn=self.warnings.append)

    def complete_outputs(self):
        """Complete outputs at canonical or `.old-` names, as comparable signatures."""
        found = set()
        for entry in os.listdir(self.dir):
            path = self.dir / entry
            canonical = entry in (self.output.name, self.parts.name)
            old = ".old-" in entry
            if not (canonical or old):
                continue
            if path.is_file():
                found.add(("file", path.read_bytes()))
            elif path.is_dir():
                datas = tuple(sorted(p.read_bytes() for p in path.iterdir()))
                found.add(("set", datas))
        return found

    def assert_only_new(self, new):
        names = sorted(os.listdir(self.dir))
        if new.parts is None:
            self.assertEqual(names, [self.output.name])
            self.assertEqual(self.output.read_bytes(), new.single)
        else:
            self.assertEqual(names, [self.parts.name])
            self.assertEqual(sorted(os.listdir(self.parts)), sorted(n for n, _ in new.parts))


def new_outputs(case, set_id_tag):
    return {
        "set": new_set(case.output, IDS[-1], 2, set_id_tag),
        "file": NewOutput(single=single_archive(set_id_tag)),
    }


class ClassifyTests(Case):
    def test_blocking_entries(self):
        cases = {
            "no set line": lambda: (self.parts / "x.txt").write_bytes(b"hello\n"),
            "a part of other output": lambda: (self.parts / "p.sh").write_bytes(
                part("other.sh", IDS[0], 1, 2, "x")
            ),
            "a directory": lambda: (self.parts / "sub").mkdir(),
            "malformed set line": lambda: (self.parts / "m.sh").write_bytes(
                b"#!/bin/bash\n# aiar-set: nope part 1 of 2 #\n"
            ),
        }
        for reason, make in cases.items():
            with self.subTest(reason):
                shutil.rmtree(self.parts, ignore_errors=True)
                self.parts.mkdir()
                (self.parts / "good.sh").write_bytes(part(self.output.name, IDS[0], 1, 2, "g"))
                make()
                state = classify(self.output)
                self.assertEqual(len(state.blocking), 1)
                self.assertTrue(state.blocking[0][1].startswith(reason), state.blocking)
                before = self.snapshot()
                with self.assertRaises(ReplacementRefused) as cm:
                    self.run_replace(NewOutput(single=single_archive("new")))
                self.assertIn(str(state.blocking[0][0]), str(cm.exception))
                self.assertEqual(self.snapshot(), before)

    def test_non_archive_at_output_blocks(self):
        self.output.write_bytes(b"precious notes\n")
        before = self.snapshot()
        with self.assertRaises(ReplacementRefused):
            self.run_replace(new_set(self.output, IDS[0], 2, "n"))
        self.assertEqual(self.snapshot(), before)

    def test_sets_for_different_outputs_are_separate(self):
        sh = self.dir / "release.sh"
        ps = self.dir / "release.ps1"
        for out in (sh, ps):
            d = parts_directory(out)
            d.mkdir()
            (d / part_name(out, 1, 2)).write_bytes(part(out.name, IDS[0], 1, 2, out.suffix))
            (d / part_name(out, 2, 2)).write_bytes(part(out.name, IDS[0], 2, 2, out.suffix))
        self.assertEqual(classify(sh).blocking, [])
        self.assertEqual(classify(ps).blocking, [])
        replace_output(self.dir / "release.py", IDS[1], NewOutput(single=single_archive("py")), warn=self.warnings.append)
        self.assertEqual(len(os.listdir(parts_directory(sh))), 2)
        self.assertEqual(len(os.listdir(parts_directory(ps))), 2)


class RecoveryTests(Case):
    def test_lone_old_set_is_restored(self):
        old = self.dir / f"{self.parts.name}.old-{IDS[5]}"
        old.mkdir()
        for n in (1, 2):
            (old / part_name(self.output, n, 2)).write_bytes(part(self.output.name, IDS[0], n, 2, "o"))
        state, notes = recover(classify(self.output))
        self.assertTrue(state.d_exists)
        self.assertFalse(old.exists())
        self.assertIn("Restored", notes[0])

    def test_lone_old_file_is_restored(self):
        old = self.dir / f"{self.output.name}.old-{IDS[5]}"
        old.write_bytes(single_archive("o"))
        state, _ = recover(classify(self.output))
        self.assertTrue(state.o_exists)

    def test_incomplete_old_set_is_not_restored(self):
        old = self.dir / f"{self.parts.name}.old-{IDS[5]}"
        old.mkdir()
        (old / part_name(self.output, 1, 2)).write_bytes(part(self.output.name, IDS[0], 1, 2, "o"))
        state, notes = recover(classify(self.output))
        self.assertFalse(state.d_exists)
        self.assertEqual(notes, [])

    def test_two_complete_olds_are_not_restored(self):
        (self.dir / f"{self.output.name}.old-{IDS[5]}").write_bytes(single_archive("a"))
        (self.dir / f"{self.output.name}.old-{IDS[6]}").write_bytes(single_archive("b"))
        state, notes = recover(classify(self.output))
        self.assertFalse(state.o_exists)
        self.assertEqual(notes, [])

    def test_keep_directory_is_never_touched(self):
        keep = self.dir / f"{self.parts.name}.old-keep"
        keep.mkdir()
        (keep / "mine.txt").write_bytes(b"mine\n")
        self.run_replace(new_set(self.output, IDS[0], 2, "n"))
        self.assertEqual((keep / "mine.txt").read_bytes(), b"mine\n")

    def test_leftover_with_other_files_is_kept_and_reported(self):
        stray = self.dir / f"{self.parts.name}.old-{IDS[7]}"
        stray.mkdir()
        (stray / "notes.txt").write_bytes(b"mine\n")
        self.run_replace(NewOutput(single=single_archive("n")))
        self.assertTrue((stray / "notes.txt").exists())
        self.assertTrue(any("kept" in w and str(stray) in w for w in self.warnings))


class TransitionTests(Case):
    def reset(self):
        for entry in os.listdir(self.dir):
            p = self.dir / entry
            shutil.rmtree(p) if p.is_dir() else p.unlink()
        self.warnings.clear()

    def test_every_transition(self):
        for old_kind in ("none", "O", "D", "both"):
            for new_kind in ("set", "file"):
                with self.subTest(old=old_kind, new=new_kind):
                    self.reset()
                    self.write_old(old_kind)
                    new = new_outputs(self, "new")[new_kind]
                    where = self.run_replace(new)
                    self.assertEqual(where, self.parts if new_kind == "set" else self.output)
                    self.assert_only_new(new)
                    self.assertEqual(self.warnings, [])

    def test_failure_at_every_step_restores_the_old_output(self):
        for old_kind in ("none", "O", "D", "both"):
            for new_kind in ("set", "file"):
                for at in range(4):
                    with self.subTest(old=old_kind, new=new_kind, rename=at):
                        self.reset()
                        self.write_old(old_kind)
                        before = self.snapshot()
                        new = new_outputs(self, "new")[new_kind]
                        try:
                            self.run_replace(new, FaultOps(at=at, only="rename"))
                        except OutputFailed:
                            self.assertEqual(self.snapshot(), before)
                        else:
                            self.assert_only_new(new)

    def test_write_failure_removes_only_the_staged_entry(self):
        for new_kind in ("set", "file"):
            for at in range(3):
                with self.subTest(new=new_kind, write=at):
                    self.reset()
                    self.write_old("both")
                    before = self.snapshot()
                    try:
                        self.run_replace(new_outputs(self, "new")[new_kind], FaultOps(at=at, only="write"))
                    except OutputFailed:
                        self.assertEqual(self.snapshot(), before)

    def test_crash_after_every_step_then_a_failing_run_then_a_good_run(self):
        for old_kind in ("O", "D", "both"):
            for new_kind in ("set", "file"):
                for at in range(12):
                    with self.subTest(old=old_kind, new=new_kind, crash=at):
                        self.reset()
                        old = set(self.write_old(old_kind))
                        new = new_outputs(self, "new")[new_kind]
                        new_sig = (
                            ("file", new.single)
                            if new.parts is None
                            else ("set", tuple(sorted(d for _, d in new.parts)))
                        )
                        try:
                            self.run_replace(new, FaultOps(at=at, crash=True))
                        except Crash:
                            pass
                        present = self.complete_outputs()
                        self.assertTrue(old <= present or new_sig in present, (sorted(os.listdir(self.dir))))
                        # A next run that fails while writing changes nothing for the worse.
                        try:
                            self.run_replace(new_outputs(self, "next")["set"], FaultOps(at=1, only="write"))
                        except (OutputFailed, ReplacementRefused):
                            pass
                        present = self.complete_outputs()
                        self.assertTrue(old <= present or new_sig in present, (sorted(os.listdir(self.dir))))
                        # And a good run ends with only its output.
                        final = new_outputs(self, "final")[new_kind]
                        self.run_replace(final)
                        self.assert_only_new(final)

    def test_removal_failure_after_swap_warns_and_next_run_cleans_up(self):
        self.write_old("D")
        new = new_outputs(self, "new")["set"]
        self.run_replace(new, FaultOps(at=0, only="remove"))
        self.assertTrue(any("could not remove" in w for w in self.warnings))
        self.assertEqual(len(os.listdir(self.dir)), 2)  # D and its .old- copy
        self.warnings.clear()
        final = new_outputs(self, "final")["file"]
        self.run_replace(final)
        self.assert_only_new(final)
        self.assertEqual(self.warnings, [])


    @unittest.skipUnless(os.name == "nt", "Windows refuses to rename a directory with an open file in it")
    def test_open_part_on_windows_rolls_back(self):
        for old_kind in ("D", "both"):
            for new_kind in ("set", "file"):
                with self.subTest(old=old_kind, new=new_kind):
                    self.reset()
                    self.write_old(old_kind)
                    before = self.snapshot()
                    held = next(self.parts.iterdir())
                    with open(held, "rb"):
                        with self.assertRaises(OutputFailed):
                            self.run_replace(new_outputs(self, "new")[new_kind])
                    self.assertEqual(self.snapshot(), before)


if __name__ == "__main__":
    unittest.main()
