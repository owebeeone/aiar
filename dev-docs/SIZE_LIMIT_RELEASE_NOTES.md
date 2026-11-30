# Release notes: size-limited archives (aiar 0.3.0, Rust CLI 0.3.0)

Draft for the next minor release of both lines: the Python package goes from
0.2.0 to 0.3.0, and the Rust CLI from 0.1.0 to 0.3.0 (decided 30 November
2026, so both carry the same number). aiar makes no backward-compatibility
guarantee between these versions.

## Changed default: archives over 512 KiB become a set

`aiar create` now limits the size of each output file to 512 KiB (524288
bytes), extractor included. This applies to every run unless turned off.

- A command that made an archive over 512 KiB now writes a **parts
  directory**, `<-o>.parts/`, holding several smaller archives (parts),
  instead of one file. Pass `--max-size unlimited` (or `0`) for one file.
- **Standard output** works only for a single file. Without `-o`, a run that
  needs several parts fails with status 1 and writes nothing; add `-o`, or
  `--max-size unlimited`.
- **aiar 0.2's `aiar extract`**, given one part of a set, extracts that part
  only and reports success. Recipients of a set need the parts' own
  extractors, or `aiar extract` 0.3 or later.

## New

- `aiar create --max-size SIZE`: a whole number of bytes, optionally with a
  binary unit (`B`, `K`/`KiB`, `M`/`MiB`, `G`/`GiB`, any case); `0` or
  `unlimited` for no limit. Decimal units, fractions and negative numbers are
  usage errors (status 2).
- Sets keep each Git repository in one part when it fits, split larger ones
  along directories, and never split or reject a file: a file over the limit
  gets a part of its own, with a warning. Each part's header lists the
  repositories it holds completely or in part.
- Running any part, with its own extractor (bash, Python, Node.js,
  PowerShell) or `aiar extract`, finds the other parts beside it, checks the
  set and extracts it all. New options: `--this-part`, `--partial` (status 3
  when parts are missing), and for self-extractors `-h`/`--help`.
  `aiar extract -t` lists the parts of a set.
- Re-running `aiar create` with the same `-o` replaces earlier output safely,
  removes only aiar output for that `-o`, and never archives its own output.
- `-v` on `create` prints a summary line for each part.
- Both CLIs produce identical sets and print the same messages.

## Also changed

- Every 0.3 archive, single or multi-part, carries the 0.3 extractors. Records
  are written exactly as before.
- Self-extractors now reject unknown arguments (status 2); 0.2's ignored them.
- The bash extractor runs on bash 3.2 (macOS `/bin/bash`).
- `aiar extract` recognises the Python and PowerShell formats by their
  records, not by the extractor's function names.

## Known limitations

- Python will not run a part that starts with a UTF-8 BOM and declares
  latin-1 (a set holding text that is not UTF-8); Node.js will not run any
  script whose `#!` line follows a BOM. `aiar extract` reads both.
- Self-extractors report a part re-saved as UTF-16 and ask for UTF-8;
  `aiar extract` decodes it.
- The limit is best effort: a part holding one file larger than the limit
  exceeds it.
