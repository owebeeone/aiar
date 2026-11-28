# Implementation plan: size-limited archives

28 November 2026. Implements [SIZE_LIMIT_DESIGN.md](SIZE_LIMIT_DESIGN.md).
Written against aiar 0.2.0 (`cab0986`) plus the Rust port (`dd81e75`,
`9714cc7`), which at the time of writing exists only on the `main` branch of the
checkout on zt-magenta (`D:\projects\limbo\aiar`).

## Scope

- **Changes:** the `aiar` repository only:
  - Python: `src/aiar/` (`aiar_base.py` and the new modules below), `tests/`;
  - Rust: `rust/src/`, `rust/Cargo.toml` and `rust/Cargo.lock` (one new
    dependency, `cfg-if`, if a step needs platform-conditional code), and the
    regenerated `rust/src/templates/`;
  - `README.md`, `rust/README.md`, `RELEASE.md` notes, and these dev-docs.
- **Reference only:** Gearu (release tooling), the release workflows
  (`publish.yml`, `rust-release.yml`, `dist-workspace.toml`), and the
  GyldanDB workspace, whose release sources are the measurement case.
- **Not in scope:** making a release on either line. Phase 5 prepares both;
  tagging and publishing follow `RELEASE.md` and happen only when asked for.

## Before starting

- **Bring the branches together.** Upstream `main` is `cab0986`. Two commits
  sit on top of it in different checkouts, and both are unpushed:
  - the Rust port (`dd81e75`, `9714cc7`) on zt-magenta;
  - this design and plan (`f55c94e`) on the Mac.

  They touch different files (`dev-docs/` against everything else), so they
  merge without conflict. Push the Rust port, then rebase `f55c94e` onto it.
  Step 1.1 starts from that combined `main`.
- **Python is the reference; Rust follows.** The Rust CLI promises the same
  options and byte-identical archives (apart from random identifiers), and
  `tests/rust_parity_test.py` enforces it. Each Python step defines behaviour.
  Its Rust counterpart (an `R` step) matches it, and the parity test is
  extended to cover it.
- **Templates are generated.** `rust/src/templates/*.txt` is produced from the
  Python templates by `rust/tools/gen_templates.py`. Any step that changes a
  Python extractor template runs the generator and commits the regenerated files
  in the same commit, or the parity test fails.
- **Language floors.** Python code must run on 3.9 (no `match`, no runtime
  `X | Y` unions). Rust code must build on the declared `rust-version`, 1.74.
- **Platform-conditional Rust** in new or changed code uses `cfg_if::cfg_if!`
  blocks or platform modules, never `#[cfg(...)]` on an individual item or
  import (standing rule; see "Findings outside scope" for the existing uses).
- **Gate environment.** The roundtrip tests skip an extractor whose
  interpreter (`bash`, `node`, `pwsh`) is missing, and the parity test needs a
  built `rust/target/release/aiar` (or `$AIAR_RUST_BIN`). Each phase's gate is
  the full suite run locally with **all three interpreters installed and the
  Rust CLI built**, so that nothing is skipped, plus `cargo test`. It runs on
  macOS and on Windows (zt-magenta), since part names, directory renames and
  path handling differ.

## Structure

Python's `aiar_base.py` is one 1,360-line module. New code goes in new modules
so that steps touch separate files and can be worked on in parallel. The Rust
port already uses one module per concern, and gains the same new modules:

| Concern | Python | Rust | First step |
|---|---|---|---|
| Size parsing | `aiar/sizes.py` | `rust/src/sizes.rs` | 1.1 / R1.1 |
| Record and header rendering to bytes | `aiar/records.py` | `archive.rs` (existing) | 1.2 / R1.2 |
| Groups and units | `aiar/grouping.py` | `rust/src/grouping.rs` | 1.3 / R1.2 |
| Packer and `Plan` | `aiar/packing.py` | `rust/src/packing.rs` | 1.4 / R1.2 |
| Part and directory names | `aiar/naming.py` | `rust/src/naming.rs` | 1.5 / R1.1 |
| Set lines, discovery, checking | `aiar/sets.py` | `rust/src/sets.rs` | 2.1 / R2.1 |
| Writing a set, replacing output | `aiar/output.py` | `rust/src/output.rs` | 2.2 / R2.2 |

