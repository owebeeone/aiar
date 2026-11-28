# Implementation plan: size-limited archives

28 November 2026. Implements [SIZE_LIMIT_DESIGN.md](SIZE_LIMIT_DESIGN.md).
Written against aiar 0.2.0 (upstream `main`, `cab0986`).

## Scope

- **Changes:** the `aiar` repository only: `src/aiar/` (`aiar_base.py` and any
  new modules it is split into), `tests/`, `README.md`, and these dev-docs.
- **Reference only:** Gearu (release tooling) and the GyldanDB workspace, whose
  release sources are the measurement case.
- **Not in scope:** making a release. Phase 5 prepares one; tagging and
  publishing follow `RELEASE.md` and happen only when asked for.

## Before starting

- Start from upstream `main`. The implementation is Python only: there is no
  Rust implementation of aiar in this repository, among the owner's GitHub
  repositories, or on this machine (checked 28 November 2026). If one exists
  elsewhere, it needs its own plan for the same format changes (set line,
  `a:` records, set discovery).
- `aiar` supports Python 3.9. New code must not use syntax newer than 3.9
  (no `match`, no `X | Y` type unions at runtime).
- The repository has no CI test workflow; `publish.yml` only builds and
  uploads. The roundtrip tests skip an extractor whose interpreter
  (`bash`, `node`, `pwsh`) is missing. Each phase's gate is the full test suite
  run locally with **all three interpreters installed**, so that no extractor
  test is skipped.

## Structure

`aiar_base.py` is one 1,360-line module that holds the five extractor templates,
the writer and the CLI. New code goes in new modules so that steps touch
separate files and can be worked on in parallel:

| Module | Holds | Created in |
|---|---|---|
| `aiar/sizes.py` | `parse_size` | 1.1 |
| `aiar/records.py` | record and header rendering to bytes | 1.2 |
| `aiar/grouping.py` | groups and units | 1.3 |
| `aiar/packing.py` | the packer and the `Plan` it returns | 1.4 |
| `aiar/naming.py` | part names and the parts directory name | 1.5 |
| `aiar/sets.py` | set lines, set discovery and checking (shared by creation and `aiar extract`) | 2.1 |
| `aiar/output.py` | writing a set and replacing earlier output | 2.2 |

The extractor templates stay in `aiar_base.py`. Phase 3 changes each template in
its own step.

LOC figures below are estimates of new and changed lines, tests included.

## Phase 1: planning library

Milestone: given files and a limit, aiar can compute the exact set of parts,
their contents and their names, with nothing written. No user-visible change.

Steps 1.1, 1.3 and 1.5 depend on nothing and can run in parallel. Step 1.4
needs 1.2's size interface and 1.3's units, but can start against stub sizes.

### Step 1.1: size parsing (~80 LOC)

`parse_size(text) -> Optional[int]`: byte counts, `k`/`Ki`/`KiB`, `M`/`Mi`/`MiB`,
`KB`, `MB`, case-insensitive; `0` and `unlimited` return `None` (no limit);
anything else raises `ValueError` with the accepted forms. Unit tests.

### Step 1.2: render records and headers to bytes (~250 LOC)

Split `_write_aiar_data_section` into `render_record(path, base_dir, lang,
binary_all) -> bytes` and a writer that emits rendered records. Add
`render_header(lang, has_binary, header_lines) -> bytes`, where `header_lines`
are the part header comment lines (empty for today's archives).

The existing `create_aiar_*` functions are rebuilt on these with no change in
output. Gate: for each of the five languages, with and without binary files,
output is byte-identical to 0.2.0's for the same separator (inject the separator
in the test).

### Step 1.3: grouping (~150 LOC)

`group_files(files, operands) -> list[Group]`: each file's innermost Git
working tree (using `find_git_root`), otherwise the command-line path that
selected it. Tests with nested repositories (a root repository with member
repositories inside it), files outside any repository, and two operands.

### Step 1.4: units and packer (~300 LOC)

- `make_units(group, sizes, capacity)`: a group that fits is one unit;
  otherwise split by directory level, recursively, down to single files.
- `pack(units, header_size, limit, oversize) -> Plan`: first fit in sorted
  path order. A part's header size depends on whether the part holds a binary
  file. Fail with the smallest workable limit when the limit is below header
  plus smallest record.
