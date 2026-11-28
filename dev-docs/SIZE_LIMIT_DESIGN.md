# Design: size-limited archives (`aiar create --max-size`)

28 November 2026. Design only. Written against aiar 0.2.0 with the Rust port,
at `cde666d` on `main`. Revised after the round-1 and round-2 reviews; see
[SIZE_LIMIT_DESIGN-RemPlan.md](SIZE_LIMIT_DESIGN-RemPlan.md) and
[SIZE_LIMIT_DESIGN-RemPlan-2.md](SIZE_LIMIT_DESIGN-RemPlan-2.md).

Status: **accepted at aiar `d5f25cb` after
[SIZE_LIMIT_DESIGN-ReviewSafety-3.md](SIZE_LIMIT_DESIGN-ReviewSafety-3.md) and
[SIZE_LIMIT_DESIGN-ReviewConsistency-3.md](SIZE_LIMIT_DESIGN-ReviewConsistency-3.md)
reported GO; this accepts the design only.** The three P3 findings from that
Consistency review (N3-P3-1 to N3-P3-3) were fixed afterwards, on 29 November
2026, together with the alignment of the implementation plan: UTF-16 and
malformed siblings in discovery, a one-part packing result, and `-h`.

## Implementations

aiar has two command-line implementations: the Python package and the Rust
port in `rust/`, which promises the same options and byte-identical archives.
Everything here applies to both. The two must produce identical sets for the
same inputs and limit, apart from the random separator and set identifier, and
each CLI's `aiar extract` must behave as specified below. The self-extractor
templates are shared: the Rust copies are generated from the Python ones.

There are five formats: four self-extractors (bash, Python, Node.js,
PowerShell) and bare, which has no extractor and is read only by `aiar extract`.

## Problem

An archive can be too large to paste or upload where it is needed. The
release sources of GyldanDB (402 files from 25 repositories) make a single
3.7 MiB archive. `aiar create` has no way to produce several smaller archives,
so the only workaround is to run it once per hand-picked subset and check the
sizes by hand.

## Requirements

From the request:

1. A command-line limit on the size of each archive file, defaulting to
   512 KiB (first requested as 100 KiB, revised 28 November 2026); `0` or
   `unlimited` means one file with no limit.
2. Files from the same repository stay together in one archive, preferably.
3. One archive may hold several repositories.

Derived:

4. Running any one part extracts the whole set: its extractor finds the other
   parts beside it, and reports any that are missing before writing anything.
   Each self-extracting part carries a complete extractor, so no separate tool
   is needed.
5. When everything fits in one part, or the limit is off, the output is one
   file at `-o`, with no set line and no part tag, and its records are written
   exactly as today. Its extractor is the 0.3 template (see "Templates").
6. Output is deterministic for the same inputs and limit, apart from the random
   separator and set identifier.

## What the GyldanDB release sources show

Measured on the 402 files above, with an earlier prototype bash header of
about 2.3 KiB and, at 100 KiB, with `database.h` chunked. The figures are
illustrative; the implementation plan re-measures them against the final
headers and records them in a fixture.

| Limit | Parts | Repositories split across parts | Files over the limit |
|---|---|---|---|
| 100 KiB | 39 (lower bound 39) | 10 of 25 | 1 (`database.h`, 227 KiB) |
| 256 KiB | 18 | 4 | 0 |
| 512 KiB | 9 | 1 | 0 |
| 1 MiB | 4 | 0 | 0 |

At the 512 KiB default this set needs about 9 parts and splits one
repository, and no file is over the limit. Smaller limits split more. So
requirement 2 cannot always hold: a repository bigger than the limit must be
split. The design guarantees instead that **a repository that fits in one part
is never split**, and one that does not fit is split along directory
boundaries.

**A file is never split, and never rejected for its size.** A file bigger
than the limit is written whole, in an aiar file (part) of its own that
exceeds the limit. The limit is best effort (decided 28 November 2026).

## Command line

```text
aiar create [-o NAME] [--max-size SIZE] [existing options] PATHS...
```

- `--max-size SIZE` sets the largest size in bytes of each output file,
  extractor included. **The default is 512 KiB (524288 bytes) and always
  applies.** SIZE is a whole number, optionally followed by a binary unit,
  case-insensitive: `K`, `KiB` (1024), `M`, `MiB`, `G`, `GiB`, or `B`. So
  `512k`, `512KiB` and `524288` are the same. Decimal units (`KB`, `MB`),
  fractions and negative numbers are rejected, with a message that names the
  accepted forms. Any value equal to zero, or `unlimited`, means no limit: one
  file.