The self-extractor templates stay in `aiar_base.py`; the Rust copies are
regenerated from them.

Fixtures used by both implementations (the GyldanDB size list, naming cases)
live in `tests/fixtures/` as JSON. Python tests and Rust tests read the same
files, so the two cannot drift on expected values.

LOC figures below are estimates of new and changed lines, tests included.

## Phase 1: planning library

Milestone: given files and a limit, both implementations compute the same
parts, contents and names, with nothing written. No user-visible change.

Steps 1.1, 1.3 and 1.5 depend on nothing and can run in parallel. Step 1.4
needs 1.2's size interface and 1.3's units, but can start against stub sizes.
R1.1 needs 1.1 and 1.5; R1.2 needs 1.2 to 1.4.

### Step 1.1: size parsing (~80 LOC)

`parse_size(text) -> Optional[int]`: byte counts, `k`/`Ki`/`KiB`, `M`/`Mi`/`MiB`,
`KB`, `MB`, case-insensitive; `0` and `unlimited` return `None` (no limit);
anything else raises `ValueError` with the accepted forms. Unit tests, with the
cases in `tests/fixtures/sizes.json`.

### Step 1.2: render records and headers to bytes (~250 LOC)

Split `_write_aiar_data_section` into `render_record(path, base_dir, lang,
binary_all) -> bytes` and a writer that emits rendered records. Add
`render_header(lang, has_binary, header_lines) -> bytes`, where `header_lines`
are the part header comment lines (empty for today's archives).

The existing `create_aiar_*` functions are rebuilt on these with no change in
output. Gate: for each of the five languages, with and without binary files,
output is byte-identical to 0.2.0's for the same separator (inject the separator
in the test); `gen_templates.py` produces unchanged templates.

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
(39 parts at 100 KiB) reproduced from the recorded size list in
`tests/fixtures/gyldan-release-sizes.json`.

### Step 1.5: naming (~120 LOC)

`part_name(output, n, total)` and `parts_directory(output)` per the design's
naming table, plus the `.new-<id>` and `.old-<id>` staging names. Table-driven
tests from `tests/fixtures/naming.json` covering every row, and a check that
`_detect_lang_from_extension` returns the right language for every generated
name.

### Step R1.1: Rust size parsing and naming (~220 LOC)

`sizes.rs` and `naming.rs`, matching 1.1 and 1.5. The Rust language detection
must agree with Python's for every generated name. Tests read the same
fixtures.

### Step R1.2: Rust rendering sizes, grouping and packing (~400 LOC)

Expose exact record and header byte lengths from `archive.rs` with no change
to its output. Add `grouping.rs` (using `collect::find_git_root`) and
`packing.rs`, matching 1.2 to 1.4. Tests: the GyldanDB fixture packs to the
same 39 parts with the same contents as Python's.

## Phase 2: writing sets

Milestone: `aiar create`, in both implementations, writes size-limited sets
with set lines, into a parts directory, replacing earlier output safely. The
two produce identical sets. Each part extracts on its own with today's
extractors (each part is a valid archive). Whole-set extraction comes in
Phase 3. Over-limit files work with `--oversize alone` or `error`.

Steps 2.1 and 2.2 can run in parallel. Step 2.3 needs both. Each R step needs
its Python step.

### Step 2.1: set line and part header (~170 LOC)

`aiar/sets.py`: `set_line(set_id, n, total, comment)`, `parse_set_line(text)`
(matches anywhere in the first 20 lines, any comment marker), and the "complete"
and "partial" description lines from a `Plan`. Each template in `aiar_base.py`
gains a slot at line 2 for these lines; regenerate the Rust templates. A
single-part archive has no set line, so it stays identical to 0.2.0 output
(re-run the Step 1.2 gate).

### Step 2.2: output and replacement (~300 LOC)

