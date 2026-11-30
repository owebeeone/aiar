# Implementation plan: size-limited archives

28 November 2026, aligned on 29 November 2026 with the accepted design.
Implements [SIZE_LIMIT_DESIGN.md](SIZE_LIMIT_DESIGN.md), accepted at `d5f25cb`
and revised on 29 November 2026 for the three P3 findings of
[SIZE_LIMIT_DESIGN-ReviewConsistency-3.md](SIZE_LIMIT_DESIGN-ReviewConsistency-3.md).
Written against aiar 0.2.0 (`cab0986`) plus the Rust port (`dd81e75`,
`9714cc7`) on `main`.

Where this plan and the design differ, the design controls. Section names in
quotation marks below are the design's.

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
- **Not in scope:** making a release on either line. Phase 4 prepares both;
  tagging and publishing follow `RELEASE.md` and happen only when asked for.
  Also not in scope: everything under the design's "Not covered", including
  the extractors' pre-existing path checks and a lock against concurrent runs.

## Open decisions

Decided 29 November 2026: Node.js supports multi-part extraction (Step 3.4).

Decided 30 November 2026: the Rust CLI goes from 0.1.0 to 0.3.0, the same
number as the Python package (Step 4.2). No decisions are open.

Choices the design made that the operator has not stated directly, and may
still change before the step that implements them: the binary-only size
grammar (Step 1.1), `--partial` exiting 3 when parts are missing (Step 3.1),
and self-extractors rejecting unknown arguments (Steps 3.2 to 3.5).

## Before starting

- **Start from `main`.** It holds the Rust port and this design and plan.
  Step 1.1 starts from it.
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
  `X | Y` unions). Rust code must build on the declared `rust-version`, 1.74. The bash
  extractor must run on bash 3.2 (see the design's "Bash 3.2").
- **Platform-conditional Rust** in new or changed code uses `cfg_if::cfg_if!`
  blocks or platform modules, never `#[cfg(...)]` on an individual item or
  import (standing rule; see "Findings outside scope" for the existing uses).
- **Gate environment.** The roundtrip tests skip an extractor whose
  interpreter (`bash`, `node`, `pwsh`) is missing, and the parity test needs a
  built `rust/target/release/aiar` (or `$AIAR_RUST_BIN`). Each phase's gate is
  the full suite run locally with **all three interpreters installed and the
  Rust CLI built**, so that nothing is skipped, plus `cargo test`.
- **Hosts** (decided 28 November 2026). Development happens mainly on
  **zt-dabeest**. Gates run on whichever hosts cover the platforms a step
  touches, since part names, directory renames, path handling and tool
  variants differ:

  | Host | Covers |
  |---|---|
  | zt-dabeest (main development) | Windows 11 (PowerShell) and Linux x86-64 under WSL |
  | MacBook | macOS on ARM: POSIX with BSD tools, `/bin/bash` 3.2 |
  | zt-rpi | Linux on ARM; work only on its XFS or Btrfs volume, never the root file system |
  | zt-magenta | a second Windows host, with Git Bash |

  A phase gate needs at least zt-dabeest (both Windows and WSL) and the
  MacBook. Add zt-rpi for anything touching paths, file systems or the Rust
  build.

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
| Part, directory and staging names | `aiar/naming.py` | `rust/src/naming.rs` | 1.5 / R1.1 |
| Set lines, header lines, recognition, discovery | `aiar/sets.py` | `rust/src/sets.rs` | 2.1 / R2.1 |
| Classifying earlier output, recovery | `aiar/output.py` | `rust/src/output.rs` | 2.2 / R2.2 |
| Writing and swapping output | `aiar/output.py` | `rust/src/output.rs` | 2.3 / R2.3 |

The self-extractor templates stay in `aiar_base.py`; the Rust copies are
regenerated from them.

Fixtures used by both implementations (the GyldanDB size list, naming cases,
size strings, header-name encodings) live in `tests/fixtures/` as JSON. Python
tests and Rust tests read the same files, so the two cannot drift on expected
values.

LOC figures below are estimates of new and changed lines, tests included.

## Phase 1: planning library

Milestone: given files and a limit, both implementations compute the same
parts, contents and names, with nothing written. No user-visible change.

Steps 1.1, 1.3 and 1.5 depend on nothing and can run in parallel. Step 1.4
needs 1.2's size interface and 1.3's units, but can start against stub sizes.
R1.1 needs 1.1 and 1.5; R1.2 needs 1.2 to 1.4.

### Step 1.1: size parsing (~80 LOC)

`parse_size(text) -> Optional[int]`, per the design's "Command line": a whole
number, optionally followed by a binary unit, case-insensitive: `B`, `K`,
`KiB`, `M`, `MiB`, `G`, `GiB`. Any value equal to zero (`0`, `0k`) and
`unlimited` return `None` (no limit). Decimal units (`KB`, `MB`), fractions,
negative numbers and anything else raise `ValueError` with a message naming the
accepted forms; the CLI turns that into status 2. Unit tests, with the cases in
`tests/fixtures/sizes.json`.

### Step 1.2: render records and headers to bytes (~250 LOC)

Split `_write_aiar_data_section` into `render_record(path, base_dir, lang,
binary_all) -> bytes` and a writer that emits rendered records. Add
`render_header(lang, variant, header_lines) -> bytes`, where `variant` is the
header variant (bash with or without the binary supplement, Python with or
without the latin-1 coding line) and `header_lines` are the part header lines
(empty for a single archive).

The existing `create_aiar_*` functions are rebuilt on these with no change in
output. This is a refactor: the 0.3 templates arrive in Steps 2.1 and 3.2 to
3.5. Gate: for each of the five languages, with and without binary files,
output is byte-identical to 0.2.0's for the same separator (inject the separator
in the test); `gen_templates.py` produces unchanged templates.