- A file that cannot fit in one part even on its own gets a part to itself,
  larger than the limit. aiar warns on standard error, naming the file, its
  size and the part, and the part header says so (see "Part header"). There
  is no option to split such a file or to make it an error.
- Without `-o` the archive goes to standard output, as today. That works only
  when the result is one file. If it needs more than one part, creation fails
  before writing anything, with a message that names `-o` and
  `--max-size unlimited`. A single part that is over the limit only because it
  holds one large file still goes to standard output, with the warning.

Decided 28 November 2026: the limit applies whenever it is not turned off;
`0` or `unlimited` gives one file. The default was first set at 100 KiB and
revised the same day to 512 KiB, which keeps most single-repository archives
in one part and still splits a whole-workspace archive into a few.

### Consequence for existing use

- A command that makes an archive over 512 KiB now writes a parts directory
  instead of one file, and the same command writing to standard output fails
  until `--max-size unlimited` is added. There is no setting that changes the
  default; pass `--max-size unlimited` on each run that needs one file.
- aiar 0.2's `aiar extract`, given one part, extracts that part only and
  reports success. Recipients of a set need the parts' own extractors, or
  `aiar extract` 0.3 or later. The release notes and README say so.
- The release is a minor version: Python 0.2.0 to 0.3.0 (decided 28 November
  2026). aiar does not guarantee backward compatibility.

### Messages and exit statuses (`create`)

| Situation | Standard output | Standard error | Status |
|---|---|---|---|
| One file written to `-o` | `aiar script created at '<-o>'` (as today) | warnings | 0 |
| A set written | `aiar set created at '<parts directory>' (<M> parts)` | warnings | 0 |
| Without `-o`, one file | the archive | warnings | 0 |
| Without `-o`, several parts needed | nothing | the message above | 1 |
| Malformed `--max-size`, or another usage error | nothing | usage message | 2 |
| Replacement refused (see "Replacing earlier output") | nothing | the entries that block it | 1 |
| Write or rename failure before the new output is in place | nothing | the failure; the old output is untouched | 1 |
| Removing the old output or a leftover fails after the new output is in place | as for success | a warning naming what was left; a later run removes it | 0 |

Warnings, `Adding:` lines and the `-v` summary go to standard error. Both CLIs
print the same strings.

## Collection

Collection works as today, with one extension. aiar 0.2 never archives the
output file itself. 0.3 also never archives:

- the parts directory derived from `-o` and everything in it;
- any `<-o>.new-<uuid>` or `<-o>.old-<uuid>` file, and any
  `<parts directory>.new-<uuid>` or `<parts directory>.old-<uuid>` directory,
  where `<uuid>` is a canonical lower-case UUID.

These are excluded whether or not they are about to be replaced, and in both
CLIs, so a second run never archives the first run's output.

## Part names

The packer runs to completion before anything is written, so the number of
parts is known when the first one is named. The part tag is `NNofMM`, with NN
zero-padded to the width of MM.

| `-o` | Parts |
|---|---|
| `release.aiar.sh` | `release.aiar.01of10.sh` … `release.aiar.10of10.sh` |
| `release.aiar.sh.txt` | `release.aiar.01of10.sh.txt` … |
| `release.aiar.py` | `release.aiar.01of10.py` … |
| `release.sh` | `release.aiar.01of10.sh` … |
| `release.sh.txt` | `release.aiar.01of10.sh.txt` … |
| `release.aiar` (bare) | `release.01of10.aiar` … |
| `notes.txt` | `notes.aiar.01of10.txt` … |
| `release` | `release.aiar.01of10` … |

The rule, applied to the `-o` basename:

1. If the name has a `.aiar` component followed by more suffixes, the tag goes
   right after `.aiar`.
2. If the last suffix is `.aiar` (bare format), the tag goes before it, so the
   name still ends in `.aiar`.
3. Otherwise `.aiar.NNofMM` goes before the language suffix (`.sh`, `.py`,
   `.js`, `.ps1` and the others `_detect_lang_from_extension` knows) together
   with any `.txt` that follows it; failing that, before a final `.txt`;
   failing that, at the end.

