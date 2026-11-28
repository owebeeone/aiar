# SIZE_LIMIT_DESIGN — SAFETY-AXIS REVIEW, ROUND 2

**Review object:** dev-docs/SIZE_LIMIT_DESIGN.md at bd30ba6, revised after round 1, 28 November 2026
**Baseline:** aiar bd30ba650c8452ffe0c39ad0f2ea7884b83f4846 on main, working tree clean.
- I verified the tuple at the start and at the end of this review.
- I read the full revised design, `dev-docs/SIZE_LIMIT_DESIGN-RemPlan.md`, and `git diff cde666d bd30ba6`.
- I re-read the bash template's CR handling at bd30ba6 (`src/aiar/aiar_base.py:64-69` and `96-98`).
- Since cde666d, nothing under `src/`, `rust/` or `tests/` has changed.
- I did not read the other axis's report. The RemPlan cites it, and I used only the dispositions the RemPlan states.

**Date:** 28 November 2026
**Axis:** Safety. Independent, adversarial, read-only. The other axis runs in parallel; nothing here relies on it. Filed verbatim by the lane owner.

**Verdict: NO-GO.** 0 P0, 0 P1, 1 P2, 1 P3. All 8 round-1 findings are closed. I pre-commit to GO on a revision that resolves P2-4 as specified.

---

## Prior-finding closure table

| ID | Disposition claimed | Verified on corrected tree | Status |
|---|---|---|---|
| P1-1 | Collection excludes `-o`, its parts directory, and the `.new-<uuid>`/`.old-<uuid>` siblings of both (design "Collection", lines 130-141) | Re-traced. Run 1 is `-o release.aiar.sh .` at the default limit, which writes `release.aiar.sh.parts/`. Run 2 excludes that directory and any `.new-`/`.old-` siblings "whether or not they are about to be replaced", in both CLIs. The run-2 file list equals run 1's (Tests, lines 493-495). The secret-file variant has no path into run 2. | Closed |
| P2-1 | The replacement protocol covers all transitions, with rollback, restore-before-delete and leftovers matched by exact UUID (lines 201-252) | Re-traced all three original sequences. Details are below this table. One edge of the protocol is still open and is filed as P3-5. | Closed |
| P2-2 | The parts directory is the full `-o` basename plus `.parts`. Deletion requires the part header to name O's basename (lines 177-191 and 207-209). | Re-traced. `release.sh` gives `release.sh.parts/` and `release.ps1` gives `release.ps1.parts/`. A single-file `release.py` touches neither, and line 539 is now consistent with this. | Closed |
| P2-3 | The set line is recognised only at line 2, in the exact form for its format (lines 261-278) | Re-traced Probe 2. In `outer.aiar`, line 2 is empty and the inner set line is on line 5. The bare file is therefore a single archive and extracts as itself, beside the inner set or elsewhere (Tests, lines 520-521). The "exact" wording introduces a new defect, filed as P2-4. | Closed |
| P3-1 | Discovery reads at most 4096 bytes per file and skips symbolic links, non-regular files and unreadable files (lines 377-383) | Re-traced. A multi-GB file with no newlines costs one 4 KiB read. FIFOs are skipped. This is covered by a test (lines 524-525). | Closed |
| P3-2 | Header lines name only the `-o` basename and archive-relative paths. A group whose root is at or above the base directory is named `.`, and no `..` is written (lines 292-299). | Re-traced `cd repo/sub && aiar create -o /Users/<user>/…/x.aiar.sh .`. The group is named `.` and `-o` appears as `x.aiar.sh` only. A test greps parts for `$HOME` and the base directory (lines 481-482). | Closed |
| P3-3 | Extractors read other parts as data only, and a part of this set in another format is an error (lines 393, 397-398) | Re-traced. A marker command in part 02's extractor code never runs (Tests, lines 522-523). | Closed |
| P3-4 | "Consequence for existing use" and the release notes state that aiar 0.2 extracts one part only, with status 0 (lines 109-111) | Present in the design. | Closed |

How the three P2-1 sequences now resolve:

- **(a) The second rename fails, or the run crashes after the first rename.**
  - On failure, step 3 renames `.old-<id>` back.
  - On a crash, start-of-run recovery step 1 restores the lone complete `.old-`.
  - Leftovers are removed only at steps 4-5, after the new output is in place.
  - A next run that itself fails while writing leaves the restored output intact.
- **(b) The old output is a single file and the new output is a set.** O is renamed to `O.old-<id>` before `D.new` is renamed into place, and O.old is removed only after that. No state has O and D both holding output.
- **(c) The old output is a set and the new output is a single file.** The file is staged as `O.new-<id>` and renamed into place after D is renamed aside. A crash between the two leaves neither O nor D, plus a complete `D.old-`, which recovery restores.

