# SIZE_LIMIT_DESIGN — CONSISTENCY-AXIS REVIEW, ROUND 3 (final)

**Review object:** `dev-docs/SIZE_LIMIT_DESIGN.md` at d5f25cb, revised 28 November 2026. The round-2 object was bd30ba6.
**Baseline:** aiar d5f25cbc58b26083e6ad32b0055ed540427f4264 on `main`, working tree clean. I checked this at the start and again at the end and found no change. I read the following with `git show` / `git diff`:
- `git diff bd30ba6 d5f25cb -- dev-docs/SIZE_LIMIT_DESIGN.md`;
- `git show d5f25cb:dev-docs/SIZE_LIMIT_DESIGN.md | cat -n`;
- `SIZE_LIMIT_DESIGN-RemPlan-2.md` at d5f25cb.

The commit range changed only dev-docs. No code changed, so the code evidence from rounds 1 and 2 still applies.
**Date:** 28 November 2026
**Axis:** Consistency, with the Surface section, limited to the changed parts. Independent, adversarial, read-only. The other axis runs in parallel and nothing here relies on it. The lane owner files this report verbatim.

**Verdict: GO.** There are no open P0, P1 or P2 findings. Three new P3 findings are open: N3-P3-1 to N3-P3-3. None is architectural, and each can be fixed in the text before or during the implementation plan's alignment.

---

## Prior-finding closure table

| ID | Disposition claimed | Verified on corrected tree | Status |
|---|---|---|---|
| N-P2-1 CRLF part treated as a single archive | R1: BOM ignored, one trailing CR removed, UTF-16 decoded in `aiar extract`; a malformed prefix is an error | **Original counterexample re-traced.** A bash part is converted to CRLF. Its line 2 is `# aiar-set: <uuid> part 01 of 03 #\r`. Removing one CR leaves an exact match (lines 285–289), so it is recognised as a part. Discovery applies the same normalisation (lines 410–411). Python, PowerShell, Node.js and bare behave the same. Silent single-part extraction can no longer happen. A line 2 that starts with the prefix but is malformed now exits 1, not 0 (lines 290–292). **Prefix check against single archives.** No 0.3 single archive can trip the new error, because none has line 2 starting with `# aiar-set: ` or `// aiar-set: `. Their line 2 is: bash `# aiar: AI Archive…`; Python `import sys…` or a blank line; Node.js, PowerShell and bare a blank line. **Test.** Lines 564–568. **Residual.** The UTF-16 clause in the test has no rule behind it; see N3-P3-1. | Closed |
| N-P3-1 reserve moves the one-file threshold | Packing step 0 | The single-file output is now measured without a set line or descriptive lines (lines 356–360). The test at lines 492–494 is satisfiable. The step 0 wording opens a new gap for a lone over-limit file; see N3-P3-2. | Closed |
| N-P3-2 usage status 1 vs 2; unknown arguments | Status 2 everywhere; `--partial` with parts missing exits 3; unknown argument exits 2; `--help` exits 0 | The table and the note at lines 434–443 agree with the create table (status 2) and with argparse. The status-2 collision with `--partial` is gone. Tests are at line 571. `-h` is covered in N3-P3-3. | Closed |
| N-P3-3 bytes vs code points in encoding | Byte-level rule, upper-case `%XX`, comparison of encoded forms | Lines 313–322 define the encoding on bytes, as Python's surrogateescape and Rust's byte slices both store them. A lone 0x85 becomes `%85`, and U+2028 becomes `%E2%80%A8`. Deletion compares encoded forms. The parity test is at lines 522–524. Invalid UTF-8 bytes are now encoded, so header lines no longer put raw non-UTF-8 bytes into Python source. | Closed |
| N-P3-4 no "both O and D" row | R2: two rows added; rule for single-file leftovers | **Original counterexample re-traced: 0.3 set, then 0.2 single file, then 0.3 re-run.** A re-run to a set renames D, then O, aside and moves the new D in. A re-run to one file renames D aside and renames the new O over O. Step 3's reverse-order undo restores both if a rename fails. Step 4 removes both `.old-` entries. **Crash case.** If the run crashes between D→`D.old` and the rename over O, O (old) remains and `D.old` stays complete. Step 5 removes `D.old` on the next run. **Leftovers.** Single-file leftovers qualify only if they are aiar archives (lines 212–214). | Closed |
| Round 1: P1-1, P2-1 to P2-6, P3-1 to P3-9 | (round-1 dispositions) | I re-checked these against the changed text. The encoding is stronger. Line-2-only recognition still holds: the prefix error cannot fire on any existing single archive, and the "archived parts directory" case still extracts as itself (test at line 562). R5, the set-wide header variant, the header budget, `.parts` naming, the Collection exclusion and the swap protocol are unchanged or stronger. The extraction-table statuses were renumbered consistently. | Still closed |