Each part keeps the suffixes after the tag that `-o` has, so
`_detect_lang_from_extension`, which reads only the last suffix, gives every
part the same result it gives `-o` (a language, or none). When everything fits
in one part, the file is `-o` exactly, with no tag and no directory
(requirement 5).

### A directory for a set

When there is more than one part, the parts go in a directory of their own,
next to where `-o` points, named after the whole `-o` basename plus `.parts`:

```text
-o out/release.aiar.sh.txt
out/release.aiar.sh.txt.parts/release.aiar.01of10.sh.txt
...
out/release.aiar.sh.txt.parts/release.aiar.10of10.sh.txt
```

- Different `-o` names always give different directories, so
  `-o release.sh` and `-o release.ps1` can coexist, as their single files do
  today.
- The name is never the plain base name (`release/`), because that could be a
  directory being archived, such as a repository called `release`.
- The directory holds only the parts, so the extractor's search for the other
  parts is a scan of a directory with no unrelated files in it.
- Extraction still writes relative to the current directory, as today, not
  relative to the parts directory.
  `bash out/release.aiar.sh.txt.parts/release.aiar.01of10.sh.txt` run from the
  workspace root rebuilds the tree in the workspace root.

### Replacing earlier output for the same `-o`

Writing to `-o` today overwrites whatever archive was there. With parts, the
earlier output for the same `-o` (call it O, and its parts directory D) may be
a single file at O, a set in D, or both, so creation replaces all of it.

**What may be removed.** A file in D is aiar output for this `-o` only if line
2 is a valid set line (see "Part header") and its `aiar part … of <name>` line
names O's basename. D is removed only when every entry in it is such a file.
A file at O, or a single-file leftover `O.old-<u>` or `O.new-<u>`, is aiar
output only if it is an aiar archive (it has a `SEPARATOR` definition), and is
removed or replaced only then. If D holds anything else, or a subdirectory, or the
file at O is not an aiar archive while it would be removed, creation fails
before changing anything and lists the blocking entries (status 1).

**Names used.** For this run's set identifier `<id>`: `D.new-<id>`,
`D.old-<id>`, `O.new-<id>`, `O.old-<id>`. Leftovers from earlier runs are
recognised only by an exact canonical-UUID suffix, so a user's `D.old-keep`
is never touched.

**Start of run: recovery.**

1. If neither O nor D exists and exactly one `O.old-<u>` or `D.old-<u>`
   exists that is complete (for D: every part of one set present; for O: an
   aiar archive), rename it back into place and report that it was restored.
2. Anything else left over is noted and left alone until step 5 of the
   transition below.

**Transition.** Each case first writes the new output under a `.new-<id>`
name, so a failure while writing leaves the old output untouched and only
removes the `.new-<id>` entry.

| Old output | New output | Steps after writing the new output |
|---|---|---|
| D | set | rename D to `D.old-<id>`; rename `D.new-<id>` to D |
| O | set | rename O to `O.old-<id>`; rename `D.new-<id>` to D |
| D | one file | rename D to `D.old-<id>`; rename `O.new-<id>` to O |
| O | one file | rename `O.new-<id>` over O |
| both O and D | set | rename D to `D.old-<id>`; rename O to `O.old-<id>`; rename `D.new-<id>` to D |
| both O and D | one file | rename D to `D.old-<id>`; rename `O.new-<id>` over O |
| none | either | rename the `.new-<id>` entry into place |

3. If any rename fails (on Windows, the usual cause is a program holding a
   file open), undo the renames already made in this run, in reverse order,
   remove the `.new-<id>` entry, report the path that failed, and exit with
   status 1. The old output is then exactly as it was. This covers a failure
   of the first rename as well as of the one that moves the new output in.
4. Only after the new output is in place, remove `D.old-<id>` and
   `O.old-<id>`.
5. Then remove leftovers from earlier runs that hold only aiar output for this
   `-o`. Leftovers holding anything else are reported and left alone.
6. A failure in step 4 or 5 does not undo anything: the new output is in
   place, so the run warns, names what was left, and exits with status 0. A
   later run's step 5 removes it.

After every step, and after any crash, a complete copy of the old or the new output exists under a canonical or
`.old-` name: a crash after the first rename leaves the old output in
`.old-<id>`, which the next run's recovery restores. A run that completes
leaves only the new output at O or D, even when it started with both; it never
leaves old and new output side by side.

