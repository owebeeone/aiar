"""Grouping of archived files by repository.

See "Grouping" in dev-docs/SIZE_LIMIT_DESIGN.md. The group of a file is its
innermost Git working tree; a file outside any repository belongs to the group
of the command-line path that selected it.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple


@dataclass(frozen=True)
class Group:
    """Files from one repository (or one operand outside any repository).

    `root` is the absolute root of the group. `name` is its path relative to
    the archive's base directory, or "." when the root is at or above it.
    `files` are absolute paths, sorted.
    """

    root: Path
    name: str
    files: Tuple[Path, ...]


def relative_name(path: Path, base_dir: Path) -> str:
    """`path` relative to `base_dir` as a POSIX path, or "." at or above it."""
    if path == base_dir or path in base_dir.parents:
        return "."
    try:
        return path.relative_to(base_dir).as_posix()
    except ValueError:
        # Not under the base directory; only its last component is archived.
        return path.name


class _GitRootFinder:
    """Innermost Git working tree of a directory, cached per directory."""

    def __init__(self) -> None:
        self._cache: Dict[Path, Optional[Path]] = {}

    def __call__(self, directory: Path) -> Optional[Path]:
        visited = []
        current = directory
        result: Optional[Path] = None
        while True:
            if current in self._cache:
                result = self._cache[current]
                break
            visited.append(current)
            if (current / ".git").exists():
                result = current
                break
            if current == current.parent:
                break
            current = current.parent
        for d in visited:
            self._cache[d] = result
        return result


def _operand_for(path: Path, operands: Sequence[Path]) -> Optional[Path]:
    for operand in operands:
        if path == operand or operand in path.parents:
            return operand
    return None


def group_files(files: Iterable[Path], operands: Sequence[Path], base_dir: Path) -> List[Group]:
    """Group resolved `files` by innermost Git working tree, else by operand.

    `operands` are the resolved command-line paths in the order given; a file
    outside any repository goes to the first operand that contains it.
    Groups are returned sorted by name, then root.
    """
    find_root = _GitRootFinder()
    members: Dict[Path, List[Path]] = {}
    for path in files:
        root = find_root(path.parent)
        if root is None:
            root = _operand_for(path, operands) or path.parent
        members.setdefault(root, []).append(path)

    groups = [
        Group(root=root, name=relative_name(root, base_dir), files=tuple(sorted(paths)))
        for root, paths in members.items()
    ]
    groups.sort(key=lambda g: (g.name, g.root.as_posix()))
    return groups