## Changed-range analysis

Changes since bd30ba6, all within the RemPlan-2 dispositions:
- **Messages table.** Two rows now separate a failure before the swap (status 1) from a failure to clean up after the swap (status 0, warning).
- **Replacing earlier output.** A rule for single-file leftovers was added, along with two "both" rows. Step 3 is now a general reverse-order undo, and step 6 handles cleanup after the swap. The invariant was reworded: "a run that completes leaves only the new output".
- **Part header.** A Recognition paragraph was added, and the encoding rule is now byte-level.
- **Packing.** Step 0 was added.
- **Extraction.** Discovery now uses the same normalisation. The options table gives `--partial` with parts missing status 3, `--this-part` with `--partial` status 2, unknown arguments status 2 and `--help` status 0, and the note on status 2 was added.
- **Tests.** Tests were added for each of these changes.

Nothing falls outside the dispositions.

**Scope and necessity of what this round adds, against the operator directives:**
- **`--partial` exit status 2 → 3.** This keeps status 2 meaning a usage error, as it does in argparse and `create`. It narrows ambiguity and adds no capability. Accepted.
- **Self-extractors reject unknown arguments and handle `--help`.** Once extractors take options (needed for R4 recovery), a mistyped option such as `--partail` would otherwise run a full extraction silently. Directive 8 waives backward compatibility. Accepted as necessary.
- **Packing step 0.** This is the remedy for N-P3-1 and serves directive 2 and R5. Accepted.
- **Byte-level encoding.** This serves directive 9: Python and Rust must produce identical bytes. Accepted.
- **Post-swap cleanup failure returns status 0.** This follows from "the new output is in place". It is consistent with the operator's best-effort stance. Accepted.

**New architectural root cause: none.** Each of the three new findings below is a gap in wording or the rule table, and each can be fixed in the text.

---

## 0. Evidence base

- **Changed design lines at d5f25cb:**
  - 90–97: Command line, stdout and over-limit text;
  - 117–128: messages table;
  - 209–264: replacement;
  - 285–295: recognition;
  - 313–322: encoding;
  - 356–360: Packing step 0;
  - 405–412: discovery;
  - 428–443: options table and note;
  - 489–575: tests.
- **Code facts used:**
  - The bash header ` #` CRLF guard and the bash `\r` strip (aiar_base.py:66–69, 97–98, 662–666).
  - `aiar extract` decodes UTF-16 and strips BOMs (aiar_base.py:870–874).
  - Line 2 of every 0.2/0.3 single-archive template: bash `# aiar: AI Archive…` (rust/src/templates/bash.txt:2); Python `import sys…` or blank; Node.js, PowerShell and bare blank.
  - argparse usage errors exit with status 2.

## Problem, requirement provenance, and scope

The problem, the requirements and how they trace to directives 1–10 are unchanged from rounds 1 and 2. The additions in this round are assessed above and are each justified by necessity or a directive. No component outside the aiar repository is touched.

Deferrals are respected:
- Node.js multi-part support: the outcome stays open and its fallback form is stated.
- The Rust version is not addressed.

The implementation plan is out of scope by decision, so this report contains no plan/design divergence findings.

## 1. Findings

### [N3-P3-1] No rule tells a self-extractor how to identify a UTF-16 sibling, which the test says must be "reported as unreadable … never as missing"

- **Location:** Recognition, lines 285–289: self-extractors do not decode UTF-16. Discovery, lines 408–411: "unreadable" means files that cannot be read, and those are skipped. Test, lines 566–568.
- **Violated invariant:** Every test must follow from a stated rule.
- **State sequence:**
  1. Part 02 of a three-part set is re-encoded to UTF-16 by PowerShell `>`.
  2. `bash part01.sh` reads part 02's first 4096 bytes. Line 2 does not match, because the file is UTF-16 and is not decoded.
  3. Part 02 is not a part, so part number 02 is missing. The rules lead to `missing parts 02 of 03 (expected …)`, status 1.
  4. The test requires "reported as unreadable … never as missing". No rule says how a self-extractor detects UTF-16 (for example, a `FF FE` or `FE FF` BOM) or what it reports.
- **Related ambiguity:** "a malformed prefix is an error (status 1)" is stated for the run part. For a sibling it is unclear whether it blocks extraction or is ignored.
- **Impact:** The test cannot be satisfied as written. Implementers will differ, which breaks the six-row conformance suite. The user-visible effect is limited to a misleading message: nothing is written and the status is 1 in every reading.
- **Required correction:** Choose one of the following:
  - State that self-extractors recognise a UTF-16 BOM on a candidate and report it as `<name>: UTF-16, re-save as UTF-8 or use aiar extract`, alongside the missing-part report.
  - Reword the test to expect a missing-part report.

  In either case, state how a sibling with a malformed prefix is treated.