### Step 1.3: grouping (~150 LOC)

`group_files(files, operands) -> list[Group]`, per the design's "Grouping":
each file's innermost Git working tree (using `find_git_root`), otherwise the
command-line path that selected it. Tests with nested repositories (a root
repository with member repositories inside it), files outside any repository,
and two operands.

### Step 1.4: units and packer (~300 LOC)

Per the design's "Packing":

- `fits_single(records, variant, limit)`: step 0. The single-file size is the
  header variant with no set line and no descriptive lines, plus every record.
- `set_header_size(variant, unit_count, lang)`: the header variant, the set
  line, the `aiar part` line with the widest part number possible for
  `unit_count`, and the 1024-byte descriptive budget. The same for every part.
- `choose_variant(records, lang)`: once per set, from all its records.
- `make_units(group, sizes, capacity)`: a group that fits is one unit;
  otherwise split by directory level, recursively, down to single files.
- `pack(units, header_size, limit) -> Plan`: first fit in sorted path order.
  A file larger than the limit is a unit of its own that opens a new part and
  shares it with nothing; `Plan` marks that part as over the limit. Nothing is
  rejected for size, including a limit below header plus smallest record.
- A `Plan` with one part (step 4: only a lone over-limit file) is reported as a
  single file, so callers never write a one-part set.
- `Plan` records, for each part, its units, size, over-limit file if any, and
  which groups are complete or partial in it, with the other parts each partial
  group is in.

Tests: a tree a few bytes under the limit as a single file is one file, a few
bytes over is a set; no part over the limit except single-file over-limit
parts, at a limit that each part's units fill exactly with partial groups
present; an over-limit file alone in its part; one over-limit input file gives
a single-file `Plan`; a group that fits is never split; split groups break
only at directories; files outside any repository group by operand;
deterministic output; the variant is set-wide. The GyldanDB release sources
are packed from the recorded size list in
`tests/fixtures/gyldan-release-sizes.json`, at the default and at 100 KiB
(where `database.h` and `native_open.h`, which is under 100 KiB alone but
not with the part header, each get an over-limit part). The design's figures
were measured with an earlier header and with chunking, so this step
re-measures them with the final header sizes and records the part counts in
the fixture; later gates use those recorded counts.

