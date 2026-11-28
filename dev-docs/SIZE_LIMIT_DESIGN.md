# Design: size-limited archives (`aiar create --max-size`)

28 November 2026. Design only. Written against aiar 0.2.0 (upstream `main`,
`cab0986`).

## Implementations

aiar has two command-line implementations: the Python package and the Rust
port in `rust/`, which promises the same options and byte-identical archives.
Everything here applies to both. The two must produce identical sets for the
same inputs and limit, apart from the random separator and set identifier, and
each CLI's `aiar extract` must behave as specified below. The self-extractor
templates are shared: the Rust copies are generated from the Python ones.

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
2. Files from the same repository stay together in one archive.
3. One archive may hold several repositories.

Derived:

4. Running any one part extracts the whole set: its extractor finds the other
   parts beside it, and reports any that are missing before writing anything.
   Each part still carries a complete extractor, so no separate tool is needed.
5. When everything fits in one part, or the limit is off, the output is the
   same as today's.
6. Output is deterministic for the same inputs and limit, apart from the random
   separator.

## What the GyldanDB release sources show

Measured on the 402 files above, with the bash extractor's 2.3 KiB header:

| Limit | Parts | Repositories split across parts | Files over the limit |
|---|---|---|---|
| 100 KiB | 39 (lower bound 39) | 10 of 25 | 1 (`database.h`, 227 KiB) |
| 256 KiB | 18 | 4 | 0 |
| 512 KiB | 9 | 1 | 0 |
| 1 MiB | 4 | 0 | 0 |

At the 512 KiB default this set needs 9 parts, splits one repository, and no
file is over the limit. Smaller limits split more: at 100 KiB, 10 repositories,
and `database.h` is over the limit. (The 100 KiB part counts were measured
with `database.h` chunked; under the rule below it takes a part of its own, so
the count may differ by one.) So requirement 2 cannot always hold: a
repository bigger than the limit must be split. The design states what it
guarantees instead: **a repository that fits in one part is never split**, and
one that does not fit is split along directory boundaries.

**A file is never split, and never rejected for its size.** A file bigger
than the limit is written whole, in an aiar file (part) of its own that
exceeds the limit. The limit is best effort (decided 28 November 2026).

## Command line

```text
aiar create -o NAME [--max-size SIZE] PATHS...
```

- `--max-size SIZE` sets the largest size in bytes of each output file,
  extractor included. **The default is 512 KiB (524288 bytes) and always
  applies.** SIZE accepts a plain byte count or a suffix: `k`/`Ki`/`KiB`
  (1024), `M`/`Mi`/`MiB`, `KB` (1000), `MB`. `0` or `unlimited` means no limit:
  one file, as aiar 0.2 writes.
- A file that cannot fit in one part even on its own gets a part to itself,
  larger than the limit. aiar warns on standard error, naming the file, its
  size and the part, and the part header says so (see "Part header"). There
  is no option to split such a file or to make it an error.
- Splitting needs `-o`. Writing to standard output an archive that needs more than
  one part is an error, because several files cannot go to one stream. A
  single part that is over the limit only because it holds one large file
  goes to standard output, with the warning. The message
  names `--max-size unlimited`.

Decided 28 November 2026: the limit applies whenever it is not turned off;
`0` or `unlimited` gives one file. The default was first set at 100 KiB and
revised the same day to 512 KiB, which keeps most single-repository archives
in one part and still splits a whole-workspace archive into a few.

Consequence for existing use: a command that makes an archive over 512 KiB now
writes several part files instead of one, and the same archive written to
standard output fails until `--max-size unlimited` is added. This is a visible
change of default, so the release notes must say so. The release is a minor
version: Python 0.2.0 to 0.3.0 (decided 28 November 2026). aiar does not
guarantee backward compatibility, so no option restores the old default.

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
| `release.aiar` (bare) | `release.01of10.aiar` … |
| `release` | `release.aiar.01of10` … |

