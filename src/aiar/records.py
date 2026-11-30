"""Rendering of archive headers and records to exact bytes.

Each record and header is rendered on its own, so its size is known before
anything is written (see "Packing" in dev-docs/SIZE_LIMIT_DESIGN.md). The
bytes are what the writer emits: UTF-8, with text bytes that are not valid
UTF-8 passed through unchanged.
"""

import base64
import sys
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional, TextIO

SEPARATOR_PREFIX = "++++++++++--------:"

# The prefix put in front of every data line, by language.
COMMENT_PREFIX = {
    "bash": "",
    "py": "# ",
    "nodejs": "// ",
    "powershell": "# ",
    "bare": "",
}

# Bytes allowed in a text file: tab, LF, FF, CR, printable ASCII, and every byte >= 0x80
# so that any ASCII-compatible 8-bit or multi-byte encoding (Latin-1, cp1252, UTF-8,
# Shift-JIS, ...) counts as text. Any other control byte (NUL, BEL, ESC, DEL, ...)
# makes the file binary; this also classifies UTF-16/UTF-32 files as binary.
_TEXT_BYTES = bytes([9, 10, 12, 13]) + bytes(range(0x20, 0x7F)) + bytes(range(0x80, 0x100))


def normalize_lang(lang: Optional[str]) -> str:
    """The canonical language name: bash, py, nodejs, powershell or bare."""
    if lang in ("powershell", "ps1"):
        return "powershell"
    if lang in ("bare", "aiar"):
        return "bare"
    if lang in ("py", "nodejs"):
        return lang
    return "bash"


def new_separator() -> str:
    """A fresh random separator, `++++++++++--------:<uuid>:`."""
    return f"{SEPARATOR_PREFIX}{uuid.uuid4()}:"


def to_bytes(text: str) -> bytes:
    return text.encode("utf-8", errors="surrogateescape")


def is_binary_file(filepath) -> bool:
    """Detect if a file must be stored as binary (base64)."""
    try:
        with open(filepath, "rb") as f:
            data = f.read()
        return bool(data.translate(None, _TEXT_BYTES))
    except Exception:
        return False


def has_non_utf8_text(files_to_archive, binary_all=False) -> bool:
    """Check if any text (non-binary) file is not valid UTF-8."""
    if binary_all:
        return False
    for filepath in files_to_archive:
        if is_binary_file(filepath):
            continue
        try:
            Path(filepath).read_bytes().decode("utf-8")
        except UnicodeDecodeError:
            return True
        except OSError:
            continue
    return False


def has_binary_file(files_to_archive) -> bool:
    """Check if any of the files are binary."""
    for filepath in files_to_archive:
        if is_binary_file(filepath):
            return True
    return False


@dataclass(frozen=True)
class HeaderVariant:
    """Which optional parts a header carries.

    `binary_supplement`: the bash base64 decoder. `latin1`: the Python
    latin-1 coding line. Other languages have a single header.
    """

    binary_supplement: bool = False
    latin1: bool = False


# The slot at the start of line 2 of every template, where a part's header lines go.
PART_HEADER_SLOT = "@@AIAR_PART_HEADER@@"


def render_header_text(lang: str, separator: str, variant: HeaderVariant, part_header: str = "") -> str:
    """The extractor header for `lang`, as written before the records.

    `part_header` is a set part's header lines in their final form (see
    sets.part_header), each with its newline; empty for a single archive.
    """
    return _render_template(lang, separator, variant).replace(PART_HEADER_SLOT, part_header)