### Step 1.5: naming (~150 LOC)

Per the design's "Part names" and "A directory for a set":

- `part_name(output, n, total)`: the three-rule table, including `.txt` after a
  language suffix and a final `.txt` alone, with NN padded to the width of MM.
- `parts_directory(output)`: the whole `-o` basename plus `.parts`.
- `staging_names(path, set_id)`: `.new-<id>` and `.old-<id>`, and
  `is_staging_leftover(name, base)`, which matches only an exact canonical
  lower-case UUID suffix (`D.old-keep` does not match).

Table-driven tests from `tests/fixtures/naming.json` covering every row of the
design's table, and a check that `_detect_lang_from_extension` gives every
generated name the same result it gives `-o`.

### Step R1.1: Rust size parsing and naming (~220 LOC)

`sizes.rs` and `naming.rs`, matching 1.1 and 1.5. The Rust language detection
must agree with Python's for every generated name. Tests read the same
fixtures.

### Step R1.2: Rust rendering sizes, grouping and packing (~400 LOC)

Expose exact record and header byte lengths from `archive.rs` with no change
to its output. Add `grouping.rs` (using `collect::find_git_root`) and
`packing.rs`, matching 1.2 to 1.4. Tests: the GyldanDB fixture packs to the
same parts, at the default and at 100 KiB, with the same contents as
Python's. The fixture records each file's part number in both POSIX and
Windows path order: Windows orders paths without regard to case, in both
implementations, so mixed-case names can pack differently there (7 files in
the bare format at 100 KiB). Each platform checks its own order.

## Phase 2: writing sets

Milestone: `aiar create`, in both implementations, writes size-limited sets
with set lines and part headers, into a parts directory, replacing earlier
output safely, and never archiving its own earlier output. The two produce
identical sets. Each part extracts on its own with 0.2's extractor code (each
part is a valid archive); whole-set extraction comes in Phase 3. A file over
the limit is written whole in a part of its own, with a warning.

Step 2.1 and 2.2 can run in parallel. Step 2.3 needs 2.2; Step 2.4 needs 2.1
and 2.3. Each R step needs its Python step.

### Step 2.1: set line, recognition and part header (~300 LOC)

`aiar/sets.py`, per the design's "Part header":

- `set_line(set_id, n, total, lang)`: the exact per-format form (bash with the
  closing ` #`; Python, PowerShell and bare `# `; Node.js `// `).
- `read_set_line(first_bytes, lang, decode_utf16)`: recognition at line 2 only.
  Ignore a UTF-8 BOM on line 1, remove one trailing CR from line 2, and decode
  UTF-16 first when `decode_utf16` is set (`aiar extract`). Returns a set line,
  "none" (a single archive), or "malformed" (the prefix without an exact
  match). Each caller decides what "malformed" means, as the design states.
- `encode_header_name(raw_bytes)`: the byte-level `%XX` rule (bytes below 0x20,
  0x7F, `%`, bytes of 0x80 or above outside valid UTF-8, and the UTF-8
  sequences of U+0085, U+2028, U+2029), upper-case hex. Cases in
  `tests/fixtures/header-names.json`.
- `header_lines(plan, part)`: the `aiar part NN of MM of <-o basename>, limit
  <bytes>` line at the widest width, and the `complete:`, `partial:` and
  `over limit:` lines within 1024 bytes, ending in `… and N more` when they do
  not fit. Names are archive-relative; a group at or above the base directory
  is `.`.
- Each template in `aiar_base.py` gains a line-2 slot for these lines.
  Regenerate the Rust templates. A single archive leaves the slot empty, so
  its output is unchanged (re-run the Step 1.2 gate).

