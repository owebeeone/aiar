"""Names of parts, parts directories and staging entries.

See "Part names", "A directory for a set" and "Replacing earlier output for
the same `-o`" in dev-docs/SIZE_LIMIT_DESIGN.md.
"""

import re
from pathlib import Path
from typing import Optional, Tuple, Union

# Suffixes that select a self-extractor language (as `_detect_lang_from_extension`
# knows them), apart from `.aiar`, which is handled by its own rules.
LANGUAGE_SUFFIXES = frozenset({"py", "js", "sh", "bash", "zsh", "ps1", "psm1"})

PARTS_DIRECTORY_SUFFIX = ".parts"

_CANONICAL_UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
_STAGING_RE = re.compile(r"\.(new|old)-(" + _CANONICAL_UUID + r")")


def part_tag(n: int, total: int) -> str:
    """`NNofMM`, with NN zero-padded to the width of MM."""
    if total < 1 or n < 1 or n > total:
        raise ValueError(f"part {n} of {total} is out of range")
    width = len(str(total))
    return f"{n:0{width}d}of{total}"


def part_name(output: Union[str, Path], n: int, total: int) -> str:
    """The file name of part `n` of `total` for the `-o` path `output`."""
    name = Path(output).name
    tag = part_tag(n, total)
    components = name.split(".")
    stem, suffixes = components[0], components[1:]
    lowered = [s.lower() for s in suffixes]

    # Rule 1: a `.aiar` component followed by more suffixes; the tag goes right after it.
    for i in range(len(suffixes) - 2, -1, -1):
        if lowered[i] == "aiar":
            return ".".join([stem] + suffixes[: i + 1] + [tag] + suffixes[i + 1:])

    # Rule 2: the last suffix is `.aiar` (bare); the tag goes before it.
    if lowered and lowered[-1] == "aiar":
        return ".".join([stem] + suffixes[:-1] + [tag, suffixes[-1]])

    # Rule 3: `.aiar.NNofMM` before the language suffix and any `.txt` after it,
    # failing that before a final `.txt`, failing that at the end.
    insert_at = len(suffixes)
    if lowered and lowered[-1] in LANGUAGE_SUFFIXES:
        insert_at = len(suffixes) - 1
    elif len(lowered) >= 2 and lowered[-1] == "txt" and lowered[-2] in LANGUAGE_SUFFIXES:
        insert_at = len(suffixes) - 2
    elif lowered and lowered[-1] == "txt":
        insert_at = len(suffixes) - 1
    return ".".join([stem] + suffixes[:insert_at] + ["aiar", tag] + suffixes[insert_at:])


def parts_directory(output: Union[str, Path]) -> Path:
    """The parts directory for `output`: the whole `-o` name plus `.parts`."""
    output = Path(output)
    return output.with_name(output.name + PARTS_DIRECTORY_SUFFIX)


def staging_path(path: Union[str, Path], kind: str, set_id: str) -> Path:
    """`<path>.new-<id>` or `<path>.old-<id>`."""
    if kind not in ("new", "old"):
        raise ValueError(f"unknown staging kind '{kind}'")
    if re.fullmatch(_CANONICAL_UUID, set_id) is None:
        raise ValueError(f"'{set_id}' is not a canonical lower-case UUID")
    path = Path(path)
    return path.with_name(f"{path.name}.{kind}-{set_id}")


def staging_leftover(name: str, base: str) -> Optional[Tuple[str, str]]:
    """If `name` is `<base>.new-<uuid>` or `<base>.old-<uuid>`, return (kind, uuid).

    Only an exact canonical lower-case UUID suffix matches, so `<base>.old-keep`
    is never taken for a leftover.
    """
    if not name.startswith(base):
        return None
    match = _STAGING_RE.fullmatch(name[len(base):])
    if match is None:
        return None
    return match.group(1), match.group(2)