The rule:

1. If the name has a `.aiar` component followed by more suffixes, the tag goes
   right after `.aiar`.
2. If the last suffix is `.aiar` (bare format), the tag goes before it, so the
   name still ends in `.aiar`.
3. Otherwise `.aiar.NNofMM` goes before the language suffix (`.sh`, `.py`,
   `.js`, `.ps1` and the others `_detect_lang_from_extension` knows), or at the
   end if there is none.

Every part still ends in its language suffix, so `_detect_lang_from_extension`,
which reads only the last suffix, works unchanged. When everything fits in one
part, the file is `-o` exactly, with no tag and no directory (requirement 5).

### A directory for a set

When there is more than one part, the parts go in a directory of their own,
next to where `-o` points. The directory is named after `-o` with every suffix
from `.aiar` on (or every language and `.txt` suffix, when there is no `.aiar`)
replaced by `.aiar-parts`:

```text
-o out/release.aiar.sh.txt
out/release.aiar-parts/release.aiar.01of10.sh.txt
...
out/release.aiar-parts/release.aiar.10of10.sh.txt
```

- The name is never the plain base name (`release/`), because that could be a
  directory being archived, such as a repository called `release`.
- The directory holds only the parts. The extractor's search for the other parts
  is then a scan of its own directory with no unrelated files in it.
- Extraction still writes relative to the current directory, as today, not
  relative to the parts directory. `bash out/release.aiar-parts/release.aiar.01of10.sh.txt`
  run from the workspace root rebuilds the tree in the workspace root.
### Replacing earlier output for the same `-o`

Writing to `-o` today overwrites whatever archive was there. With parts, the
earlier output for the same `-o` may be a single file, a parts directory, or
both, so creation replaces all of it:

- **Earlier parts directory.** Every file in it that carries a set line is
  removed, and the directory with them.
- **Earlier single file at `-o`.** It is replaced, as today, or removed if the
  new output is a parts directory.
- **Anything else is never removed.** If the parts directory holds a file with
  no set line, or a subdirectory, creation fails before writing, lists those
  entries, and leaves everything as it was. The same applies if the file at
  `-o` is not an aiar archive (it has no `SEPARATOR` line) and the new output
  is a parts directory.

The swap is done so that a failure leaves either the old output or the new
one, never a mixture:

1. Write the new set into a fresh sibling directory,
   `release.aiar-parts.new-<set id>/`.
2. Rename the old parts directory to `release.aiar-parts.old-<set id>/`,
   rename the new one to `release.aiar-parts/`, then remove the old one.
3. If creation fails at step 1, remove the fresh directory and leave the old
   output alone.

A crash between the renames leaves a `.new-` or `.old-` directory beside the
parts directory. The next run for the same `-o` reports it and removes it if
it holds only aiar parts.

When the new output is a single file (everything fits, or
`--max-size unlimited`), an earlier parts directory for the same `-o` is
removed by the same rules, so a stale set is never left beside the new
archive.

Names are a convention, not what holds a set together: an upload may rename a
file (`release.aiar.03of10 (1).sh`). The extractor identifies parts by the set
header below, never by name alone.

Parts that end up side by side anyway, such as several sets downloaded into
one folder, are told apart by the set identifier.

## Part header

Line 2 of every part, the first line after the shebang or coding line, is the
set line. Extractors read it to find and check the other parts:

```text
# aiar-set: 6f1c2a9e-0b7d-4e3a-9a51-2d8c4f7e1b30 part 03 of 10 #
```

- The set identifier is a random UUID chosen once per `create` run. Every part
  of one run carries the same one, and no other run does.
- In the Node.js extractor the comment marker is `//`. Readers match the
  pattern `aiar-set: <uuid> part <n> of <m>` anywhere in a part's first 20
  lines, whatever the comment marker.

The lines after it say what the part holds, for a person or a model reading
one part:

