"""A fixed tree and fixed separator for byte-identity checks of `create_aiar`.

`tests/fixtures/golden/` holds the archives the current templates write for these cases.
Every name is lower case, so records sort the same on Windows, where Python
orders paths without regard to case, as on POSIX.
`python tests/golden_tree.py` regenerates them; do that only when an archive
format change is intended.
"""

import io
import sys
import uuid
from pathlib import Path
from unittest import mock

FIXED_UUID = uuid.UUID("11111111-2222-4333-8444-555555555555")
GOLDEN_DIR = Path(__file__).parent / "fixtures" / "golden"
LANGS = ("bash", "py", "nodejs", "powershell", "bare")

TEXT_FILES = {
    "readme.md": b"# Title\n\nSome text.\n",
    "src/main.c": b"int main(void) {\n    return 0;\n}\n",
    "src/no_newline.txt": b"last line without newline",
    "src/crlf.txt": b"line one\r\nline two\r\n",
    "src/utf8.txt": "café   über\n".encode("utf-8"),
    "empty.txt": b"",
}
LATIN1_FILE = {"legacy/latin1.txt": b"caf\xe9\n"}
BINARY_FILE = {"assets/blob.bin": bytes(range(256)) * 3}

CASES = {
    "text": {**TEXT_FILES},
    "latin1": {**TEXT_FILES, **LATIN1_FILE},
    "binary": {**TEXT_FILES, **BINARY_FILE},
    "binary_all": {**TEXT_FILES},
}


def build_tree(root: Path, case: str):
    files = []
    for rel, data in CASES[case].items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        files.append(path)
    return files


def render(create_aiar, root: Path, case: str, lang: str) -> bytes:
    files = build_tree(root, case)
    out = io.StringIO()
    with mock.patch("uuid.uuid4", return_value=FIXED_UUID):
        create_aiar(out, set(files), root, binary_all=(case == "binary_all"), lang=lang)
    return out.getvalue().encode("utf-8", errors="surrogateescape")


def golden_path(case: str, lang: str) -> Path:
    return GOLDEN_DIR / f"{lang}-{case}.txt"


def main():
    import shutil
    import tempfile

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
    from aiar import create_aiar

    GOLDEN_DIR.mkdir(parents=True, exist_ok=True)
    for case in CASES:
        for lang in LANGS:
            root = Path(tempfile.mkdtemp(prefix="aiar_golden_")).resolve()
            try:
                golden_path(case, lang).write_bytes(render(create_aiar, root, case, lang))
            finally:
                shutil.rmtree(root, ignore_errors=True)
            print(f"wrote {golden_path(case, lang)}")


if __name__ == "__main__":
    main()