`aiar/output.py`: write a `Plan` into a fresh `.new-<id>` directory, then swap
it in as the design's "Replacing earlier output for the same `-o`" specifies.
This covers:

- the safety checks (no file without a set line, no subdirectory, non-aiar
  file at `-o`);
- removing an old parts directory when the new output is a single file;
- reporting and cleaning leftover `.new-` and `.old-` directories.

Tests for every case in the design's test list under that heading, including a
failure injected while writing, which must leave the old output unchanged. Run
them on Windows too, where a directory cannot be renamed while a file in it is
open.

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

### Step R2.1: Rust set lines and part headers (~150 LOC)

`sets.rs` (set line writing and parsing) and the header slot in
`archive.rs`, using the regenerated templates. Extend the parity test so that
it normalises set identifiers as it does separators.

### Step R2.2: Rust output and replacement (~300 LOC)

`output.rs`, matching 2.2, including the safety checks and staging swap.
Windows-specific handling, if any, goes in a `cfg_if!` block or a platform
module. Rust tests for the same cases.

### Step R2.3: Rust command line and set parity (~200 LOC)

The same options in `main.rs`, with the same help text, messages and exit
statuses. Extend `tests/rust_parity_test.py` to create sets with both CLIs on
the same trees and compare every part, the directory name and the replacement
behaviour.

## Phase 3: whole-set extraction

Milestone: running any part, with any of the five self-extractors or either
CLI's `aiar extract`, finds the other parts, reports missing or conflicting
ones before writing, and extracts the set in order. `--this-part` and
`--partial` work everywhere.

Step 3.1 comes first because its fixtures serve all the others. After it,
steps 3.2 to 3.5 and R3.1 are independent: each touches one extractor and its
tests, and they can run in parallel. Steps 3.2 to 3.5 each regenerate the Rust
templates, so they commit those files one after another, not at the same time.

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
  messages. Its rows are the five self-extractors, Python `aiar extract` and
  Rust `aiar extract`. In this step only the Python `aiar extract` row is
  enabled.

### Step 3.2: bash extractor (~250 LOC)

- Argument handling (`--this-part`, `--partial`) and discovery by scanning the
  directory of `$0` with `head -n 20` and a pattern match on the set line.
  Missing and conflicting reports and exit statuses match 3.1's messages.
  Duplicates are compared with `cmp`.
- Extraction in part order by running the existing data loop over each part
  file.
- Every added line keeps the ` #` ending the template uses to guard against CRLF.

Regenerate the Rust templates. Enable the bash row of the conformance suite.

### Step 3.3: Python self-extractor (~200 LOC)

As 3.2, using `__file__`. Regenerate the Rust templates. Enable its row.

### Step 3.4: Node.js self-extractor (~200 LOC)

As 3.2, using `__filename`, with `//` set lines. Regenerate the Rust
templates. Enable its row.

### Step 3.5: PowerShell self-extractor (~200 LOC)

As 3.2, using `$PSCommandPath`. Regenerate the Rust templates. Enable its row.

### Step R3.1: Rust `aiar extract` (~300 LOC)

Set discovery and checking in `sets.rs`, and whole-set extraction,
`--this-part`, `--partial` and `-t` in `extract.rs` and `main.rs`, matching 3.1.
Enable the Rust row of the conformance suite.

## Phase 4: files larger than the limit

Milestone: `--oversize split` works in both CLIs and becomes the default. A
file of any size is carried in chunks over consecutive parts and rebuilt
exactly by every extractor.

Step 4.1 comes first, and R4.1 follows it. Steps 4.2 to 4.6 and R4.2 each touch
one extractor and are independent. Steps 4.3 to 4.6 regenerate the Rust
templates, so they commit those files one after another.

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

Bash (4.3), Python (4.4), Node.js (4.5) and PowerShell (4.6), each regenerating
the Rust templates and enabling its row for the chunked fixtures.

### Step R4.1: Rust chunk writing and packing (~250 LOC)

