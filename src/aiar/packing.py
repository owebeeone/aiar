"""Packing of records into size-limited parts.

See "Packing" in dev-docs/SIZE_LIMIT_DESIGN.md. Everything here works on byte
counts measured by records.py; nothing is written.

0. One file if the single-file output fits (or there is no limit).
1. Every part of a set has the same header size, which depends only on the
   widest part number (see `plan_archive`).
2. A group that fits in one part is one unit; one that does not is divided by
   directory level until every piece fits or is a single file.
3. Units are placed first fit, in path order. A file larger than the limit
   gets a part of its own that nothing else joins.
4. A packing result of one part is written as one file.
"""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from .grouping import Group

# The bytes reserved for the `complete:`, `partial:` and `over limit:` header lines.
DESCRIPTION_BUDGET = 1024


@dataclass(frozen=True)
class Unit:
    """Files that are always placed in the same part."""

    group: str
    files: Tuple[Path, ...]
    size: int

    @property
    def key(self) -> Path:
        return self.files[0]


@dataclass
class Part:
    number: int
    header_size: int
    units: List[Unit] = field(default_factory=list)
    over_limit: bool = False  # holds one file that is larger than the limit

    @property
    def size(self) -> int:
        return self.header_size + sum(u.size for u in self.units)

    @property
    def files(self) -> List[Path]:
        return sorted(f for u in self.units for f in u.files)


@dataclass
class Plan:
    """The result of packing.

    `single` is True when the output is one file: everything fits, the limit
    is off, or the input is one file over the limit (`over_limit` then names
    it). Otherwise `parts` holds two or more parts.
    """

    limit: Optional[int]
    single: bool
    single_size: int
    parts: List[Part] = field(default_factory=list)
    over_limit: Optional[Path] = None
    part_width: int = 0

    def groups_in(self, number: int) -> Tuple[List[str], List[Tuple[str, List[int]]]]:
        """The groups complete in part `number`, and the partial ones with their other parts."""
        where: Dict[str, List[int]] = {}
        for part in self.parts:
            for unit in part.units:
                numbers = where.setdefault(unit.group, [])
                if part.number not in numbers:
                    numbers.append(part.number)
        complete: List[str] = []
        partial: List[Tuple[str, List[int]]] = []
        for group in sorted(where):
            numbers = sorted(where[group])
            if number not in numbers:
                continue
            if numbers == [number]:
                complete.append(group)
            else:
                partial.append((group, [n for n in numbers if n != number]))
        return complete, partial


def make_units(group: Group, record_sizes: Mapping[Path, int], capacity: int) -> List[Unit]:
    """Divide `group` into units that each fit in `capacity` bytes where possible.

    A group that fits is one unit. Otherwise it is divided by its next
    directory level: the files directly in a directory form one piece and each
    subdirectory another, and each piece is divided again until it fits or is
    a single file. A single file that does not fit is a unit of its own.
    """

    def unit(files: Sequence[Path]) -> Unit:
        files = tuple(sorted(files))
        return Unit(group=group.name, files=files, size=sum(record_sizes[f] for f in files))

    def divide(directory: Path, files: List[Path]) -> List[Unit]:
        if sum(record_sizes[f] for f in files) <= capacity or len(files) == 1:
            return [unit(files)]
        direct = [f for f in files if f.parent == directory]
        below: Dict[Path, List[Path]] = {}
        for f in files:
            if f.parent != directory:
                child = directory / f.relative_to(directory).parts[0]
                below.setdefault(child, []).append(f)
        units: List[Unit] = []
        if direct:
            if sum(record_sizes[f] for f in direct) <= capacity:
                units.append(unit(direct))
            else:
                units.extend(unit([f]) for f in direct)
        for child in sorted(below):
            units.extend(divide(child, below[child]))
        return units

    files = list(group.files)
    if not files:
        return []
    # A file operand outside any repository is its own group, with itself as root.
    start = group.root.parent if group.root in files else group.root
    if any(start not in f.parents for f in files):
        raise ValueError(f"group '{group.name}' has files outside its root {group.root}")
    return divide(start, files)


def pack(units: Sequence[Unit], header_size: int, limit: int) -> List[Part]:
    """Place `units` first fit, in path order, into parts of at most `limit` bytes.

    A unit that cannot fit on its own (a single file larger than the limit)
    opens a part that nothing else joins.
    """
    parts: List[Part] = []
    for u in sorted(units, key=lambda u: u.key):
        if header_size + u.size > limit:
            part = Part(number=len(parts) + 1, header_size=header_size, units=[u], over_limit=True)
            parts.append(part)
            continue
        for part in parts:
            if not part.over_limit and part.size + u.size <= limit:
                part.units.append(u)
                break
        else:
            parts.append(Part(number=len(parts) + 1, header_size=header_size, units=[u]))
    return parts


def digits(n: int) -> int:
    return len(str(max(n, 1)))


def plan_archive(
    groups: Sequence[Group],
    record_sizes: Mapping[Path, int],
    single_size: int,
    set_header_size: Callable[[int], int],
    limit: Optional[int],
) -> Plan:
    """Plan one file or a set.

    `single_size` is the whole single-file output (header with no set line or
    descriptive lines, plus every record). `set_header_size(width)` is the
    header size of every part of a set whose part numbers are `width` digits
    wide, including the set line, the `aiar part` line and DESCRIPTION_BUDGET.

    The width is the widest part number possible, the number of units. It
    starts from the number of files (every file a unit) and is narrowed until
    it matches the number of units; a smaller header never gives more units,
    so this settles.
    """
    if limit is None or single_size <= limit:
        return Plan(limit=limit, single=True, single_size=single_size)

    width = digits(sum(len(g.files) for g in groups))
    while True:
        header_size = set_header_size(width)
        capacity = limit - header_size
        units = [u for g in groups for u in make_units(g, record_sizes, capacity)]
        if digits(len(units)) >= width or width == 1:
            break
        width = digits(len(units))

    parts = pack(units, header_size, limit)
    if len(parts) == 1:
        only = parts[0]
        over = only.files[0] if only.over_limit and len(only.files) == 1 else None
        return Plan(limit=limit, single=True, single_size=single_size, over_limit=over)
    return Plan(limit=limit, single=False, single_size=single_size, parts=parts, part_width=width)