Tests: every format's set line round-trips through `read_set_line`, also after
CRLF conversion and with a BOM; a malformed prefix is "malformed"; a set line
at line 3 or deeper, or inside an archived part, is never read; names with
`\n<command>`, `\r`, U+2028, a lone 0x85 and `%` encode as the fixture says;
no header contains the absolute base directory, `$HOME` or the `-o`
directory; the budget truncates with the right count.

### Step 2.2: earlier output and recovery (~250 LOC)

`aiar/output.py`, the first half of the design's "Replacing earlier output for
the same `-o`":

- `classify(o_path)`: what exists at O, D, and among `.new-<u>`/`.old-<u>`
  leftovers of either. A file in D is aiar output for this `-o` only if its
  line 2 is a valid set line and its `aiar part … of <name>` line equals O's
  encoded basename. D qualifies only if every entry is such a file. A file at
  O, or a single-file leftover, qualifies only if it is an aiar archive (it has
  a `SEPARATOR` definition). Anything else that would be removed blocks the
  run with the list of blocking entries (status 1), before any change.
- `recover(state)`: start-of-run recovery. If neither O nor D exists and
  exactly one complete `.old-<u>` exists (for D, every part of one set; for O,
  an aiar archive), rename it back and report it. Other leftovers are noted.

Tests: each blocking case (a file with no set line in D, a part naming another
`-o`, a subdirectory, a non-aiar file at O, a malformed set line in D); sets
for `release.sh` and `release.ps1` classified separately; recovery of a lone
`.old-` set and a lone `.old-` file; `D.old-keep` never touched; two complete
`.old-` copies not restored and reported.

### Step 2.3: writing and swapping (~300 LOC)

`aiar/output.py`, the second half:

- Write the new output under `.new-<id>`; a write failure removes only that
  entry (status 1).
- The swap for all seven rows of the design's transition table: D, O, both and
  none, to a set and to one file.
- On any failed rename, undo this run's renames in reverse order, remove the
  `.new-<id>` entry, name the path and exit 1; this covers the first rename.
- After the new output is in place, remove `D.old-<id>` and `O.old-<id>`, then
  leftovers from earlier runs that hold only aiar output for this `-o`.
  Leftovers holding anything else are reported and kept. A failure here warns,
  names what was left, and exits 0.

Tests: every transition, with a fault injected after each step and then a
next run that itself fails while writing: a complete old or new output always
exists, and O and D never both hold output after a completed run; a
first-rename failure leaves the old output exactly as it was; a post-swap
removal failure warns with status 0 and the next run removes the leftover.
Run on Windows (zt-dabeest and zt-magenta) with a part held open during the
swap, which must roll back.

### Step 2.4: command line and collection (~250 LOC)

- `--max-size` (default 512 KiB), parsed by Step 1.1. There is no option to
  split or reject an over-limit file.
- Collection excludes `-o`, its parts directory and everything in it, and
  every `.new-<uuid>`/`.old-<uuid>` sibling of either (the design's
  "Collection").
- Wire `create`: plan with Phase 1, then write one file as today (through
  Steps 2.2 and 2.3 for replacement) or a set.
- Standard output: one file (including a lone over-limit file) goes there;
  needing several parts fails with status 1 before writing, with the message
  naming `-o` and `--max-size unlimited`.