Matching 4.1, with `--oversize split` the default. Extend the parity test to a
set with a chunked text file and a chunked binary file.

### Step R4.2: `a:` in Rust `aiar extract` (~120 LOC)

Matching 4.2. Enable the Rust row for the chunked fixtures.

## Phase 5: documentation and release preparation

Milestone: the feature is documented and both release lines are ready for a
minor release when one is asked for.

### Step 5.1: documentation (~220 lines of text)

`README.md`:

- the size limit and its 100 KiB default, and `--max-size unlimited`;
- part names and the parts directory;
- whole-set extraction, `--this-part`, `--partial` and missing-part reports;
- replacement of earlier output;
- `--oversize`;
- a note for language models in the archive header text, saying an archive may
  be one part of several and how to tell from the set line.

`rust/README.md`: that the Rust CLI supports the same options. Update both
CLIs' `create --help` and the extractor usage text to match.

### Step 5.2: release preparation (small)

- Release notes stating the change of default for both lines: archives over
  100 KiB now come out as a set, and standard output needs
  `--max-size unlimited` for them.
- Python package 0.3.0 and Rust CLI 0.2.0 (both minor). Check with
  `gearu plan --bump minor` and
  `gearu plan --config rust/gearu.toml --bump minor`, which are read-only.
- No tag, GitHub Release or publication without an explicit request.

## Gates

| After | Gate |
|---|---|
| Each step | Its own tests, the existing suite and `cargo test` pass. |
| Phase 1 | Step 1.2's byte-identity check on all five languages; templates regenerate unchanged; both implementations pack the GyldanDB fixture into the same 39 parts. |
| Phase 2 | A real multi-part set of the GyldanDB release sources, made by each CLI, is identical apart from identifiers, and each part extracts on its own. |
| Phase 3 | The conformance suite passes on all seven rows, on macOS and on Windows; running any single GyldanDB part rebuilds the full tree. |
| Phase 4 | The GyldanDB set at 100 KiB, with `database.h` chunked, rebuilds byte-identically from any part, with each extractor. |
| Phase 5 | Both `gearu plan --bump minor` checks report no problems. |

## Parallel work

| Can run together | Touches |
|---|---|
| 1.1, 1.3, 1.5 | `sizes.py`, `grouping.py`, `naming.py` |
| 1.2 with any of those | `records.py`, writer in `aiar_base.py` |
| R1.1 with 1.2 to 1.4 | `sizes.rs`, `naming.rs` |
| 2.1, 2.2 | `sets.py` and templates, `output.py` |
| R2.2 with 2.3 | `output.rs` |
| 3.2, 3.3, 3.4, 3.5, R3.1 | one extractor each (template regeneration committed in turn) |
| 4.2 to 4.6, R4.1, R4.2 | one extractor each, or the Rust writer |

Rust steps can lag their Python steps by a phase if needed, but a phase is not
complete, and no release is prepared, until its Rust steps and parity tests
pass.

Phase 4 does not depend on Phase 3 beyond the conformance suite from 3.1. If
3.1 is done, Step 4.1 can start alongside 3.2 to 3.5. The template steps of the
two phases touch the same templates and should not run at the same time for
the same extractor.

## Estimated size

About 5,700 lines across 29 steps: roughly 3,500 Python, 1,940 Rust and 220 of
documentation. The largest single step is R1.2 (~400 lines).

## Findings outside scope

- **Per-item `#[cfg]` in the Rust port.** `rust/src/main.rs` (lines 228 and
  234, `make_executable`) and `rust/src/paths.rs` (lines 115, 121, 126 and 132)
  put `#[cfg(unix)]` and `#[cfg(not(unix))]` directly on individual functions.
  The standing rule asks for `cfg_if!` blocks or platform modules, so that a
  condition cannot silently attach to the next item when an edit removes one.
  Impact: a latent risk of exactly that failure on edits; no current defect.
  Suggested change: move each pair into a `cfg_if!` block or a `platform`
  module. It does not block this plan. Steps that touch these functions should
  apply the rule to them; the rest needs separate authorisation.
