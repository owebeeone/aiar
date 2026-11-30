"""Set lines, their recognition, and part headers.

See "Part header" in dev-docs/SIZE_LIMIT_DESIGN.md. Line 2 of every part is
its set line, in an exact per-format form; the lines after it say what the
part holds. A single archive has no set line.
"""

import re
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Sequence, Tuple, Union

from .packing import DESCRIPTION_BUDGET, Plan
from .records import normalize_lang, relative_record_path, to_bytes

# The placeholder for the part header at the start of line 2 of every template.
PART_HEADER_SLOT = "@@AIAR_PART_HEADER@@"

_UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
_BOM_UTF8 = b"\xef\xbb\xbf"
_BOMS_UTF16 = (b"\xff\xfe", b"\xfe\xff")
ELLIPSIS = "…"

# A name byte sequence written as %XX: the UTF-8 forms of U+0085, U+2028, U+2029.
_LINE_BREAKS_UTF8 = (b"\xc2\x85", b"\xe2\x80\xa8", b"\xe2\x80\xa9")


def comment_prefix(lang: str) -> str:
    """The prefix of every header line: `// ` for Node.js, `# ` otherwise."""
    return "// " if normalize_lang(lang) == "nodejs" else "# "


def _line(lang: str, text: str) -> str:
    """One header line in its exact form, with its newline."""
    tail = " #" if normalize_lang(lang) == "bash" else ""
    return f"{comment_prefix(lang)}{text}{tail}\n"


def _number(n: int, total: int) -> str:
    return f"{n:0{len(str(total))}d}"


def set_line(set_id: str, n: int, total: int, lang: str) -> str:
    """Line 2 of part `n` of `total`, with its newline."""
    return _line(lang, f"aiar-set: {set_id} part {_number(n, total)} of {total}")


# --- Recognition ---------------------------------------------------------------


@dataclass(frozen=True)
class SetLine:
    """A recognised set line. `lang` is the format, from line 1 and line 2."""

    set_id: str
    number: int
    total: int
    lang: str


NONE = "none"
MALFORMED = "malformed"

# Line 1 of each format's template.
_FIRST_LINES = (
    ("bash", re.compile(r"#!/bin/bash")),
    ("nodejs", re.compile(r"#!/usr/bin/env node")),
    ("powershell", re.compile(r"#Requires -Version .*")),
    ("bare", re.compile(r'SEPARATOR=".*"')),
    ("py", re.compile(r"(# -\*- coding: latin-1 -\*-)?")),
)


def _format_of(first_line: str) -> Optional[str]:
    for lang, pattern in _FIRST_LINES:
        if pattern.fullmatch(first_line):
            return lang
    return None


def _set_pattern(lang: str) -> "re.Pattern[str]":
    tail = " #" if lang == "bash" else ""
    prefix = re.escape(comment_prefix(lang))
    return re.compile(rf"{prefix}aiar-set: ({_UUID}) part ([0-9]+) of ([0-9]+){re.escape(tail)}")


def _first_two_lines(data: bytes, decode_utf16: bool) -> Optional[Tuple[str, str]]:
    """Lines 1 and 2 after undoing transport changes; None if UTF-16 not decoded."""
    if data[:2] in _BOMS_UTF16:
        if not decode_utf16:
            return None
        encoding = "utf-16-le" if data[:2] == b"\xff\xfe" else "utf-16-be"
        # A part's first lines are ASCII; an odd byte cut off at the read limit is dropped.
        body = data[2:]
        text = body[: len(body) - len(body) % 2].decode(encoding, errors="replace")
    else:
        if data.startswith(_BOM_UTF8):
            data = data[len(_BOM_UTF8):]
        text = data.decode("latin-1")
    lines = text.split("\n", 2)
    first = lines[0]
    second = lines[1] if len(lines) > 1 else ""
    if first.endswith("\r"):
        first = first[:-1]
    if second.endswith("\r"):
        second = second[:-1]
    return first, second


