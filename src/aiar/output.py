"""Replacing earlier output for the same `-o`.

See "Replacing earlier output for the same `-o`" and "Collection" in
dev-docs/SIZE_LIMIT_DESIGN.md. O is the `-o` path and D its parts directory.
New output is written under a `.new-<id>` name and swapped into place, so a
complete copy of the old or the new output exists after every step.
"""

import os
import re
import shutil
import stat
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, List, Optional, Sequence, Tuple

from .naming import parts_directory, staging_leftover, staging_path
from .sets import SetLine, encode_header_name, read_part_line, read_set_line

# How much of a file is read to decide whether it is aiar output.
_PROBE_BYTES = 65536

# The separator definition of every format (bash, Python, bare, Node.js, PowerShell).
_SEPARATOR_DEFINITION = re.compile(
    rb'^(?:const |\$)?SEPARATOR ?= ?"\+{10}-{8}:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}:"',
    re.MULTILINE,
)


class ReplacementRefused(Exception):
    """Earlier output can't be replaced: entries that are not aiar output for this `-o`."""

    def __init__(self, output: Path, blocking: Sequence[Tuple[Path, str]]):
        self.output = output
        self.blocking = list(blocking)
        lines = [f"cannot replace the earlier output for '{output}'; these are not aiar output for it:"]
        lines += [f"  {path}: {reason}" for path, reason in self.blocking]
        super().__init__("\n".join(lines))


class OutputFailed(Exception):
    """Writing or renaming failed before the new output was in place; nothing changed."""


@dataclass
class Leftover:
    """A `.new-<uuid>` or `.old-<uuid>` sibling of O or D."""

    path: Path
    target: str  # "O" or "D"
    stage: str  # "new" or "old"
    uuid: str
    qualifies: bool  # holds only aiar output for this -o
    complete: bool  # O: an aiar archive; D: every part of one set


@dataclass
class State:
    output: Path
    directory: Path
    o_exists: bool
    d_exists: bool
    blocking: List[Tuple[Path, str]] = field(default_factory=list)
    leftovers: List[Leftover] = field(default_factory=list)


def _lexists(path: Path) -> bool:
    return os.path.lexists(path)


def _is_regular_file(path: Path) -> bool:
    try:
        return stat.S_ISREG(os.lstat(path).st_mode)
    except OSError:
        return False


def _is_directory(path: Path) -> bool:
    try:
        return stat.S_ISDIR(os.lstat(path).st_mode)
    except OSError:
        return False


def _probe(path: Path) -> Optional[bytes]:
    try:
        with open(path, "rb") as f:
            return f.read(_PROBE_BYTES)
    except OSError:
        return None


def is_aiar_archive(path: Path) -> bool:
    """A regular file whose header defines an aiar SEPARATOR."""
    if not _is_regular_file(path):
        return False
    data = _probe(path)
    if data is None:
        return False
    if data.startswith(b"\xef\xbb\xbf"):
        data = data[3:]
    return _SEPARATOR_DEFINITION.search(data) is not None


def _inspect_part(path: Path, encoded_name: str) -> Tuple[Optional[SetLine], Optional[str]]:
    """The set line of `path` if it is a part for the `-o` named `encoded_name`, else a reason."""
    if _is_directory(path):
        return None, "a directory"
    if not _is_regular_file(path):
        return None, "not a regular file"
    data = _probe(path)
    if data is None:
        return None, "unreadable"
    found = read_set_line(data)
    if not isinstance(found, SetLine):
        return None, "malformed set line" if found == "malformed" else "no set line"
    part = read_part_line(data, found)
    if part is None:
        return None, "no aiar part line"
    if part.output_name != encoded_name:
        return None, f"a part of other output ({part.output_name})"
    return found, None


def inspect_directory(directory: Path, output_name: str) -> Tuple[List[Tuple[Path, str]], bool]:
    """Entries of `directory` that are not parts for `output_name`, and whether it holds a complete set."""
    if not _is_directory(directory):
        return [(directory, "not a directory")], False
    encoded = encode_header_name(output_name)
    blocking: List[Tuple[Path, str]] = []
    lines: List[SetLine] = []
    try:
        names = sorted(os.listdir(directory))
    except OSError as e:
        return [(directory, f"unreadable ({e.strerror})")], False
    for name in names:
        path = directory / name
        found, reason = _inspect_part(path, encoded)
        if reason is not None:
            blocking.append((path, reason))
        else:
            lines.append(found)
    complete = (
        not blocking
        and bool(lines)
        and len({(s.set_id, s.total, s.lang) for s in lines}) == 1
        and sorted(s.number for s in lines) == list(range(1, lines[0].total + 1))
    )
    return blocking, complete


def _leftovers(output: Path, directory: Path) -> List[Leftover]:
    parent = output.parent
    try:
        names = sorted(os.listdir(parent if str(parent) else "."))
    except OSError:
        return []
    found: List[Leftover] = []
    for name in names:
        path = parent / name
        o_match = staging_leftover(name, output.name)
        if o_match is not None:
            ok = is_aiar_archive(path)
            found.append(Leftover(path, "O", o_match[0], o_match[1], qualifies=ok, complete=ok))
            continue
        d_match = staging_leftover(name, directory.name)
        if d_match is not None:
            blocking, complete = inspect_directory(path, output.name)
            found.append(Leftover(path, "D", d_match[0], d_match[1], qualifies=not blocking, complete=complete))
    return found