def _render_template(lang: str, separator: str, variant: HeaderVariant) -> str:
    """The header with PART_HEADER_SLOT still in it (rust/tools/gen_templates.py uses this)."""
    from . import aiar_base as t  # the templates live in aiar_base

    lang = normalize_lang(lang)
    slot = PART_HEADER_SLOT
    if lang == "py":
        coding_line = "# -*- coding: latin-1 -*-" if variant.latin1 else ""
        return (
            t.AIAR_PYTHON_HEADER.replace("{coding_line}", coding_line)
            .replace("{part_header}", slot)
            .replace("{separator}", separator)
        )
    if lang == "nodejs":
        return t.NODE_JS_HEADER.replace("{part_header}", slot).replace("{separator}", separator)
    if lang == "powershell":
        return t.POWERSHELL_HEADER.replace("{part_header}", slot).replace("{separator}", separator)
    if lang == "bare":
        return f"SEPARATOR=\"{separator}\"\n{slot}\n"
    # bash: normalize all line endings to LF, then end every line after the shebang
    # with " #" so any stray CR is inside a comment. Empty lines become "#". The
    # slot starts line 2, so the part header lines (already in final form) are
    # never processed here.
    supplement = t.AIAR_BINARY_SUPPLEMENT if variant.binary_supplement else ""
    header = (
        t.AIAR_HEADER.replace("{separator}", separator)
        .replace("{binary_supplement}", supplement)
        .replace("{part_header}", slot)
    )
    header = header.replace("\r\n", "\n").replace("\r", "\n")
    lines = header.split("\n")
    return lines[0] + "\n" + "\n".join("#" if line == "" else line + " #" for line in lines[1:]) + "\n"


def render_header(lang: str, separator: str, variant: HeaderVariant, part_header: str = "") -> bytes:
    return to_bytes(render_header_text(lang, separator, variant, part_header))


def relative_record_path(filepath: Path, base_dir: Path) -> str:
    return filepath.relative_to(base_dir).as_posix()


def render_record_text(filepath: Path, base_dir: Path, separator: str, lang: str, binary_all: bool = False) -> str:
    """One record: its separator line and body. Raises OSError if unreadable."""
    prefix = COMMENT_PREFIX[normalize_lang(lang)]
    relative_path = relative_record_path(filepath, base_dir)
    if binary_all or is_binary_file(filepath):
        with open(filepath, "rb") as f:
            encoded = base64.b64encode(f.read()).decode("ascii")
        lines = [f"{prefix}{separator}b:{relative_path}\n"]
        # base64 in lines of 76 characters for readability
        lines.extend(f"{prefix}{encoded[i:i + 76]}\n" for i in range(0, len(encoded), 76))
        return "".join(lines)
    # Text is copied byte-for-byte in whatever encoding it uses (and with its original
    # line endings). Bytes that aren't valid UTF-8 are carried as surrogate escapes.
    content = Path(filepath).read_bytes().decode("utf-8", errors="surrogateescape")
    if content and not content.endswith("\n"):
        content += "\n"
    if prefix and content:
        # Comment each line; split only on LF so CR/FF stay inside their line
        content = prefix + content[:-1].replace("\n", "\n" + prefix) + "\n"
    return f"{prefix}{separator}t:{relative_path}\n{content}"


def render_record(filepath: Path, base_dir: Path, separator: str, lang: str, binary_all: bool = False) -> bytes:
    return to_bytes(render_record_text(filepath, base_dir, separator, lang, binary_all))


def write_records(
    output_file: TextIO,
    files_to_archive: Iterable[Path],
    base_dir: Path,
    separator: str,
    lang: str,
    binary_all: bool = False,
    verbose: bool = False,
) -> None:
    """Write the records of `files_to_archive`, sorted, to a text stream.

    The stream must use UTF-8 with errors="surrogateescape". A file that
    cannot be read is skipped with a warning.
    """
    for filepath in sorted(files_to_archive):
        try:
            if verbose:
                # stderr, so verbose output never ends up inside an archive written to stdout
                print(f"Adding: {relative_record_path(filepath, base_dir)}", file=sys.stderr)
            output_file.write(render_record_text(filepath, base_dir, separator, lang, binary_all))
        except Exception as e:
            print(
                f"Warning: Could not read file '{filepath}'. Skipping. Error: {e}",
                file=sys.stderr,
            )