```text
# aiar part 03 of 10 of release.aiar.sh.txt, limit 524288 bytes #
# complete: gyldan-catalog gyldan-journal #
# partial: gyldan-engine/include/gyldan/engine (also in parts 04-06) #
```

These lines list every group the part holds in full, and every group it holds
only some files of, with the other parts that group is in.

## Grouping

A **group** is the set of files from one repository:

- The group of a file is its innermost Git working tree (`find_git_root`,
  which aiar already has). A workspace whose members are nested repositories,
  such as a GWZ root, therefore gives one group per member, with the root
  repository's own files as one more group.
- A file outside any repository belongs to the group of the command-line path
  that selected it.

## Packing

1. **Measure exactly.** Render every file's record (separator line plus body,
   with the language's comment prefix, encoded as written) and take its byte
   length. Take the header's length for the language, once without and once
   with the binary supplement. The limit is checked against these real byte
   counts, not estimates.
2. **Make units.** A group that fits in one part (header included) is one unit.
   A group that does not fit is divided by its next directory level, and each
   piece is divided again until every piece fits or is a single file. A single
   file that does not fit is a unit of its own and gets a part of its own.
3. **Place units, first fit, in path order.** Take units in sorted path order
   and put each into the first part with room. An over-limit file's unit
   always opens a new part, and nothing else is added to that part. A part's header is the bash
   header with the binary supplement if any unit in it is binary.

At 100 KiB, first fit reached the lower bound (39 parts) on the measured data,
where filling one part at a time ("next fit") needed 46. It does not keep the pieces
of a split repository in consecutive parts. The header lines above say where
the other pieces are, and nothing in extraction depends on part order.

The limit is best effort: no file is rejected for its size. Even with a limit
smaller than the header plus the smallest record, creation succeeds, with
every file in a part of its own and a warning for each part over the limit.

## Files larger than the limit

A file is the smallest unit and is never divided. One larger than the limit
is written as an ordinary `t:` or `b:` record, alone in its part, so the record
format and every extractor's record handling are unchanged. The part's header
lines say why it is over the limit, here with `--max-size 100KiB`:

```text
# aiar part 05 of 40 of release.aiar.sh.txt, limit 102400 bytes #
# over limit: gyldan-engine/include/gyldan/engine/database.h (232448 bytes, one file) #
```

The `-v` summary and the warning name the same file. Anyone who needs every
part under the limit raises `--max-size` or moves the file to an archive of its
own.

## Extraction

Running any part extracts the whole set: `bash release.aiar.03of10.sh`.
The other self-extractors and `aiar extract release.aiar.03of10.sh` do the
same. A file with no set line is a single archive and extracts as today.

1. **Find the parts.** The extractor reads its own set line, then scans the
   regular files in its own directory (the directory of `$0`, `__file__`,
   `__filename` or `$PSCommandPath`). For each it reads the first 20 lines and
   keeps those with the same set identifier. Today's bash extractor already
   reads its own data from `$0`, so it already knows its own path.
2. **Check the set.** Every part number from 1 to M must be present, and every
   part must give the same M. Problems are reported together, before anything
   is written:
   - missing parts, by number and by the expected name, for example
     `missing parts 04, 07 of 10 (expected release.aiar.04of10.sh, release.aiar.07of10.sh)`;
   - the same part number found in two files: their contents are compared, and
     identical copies are accepted with a note, different ones are an error;
   - files with the same base name but a different set identifier, reported as
     belonging to another set and ignored.
   With anything missing or conflicting the extractor writes nothing and exits
   with status 1.
3. **Extract in part order,** 1 to M, using each part's own data section and
   separator, with the same skip-existing rule as today.

Options, accepted by every self-extractor and by `aiar extract`:

- `--this-part` extracts only the file run, and does not look for others. This
  is how a single part was extracted before.
- `--partial` extracts the parts that are present, in order, after reporting
  the missing ones, and exits with status 2. Groups that reach into a missing
  part are listed as incomplete.
