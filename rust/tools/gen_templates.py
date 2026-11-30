"""Regenerate rust/src/templates/*.txt from the Python implementation.

The Rust CLI embeds these headers so its archives match the Python version byte
for byte. Run this after changing any extractor template in aiar_base.py:

    python rust/tools/gen_templates.py

Each template is the exact header the Python generator writes, with the
separator replaced by @@AIAR_SEPARATOR@@ and the part header slot at the start
of line 2 left as @@AIAR_PART_HEADER@@ (empty for a single archive).
"""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from aiar import records  # noqa: E402

PLACEHOLDER = "@@AIAR_SEPARATOR@@"
OUT_DIR = REPO / "rust" / "src" / "templates"


def render(lang, binary_supplement=False, latin1=False):
    variant = records.HeaderVariant(binary_supplement=binary_supplement, latin1=latin1)
    return records._render_template(lang, PLACEHOLDER, variant)


TEMPLATES = {
    "bash.txt": lambda: render("bash"),
    "bash_binary.txt": lambda: render("bash", binary_supplement=True),
    "python.txt": lambda: render("py"),
    "python_latin1.txt": lambda: render("py", latin1=True),
    "nodejs.txt": lambda: render("nodejs"),
    "powershell.txt": lambda: render("powershell"),
    "bare.txt": lambda: render("bare"),
}


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for name, make in TEMPLATES.items():
        (OUT_DIR / name).write_bytes(make().encode("utf-8"))
        print(f"wrote {OUT_DIR / name}")


if __name__ == "__main__":
    main()
