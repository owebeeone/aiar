"""The GyldanDB release sources as a size list, for packing tests.

`tests/fixtures/gyldan-release-sizes.json` records, for each of the 402 files
of the GyldanDB release sources (25 repositories, snapshot of 28 November
2026), its group and its exact record size in each format. For each format at
the 512 KiB default and at 100 KiB it also records what the packer gives: the
part count, the part header size, and each file's part number in fixture
order. The Rust tests (`rust/src/packing.rs`) check against the same values.

Regenerate from an extracted snapshot with:

    python tests/gyldan_fixture.py EXTRACTED_DIR

or re-record only the packing results, keeping the sizes, with:

    python tests/gyldan_fixture.py --refresh

The header sizes used here are today's extractor headers plus the set line,
the widest `aiar part` line and the descriptive budget, in the forms the design
gives. Steps 2.1 and 3.2 to 3.5 change the headers; re-record the counts then.
"""

import json
import os
import sys
from pathlib import Path, PurePosixPath, PureWindowsPath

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

# Windows orders paths without regard to case, as Python's Path does there and
# the Rust port copies, so mixed-case names can pack differently. Both
# orderings are recorded; `HOST_ORDER` is the one this platform's packer gives.
ORDERS = {"posix": PurePosixPath, "windows": PureWindowsPath}
HOST_ORDER = "windows" if os.name == "nt" else "posix"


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


def plan(fixture: dict, lang: str, limit, flavour=Path):
    """Plan the fixture's files for `lang` at `limit` with the real packer.

    `flavour` is the path class, which sets the path order: `Path` for this
    host's, or one of `ORDERS`.
    """
    from aiar.grouping import Group
    from aiar.packing import plan_archive

    root = flavour(ROOT.as_posix())
    files = fixture["files"]
    sizes = {root / f["path"]: f["record"][lang] for f in files}
    members = {}
    for f in files:
        members.setdefault(f["group"], []).append(root / f["path"])
    groups = [Group(root=root / g, name=g, files=tuple(sorted(p))) for g, p in sorted(members.items())]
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
    return record_plans(fixture)


def assignment(fixture: dict, p) -> list:
    """Each fixture file's part number, in fixture order (all 1 for a single file)."""
    part_of = {f.as_posix(): part.number for part in p.parts for f in part.files}
    return [part_of.get(f"{ROOT.as_posix()}/{f['path']}", 1) for f in fixture["files"]]


def record_plans(fixture: dict) -> dict:
    """Record the packer's results for every format and limit in `fixture`."""
    for key in ("parts", "header_size", "assignments"):
        fixture[key] = {}
    for lang in LANGS:
        for key in ("parts", "header_size", "assignments"):
            fixture[key][lang] = {}
        for limit in LIMITS:
            p = plan(fixture, lang, limit, ORDERS["posix"])
            fixture["parts"][lang][str(limit)] = 1 if p.single else len(p.parts)
            fixture["header_size"][lang][str(limit)] = p.parts[0].header_size if p.parts else None
            fixture["assignments"][lang][str(limit)] = {
                order: assignment(fixture, plan(fixture, lang, limit, flavour)) for order, flavour in ORDERS.items()
            }
    return fixture


def _dump(fixture: dict) -> str:
    # One file record per line keeps the fixture readable and its diffs small.
    lines = ["{"]
    lines.append(f' "source": {json.dumps(fixture["source"])},')
    lines.append(' "files": [')
    files = fixture["files"]
    for i, f in enumerate(files):
        lines.append("  " + json.dumps(f) + ("," if i + 1 < len(files) else ""))
    lines.append(" ],")
    keys = ("parts", "header_size", "assignments")
    for k, key in enumerate(keys):
        lines.append(f' {json.dumps(key)}: {{')
        langs = list(fixture[key])
        for j, lang in enumerate(langs):
            comma = "," if j + 1 < len(langs) else ""
            lines.append(f"  {json.dumps(lang)}: {json.dumps(fixture[key][lang])}{comma}")
        lines.append(" }" + ("," if k + 1 < len(keys) else ""))
    lines.append("}")
    return "\n".join(lines) + "\n"


def main():
    if sys.argv[1:] == ["--refresh"]:
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
        fixture = record_plans(load())
    else:
        fixture = build(Path(sys.argv[1]))
    FIXTURE.write_bytes(_dump(fixture).encode("utf-8"))
    print(f"wrote {FIXTURE}: {len(fixture['files'])} files")
    print(json.dumps(fixture["parts"]))


if __name__ == "__main__":
    main()