## Changed-range analysis

The diff since cde666d rewrites the design text only. I sorted each change against the RemPlan dispositions:

- **Within the dispositions:**
  - "Collection": M1 / P1-1.
  - The `.parts` naming and the basename check on deletion: M2.
  - The line-2 set line: M3.
  - The four-transition protocol and recovery: M4.
  - Bounded discovery, the no-execute rule, archive-relative names, and the 0.2 note: S-P3-1 to S-P3-4.
- **Other-axis dispositions, assessed here only for safety:**
  - Percent-encoding of header names (C-P1-1). I checked the encoded set against each extractor's line terminators:
    - bash, PowerShell and Python comments end only at LF or CR;
    - JavaScript `//` comments also end at U+2028 and U+2029;
    - U+0085 is a conservative addition.

    Records come after each extractor's `exit` and are not executed. This makes the header lines the only place before the extractor code where a name can appear, which is the place the rule protects. The rule does not widen exposure.
  - 0.3 templates for single archives (C-P2-1). A file with no set line takes no discovery path (line 375), so a single 0.3 archive does not scan its directory.
  - One header variant per set (C-P2-2), and a bounded header budget (C-P2-3).
  - A binary-only size grammar (C-P3-7). This narrows behaviour.
  - The extraction options table (C-P3-5).
  - The Node.js fallback shape (C-P3-8).
- **Scope check.** Every addition traces to operator directives 3 and 5, or to a round-1 finding. None changes a component outside aiar or adds a dependency:
  - The four-transition protocol is the necessary form of directive 5, given P2-1.
  - The encoding rule is necessary because the design itself puts user-controlled names above the extractor code.
  - The binary-only size grammar narrows what directive 1 asked for; it does not widen it.
  - The options table only specifies options that already existed in round 1.
- **No new architectural root cause.** The new P2-4 is a local specification defect in the M3 remedy. The new P3-5 is a missing row in the M4 table.

---

## 0. Evidence base

- **Object and inputs.** The design at bd30ba6 (544 lines) and the RemPlan (54 lines). The round-1 counterexamples, Probe 1 (a sibling parts directory is archived) and Probe 2 (a bare archive of parts has a set line on line 5), were re-traced against the new text. No re-run was needed, because the code is unchanged and the outcome depends only on the text's rules.
- **CR handling in the shipped bash template.**
  - The template comment (`aiar_base.py:66-68`) says every line ends in `#` "to guard against a possible CRLF line ending".
  - The data loop strips a trailing CR from record paths (`aiar_base.py:97-98`).
  - CRLF tolerance is therefore an existing behaviour of the extractors.

## Problem, requirement provenance, and scope

The round-1 assessment stands. The revision restores requirement 2 as "preferably", matching directive 1's wording. It narrows the size grammar and states requirement 5 precisely. Nothing expands the components touched or adds a prerequisite. The deferred items (Node.js multi-part support, the Rust version number) are not assessed. Line 418 now states the open Node.js decision and the fallback shape it would take, which is within scope as shape.

## 1. Findings

### [P2-4] An exact line-2 match without tolerating CR silently turns a CRLF-converted part into a "single archive" that extracts one part with status 0

- **Location.**
  - Lines 275-278: "A file is a part only if its line 2 matches its format's form exactly."
  - Line 375: "A file with no set line is a single archive and extracts as today."
- **Violated invariant.**
  - Requirement 4: running any part extracts the whole set or reports what is missing.
  - The extractors' existing CRLF tolerance (`aiar_base.py:66-68`, `97-98`).
- **Sequence.**
  1. A set named `release.aiar.sh.txt`, the `.txt` form that exists for upload sites, passes through a CRLF-converting step. Examples are Git with `core.autocrlf=true` on Windows, a Windows editor or an upload pipeline. Windows with Git Bash is a target platform under directive 10.
  2. `bash release.aiar.01of09.sh.txt` reads its own line 2 as `# aiar-set: … part 01 of 09 #\r`.
  3. That is not an exact match, so the file is treated as a single archive. It extracts only part 01, prints "Extraction complete." and exits 0.
  4. The Python, Node.js and PowerShell readers do the same when they compare line 2 byte for byte.
- **Impact.** The tree is incomplete and the run reports success. This is the degraded outcome P3-4 documented for aiar 0.2. Under this rule the 0.3 extractor reaches it on its own whenever a part has CRLF line endings. The other CRLF parts are also not recognised by discovery. That failure is loud only when the run part itself matched.
- **Required correction.**
  - Before matching any line 2, in every reader (discovery, the single-archive test and deletion), strip one trailing CR.
  - Treat a line 2 that begins with the format's set-line prefix (`# aiar-set: ` or `// aiar-set: `) but does not otherwise match as an error with status 1, never as a single archive.
