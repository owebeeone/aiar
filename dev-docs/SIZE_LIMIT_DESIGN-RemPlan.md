# Remediation plan: size-limit design, round 1

28 November 2026. Answers [SIZE_LIMIT_DESIGN-ReviewSafety.md](SIZE_LIMIT_DESIGN-ReviewSafety.md)
and [SIZE_LIMIT_DESIGN-ReviewConsistency.md](SIZE_LIMIT_DESIGN-ReviewConsistency.md),
both of the design at `cde666d`. Every finding is resolved in one revision of
[SIZE_LIMIT_DESIGN.md](SIZE_LIMIT_DESIGN.md). The operator approved the
remedies marked "choice" below on 28 November 2026.

The implementation plan is not changed in this round. It will be brought into
line with the design once the design reaches GO, as a separate change.

## Blind convergence

Both reviewers found these independently. Severity is the higher of the two.

| Merged | Safety | Consistency | Root cause |
|---|---|---|---|
| M1 (P1) | P1-1 | P2-6 | Earlier output is not excluded from collection |
| M2 (P2) | P2-2 | P2-5 | Different `-o` names share one parts directory |
| M3 (P2) | P2-3 | P2-4 | Set line matched anywhere in the first 20 lines |
| M4 (P2) | P2-1 | P3-6 | Replacement has no complete swap protocol |

## Dispositions

| ID | Disposition | Design section | Closure test (in the design's Tests) |
|---|---|---|---|
| M1 | Collection excludes `-o`, its parts directory, and every `.new-<uuid>`/`.old-<uuid>` sibling of either, in both CLIs. | Collection | Re-running with `-o` inside the tree archives none of them |
| M2 | Choice: the parts directory is the full `-o` name plus `.parts` (`release.aiar.sh.parts/`), so different `-o` give different directories. Deletion also requires each part's header to name the same `-o` basename. | A directory for a set; Replacing earlier output | Sets for `release.sh` and `release.ps1`, then a single `release.py`, all survive |
| M3 | Choice: the set line is recognised only at line 2, in the exact form for the format. Applies to discovery, the single-archive test and deletion. | Part header | A single archive of a parts directory extracts as itself, beside or away from the inner set |
| M4 | A complete protocol for all four transitions (set to set, file to set, set to file, file to file): stage, rename the old output aside, rename the new in, roll back on failure, and remove the old only after the new is in place. Start-of-run recovery restores a lone complete `.old-` copy. Leftovers are matched by exact UUID suffix and removed only after the run commits. | Replacing earlier output | Fault injection after each step, for each transition, then a failing next run; on Windows with a part held open |
| C-P1-1 | Choice: every name written into a header line (paths and the `-o` basename) has control characters, DEL, U+0085, U+2028, U+2029 and `%` percent-encoded, so no header line can be broken into code. | Part header | Names containing `\n<command>`, `\r` and U+2028, in all four self-extractors, never run the command |
| C-P2-1 | Choice: every archive made by 0.3, single or multi-part, uses the new extractor templates. Requirement 5 becomes: when everything fits, the output is one file at `-o`, with no set line and no tag, and its records are unchanged. The fit check measures the new header. | Requirements; Extraction | A fitting tree equals the `--max-size unlimited` output apart from the separator, in all five formats |
| C-P2-2 | Choice: the header variant (bash binary supplement, Python latin-1 coding line) is chosen once per set from all its records, so every part carries it when any part needs it. | Packing | A bash set with text only in part 01 and binary in part 02 rebuilds fully when part 01 is run |
| C-P2-3 | Choice: header size is bounded by construction. The fixed lines use the widest part number possible (from the number of units). The descriptive lines share a fixed budget of 1024 bytes, and lists that do not fit end with `… and N more`. Packing measures the static header plus that budget. | Part header; Packing | At a limit that each part's units fill exactly, with partial groups, every written part is at most the limit, per language |
| C-P3-1 | The detection claim becomes "detection gives each part the same result as `-o`". The naming rule treats a trailing `.txt` explicitly. | Part names | Naming fixture with `release.sh.txt` and `notes.txt` |
| C-P3-2 | Bare has no extractor: "four self-extractors and both CLIs' `aiar extract`". Bare's set line form is stated. | Part header; Extraction; Tests | Conformance suite has six rows; bare sets are read by both `aiar extract` rows |
| C-P3-3 | Leftovers fixed: the baseline cites `cde666d`; the measurement table is marked as measured with an earlier header and chunking, to be re-measured; "bash header" becomes "the language's header"; requirement 6 names the set identifier; "how a single part was extracted before" corrected. | throughout | The plan's fixture step re-measures the table |
| C-P3-4 | Dispute in part, evidence: on this Mac (macOS 26.6.2) `base64 -d` decodes and `sed 's/\r$//'` leaves a trailing `r` alone, so the existing choices work. The section now says to keep them, and the bash test row covers a base64 line ending in `r`. | Bash 3.2 | Binary round trip under macOS `/bin/bash` with a base64 line ending in `r` |
| C-P3-5 | Decision table for extraction options and statuses; foreign sets are reported by count whatever their names; leftovers holding anything else are reported and left alone. | Extraction; Replacing earlier output | One conformance row per table line |
| C-P3-6 | Merged into M4. | | |
| C-P3-7 | Create-side messages, streams and exit statuses stated. Size grammar made binary-only and case-insensitive (`K`, `KiB`, `M`, `MiB`, `G`, `GiB`; integers only); decimal `KB`/`MB` are rejected with a hint. Synopsis shows `-o` as optional. | Command line; Messages and exit statuses | CLI tests on the exact strings and statuses in both CLIs |
| C-P3-8 | The Node.js decision is marked open, with the fallback shape: a Node.js result needing several parts is an error naming `--max-size unlimited`. | Extraction | Present in the design; tested once decided |
| C-P3-9 | Tests added for header lines, `-v`, `-t` on sets, `--partial` listings, grouping by operand, determinism, bash 3.2 execution and Python/Rust set parity. | Tests | Each rule maps to a test |
| S-P3-1 | Discovery reads at most the first 4096 bytes of each candidate, skips symbolic links, non-regular and unreadable files. | Extraction | A 1 GiB file with no newlines beside a set does not slow extraction |
| S-P3-2 | Header lines name only the `-o` basename and paths relative to the archive's base directory; a group whose root is at or above it is named `.`. | Part header; Grouping | No part contains the absolute base directory, `$HOME` or the `-o` directory |
| S-P3-3 | Extractors read other parts as data only, never execute, source or import them, and reject a part whose format differs from the running one. | Extraction | A part 02 whose extractor code is replaced by a marker command extracts its records without running it |
| S-P3-4 | "Consequence for existing use" and the release notes say that aiar 0.2 extracts one part only, with status 0. | Consequence for existing use | Release notes and README state it |

## Out of scope, recorded

- Safety section 3: the bash extractor's missing traversal check, and the
  Node.js and PowerShell prefix checks. Pre-existing; a separate change.
- Concurrent `create` runs to the same `-o`. A lock is a later change.
