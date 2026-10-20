"""Regenerate rust/src/templates/*.txt from the Python implementation.

The Rust CLI embeds these headers so its archives match the Python version byte
for byte. Run this after changing any extractor template in aiar_base.py:

    python rust/tools/gen_templates.py

Each template is the exact header the Python generator writes, with the
separator replaced by @@AIAR_SEPARATOR@@.
"""
import io
import sys
import uuid
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from aiar import aiar_base  # noqa: E402

PLACEHOLDER = "@@AIAR_SEPARATOR@@"
FIXED_UUID = uuid.UUID("00000000-0000-4000-8000-000000000000")
SEPARATOR = f"++++++++++--------:{FIXED_UUID}:"
OUT_DIR = REPO / "rust" / "src" / "templates"


def render(func, binary_all=False, non_utf8=False):
    out = io.StringIO()
    with mock.patch.object(aiar_base.uuid, "uuid4", return_value=FIXED_UUID), \
            mock.patch.object(aiar_base, "_has_non_utf8_text", return_value=non_utf8):
        func(out, [], REPO, binary_all=binary_all)
    text = out.getvalue()
    assert SEPARATOR in text
    return text.replace(SEPARATOR, PLACEHOLDER)


TEMPLATES = {
    "bash.txt": lambda: render(aiar_base.create_aiar_bash),
    "bash_binary.txt": lambda: render(aiar_base.create_aiar_bash, binary_all=True),
    "python.txt": lambda: render(aiar_base.create_aiar_python),
    "python_latin1.txt": lambda: render(aiar_base.create_aiar_python, non_utf8=True),
    "nodejs.txt": lambda: render(aiar_base.create_aiar_nodejs),
    "powershell.txt": lambda: render(aiar_base.create_aiar_powershell),
    "bare.txt": lambda: render(aiar_base.create_aiar_bare),
}


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for name, make in TEMPLATES.items():
        (OUT_DIR / name).write_bytes(make().encode("utf-8"))
        print(f"wrote {OUT_DIR / name}")


if __name__ == "__main__":
    main()