Names are a convention, not what holds a set together: an upload may rename a
file (`release.aiar.03of10 (1).sh`). The extractor identifies parts by the set
line, never by name alone. Parts that end up side by side anyway, such as
several sets downloaded into one folder, are told apart by the set identifier.

## Part header

**The set line is line 2 of every part**, in every format, and only there.
Line 1 is the shebang (bash, Node.js), `#Requires` (PowerShell), the coding
line or an empty line (Python), or the `SEPARATOR=` line (bare). Its exact
forms:

```text
# aiar-set: 6f1c2a9e-0b7d-4e3a-9a51-2d8c4f7e1b30 part 03 of 10 #     (bash)
# aiar-set: 6f1c2a9e-0b7d-4e3a-9a51-2d8c4f7e1b30 part 03 of 10       (Python, PowerShell, bare)
// aiar-set: 6f1c2a9e-0b7d-4e3a-9a51-2d8c4f7e1b30 part 03 of 10      (Node.js)
```

- The set identifier is a random canonical lower-case UUID chosen once per
  `create` run. Every part of one run carries the same one, and no other run
  does.
- **Recognition.** Before line 2 is compared, three transport changes are
  undone, as the extractors already tolerate them elsewhere: a UTF-8 BOM at
  the start of line 1 is ignored, one trailing CR on line 2 is removed, and
  `aiar extract` (but not the self-extractors) decodes UTF-16 input first, as
  it does today. After that, a file is a part only if line 2 matches its
  format's form exactly. A line 2 that starts with the format's set-line
  prefix (`# aiar-set: ` or `// aiar-set: `) but does not otherwise match is
  never a single archive: in the file being run, or given to `aiar extract`,
  it is an error (status 1); in another file found by discovery it is reported
  and that file is ignored (see "Extraction"); in deletion that file is not
  aiar output. Text further down, including an
  archived aiar part, is never read as a set line. This one rule is used by
  discovery, by the single-archive test, and by deletion. A single archive has
  no set line.

The lines after it say what the part holds, for a person or a model reading
one part:

```text
# aiar part 03 of 10 of release.aiar.sh.txt, limit 524288 bytes #
# complete: gyldan-catalog gyldan-journal #
# partial: gyldan-engine/include/gyldan/engine (also in parts 04-06) #
```

- They list every group the part holds in full, every group it holds only
  some files of with the other parts that group is in, and any over-limit file
  (see "Files larger than the limit").