- Messages, streams and statuses exactly as the design's "Messages and exit
  statuses (`create`)" table, including `aiar set created at '<dir>' (<M>
  parts)`. The over-limit warning names the file, its size and the part.
- The `-v` summary on standard error, one line per part.

CLI tests for each row of the messages table, with exact strings; a second run
with `-o` inside the archived tree archives none of the first run's output and
has the same file list; and an updated test for any existing test that made an
archive over 512 KiB (it now needs `--max-size unlimited` or expects a set).

### Step R2.1: Rust set lines and part headers (~250 LOC)

`sets.rs` (set line writing and recognition, header-name encoding, header
lines and budget) and the header slot in `archive.rs`, using the regenerated
templates and the same fixtures. Extend the parity test so that it normalises
set identifiers as it does separators.

### Step R2.2: Rust earlier output and recovery (~220 LOC)

`output.rs`, matching 2.2, with the same tests.

### Step R2.3: Rust writing and swapping (~280 LOC)

`output.rs`, matching 2.3. Windows-specific handling, if any, goes in a
`cfg_if!` block or a platform module. Rust tests for the same cases, including
fault injection.

### Step R2.4: Rust command line and set parity (~250 LOC)

The same options, collection exclusions, help text, messages and exit
statuses in `main.rs`. Extend `tests/rust_parity_test.py` to create sets with
both CLIs on the same trees and compare every part, the directory name and the
replacement behaviour, including a name holding a lone 0x85 byte and a `%`.

## Phase 3: whole-set extraction

Milestone: running any part, with any of the four self-extractors or either
CLI's `aiar extract`, finds the other parts, reports missing or conflicting
ones before writing, and extracts the set in order. The options table in the
design's "Extraction" holds everywhere it applies.

Step 3.1 comes first because its fixtures serve all the others. After it,
steps 3.2 to 3.5 and R3.1 are independent: each touches one extractor and its
tests, and they can run in parallel. Steps 3.2 to 3.5 each regenerate the Rust
templates, so they commit those files one after another, not at the same time.

All extractors follow the same rules from the design: discovery in the part's
own directory only; skip symbolic links, non-regular and unreadable files;
read at most 4096 bytes of each candidate; recognise line 2 as in Step 2.1;
note and ignore a malformed sibling; read other parts as data only, never
executing, sourcing or importing them; reject a part of this set in another
format; compare duplicate part numbers by content.

### Step 3.1: `aiar extract` and the shared conformance tests (~500 LOC)

- `aiar/sets.py`: `discover(part_path) -> SetReport`: candidates as above,
  with UTF-16 decoded; group by set identifier; find missing, duplicate and
  foreign parts and format mismatches; count other sets
  (`ignored N parts of K other sets`).
- `aiar extract` on a part: whole-set extraction in part order with today's
  skip-existing rule; `--this-part`; `--partial` (status 3 when parts are
  missing, listing groups that reach into a missing part); `--this-part` with
  `--partial` is a usage error (status 2); `-t` reports parts found, missing,
  other sets and each part's files (status 0, or 1 if incomplete). The run
  file's own malformed set line exits 1. `--include`, `--exclude`, `-C` and
  `-v` apply to every part; `-C` does not change where discovery looks.
- `tests/set_extract_test.py`: a conformance suite parameterised by extractor,
  with six rows: the four self-extractors and the Python and Rust
  `aiar extract`, which also cover bare sets. It builds fixture sets and checks
  each row's result tree, exit status and messages against every test in the
  design's "Tests" under Extraction: complete set, missing part, renamed part,
  identical and differing duplicates, other sets beside it, a part in another
  format, CRLF and BOM copies, a UTF-16 sibling, a malformed sibling, a single
  archive whose content is a parts directory, a replaced extractor body in
  part 02 (the marker never runs), a 1 GiB file with no newlines, a FIFO and a
  symbolic link beside the set, extraction from another directory and with
  `-C`, and a second run after full extraction. In this step only the Python
  `aiar extract` row is enabled.

**Extraction messages** (fixed in Step 3.1; every row prints exactly these).
`<name>` is a file's name in the part's directory; `NN` and `MM` are part
numbers padded to the width of the part count.

1. The run part is read first. A malformed line 2 gives
   `Error: <name>: malformed set line` and status 1. No set line: a single
   archive, extracted as today.
2. The other entries of its directory are scanned in byte order of their
   names, skipping the run part's own name, symbolic links, anything that is
   not a regular file, and unreadable files. Each prints at most one line, to
   standard error, as it is met:
   - `<name>: malformed set line, ignored`
   - `<name>: UTF-16, re-save as UTF-8 or use aiar extract` (self-extractors;
     `aiar extract` decodes it instead);
   - `Error: <name> is a part of this set in another format`;
   - `Error: <name> says this set has <K> parts, not <MM>`.
3. For each part number with more than one file, in number order, each later
   file is compared with the first: `<a> and <b> are identical copies of part NN; using <a>`
   or `Error: <a> and <b> are different files for part NN`.
4. `ignored <N> part(s) of <K> other set(s)` when there are any.
5. Missing parts: `missing part(s) NN, NN of MM (expected <name>, <name>)`,
   prefixed `Error: ` (or `Warning: ` with `--partial`). The expected names
   follow "Part names" from the `-o` name in the run part's `aiar part` line.
6. After any error: `Nothing was extracted.` and status 1.
7. Extraction prints today's per-file lines, part by part, then
   `Extraction complete.` (status 0). With `--partial` and parts missing it
   prints `Warning: incomplete groups: <g> <g>` (groups named in a present
   part's `partial:` line whose other parts include a missing one, in order of
   first appearance), then `Extraction incomplete: <P> of <MM> parts.`, status 3.
8. Self-extractor arguments: `--this-part`, `--partial`, `-h`, `--help`. Help
   goes to standard output with status 0; an unknown argument prints
   `Error: unknown argument '<arg>'` and the usage to standard error, status
   2; `--this-part` with `--partial` prints
   `Error: --this-part and --partial cannot be used together` and the usage,
   status 2.
9. `aiar extract -t` on a part lists, per present part in order,
   `part NN of MM: <name>` and then that part's files as `-t` lists them
   today; messages 2 to 5 go to standard error; status 1 if a part is
   missing or conflicting, else 0.

### Step 3.2: bash extractor (~300 LOC)

- Arguments: `--this-part`, `--partial`, `--help` and `-h` (usage, nothing
  written, status 0); anything else is a usage error with status 2.
- Discovery by scanning the directory of `$0`, reading each candidate with
  `head -c 4096`, skipping a UTF-8 BOM, stripping one CR, and matching line 2
  exactly. A candidate starting with a UTF-16 BOM gets the UTF-16 note.
  Messages and statuses match 3.1's. Duplicates are compared with `cmp`.
- Extraction in part order by running the existing data loop over each part
  file as data.
- Every added line keeps the ` #` ending the template uses to guard against CRLF.
- Bash 3.2 only, per the design: no associative arrays, `mapfile` or bash 4+
  expansions, no `set -u` on possibly empty arrays, and only tool options that
  BSD and GNU both accept. Keep `base64 -d` and `sed 's/\r$//'`.