- **Closure test:** The UTF-16 sibling and malformed-prefix sibling rows produce the stated message and status in all six rows.

### [N3-P3-2] Step 0 sends a lone over-limit file into "pack into a set", which conflicts with the rule that it goes to standard output as a single file

- **Location:**
  - Packing step 0, lines 358–360: "If that is at most the limit … write one file. Only otherwise pack into a set."
  - Command line, lines 96–97: "A single part that is over the limit only because it holds one large file still goes to standard output."
  - The matching test.
- **Violated invariant:** A one-part result is one file at `-o` with no set line (R5, line 43), or it goes to standard output.
- **State sequence:**
  1. Run `aiar create -o big.sh database.h` with `--max-size 100k`.
  2. Step 0's single-file output is over the limit, so step 0 says to pack into a set.
  3. Packing yields M = 1.
  4. The text does not say whether the output is then `big.sh` or `big.sh.parts/big.aiar.1of1.sh` with a set line and an `over limit:` line.
  5. Without `-o`, the stdout rule implies a single file, but step 0 says "set".
- **Impact:** User-visible output differs between readings, and the Python/Rust parity test would fail if the two implementations read it differently.
- **Required correction:** State that a packing result with M = 1 is written as one file at `-o` (or to standard output) with no set line, together with the over-limit warning.
- **Closure test:** A single over-limit file with `-o` and without it, in both CLIs, gives one file with no set line, the warning, and status 0.

### [N3-P3-3] Self-extractors give `--help` status 0 but treat `-h` as an unknown argument with status 2

- **Location:** Options table, lines 438–439. Only `--help` is listed.
- **Problem:**
  - `aiar` and `aiar extract` accept `-h` through argparse. A user who types `bash part.sh -h` gets "unknown argument", status 2. Users would expect `-h` and `--help` to be equivalent.
  - The table also leaves open whether `--help` alone suppresses extraction. It probably does, because the row says "usage message".
- **Impact:** A small first-day surprise. It is P3, not P2, because directive 8 places no compatibility constraint on fixing it later.
- **Required correction:** List `-h` with `--help`, or state that it is deliberately excluded. Also state that help writes nothing.
- **Closure test:** A table row for `-h` in each of the four self-extractors.

## 2. Invariant analysis

| Invariant | Status at d5f25cb |
|---|---|
| Archived content and paths are never executed | Holds; strengthened by byte-level encoding |
| R4: any part extracts the whole set, or reports missing parts before writing | Holds, including for CRLF and BOM transport. The UTF-16 message for self-extractors is unspecified (N3-P3-1) |
| R5: a fitting result is one file with unchanged records | Holds (step 0). The lone over-limit case is unspecified (N3-P3-2) |
| The header size does not depend on packing, and the limit is measured on real bytes | Holds |
| Replacement leaves a complete old or new output, and a completed run leaves only the new output | Holds for all six transitions, including "both", with reverse-order undo |
| Usage errors are status 2 everywhere | Holds, except for the `-h` gap (N3-P3-3) |
| Python/Rust parity | Holds structurally, and name encoding is now byte-defined |

## 3. Surface (changed parts only)

1. **Statuses.**
   - `bash part.sh --partial` with part 02 missing reports the missing part, extracts the parts present and exits 3.
   - `--this-part --partial` exits 2 with usage, like any argparse misuse.
   - A cleanup failure after the swap exits 0 with a warning naming the leftover. A later run removes it, so I do not need to act.

   I had to guess at nothing here.
2. **Unknown arguments.**
   - `bash part.sh --partail` exits 2 with usage and writes nothing.
   - `bash part.sh --help` exits 0.
   - `bash part.sh -h` exits 2. This is the one guess point (N3-P3-3).
3. **CRLF-transported parts.**
   - A set pasted through a Windows editor is found and extracted in full by any part, with status 0.
   - A part re-saved as UTF-16 works with `aiar extract`.
   - Run through a self-extractor, the text does not settle whether I am told "missing" or "UTF-16" (N3-P3-1). In both readings I am not misled into thinking extraction succeeded: nothing is written and the status is 1.

## 4. Risks and next action

- **Risk.** Low. The three P3 findings affect messages and one output-shape edge case. None risks data loss, silent partial extraction or code execution.
- **Next action.** Fold N3-P3-1 to N3-P3-3 into the text when the implementation plan is brought into line with the design: a one-line rule for each, plus the stated test rows. No further review round is needed for them under this axis.
- **Recorded, not changed.** The pre-existing Python self-extractor compile failure on non-UTF-8 archived paths in the data section is unchanged, and it remains out of scope as recorded in RemPlan-2.