def read_set_line(first_bytes: bytes, decode_utf16: bool = False) -> Union[SetLine, str]:
    """Recognise the set line in the first bytes of a file.

    Returns a SetLine, NONE (no set line: a single archive or not aiar at all)
    or MALFORMED (line 2 starts with a set-line prefix but does not match its
    format's form exactly). A UTF-16 file is decoded only when `decode_utf16`
    is set; otherwise it is NONE here, and callers that must report it check
    `is_utf16` themselves.
    """
    lines = _first_two_lines(first_bytes, decode_utf16)
    if lines is None:
        return NONE
    first, second = lines
    if not (second.startswith("# aiar-set: ") or second.startswith("// aiar-set: ")):
        return NONE
    lang = _format_of(first)
    if lang is None:
        return MALFORMED
    match = _set_pattern(lang).fullmatch(second)
    if match is None:
        return MALFORMED
    set_id, number, total = match.group(1), match.group(2), match.group(3)
    n, m = int(number), int(total)
    if len(number) != len(total) or len(total) != len(str(m)) or not (1 <= n <= m) or m < 2:
        return MALFORMED
    return SetLine(set_id=set_id, number=n, total=m, lang=lang)


@dataclass(frozen=True)
class PartLine:
    """The `aiar part NN of MM of <name>, limit <bytes>` line (line 3)."""

    number: int
    total: int
    output_name: str  # encoded, as written
    limit: int


def read_part_line(first_bytes: bytes, set_line_: SetLine) -> Optional[PartLine]:
    """Line 3 of a part whose set line is `set_line_`, or None if it does not match."""
    if first_bytes.startswith(_BOM_UTF8):
        first_bytes = first_bytes[len(_BOM_UTF8):]
    lines = first_bytes.decode("utf-8", errors="surrogateescape").split("\n", 3)
    if len(lines) < 4:
        return None
    line = lines[2][:-1] if lines[2].endswith("\r") else lines[2]
    tail = " #" if set_line_.lang == "bash" else ""
    prefix = re.escape(comment_prefix(set_line_.lang))
    match = re.fullmatch(
        rf"{prefix}aiar part ([0-9]+) of ([0-9]+) of (.*), limit ([0-9]+) bytes{re.escape(tail)}", line
    )
    if match is None:
        return None
    number, total = int(match.group(1)), int(match.group(2))
    if (number, total) != (set_line_.number, set_line_.total):
        return None
    return PartLine(number=number, total=total, output_name=match.group(3), limit=int(match.group(4)))


def is_utf16(first_bytes: bytes) -> bool:
    return first_bytes[:2] in _BOMS_UTF16


# --- Names in headers ----------------------------------------------------------


def _utf8_length(data: bytes, i: int) -> int:
    """Length of the valid UTF-8 sequence starting at `i`, or 0."""
    b = data[i]
    if 0xC2 <= b <= 0xDF:
        n, lo, hi = 2, 0x80, 0xBF
    elif b == 0xE0:
        n, lo, hi = 3, 0xA0, 0xBF
    elif 0xE1 <= b <= 0xEC or 0xEE <= b <= 0xEF:
        n, lo, hi = 3, 0x80, 0xBF
    elif b == 0xED:
        n, lo, hi = 3, 0x80, 0x9F
    elif b == 0xF0:
        n, lo, hi = 4, 0x90, 0xBF
    elif 0xF1 <= b <= 0xF3:
        n, lo, hi = 4, 0x80, 0xBF
    elif b == 0xF4:
        n, lo, hi = 4, 0x80, 0x8F
    else:
        return 0
    if i + n > len(data):
        return 0
    if not lo <= data[i + 1] <= hi:
        return 0
    if any(not 0x80 <= c <= 0xBF for c in data[i + 2: i + n]):
        return 0
    return n