- `-t` (`aiar extract` only, as today) writes nothing. It reports the parts
  found, any that are missing, and the files each part would create.

Running a second part of a set already extracted finds the same set and skips
every existing file, so it changes nothing.

### Bash 3.2

The bash extractor must run on bash 3.2, the `/bin/bash` that macOS ships
(decided 28 November 2026). Linux and Git for Windows ship 5.x, so code
written for 3.2 runs everywhere. That rules out:

- associative arrays (`declare -A`), `mapfile` and `readarray`;
- `${v,,}` and `${v^^}`, `**` globstar, `coproc`, `|&` and `;&`;
- namerefs (`declare -n`), `wait -n`, negative array indices and `${v@Q}`.

Use indexed arrays, `while IFS= read -r` loops, `tr` and `printf %q` instead.
Before bash 4.4, `set -u` treats an empty array as unbound, so either avoid
`set -u` or expand arrays as `${a[@]+"${a[@]}"}`.

The tools it calls differ too: BSD on macOS, GNU on Linux. Use only options
both accept (for example `base64 --decode`, not `-d` or `-D`; no `stat` or
`sed -i`), following the existing extractor's choices.

## Verbose output

With `-v`, after writing it prints one line per part: name, size, number of
files, and the groups complete or partial in it.

## Tests

- Everything fits: the output is byte-identical to the archive made with
  `--max-size unlimited`, apart from the separator.
- `--max-size 0` and `--max-size unlimited` write one file however large; the
  default splits above 524288 bytes; size suffixes parse as specified and
  malformed sizes are rejected.
- No part exceeds the limit, measured on the files written, for each language,
  with and without binary files, except a part holding a single over-limit
  file.
- A group that fits is never split across parts.
- An over-limit group splits only at directory boundaries.
- Extracting all parts in any order rebuilds the input tree exactly.
- A text file and a binary file each over the limit get a part of their own,
  nothing else is placed in those parts, the warning and the "over limit"
  header line name them, and they rebuild exactly.
- A single-part archive over the limit only because of one large file goes to
  standard output with the warning.
- A limit below header plus the smallest record still succeeds: one file per
  part, each over-limit part warned about.
- Standard output fails when splitting would be needed, under the default
  limit as well as an explicit one, and succeeds with `--max-size unlimited`.
- Part names follow the naming table for each row, and every part's language
  is detected from its name.
- Running any one part, in each of the five extractors, extracts the whole set;
  the result equals extracting with `--max-size unlimited`.
- A missing part: nothing is written, the missing numbers and expected names
  are reported, and the status is 1. With `--partial` the present parts are
  extracted and the status is 2.
- A renamed part is still found by its set line.
- A duplicate identical part is accepted; a differing duplicate is an error.
- A part of another set in the same directory is ignored and reported as
  another set.
- A multi-part set is written into `<name>.aiar-parts/`; a single-part archive
  is written to `-o` with no directory.
- Re-running with the same `-o` replaces an earlier parts directory, from a
  set of a different size and from a single-file run, and an earlier single
  file when the new output is a set. Afterwards only the new output exists.
- A parts directory holding a file with no set line, or a subdirectory, makes
  creation fail before anything changes; so does a non-aiar file at `-o` when
  the new output is a set.
- A failure while writing the new set leaves the earlier output unchanged.
- A leftover `.new-` or `.old-` directory is reported and removed on the next
  run.
- Extracting from the parts directory writes relative to the current
  directory.
- `--this-part` extracts only that part.
- Running a second part after a full extraction changes nothing.

## Not covered

- Splitting a single file across parts. A file over the limit is written
  whole in a part of its own.

- A limit on the number of files per part, or on lines rather than bytes.
- Compression. An archive's text is meant to be read as it is.
- Removing earlier output written for a different `-o`.
- Finding parts in directories other than the one the run part is in.