- In this step a file larger than the limit follows `--oversize alone` or
  `error`. `split` arrives in Phase 4. Until then `pack` rejects it with a
  clear "not yet supported" error.
- `Plan` records, for each part, its units, size, and which groups are complete
  or partial in it, with the other parts each partial group is in.

Tests: no part over the limit; a group that fits is never split; split groups
break only at directories; deterministic output; the GyldanDB measurement
(39 parts at 100 KiB) reproduced from a recorded size list kept as a fixture.

### Step 1.5: naming (~120 LOC)

`part_name(output, n, total)` and `parts_directory(output)` per the design's
naming table, plus the `.new-<id>` and `.old-<id>` staging names. Table-driven
tests covering every row, and a check that `_detect_lang_from_extension`
returns the right language for every generated name.

## Phase 2: writing sets

Milestone: `aiar create` writes size-limited sets with set lines, into a parts
directory, replacing earlier output safely. Parts extract one at a time with
today's extractors (each part is a valid archive). Whole-set extraction comes
in Phase 3. Over-limit files work with `--oversize alone` or `error`.

Steps 2.1 and 2.2 can run in parallel. Step 2.3 needs both.

### Step 2.1: set line and part header (~150 LOC)

`aiar/sets.py`: `set_line(set_id, n, total, comment)`, `parse_set_line(text)`
(matches anywhere in the first 20 lines, any comment marker), and the "complete"
and "partial" description lines from a `Plan`. Each template in `aiar_base.py`
gains a slot at line 2 for these lines. A single-part archive has no set line,
so it stays identical to 0.2.0 output (re-run the Step 1.2 gate).

### Step 2.2: output and replacement (~300 LOC)

`aiar/output.py`: write a `Plan` into a fresh `.new-<id>` directory, then swap
it in as the design's "Replacing earlier output for the same `-o`" specifies.
This covers:

- the safety checks (no file without a set line, no subdirectory, non-aiar
  file at `-o`);
- removing an old parts directory when the new output is a single file;
- reporting and cleaning leftover `.new-` and `.old-` directories.

Tests for every case in the design's test list under that heading, including a
failure injected while writing, which must leave the old output unchanged.

### Step 2.3: command line (~200 LOC)

- `--max-size` (default 100 KiB) and `--oversize {alone,error}`. `split` is
  listed in help as coming in a later version only if Phase 4 is not in the
  same release.
- The standard output rule, with an error message that names
  `--max-size unlimited`.
- Wire `create` to plan with Phase 1 and write with Step 2.2.
- The `-v` summary, one line per part.

CLI tests for these, and an updated test for any existing test that made an
archive over 100 KiB (it now needs `--max-size unlimited` or expects a set).

## Phase 3: whole-set extraction

Milestone: running any part, with any of the five extractors, finds the other
parts, reports missing or conflicting ones before writing, and extracts the
set in order. `--this-part` and `--partial` work everywhere.

Step 3.1 comes first because its fixtures serve all the others. After it,
steps 3.2 to 3.5 are independent: each touches one template and its tests, and
they can run in parallel.

### Step 3.1: `aiar extract` and the shared conformance tests (~350 LOC)

- `aiar/sets.py`: `discover(part_path) -> SetReport` (scan the part's
  directory, read first 20 lines, group by set identifier, find missing,
  duplicate and foreign parts). Duplicate parts are compared by content.
- `aiar extract`: whole-set extraction in order, `--this-part`, `--partial`
  (status 2), `-t` reporting.
- `tests/set_extract_test.py`: a conformance suite parameterised by extractor.
  It builds fixture sets (complete, missing part, renamed part, identical and
  differing duplicates, another set beside it, extraction from another
  working directory) and checks each extractor's result tree, exit status and
  messages. In this step only the `aiar extract` row is enabled.

### Step 3.2: bash extractor (~250 LOC)

- Argument handling (`--this-part`, `--partial`) and discovery by scanning the
  directory of `$0` with `head -n 20` and a pattern match on the set line.
  Missing and conflicting reports and exit statuses match 3.1's messages.
  Duplicates are compared with `cmp`.
- Extraction in part order by running the existing data loop over each part
  file.
- Every added line keeps the ` #` ending the template uses to guard against CRLF.