def classify(output: Path) -> State:
    """What exists at O, at D, and among their `.new-`/`.old-` leftovers.

    `blocking` lists what would be removed but is not aiar output for this
    `-o`: a non-archive at O, or anything in D that is not one of its parts.
    """
    directory = parts_directory(output)
    state = State(output, directory, _lexists(output), _lexists(directory))
    if state.o_exists and not is_aiar_archive(output):
        state.blocking.append((output, "not an aiar archive"))
    if state.d_exists:
        blocking, _ = inspect_directory(directory, output.name)
        state.blocking.extend(blocking)
    state.leftovers = _leftovers(output, directory)
    return state


class FileOps:
    """The file operations used by replacement. Tests override them to inject faults."""

    def rename(self, src: Path, dst: Path) -> None:
        os.replace(src, dst)

    def mkdir(self, path: Path) -> None:
        os.mkdir(path)

    def write(self, path: Path, data: bytes) -> None:
        with open(path, "xb") as f:
            f.write(data)

    def remove(self, path: Path) -> None:
        if _is_directory(path):
            shutil.rmtree(path)
        else:
            os.remove(path)


def recover(state: State, ops: Optional[FileOps] = None) -> Tuple[State, List[str]]:
    """Start-of-run recovery: restore a lone complete `.old-` copy when O and D are both gone."""
    ops = ops or FileOps()
    if state.o_exists or state.d_exists:
        return state, []
    complete_old = [lo for lo in state.leftovers if lo.stage == "old" and lo.complete]
    if len(complete_old) != 1:
        return state, []
    (lo,) = complete_old
    target = state.output if lo.target == "O" else state.directory
    try:
        ops.rename(lo.path, target)
    except OSError as e:
        return state, [f"Warning: could not restore '{target}' from '{lo.path}': {e.strerror or e}"]
    return classify(state.output), [f"Restored '{target}' from '{lo.path}', left by an interrupted run."]


# --- Writing and swapping (Step 2.3) -------------------------------------------


@dataclass
class NewOutput:
    """What to write: one file (`parts` is None) or a set of named parts."""

    single: Optional[bytes] = None
    parts: Optional[List[Tuple[str, bytes]]] = None


def _remove_quietly(ops: FileOps, path: Path) -> None:
    try:
        if _lexists(path):
            ops.remove(path)
    except OSError:
        pass


def _stage(output: Path, directory: Path, set_id: str, new: NewOutput, ops: FileOps) -> Path:
    """Write the new output under its `.new-<id>` name; on failure remove only that entry."""
    if new.parts is None:
        staged = staging_path(output, "new", set_id)
    else:
        staged = staging_path(directory, "new", set_id)
    try:
        if new.parts is None:
            ops.write(staged, new.single or b"")
        else:
            ops.mkdir(staged)
            for name, data in new.parts:
                ops.write(staged / name, data)
    except OSError as e:
        _remove_quietly(ops, staged)
        raise OutputFailed(f"cannot write '{e.filename or staged}': {e.strerror or e}") from e
    return staged


def _swap(state: State, set_id: str, staged: Path, to_set: bool, ops: FileOps) -> List[Path]:
    """Move the new output into place; on a failed rename undo this run's renames.

    Returns the `.old-<id>` entries made, to be removed afterwards.
    """
    output, directory = state.output, state.directory
    steps: List[Tuple[Path, Path]] = []
    if state.d_exists:
        steps.append((directory, staging_path(directory, "old", set_id)))
    if to_set:
        if state.o_exists:
            steps.append((output, staging_path(output, "old", set_id)))
        steps.append((staged, directory))
    else:
        steps.append((staged, output))  # replaces O, if any, in one rename
    done: List[Tuple[Path, Path]] = []
    for src, dst in steps:
        try:
            ops.rename(src, dst)
        except OSError as e:
            undo_failed = []
            for a, b in reversed(done):
                try:
                    ops.rename(b, a)
                except OSError:
                    undo_failed.append(b)
            _remove_quietly(ops, staged)
            message = f"cannot rename '{src}' to '{dst}': {e.strerror or e}"
            if undo_failed:
                kept = ", ".join(f"'{p}'" for p in undo_failed)
                message += f"; the earlier output could not be moved back and is in {kept}"
            raise OutputFailed(message) from e
        done.append((src, dst))
    return [dst for src, dst in done if dst != output and dst != directory]


def replace_output(
    output: Path,
    set_id: str,
    new: NewOutput,
    ops: Optional[FileOps] = None,
    warn: Callable[[str], None] = lambda m: print(m, file=sys.stderr),
) -> Path:
    """Replace whatever earlier output exists for `output` with `new`.

    Raises ReplacementRefused (status 1) before changing anything if earlier
    output is not all aiar output for this `-o`, and OutputFailed (status 1)
    if writing or a rename fails, with the old output restored. Problems
    removing old copies afterwards are warnings. Returns where the new output is.
    """
    ops = ops or FileOps()
    state = classify(output)
    state, notes = recover(state, ops)
    for note in notes:
        warn(note)
    if state.blocking:
        raise ReplacementRefused(output, state.blocking)

    to_set = new.parts is not None
    staged = _stage(output, state.directory, set_id, new, ops)
    old_copies = _swap(state, set_id, staged, to_set, ops)

    # The new output is in place: failures from here on only leave things behind.
    left: List[Path] = []
    for path in old_copies:
        try:
            ops.remove(path)
        except OSError:
            left.append(path)
    for lo in state.leftovers:
        if not _lexists(lo.path):
            continue
        if not lo.qualifies:
            warn(f"Note: kept '{lo.path}', left by an earlier run; it holds files that are not aiar output for '{output}'.")
            continue
        try:
            ops.remove(lo.path)
        except OSError:
            left.append(lo.path)
    for path in left:
        warn(f"Warning: could not remove '{path}'; a later run will remove it.")
    return state.directory if to_set else output
