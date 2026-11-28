"""The GyldanDB release sources as a size list, for packing tests.

`tests/fixtures/gyldan-release-sizes.json` records, for each of the 402 files
of the GyldanDB release sources (25 repositories, snapshot of 28 November
2026), its group and its exact record size in each format, plus the part
counts the packer gives at the 512 KiB default and at 100 KiB.

Regenerate from an extracted snapshot with:

    python tests/gyldan_fixture.py EXTRACTED_DIR

The header sizes used here are today's extractor headers plus the set line,
the widest `aiar part` line and the descriptive budget, in the forms the design
gives. Steps 2.1 and 3.2 to 3.5 change the headers; re-record the counts then.
"""

import json
import sys
from pathlib import Path

FIXTURE = Path(__file__).parent / "fixtures" / "gyldan-release-sizes.json"
SEPARATOR = "++++++++++--------:00000000-0000-4000-8000-000000000000:"
SET_ID = "00000000-0000-4000-8000-000000000000"
LANGS = ("bash", "py", "nodejs", "powershell", "bare")
LIMITS = (524288, 102400)
OUTPUT_NAMES = {
    "bash": "gyldan-release-sources.aiar.sh.txt",
    "py": "gyldan-release-sources.aiar.py",
    "nodejs": "gyldan-release-sources.aiar.js",
    "powershell": "gyldan-release-sources.aiar.ps1",
    "bare": "gyldan-release-sources.aiar",
}
ROOT = Path("/gyldan")  # files are placed under this root, which never exists


def _comment(lang: str) -> str:
    return "// " if lang == "nodejs" else "# "


def _tail(lang: str) -> str:
    return " #" if lang == "bash" else ""


def set_header_size(lang: str, base_header: int, width: int, limit: int) -> int:
    widest = "9" * width
    set_line = f"{_comment(lang)}aiar-set: {SET_ID} part {widest} of {widest}{_tail(lang)}\n"
    part_line = (
        f"{_comment(lang)}aiar part {widest} of {widest} of {OUTPUT_NAMES[lang]}, "
        f"limit {limit} bytes{_tail(lang)}\n"
    )
    from aiar.packing import DESCRIPTION_BUDGET

    return base_header + len(set_line.encode()) + len(part_line.encode()) + DESCRIPTION_BUDGET


def base_header_size(lang: str, has_binary: bool, has_latin1: bool) -> int:
    from aiar import records

    variant = records.HeaderVariant(
        binary_supplement=(lang == "bash" and has_binary),
        latin1=(lang == "py" and has_latin1),
    )
    return len(records.render_header(lang, SEPARATOR, variant))


def load() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def plan(fixture: dict, lang: str, limit):
    """Plan the fixture's files for `lang` at `limit` with the real packer."""
    from aiar.grouping import Group
    from aiar.packing import plan_archive

    files = fixture["files"]
    sizes = {ROOT / f["path"]: f["record"][lang] for f in files}
    members = {}
    for f in files:
        members.setdefault(f["group"], []).append(ROOT / f["path"])
    groups = [Group(root=ROOT / g, name=g, files=tuple(sorted(p))) for g, p in sorted(members.items())]
    has_binary = any(f["binary"] for f in files)
    has_latin1 = any(f["latin1"] for f in files)
    base = base_header_size(lang, has_binary, has_latin1)
    single = base + sum(sizes.values())
    return plan_archive(groups, sizes, single, lambda w: set_header_size(lang, base, w, limit), limit)


def build(source: Path) -> dict:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
    from aiar import records

    source = source.resolve()
    paths = sorted(p for p in source.rglob("*") if p.is_file())
    files = []
    for p in paths:
        rel = p.relative_to(source).as_posix()
        binary = records.is_binary_file(p)
        data = p.read_bytes()
        try:
            data.decode("utf-8")
            latin1 = False
        except UnicodeDecodeError:
            latin1 = not binary
        files.append(
            {
                "path": rel,
                "group": rel.split("/", 1)[0],
                "bytes": len(data),
                "binary": binary,
                "latin1": latin1,
                "record": {lang: len(records.render_record(p, source, SEPARATOR, lang)) for lang in LANGS},
            }
        )
    fixture = {"source": "GyldanDB release sources, snapshot of 28 November 2026", "files": files}
    fixture["parts"] = {
        lang: {str(limit): _count(plan(fixture, lang, limit)) for limit in LIMITS} for lang in LANGS
    }
    return fixture


def _count(p) -> int:
    return 1 if p.single else len(p.parts)


def main():
    fixture = build(Path(sys.argv[1]))
    FIXTURE.write_text(json.dumps(fixture, indent=1) + "\n", encoding="utf-8")
    print(f"wrote {FIXTURE}: {len(fixture['files'])} files")
    print(json.dumps(fixture["parts"]))


if __name__ == "__main__":
    main()