- **Names in these lines are archive-relative and encoded.** The `-o` name is
  its basename only. Groups and files are named by their path relative to the
  archive's base directory, the same paths the records use; a group whose root
  is at or above the base directory is named `.`. No absolute path or `..`
  component is written. Encoding works on the name's bytes, as the records
  store them (bytes in Rust, surrogate-escaped `str` in Python): every byte
  below 0x20, the byte 0x7F, the byte `%` (0x25), every byte of 0x80 or above
  that is not part of a valid UTF-8 sequence, and every byte of the UTF-8
  sequences for U+0085, U+2028 and U+2029 is written as `%XX` with upper-case
  hex (`%0A`, `%E2%80%A8`, `%25`, `%85`). Everything else is written as it is.
  So a name can never end the comment and start a line of code in any of the
  four extractors, and both CLIs write identical bytes. Wherever a header name
  is compared (deletion compares the `of <name>` line with O's basename), the
  comparison is between encoded forms.
- **Their size is bounded.** The `aiar part` line uses the widest part number
  possible for the run (from the number of units). The `complete:`,
  `partial:` and `over limit:` lines together take at most 1024 bytes; a list
  that does not fit ends with `… and N more`. Packing reserves that budget, so
  the header's size never depends on the packing result.

## Templates

Every archive made by 0.3, single or multi-part, uses the 0.3 templates: the
0.2 extractor plus set discovery and the options below. Records are written
exactly as in 0.2.

Each format has one static header per variant: bash with or without the
binary supplement, Python with or without the latin-1 coding line. **The
variant is chosen once per set**, from all of the set's records, so every part
of a set shares one header. If any part holds a binary record, every bash part
carries the supplement; if any file needs latin-1, every Python part has the
coding line. A text-only part can then extract the binary records of another
part.

## Grouping

A **group** is the set of files from one repository:

- The group of a file is its innermost Git working tree (`find_git_root`,
  which aiar already has). A workspace whose members are nested repositories,
  such as a GWZ root, therefore gives one group per member, with the root
  repository's own files as one more group.
- A file outside any repository belongs to the group of the command-line path
  that selected it.

## Packing

0. **One file if it fits.** First measure the single-file output: the
   format's header variant with no set line and no descriptive lines, plus
   every record. If that is at most the limit, or the limit is off, write one
   file (requirement 5). Only otherwise pack into a set as below, so the
   reserve in step 1 never turns a fitting archive into a set.
1. **Measure exactly.** Render every file's record (separator line plus body,
   with the format's comment prefix, encoded as written) and take its byte
   length. Choose the set's header variant (see "Templates") and take its
   length plus the set line, the `aiar part` line at its widest, and the
   1024-byte budget for the descriptive lines. That is the header size for
   every part. The limit is checked against these byte counts.
2. **Make units.** A group that fits in one part (header included) is one unit.
   A group that does not fit is divided by its next directory level, and each
   piece is divided again until every piece fits or is a single file. A single
   file that does not fit is a unit of its own.
3. **Place units, first fit, in path order.** Take units in sorted path order
   and put each into the first part with room. An over-limit file's unit
   always opens a new part, and nothing else is added to that part.
4. **One part is one file.** If packing gives a single part, which happens
   only when the input is one file over the limit, the output is written as in
   step 0: one file at `-o`, or to standard output, with no set line and no
   descriptive lines, and with the over-limit warning. A set always has at
   least two parts.

First fit does not keep the pieces of a split repository in consecutive
parts. The header lines say where the other pieces are, and nothing in
extraction depends on which part holds what.

The limit is best effort: no file is rejected for its size. Even with a limit
smaller than the header plus the smallest record, creation succeeds, with
every file in a part of its own and a warning for each part over the limit.

## Files larger than the limit

A file is the smallest unit and is never divided. One larger than the limit
is written as an ordinary `t:` or `b:` record, alone in its part, so the record
format and every extractor's record handling are unchanged. The part's header
says why it is over the limit, here with `--max-size 100KiB`:

```text
# aiar part 05 of 40 of release.aiar.sh.txt, limit 102400 bytes #
# over limit: gyldan-engine/include/gyldan/engine/database.h (232448 bytes, one file) #
```

The `-v` summary and the warning name the same file. Anyone who needs every
part under the limit raises `--max-size` or moves the file to an archive of its
own.

## Extraction

Running any part extracts the whole set: `bash release.aiar.03of10.sh`. The
other self-extractors and `aiar extract release.aiar.03of10.sh` do the same. A
file with no set line is a single archive and extracts as today.

1. **Find the parts.** The extractor reads its own set line, then looks at the
   entries in its own directory (the directory of `$0`, `__file__`,
   `__filename` or `$PSCommandPath`, or of the path given to `aiar extract`).
   It skips symbolic links, anything that is not a regular file, and
   unreadable files, and reads at most the first 4096 bytes of each of the
   rest, checking line 2 for a set line in the same format, after the
   normalisation in "Part header". Today's bash
   extractor already reads its own data from `$0`. Two kinds of candidate are
   reported by name and then ignored:
   - one whose line 2 has the set-line prefix but is malformed
     (`<name>: malformed set line, ignored`);
   - in the self-extractors, one whose first bytes are a UTF-16 BOM (`FF FE`
     or `FE FF`), which they do not decode
     (`<name>: UTF-16, re-save as UTF-8 or use aiar extract`). `aiar extract`
     decodes it and treats it like any other candidate.

   If an ignored file was a part of this set, that part is then missing and
   step 2 reports it too, so the note explains the missing part.
2. **Check the set.** Every part number from 1 to M must be present, and every
   part must give the same M. Problems are reported together, before anything
   is written:
   - missing parts, by number and by the expected name, for example
     `missing parts 04, 07 of 10 (expected release.aiar.04of10.sh, release.aiar.07of10.sh)`;
   - the same part number found in two files: their contents are compared, and
     identical copies are accepted with a note, different ones are an error;
   - parts of other sets, whatever their names, reported as a count
     (`ignored 12 parts of 3 other sets`) and otherwise ignored;
   - a file with this set's identifier in a different format: an error.
   With anything missing or conflicting the extractor writes nothing and exits
   with status 1.
3. **Extract in part order,** 1 to M, using each part's own data section and
   separator, with the same skip-existing rule as today. Other parts are read
   as data only. No extractor executes, sources or imports another part.

| Options | Behaviour | Status |
|---|---|---|
| none, set complete | extract every part | 0 |
| none, part missing or conflicting | write nothing, report | 1 |
| `--partial`, set complete | as with no option | 0 |
| `--partial`, parts missing | report, extract the parts present, list groups that reach into a missing part as incomplete | 3 |
| `--partial`, conflicting duplicate | write nothing, report | 1 |
| `--this-part` | extract only the file run; no discovery | 0 |
| `--this-part` with `--partial` | usage error | 2 |
| an unknown argument (self-extractors) | usage message; nothing written | 2 |
| `--help` or `-h` (self-extractors) | usage message; nothing written, no discovery | 0 |
| `-t` (`aiar extract` only) | write nothing; report parts found, missing, other sets, and each part's files | 0, or 1 if the set is incomplete |

Status 2 is a usage error everywhere, as for `create` and argparse. Today's
self-extractors ignore their arguments; 0.3 ones reject unknown ones.

Options that exist today (`--include`, `--exclude`, `-C`, `-v` on
`aiar extract`) apply to the records of every part alike. `-C` sets where
files are written; discovery still looks in the part's own directory.

Running a second part of a set already extracted finds the same set and skips
every existing file, so it changes nothing.

**Node.js.** The Node.js extractor supports multi-part extraction like the
other three self-extractors (decided 29 November 2026).

### Bash 3.2

The bash extractor must run on bash 3.2, the `/bin/bash` that macOS ships
(decided 28 November 2026). Linux and Git for Windows ship 5.x, so code
written for 3.2 runs everywhere. That rules out:

- associative arrays (`declare -A`), `mapfile` and `readarray`;
- `${v,,}` and `${v^^}`, `**` globstar, `coproc`, `|&` and `;&`;
- namerefs (`declare -n`), `wait -n`, negative array indices and `${v@Q}`.

Use indexed arrays, `while IFS= read -r` loops, `tr` and `printf %q` instead.
Before bash 4.4, `set -u` treats an empty array as unbound, so either avoid
`set -u` or expand arrays as `${a[@]+"${a[@]}"}`. Quote every path, and pass
`--` or a `./` prefix where a name could start with `-`.

The tools it calls differ too: BSD on macOS, GNU on Linux. Use only options
both accept, and no `stat` or `sed -i`. The existing extractor's `base64 -d`
and `sed 's/\r$//'` work on macOS 26.6 (checked 28 November 2026: `base64 -d`
decodes and the `sed` leaves a trailing `r` alone), so new code follows them,
and the bash test row covers a base64 line that ends in `r`. `head -c`, `cmp`
and `dirname` are available on all target hosts.

## Verbose output

With `-v`, after writing, `create` prints to standard error one line per part:
name, size, number of files, and the groups complete or partial in it, marked
when the part is over the limit.

## Tests

Creation:

- Everything fits: one file at `-o`, no set line, byte-identical to the archive
  made with `--max-size unlimited`, apart from the separator, in all five
  formats.
- `--max-size 0`, `0k` and `unlimited` write one file however large; under
  the default, a tree whose single-file output is a few bytes under 524288 is
  one file, and one a few bytes over is a set; `K`/`KiB`/`M`/`MiB`/`G`/`GiB`/`B` parse
  case-insensitively; `KB`, `1.5M`, `-1` and `x` are rejected with status 2.
- No part exceeds the limit, measured on the files written, for each format and
  header variant, with and without binary files, including a limit that each
  part's units fill exactly with partial groups present; except a part holding
  a single over-limit file.
- A group that fits is never split across parts; an over-limit group splits
  only at directory boundaries; files outside any repository group by operand.
- A text file and a binary file each over the limit get a part of their own,
  nothing else is placed in those parts, the warning and the "over limit"
  header line name them, and they rebuild exactly.
- A single-part archive over the limit only because of one large file is one
  file at `-o` with no set line, or goes to standard output, with the warning; standard output fails with status 1 when
  several parts are needed, under the default limit as well as an explicit
  one, and succeeds with `--max-size unlimited`.
- A limit below header plus the smallest record still succeeds: one file per
  part, each over-limit part warned about.
- Part names follow the naming table for every row, and detection gives each
  part the same result as `-o`.
- Header lines list the right complete, partial and over-limit groups; names
  containing `\n<command>`, `\r`, U+2028 and `%` are encoded, and running every
  part in all four self-extractors never executes the command; no part
  contains the absolute base directory, `$HOME` or the `-o` directory; a list
  longer than the budget ends with `… and N more`.
- Every part of a set shares one header variant: a bash set with text only in
  part 01 and binary in part 02 rebuilds fully when part 01 is run; likewise a
  Python set with latin-1 text in one part.
- The same inputs and limit give the same parts and contents, apart from
  identifiers; Python and Rust give identical sets (the parity test),
  including for a name containing a lone 0x85 byte and a `%`; re-creating to
  that `-o` removes the old set.
- Messages, streams and statuses match the "Messages and exit statuses" table,
  in both CLIs; `-v` prints the per-part summary to standard error.

Collection and replacement:

- With `-o` inside the archived tree, a second run archives no file from the
  parts directory, `.new-` or `.old-` entries, and its file list equals the
  first run's.
- Sets for `-o release.sh` and `-o release.ps1` from the same tree coexist,
  and a later single-file `-o release.py` removes neither.
- Re-running with the same `-o` replaces an earlier set, from a set of a
  different size and from a single-file run, and an earlier single file when
  the new output is a set. Afterwards only the new output exists.
- A parts directory holding a file with no set line, a part naming another
  `-o`, or a subdirectory makes creation fail with status 1 before anything
  changes; so does a non-aiar file at `-o` when it would be removed.
- Fault injection after every step of every transition (set to set, file to
  set, set to file, file to file), then a next run that itself fails while
  writing: a complete old or new output always exists, and O and D never both
  hold output. On Windows, a part held open during the swap rolls back.
- With old output at both O and D, re-running to a set and to one file ends
  with only the new output, including under fault injection.
- A failure of the first rename leaves the old output exactly as it was, with
  status 1; a failure removing `.old-<id>` after the swap gives a warning and
  status 0, and the next run removes the leftover.
- Recovery restores a lone complete `.old-<uuid>`; a `D.old-keep` directory is
  never touched; leftovers holding other files are reported and kept.

Extraction (six rows: the four self-extractors and both CLIs' `aiar extract`,
which also cover bare sets):

- Running any one part extracts the whole set; extracting all parts in any
  order, or any single part, gives the same tree as `--max-size unlimited`.
- Every line of the options table, with its status.
- A renamed part is still found by its set line; a duplicate identical part
  is accepted; a differing duplicate is an error; parts of other sets are
  counted and ignored; a part of this set in another format is an error.
- A single archive (bare and bash) whose content is a parts directory extracts
  as itself, both beside the original parts and elsewhere.
- Every part of a three-part set converted to CRLF, in each format, and with a
  UTF-8 BOM added: running any part through each row finds all three parts and
  extracts the full tree with status 0. A UTF-16 sibling is found by
  `aiar extract`; each self-extractor names it with the UTF-16 note, reports
  its part as missing and exits 1, writing nothing.
- A line 2 that starts with the set-line prefix but is malformed exits 1 and
  writes nothing when it is the part run; in a sibling it is noted and
  ignored, and a complete set beside it still extracts with status 0.
- Unknown arguments to a self-extractor exit 2; `--help` and `-h` exit 0 and
  write nothing.
- A part 02 whose extractor code is replaced by a marker command still yields
  its records, and the marker never runs.
- A 1 GiB file with no newlines, a FIFO and a symbolic link beside a set do not
  stall or change extraction.
- Extracting from the parts directory writes relative to the current
  directory; `-C` writes elsewhere and still finds the parts.
- `-t` reports parts found, missing parts, other sets and each part's files.
- Running a second part after a full extraction changes nothing.
- The bash row runs under macOS `/bin/bash` 3.2, with a binary file whose
  base64 has a line ending in `r`.

## Not covered

- Splitting a single file across parts. A file over the limit is written whole
  in a part of its own.
- A limit on the number of files per part, or on lines rather than bytes.
- Compression. An archive's text is meant to be read as it is.
- Removing earlier output written for a different `-o`.
- Finding parts in directories other than the one the run part is in.
- Locking against two `create` runs writing the same `-o` at once.
- The pre-existing path checks in the extractors (bash has none; Node.js and
  PowerShell compare string prefixes). A separate change.