def encode_header_name(raw: Union[bytes, str]) -> str:
    """A name as written in a part header, with unsafe bytes as upper-case %XX.

    Encoded: bytes below 0x20, 0x7F, `%`, bytes of 0x80 or above outside valid
    UTF-8, and the UTF-8 sequences of U+0085, U+2028 and U+2029. A `str` is
    taken as surrogate-escaped UTF-8, as records store names.
    """
    data = to_bytes(raw) if isinstance(raw, str) else raw
    out: List[str] = []
    i = 0
    while i < len(data):
        b = data[i]
        if b < 0x80:
            out.append(f"%{b:02X}" if b < 0x20 or b in (0x25, 0x7F) else chr(b))
            i += 1
            continue
        n = _utf8_length(data, i)
        sequence = data[i: i + n]
        if n == 0:
            out.append(f"%{b:02X}")
            i += 1
        elif sequence in _LINE_BREAKS_UTF8:
            out.append("".join(f"%{c:02X}" for c in sequence))
            i += n
        else:
            out.append(sequence.decode("utf-8"))
            i += n
    return "".join(out)


# --- Part headers --------------------------------------------------------------


def _ranges(numbers: Sequence[int], total: int) -> str:
    """`04-06, 09`: runs of consecutive part numbers."""
    runs: List[Tuple[int, int]] = []
    for n in sorted(numbers):
        if runs and n == runs[-1][1] + 1:
            runs[-1] = (runs[-1][0], n)
        else:
            runs.append((n, n))
    return ", ".join(
        _number(a, total) if a == b else f"{_number(a, total)}-{_number(b, total)}" for a, b in runs
    )


def _description_lines(lang: str, items: Sequence[Tuple[str, str]], budget: int) -> str:
    """The `complete:`, `partial:` and `over limit:` lines within `budget` bytes.

    `items` are (label, text) in order. If they do not all fit, as many as fit
    are kept and the line of the first item left out ends with `… and N more`.
    """

    def render(kept: int) -> str:
        lines: List[Tuple[str, List[str]]] = []
        for label, text in items[:kept]:
            if not lines or lines[-1][0] != label:
                lines.append((label, []))
            lines[-1][1].append(text)
        omitted = len(items) - kept
        if omitted:
            label = items[kept][0]
            if not lines or lines[-1][0] != label:
                lines.append((label, []))
            lines[-1][1].append(f"{ELLIPSIS} and {omitted} more")
        return "".join(_line(lang, f"{label}: {' '.join(texts)}") for label, texts in lines)

    for kept in range(len(items), -1, -1):
        text = render(kept)
        if len(to_bytes(text)) <= budget:
            return text
    return ""  # not reached: the marker alone always fits in the budget


def part_header(
    plan: Plan,
    number: int,
    set_id: str,
    lang: str,
    output_name: str,
    base_dir: Path,
) -> str:
    """Every header line of part `number`: set line, `aiar part` line, descriptions.

    `output_name` is the `-o` basename. Names are archive-relative and encoded.
    """
    total = len(plan.parts)
    part = plan.parts[number - 1]
    lines = set_line(set_id, number, total, lang)
    lines += _line(
        lang,
        f"aiar part {_number(number, total)} of {total} of {encode_header_name(output_name)}, "
        f"limit {plan.limit} bytes",
    )
    complete, partial = plan.groups_in(number)
    items: List[Tuple[str, str]] = [("complete", encode_header_name(g)) for g in complete]
    for group, others in partial:
        word = "part" if len(others) == 1 else "parts"
        items.append(("partial", f"{encode_header_name(group)} (also in {word} {_ranges(others, total)})"))
    if part.over_limit:
        (f,) = part.files
        name = encode_header_name(relative_record_path(f, base_dir))
        items.append(("over limit", f"{name} ({part.size - part.header_size} bytes, one file)"))
    return lines + _description_lines(lang, items, DESCRIPTION_BUDGET)


def reserved_header_size(lang: str, base_header_size: int, width: int, output_name: str, limit: int) -> int:
    """The header size of every part of a set whose part numbers are `width` digits.

    The template header plus the set line and the `aiar part` line with the
    widest numbers possible, plus DESCRIPTION_BUDGET. Every part header fits
    in it (see "Packing", step 1).
    """
    widest = "9" * width
    set_id = "0" * 8 + "-0000-0000-0000-" + "0" * 12
    lines = _line(lang, f"aiar-set: {set_id} part {widest} of {widest}")
    lines += _line(lang, f"aiar part {widest} of {widest} of {encode_header_name(output_name)}, limit {limit} bytes")
    return base_header_size + len(to_bytes(lines)) + DESCRIPTION_BUDGET
