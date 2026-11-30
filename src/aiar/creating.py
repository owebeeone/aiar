"""`aiar create`: one file, or a size-limited set of parts.

See "Command line", "Packing", "Files larger than the limit" and "Verbose
output" in dev-docs/SIZE_LIMIT_DESIGN.md. Every record is rendered once; the
packer then decides between one file and a set, and nothing is written until
the whole output is known.
"""

import os
import sys
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence

from . import records
from .grouping import group_files
from .naming import part_name, parts_directory, staging_leftover
from .packing import Plan, plan_archive
from .sets import encode_header_name, part_header, reserved_header_size


@dataclass
class Rendered:
    """The output of a create run, before anything is written."""

    single: Optional[bytes] = None  # one file
    parts: List[tuple] = field(default_factory=list)  # (name, bytes) for a set
    plan: Optional[Plan] = None
    warnings: List[str] = field(default_factory=list)
    summary: List[str] = field(default_factory=list)  # the -v lines for a set


def is_own_output(path: Path, output: Path) -> bool:
    """True for `output`, its parts directory and everything in it, and their
    `.new-<uuid>`/`.old-<uuid>` siblings and everything in them (see "Collection").

    Both paths must be absolute and resolved.
    """
    directory = parts_directory(output)
    if path == output or path == directory or directory in path.parents:
        return True
    try:
        first = path.relative_to(output.parent).parts[0]
    except (ValueError, IndexError):
        return False
    return staging_leftover(first, output.name) is not None or staging_leftover(first, directory.name) is not None


def _over_limit_warning(relative: str, size: int, limit: int, where: str) -> str:
    return (
        f"Warning: '{relative}' needs {size} bytes, more than the limit of {limit} bytes; "
        f"it is written whole in {where}."
    )


def render_output(
    files: Sequence[Path],
    operands: Sequence[Path],
    base_dir: Path,
    lang: str,
    binary_all: bool,
    limit: Optional[int],
    output: Optional[str],
    verbose: bool = False,
    set_id: Optional[str] = None,
    separator: Optional[str] = None,
    log: Callable[[str], None] = lambda m: print(m, file=sys.stderr),
) -> Rendered:
    """Render one file or a set for `files` (resolved, de-duplicated).

    `output` is the `-o` path as given, or None for standard output.
    """
    lang = records.normalize_lang(lang)
    separator = separator or records.new_separator()
    set_id = set_id or str(uuid.uuid4())
    result = Rendered()

    # Records, in path order, rendered once. An unreadable file is skipped, as before.
    record_bytes: Dict[Path, bytes] = {}
    for filepath in sorted(files):
        try:
            if verbose:
                log(f"Adding: {records.relative_record_path(filepath, base_dir)}")
            record_bytes[filepath] = records.render_record(filepath, base_dir, separator, lang, binary_all)
        except Exception as e:
            log(f"Warning: Could not read file '{filepath}'. Skipping. Error: {e}")
    kept = list(record_bytes)

    variant = records.HeaderVariant(
        binary_supplement=lang == "bash" and (binary_all or records.has_binary_file(kept)),
        latin1=lang == "py" and records.has_non_utf8_text(kept, binary_all),
    )
    base_header = records.render_header(lang, separator, variant)
    single_size = len(base_header) + sum(len(b) for b in record_bytes.values())
    output_name = Path(output).name if output else "-"

    sizes = {f: len(b) for f, b in record_bytes.items()}
    plan = plan_archive(
        group_files(kept, operands, base_dir),
        sizes,
        single_size,
        lambda width: reserved_header_size(lang, len(base_header), width, output_name, limit),
        limit,
    )
    result.plan = plan

    if plan.single:
        result.single = base_header + b"".join(record_bytes[f] for f in kept)
        if plan.over_limit is not None:
            where = f"'{output}'" if output else "standard output"
            relative = records.relative_record_path(plan.over_limit, base_dir)
            result.warnings.append(_over_limit_warning(relative, sizes[plan.over_limit], limit, where))
        return result

    if output is None:
        return result  # the caller reports that a set needs -o

    total = len(plan.parts)
    for part in plan.parts:
        name = part_name(output, part.number, total)
        text = part_header(plan, part.number, set_id, lang, output_name, base_dir)
        data = records.render_header(lang, separator, variant, text) + b"".join(
            record_bytes[f] for f in part.files
        )
        result.parts.append((name, data))
        if part.over_limit:
            relative = records.relative_record_path(part.files[0], base_dir)
            result.warnings.append(
                _over_limit_warning(relative, sizes[part.files[0]], limit, f"part {name} on its own")
            )
        complete, partial = plan.groups_in(part.number)
        line = f"{name}: {len(data)} bytes, {len(part.files)} files"
        if complete:
            line += "; complete: " + " ".join(encode_header_name(g) for g in complete)
        if partial:
            line += "; partial: " + " ".join(encode_header_name(g) for g, _ in partial)
        if part.over_limit:
            line += "; over the limit"
        result.summary.append(line)
    return result


def make_executable(path: Path) -> None:
    try:
        os.chmod(path, 0o755)
    except OSError:
        pass