Enable the bash row of the conformance suite.

### Step 3.3: Python self-extractor (~200 LOC)

As 3.2, using `__file__`. Enable its row.

### Step 3.4: Node.js self-extractor (~200 LOC)

As 3.2, using `__filename`, with `//` set lines. Enable its row.

### Step 3.5: PowerShell self-extractor (~200 LOC)

As 3.2, using `$PSCommandPath`. Enable its row.

## Phase 4: files larger than the limit

Milestone: `--oversize split` works and becomes the default. A file of any
size is carried in chunks over consecutive parts and rebuilt exactly.

Step 4.1 comes first. Steps 4.2 to 4.6 each touch one extractor and are
independent; 4.2 to 4.5 could be done as one step if one person does them.

### Step 4.1: chunk writing and packing (~250 LOC)

- `aiar/records.py`: chunking at line-feed boundaries for text, falling back to
  binary when one line is too long for a part; binary chunks on multiples of
  3 bytes; `a:OFFSET:path` records.
- `aiar/packing.py`: reserve consecutive parts for a chunked file, and record
  chunked files in `Plan` and in the part header's partial lines.
- `--oversize split` enabled and made the default.

Tests: the chunks of a text file and of a binary file concatenate to the
original bytes; no part over the limit.

### Step 4.2: `a:` in `aiar extract` (~120 LOC)

Offset check, and skipping a file's `a:` chunks when its first chunk was
skipped because the file existed. Add chunked fixtures to the conformance
suite: in-order rebuild, a skipped or repeated part failing the offset check,
`--this-part` on a middle part, and a re-run after full extraction changing
nothing.

### Steps 4.3 to 4.6: `a:` in each self-extractor (~100 LOC each)

Bash (4.3), Python (4.4), Node.js (4.5) and PowerShell (4.6), each enabling its
row for the chunked fixtures.

## Phase 5: documentation and release preparation

Milestone: the feature is documented and the repository is ready for a minor
release when one is asked for.

### Step 5.1: documentation (~200 lines of text)

`README.md`:

- the size limit and its 100 KiB default, and `--max-size unlimited`;
- part names and the parts directory;
- whole-set extraction, `--this-part`, `--partial` and missing-part reports;
- replacement of earlier output;
- `--oversize`;
- a note for language models in the archive header text, saying an archive may
  be one part of several and how to tell from the set line.

Update `create --help` and the extractor usage text to match.

### Step 5.2: release preparation (small)

- Release notes stating the change of default: archives over 100 KiB now come
  out as a set, and standard output needs `--max-size unlimited` for them.
- Version 0.3.0 (minor). Check with `gearu plan --bump minor`, which is
  read-only.
- No tag, GitHub Release or publication without an explicit request.

## Gates

| After | Gate |
|---|---|
| Each step | Its own tests and the existing suite pass. |
| Phase 1 | Step 1.2's byte-identity check on all five languages; GyldanDB size fixture packs to 39 parts at 100 KiB. |
| Phase 2 | A real multi-part set of the GyldanDB release sources is created, and each part extracts on its own with that part's extractor. |
| Phase 3 | The conformance suite passes on all five rows with `bash`, `node` and `pwsh` installed; running any single GyldanDB part rebuilds the full tree. |
| Phase 4 | The GyldanDB set at 100 KiB, with `database.h` chunked, rebuilds byte-identically from any part, with each extractor. |
| Phase 5 | `gearu plan --bump minor` reports no problems. |

## Parallel work

| Can run together | Touches |
|---|---|
| 1.1, 1.3, 1.5 | `sizes.py`, `grouping.py`, `naming.py` |
| 1.2 with any of those | `records.py`, writer in `aiar_base.py` |
| 2.1, 2.2 | `sets.py` and templates, `output.py` |
| 3.2, 3.3, 3.4, 3.5 | one extractor template each |
| 4.2 to 4.6 | one extractor each |

Phase 4 does not depend on Phase 3 beyond the conformance suite from 3.1. If
3.1 is done, Step 4.1 can start alongside 3.2 to 3.5. The template steps of the
two phases then touch the same templates and should not run at the same time
for the same extractor.

## Estimated size

About 3,500 lines across 21 steps. The largest single step is 3.1 (~350 lines).