- The bash row runs under `/bin/bash` on macOS, not the first `bash` on the
  `PATH`, with a binary file whose base64 has a line ending in `r`. Where
  Docker is available, a test also runs it in the official `bash:3.2` image.

Regenerate the Rust templates. Enable the bash row of the conformance suite.

### Step 3.3: Python self-extractor (~250 LOC)

As 3.2, using `__file__` and Python 3.9 only. Regenerate the Rust templates.
Enable its row.

Limitation found in this step: Python will not run a source file that starts
with a UTF-8 BOM and declares latin-1, which a Python part needs when the set
holds text that is not UTF-8 ("SyntaxError: encoding problem"). Such a part
with a BOM added in transit cannot run as a script; `aiar extract` still reads
it. The conformance test checks the BOM case for this row with a UTF-8 set.

### Step 3.4: Node.js self-extractor (~250 LOC)

As 3.2, using `__filename`, with `//` set lines. Regenerate the Rust
templates. Enable its row.

Limitation found in this step: Node.js (checked with v22.19.0) rejects a
file whose `#!` line follows a UTF-8 BOM ("SyntaxError: Invalid or unexpected
token"), before any of the extractor runs. This was already true of 0.2's
single Node.js archives. A Node.js part with a BOM added in transit cannot
run as a script; `aiar extract` still reads it. The conformance test skips
the BOM case for this row and keeps the CRLF case.

### Step 3.5: PowerShell self-extractor (~250 LOC)

As 3.2, using `$PSCommandPath`, on Windows PowerShell 5.1 and PowerShell 7.
Regenerate the Rust templates. Enable its row.

### Step R3.1: Rust `aiar extract` (~350 LOC)

Set discovery and checking in `sets.rs`, and whole-set extraction,
`--this-part`, `--partial` and `-t` in `extract.rs` and `main.rs`, matching 3.1.
Enable the Rust row of the conformance suite.

## Phase 4: documentation and release preparation

Milestone: the feature is documented and both release lines are ready for a
minor release when one is asked for.

### Step 4.1: documentation (~250 lines of text)

`README.md`:

- the size limit, its 512 KiB default, the size grammar and
  `--max-size unlimited`;
- part names and the parts directory;
- whole-set extraction, `--this-part`, `--partial`, `-t` and missing-part
  reports, with the statuses;
- replacement of earlier output and what a failed run leaves;
- best-effort limits: a file over the limit gets an aiar file of its own;
- that aiar 0.2's `aiar extract` extracts one part only, with status 0;
- a note for language models in the archive header text, saying an archive may
  be one part of several and how to tell from the set line.

`rust/README.md`: that the Rust CLI supports the same options. Update both
CLIs' `create --help` and the extractor usage text to match.

### Step 4.2: release preparation (small)

- Release notes stating the change of default for both lines: archives over
  512 KiB now come out as a set, standard output needs `--max-size unlimited`
  for them, and 0.2 extractors read one part only.
- Python package 0.2.0 to 0.3.0 and Rust CLI 0.1.0 to 0.3.0 (both decided;
  no backward-compatibility guarantee). Check with `gearu plan --bump minor`
  and `gearu plan --config rust/gearu.toml 0.3.0`, which are read-only; the
  Rust line takes an explicit version because `--bump minor` would give 0.2.0.
- No tag, GitHub Release or publication without an explicit request.

## Gates

| After | Gate |
|---|---|
| Each step | Its own tests, the existing suite and `cargo test` pass. |
| Phase 1 | Step 1.2's byte-identity check on all five languages; templates regenerate unchanged; both implementations pack the GyldanDB fixture into the same parts, at the default and at 100 KiB, matching the counts recorded in Step 1.4. |
| Phase 2 | A real multi-part set of the GyldanDB release sources, made by each CLI, is identical apart from identifiers, and each part extracts on its own; the replacement fault-injection tests pass on zt-dabeest (Windows and WSL) and the MacBook. |
| Phase 3 | The conformance suite passes on all six rows on Windows 11 and WSL (zt-dabeest), macOS (the MacBook, with `/bin/bash` 3.2) and Linux ARM (zt-rpi); running any single GyldanDB part rebuilds the full tree, both at the default and with `--max-size 100KiB` (where `database.h` and `native_open.h` each get an over-limit part). |
| Phase 4 | Both `gearu plan --bump minor` checks report no problems. |

## Parallel work

| Can run together | Touches |
|---|---|
| 1.1, 1.3, 1.5 | `sizes.py`, `grouping.py`, `naming.py` |
| 1.2 with any of those | `records.py`, writer in `aiar_base.py` |
| R1.1 with 1.2 to 1.4 | `sizes.rs`, `naming.rs` |
| 2.1, 2.2 | `sets.py` and templates, `output.py` |
| R2.1 with 2.3 | `sets.rs`, `archive.rs` |
| R2.2, R2.3 with 2.4 | `output.rs` |
| 3.2, 3.3, 3.4, 3.5, R3.1 | one extractor each (template regeneration committed in turn) |

Rust steps can lag their Python steps by a phase if needed, but a phase is not
complete, and no release is prepared, until its Rust steps and parity tests
pass.

## Estimated size

About 5,800 lines across 23 steps: roughly 3,580 Python, 1,970 Rust and 250
of documentation. The review rounds added about 1,200 to the earlier 4,600:
mostly the replacement protocol and its fault injection (now split over Steps
2.2 and 2.3 and their Rust counterparts), header-name encoding and the budget,
recognition with transport normalisation, and the larger conformance suite.
The largest single
steps are 3.1 (~500 lines) and R1.2 (~400 lines).

## Findings outside scope

- **Per-item `#[cfg]` in the Rust port.** `rust/src/main.rs` (lines 228 and
  234, `make_executable`) and `rust/src/paths.rs` (lines 115, 121, 126 and 132)
  put `#[cfg(unix)]` and `#[cfg(not(unix))]` directly on individual functions.
  The standing rule asks for `cfg_if!` blocks or platform modules, so that a
  condition cannot silently attach to the next item when an edit removes one.
  Impact: a latent risk of exactly that failure on edits; no current defect.
  Suggested change: move each pair into a `cfg_if!` block or a `platform`
  module. It does not block this plan. Steps that touch these functions should
  apply the rule to them; the rest needs separate authorisation. Update: Step R2.4
  moved `make_executable` into a `cfg_if!` block; the `paths.rs` pairs remain.
- **Names that are not valid UTF-8 in the Rust port** (found in Steps R2.1
  and Phase 3). `paths::python_path_cmp` compares components through a lossy
  conversion, so two names that differ only in invalid bytes compare equal,
  and `-v` prints such a name with U+FFFD where Python's standard error shows
  `\udcXX`. Header names, group names and set contents are byte-identical
  (the parity test checks a name with a lone 0x85 byte on Linux). Impact:
  ordering or de-duplication of such names could differ from Python; the
  display differs. Suggested change: compare and print with
  `paths::python_str_key` and raw bytes. Not a blocker; needs separate
  authorisation.
- **Release checks on macOS** (found in Step 4.2). `gearu.toml` runs the
  whole Python suite as its release check. On the MacBook,
  `aiar_base_test.py::test_find_files_to_archive_respects_gitignore` fails,
  as it did before this work (it passes on Windows, WSL and zt-rpi; likely
  the `/var` to `/private/var` symbolic link). Impact: `gearu release` run on
  the MacBook would stop at its check. Suggested change: resolve the test's
  temporary directory. Blocks a release only if it is run on macOS. Fixed on
  30 November 2026, before the 0.3.0 release: the test resolves its root.
- **gearu version for the Rust line** (found in Step 4.2). `rust/gearu.toml`
  is used with `gearu --config`, which the installed gearu 0.2.0 does not
  have, so `gearu plan --config rust/gearu.toml 0.3.0` could not be run here.
  The Python line's `gearu plan --bump minor` reports 0.2.0 to 0.3.0 with no
  problems. Suggested step: upgrade gearu (`uv tool upgrade gearu`) before
  planning the Rust release.
- **PowerShell 7 not covered** (Phase 3 gate). The PowerShell row ran on
  Windows PowerShell 5.1 on zt-dabeest; no test host has PowerShell 7
  (`pwsh`), so the PowerShell 7 half of Step 3.5 is untested. zt-magenta, or
  installing `pwsh` on a test host, would cover it.
- **From the design reviews, recorded there and not changed here:** the bash
  extractor has no path-traversal check and the Node.js and PowerShell
  extractors compare string prefixes; the Python self-extractor fails to
  compile when an archived path is not valid UTF-8 and no latin-1 line is
  chosen; a crash in a "both O and D" swap can leave two `.old-` copies that
  recovery reports but does not restore; concurrent `create` runs to one `-o`
  are not locked against. Each is a separate change.