- **Closure test.**
  1. Convert every part of a set to CRLF (`unix2dos`).
  2. In each of the six extraction rows, running any part either extracts the whole set or exits 1 with a message.
  3. No row exits 0 having extracted one part.
  4. A part whose line 2 is malformed after the prefix exits 1.

### [P3-5] The transition table has no row for "both O and D exist", and does not state the outcome when the first rename fails or a step-4/5 removal fails

- **Location.**
  - Line 205 says the earlier output "may be … both". The table at lines 232-238 has no such row.
  - Step 3 (line 240) covers only "the rename that moves the new output into place".
  - The "Messages and exit statuses" table (line 125) gives status 1 for "Write or rename failure", without saying whether a removal failure after the commit counts as one.
- **Violated invariant.** The protocol names its state and status after every failure (lines 248-252).
- **Sequences.**
  - **Both exist.** O and D can both exist through user action or a copy. The implementation must then choose an order the text does not give.
  - **The first rename fails.** On Windows, renaming D to `D.old-<id>` fails while another program holds a part open. The text does not say to remove `D.new-<id>` and exit 1, although it implies it.
  - **A removal fails after the commit.** Removing `D.old-<id>` fails after the new output is in place, for example because an antivirus scanner holds it. The run may report status 1 even though the new output is valid.
- **Impact.** This is bounded. No sequence loses a complete copy, given that recovery and step 5 are as written. The risk is divergent Python and Rust behaviour, and a misleading status for scripts.
- **Required correction.**
  - Add the "both" row: rename D and O aside, then move the new output into place.
  - State that a failure of the first rename removes `.new-<id>` and exits 1 with the old output untouched.
  - State that a removal failure after the commit is a warning with status 0, and that the leftover is cleaned by a later run's step 5.
- **Closure test.** Fault-injection rows for each case, with identical statuses and messages in both CLIs.

## 2. Invariant analysis

| Invariant | Status at bd30ba6 |
|---|---|
| Earlier output never reaches a new archive | Holds (Collection). |
| Only output for the same `-o` is replaced | Holds (injective `.parts` name and basename check). The basename comparison must use the percent-encoded form of O's basename, since header names are encoded. This is implied by the text and is not a defect. |
| A failure leaves the old or the new output, never a mixture | Holds for every sequence I tried. The edge rows and statuses are open under P3-5. |
| Leftovers are identified exactly | Holds (canonical-UUID suffix; `D.old-keep` is never touched). An `O.new-<u>` cut off before its `SEPARATOR` line is "reported and left alone" on every run. This is a harmless, diagnosable leftover. |
| A single archive extracts as today | Holds for archives of archives. CRLF parts are broken by P2-4. |
| Nothing is written before the set has been checked; parts are read as data only | Holds. |
| Discovery cost is bounded | Holds. |
| Header text cannot become code | Holds under the encoding rule. |
| No local paths are disclosed in parts | Holds. |
| Path traversal is not widened | Holds. The pre-existing checks are recorded under "Not covered" (lines 542-543). |
| Bash 3.2 and BSD/GNU portability | Implementable. `head -c`, `cmp`, `dirname` and the `[ -L ]`/`[ -f ]`/`[ -r ]` tests exist on all target hosts. Quoting and the `--` rule are stated (lines 435-436). |

## 3. Out-of-scope observations

1. **Pre-existing path checks.** Bash has no traversal check, and Node.js and PowerShell compare string prefixes. The design now records these as a separate change (lines 542-543) and the RemPlan records them as out of scope. They are unchanged and not widened.
2. **Concurrent `create` runs to the same `-o`.** These are now explicitly not covered (line 541). Recovery step 1 run by one process can restore a `.old-` that another process is in the middle of swapping. A lock remains the follow-up.
3. **Recovery can bring back an old set the user deleted.** If a stale `.old-<u>` survived a failed removal and the user later deletes O and D by hand, recovery restores and reports that older set. The next successful run replaces it. This is a reported state, not a loss.

## 4. Risks and next action

- **Blocking: P2-4.** The text fix is to strip one trailing CR before every line-2 match, and to treat a recognisable but malformed set-line prefix as an error.
- **Non-blocking: P3-5.** It should be fixed in the same revision: the "both" row, a first-rename failure rule, and status 0 with a warning for a removal failure after the commit.
- **Next action.** Revise these two passages and add their closure tests to the design's Tests section. I pre-commit to GO on a revision that resolves P2-4 as specified.
