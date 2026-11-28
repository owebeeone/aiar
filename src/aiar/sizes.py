"""Parsing of `--max-size` values.

A size is a whole number of bytes, optionally followed by a binary unit:
`B`, `K`/`KiB`, `M`/`MiB` or `G`/`GiB`, in any letter case. Any value equal to
zero, or `unlimited`, means no limit. Decimal units, fractions and negative
numbers are rejected.
"""

import re
from typing import Optional

DEFAULT_MAX_SIZE = 512 * 1024

ACCEPTED_FORMS = (
    "a whole number of bytes, optionally followed by B, K, KiB, M, MiB, G or GiB "
    "(binary units, any case), or 0 or 'unlimited' for no limit"
)

_UNITS = {
    "": 1,
    "b": 1,
    "k": 1024,
    "kib": 1024,
    "m": 1024 ** 2,
    "mib": 1024 ** 2,
    "g": 1024 ** 3,
    "gib": 1024 ** 3,
}

_SIZE_RE = re.compile(r"([0-9]+)([A-Za-z]*)")


def parse_size(text: str) -> Optional[int]:
    """Return the size in bytes, or None for no limit.

    Raises ValueError, with a message naming the accepted forms, for anything
    that is not a valid size.
    """
    value = text.strip()
    if value.lower() == "unlimited":
        return None
    match = _SIZE_RE.fullmatch(value)
    if match is None:
        raise ValueError(f"invalid size '{text}': expected {ACCEPTED_FORMS}")
    number, unit = match.groups()
    unit = unit.lower()
    if unit not in _UNITS:
        hint = ""
        if unit in ("kb", "mb", "gb"):
            hint = f" (decimal units are not accepted; use {unit[0].upper()} or {unit[0].upper()}iB)"
        raise ValueError(f"invalid size '{text}'{hint}: expected {ACCEPTED_FORMS}")
    size = int(number) * _UNITS[unit]
    if size == 0:
        return None
    return size
