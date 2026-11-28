# SIZE_LIMIT_DESIGN — CONSISTENCY-AXIS REVIEW, ROUND 2

**Review object:** dev-docs/SIZE_LIMIT_DESIGN.md at bd30ba6, revised 28 November 2026. The round-1 object was the same file at cde666d.
**Baseline:** aiar bd30ba650c8452ffe0c39ad0f2ea7884b83f4846 on `main`, working tree clean. I checked the tuple at the start and again at the end, and it did not change.
- **How sources were read:** the design with `git show bd30ba6:dev-docs/SIZE_LIMIT_DESIGN.md | cat -n`, and the remediation plan as `SIZE_LIMIT_DESIGN-RemPlan.md` at bd30ba6.
- **Diff scope:** `git diff --stat cde666d bd30ba6` shows that only dev-docs changed. No code was touched in `src`, `rust`, `tests` or `README.md`, so the round-1 code evidence still applies.
- **macOS check:** run on this host (macOS 26.6.2) using pipes only.

**Date:** 28 November 2026
**Axis:** Consistency, with the Surface section. Independent, adversarial, read-only. The other axis runs in parallel and nothing here relies on it. Filed verbatim by the lane owner.

**Verdict: NO-GO.** No P0 or P1 findings. There is 1 new P2 (N-P2-1) and 4 new P3s (N-P3-1 to N-P3-4). All 16 round-1 findings are closed. The only blocker is N-P2-1, which a bounded change to the text fixes. I pre-commit to GO on a revision that resolves N-P2-1 as specified.

---

## Prior-finding closure table

| ID | Disposition claimed | Verified on corrected tree | Status |
|---|---|---|---|
| P1-1 header-line code injection | C-P1-1: names are percent-encoded | I re-traced the file name `big\ntouch /tmp/pwned #` and a directory with `\n` through the `over limit:` and `partial:` lines (design lines 292–299). The newline becomes `%0A`. CR, U+2028 and U+2029 (the JS line terminators) and U+0085 are also encoded. Names are now relative to the archive and only the basename of `-o` is used. The test at line 478–482 covers all four extractors. One residual ambiguity is filed as N-P3-3. | Closed |
| P2-1 R5 versus changed templates | C-P2-1: every 0.3 archive uses the 0.3 templates, and R5 is restated | R5 (lines 43–45) and Templates (lines 308–310) now say the same thing, and the test at line 455 is satisfiable. A boundary side effect is filed as N-P3-1. | Closed |
| P2-2 per-part binary supplement | C-P2-2: the header variant is chosen once per set | I re-ran the counterexample (text-only part 01, PNG in part 02) against lines 312–318. Every bash part now carries the supplement, so part 01 can extract part 02's `b:` record. The test is at line 483. | Closed |
| P2-3 header size depends on the packing result | C-P2-3: a fixed 1024-byte budget plus the widest part line | Lines 300–304 and Packing step 1 (lines 333–338) make the header size independent of packing, so the "fill exactly" test at line 461 is satisfiable. | Closed |
| P2-4 set line matched anywhere in the first 20 lines | M3: line 2 only, in the exact form | I re-traced a single bare archive of a parts directory. Its line 2 is blank, and inner text is never read (lines 275–278). The test is at line 520. | Closed. The exact-match rule introduces N-P2-1. |
| P2-5 different `-o` names share one directory | M2: `<basename>.parts`, and deletion checks the named `-o` | `release.sh.parts` and `release.ps1.parts` are distinct. Deletion also requires `of <O basename>` (lines 207–209). The test is at line 496. | Closed |
| P2-6 earlier output archived again | M1: the Collection section | Lines 132–141 exclude the parts directory and the `.new-` and `.old-` entries for both O and D. The test is at line 493. | Closed |
| P3-1 language-detection claim and `.txt` | C-P3-1 | I checked each table row against rule 3 and against `_detect_lang_from_extension`. `release.sh.txt` becomes `release.aiar.01of10.sh.txt`, and `notes.txt` becomes `notes.aiar.01of10.txt`. Both give None, the same as `-o`. `release` gives None both ways. | Closed |
| P3-2 bare treated as having an extractor | C-P3-2 | Lines 16–17 and 511 now say "four self-extractors" with six test rows. The bare set-line form is at line 268. | Closed |
| P3-3 revision leftovers | C-P3-3 | The baseline is `cde666d`. The table is marked illustrative (lines 51–54), R6 names the set identifier, the "bash header" wording is gone, and so is "extracted before". | Closed |
| P3-4 base64/sed contradiction | C-P3-4, disputed in part with evidence | I re-ran it on macOS 26.6.2. `printf 'aGVsbG8=\n' \| base64 -d` prints `hello`. `sed 's/\r$//'` keeps `abcr` and strips the CR from `xyz\r`. The text (lines 438–443) now matches both the code and the evidence, and the test is at line 530. I accept the dispute, and I withdraw my round-1 hypothesis. | Closed |
| P3-5 extraction semantics | C-P3-5: options table | The table at lines 400–409 settles the `--partial` status, foreign sets (counted whatever their names), and how the flags combine with `-C`, `--include` and `--exclude` (lines 411–413). Leftover handling is at line 245. The status-code inconsistency it adds is filed as N-P3-2. | Closed |
| P3-6 swap failure paths | M4 | I re-traced a crash between the renames for set→set, file→set and set→file. In each, the first rename leaves a complete `.old-<id>`, and recovery step 1 (lines 222–224) restores it. A failed rename into place rolls back (step 3). Removing the single file at `-o` is now part of the transition. The gap in the "both O and D" case is filed as N-P3-4. | Closed |
| P3-7 create messages, streams and statuses | C-P3-7 | The table at lines 117–125 covers this, and line 127 sends `-v`, `Adding:` and warnings to stderr. The synopsis (line 77) shows `-o` as optional. The size grammar is stated in full. | Closed |
| P3-8 Node.js open decision | C-P3-8 | Lines 418–421 mark the decision as open and give the fallback shape. | Closed |
| P3-9 rules without tests | C-P3-9 | Tests were added for header lines (478), `-v` (489), `-t` (528), the options table (516), grouping by operand (466), determinism and parity (486–487), and bash 3.2 (530). | Closed |

## Changed-range analysis

These sections are new or rewritten:
- Implementations note (lines 16–17)
- R2, which now says "preferably", matching the operator's own word
- R5 and R6
- Measurements caveat
- Command line and size grammar
- Consequence for existing use
- Messages and exit statuses
- Collection
- Part names, with two rows added and rule 3 extended
- `.parts` directory
- Replacing earlier output, rewritten as a protocol
- Part header, with exact forms, encoding and budget
- Templates
- Packing
- Extraction, with discovery limits, the data-only rule, the options table and the Node.js note
- Bash 3.2
- Verbose output
- Tests, restructured
- Not covered, with two items added

Each change maps to a disposition in the remediation plan, with these exceptions:
- The bash-quoting guidance (lines 435–436) and the safety-axis items S-P3-1 to S-P3-4 come from the other review's dispositions. They are in the plan's table, and I did not evaluate them on their merits.
- "Locking" and "pre-existing path checks" (lines 541–543) are recorded as out of scope, as the plan says.

**Scope reassessment of the added remedies against the operator directives:**
- **Binary-only, case-insensitive size grammar.** Directive 2 says "100ki" and "100kiB". Rejecting `KB` narrows the interface rather than widening it, and it removes the round-1 ambiguity. Accepted.
- **Create messages and statuses table.** It specifies behaviour the feature necessarily has. No new capability. Accepted.
- **Extraction options table.** `--this-part` and `--partial` are recovery paths that R4's write-nothing rule makes necessary. The table only fixes their semantics. Accepted.
- **`.parts` directory name.** Directive 4 calls for a directory for multiple parts. The name is the remedy for P2-5. Accepted.
- **Recovery and staging protocol.** Directive 5 asks for the old directory to be removed. A safe removal needs this protocol. Accepted.

No change adds a dependency or touches code outside the authorised repository.

**New architectural root causes:** none. The one new P2 is a recognition-rule wording defect introduced by the M3 remedy. It is not architectural.

---

## 0. Evidence base

- **Design and plan line numbers:** the design at bd30ba6 (`cat -n`) and the remediation plan at bd30ba6.
- **Code facts, unchanged since cde666d:**
  - The bash header gives every line a ` #` ending "to guard against a possible CRLF line ending" (aiar_base.py:66–69 and 662–666).
  - The bash extractor strips `\r` from paths (aiar_base.py:97–98).
  - `aiar extract` matches records with `\r?\n` (aiar_base.py:903 and 972). It decodes UTF-16 and strips a UTF-8 BOM before parsing, because "PowerShell's `>` writes UTF-16 or a BOM" (aiar_base.py:870–874).
  - `--lang` choices and argparse usage errors exit with status 2 (argparse default; `create_parser.error` at aiar_base.py:1226 and 1233).
  - Python's latin-1 coding line is chosen from file contents only (`_has_non_utf8_text`, aiar_base.py:548–561).
  - Paths in records are written raw, as `str` with surrogateescape in Python (aiar_base.py:585 and 608) and as bytes in Rust.
- **macOS 26.6.2 checks:** I ran the `base64 -d` and `sed` checks listed in the closure table above.

## Problem, requirement provenance, and scope

The problem, the requirements and their trace to directives 1–10 are unchanged from round 1 and still hold. R2 now says "preferably", which matches the operator's own word in directive 1.

The scope reassessment of the added remedies is under "Changed-range analysis" above. All of them are justified by necessity or narrow the interface. None widens it.

The two deferrals (Node.js multi-part support and the Rust version) are respected. The Node.js shape is now stated.

The implementation plan is out of scope this round by decision, so I do not report plan/design divergence.

## 1. Findings

### [N-P2-1] Exact matching of line 2 rejects a part whose line endings became CRLF, and the part then silently extracts alone with status 0

- **Location:**
  - Part header, lines 261 and 275–278: "A file is a part only if its line 2 matches its format's form exactly."
  - Extraction, lines 374–375: "A file with no set line is a single archive and extracts as today."
  - Discovery, lines 381–382.
- **Violated invariants:**
  - R4: running any part extracts the whole set, or reports the missing parts before writing.
  - The existing CRLF-tolerance invariant. Every extractor deliberately survives CRLF conversion: the bash ` #` guard, the `\r` strip, and `\r?\n` in `aiar extract`. `aiar extract` also undoes UTF-16 and BOM re-encoding.
- **State sequence:**
  1. Create a set. The bash set line is `# aiar-set: <uuid> part 01 of 03 #`.
  2. It is pasted or uploaded through a channel that converts LF to CRLF, such as Windows Notepad or a browser textarea. This is the transfer scenario the format exists for.
  3. Line 2 is now `… #\r` and does not match exactly.
  4. `bash release.aiar.01of03.sh` decides it has no set line and treats it as a single archive. It extracts only part 01 and prints "Extraction complete." with status 0. Parts 02 and 03 are never mentioned.
  5. The same happens with `aiar extract`, and with the Python, PowerShell and Node.js extractors under the same conversion.
  6. In a second case, PowerShell `>` re-encodes a sibling part to UTF-16. Discovery reads its raw bytes, finds no match, and reports the part missing. That is diagnosable but wrong, because `aiar extract` can read the part.
- **Impact:** Silent incomplete extraction with a success status. The user gets a partial tree and no warning. This is the failure R4 was written to prevent, and it occurs on the routine Windows path (directive 10).
- **Required correction:**
  - Define line 2 matching after removing one trailing `\r`.
  - Define a UTF-8 BOM on line 1 as ignored. In `aiar extract`, also define matching on UTF-16 input after the same decoding it already does.
  - State that discovery applies the same normalisation to candidate files.
- **Closure test:** Convert each part of a three-part set to CRLF, in each of the four extractor formats plus a bare set, and run part 01 through all six rows. Each must find all three parts and extract the full tree with status 0. A second case uses one UTF-16 sibling and `aiar extract`. It must find that sibling, or report it as unreadable rather than missing.

### [N-P3-1] The reserved header budget moves the one-file threshold below the limit, which contradicts the "default splits above 524288 bytes" test

- **Location:**
  - Packing step 1 (lines 333–338) and step 2 (line 339): "a group that fits in one part (header included)", measured with the set line, the widest part line and the 1024-byte budget.
  - R5 (lines 43–45): a single file has no set line and no descriptive lines.
  - Test, line 459.
- **Problem:** A tree whose single-file output is, say, 524000 bytes fits under the limit. It fails the fit check, because that check adds about 1.2 KB of header that a single file never carries. So it is written as a two-part set. The test's "splits above 524288 bytes" cannot hold in the range from (limit − reserve) to the limit.
- **Correction:** Either decide "everything fits" by the actual single-file size, header without set lines, or restate the test as "splits when the single-file size plus the set-header reserve exceeds the limit".
- **Closure test:** A tree whose single-file output is a few bytes under 524288 must give one file, or must give the documented behaviour.

### [N-P3-2] Usage-error status for extraction is 1, but 2 for creation, and unknown self-extractor arguments are unspecified

- **Location:** The options table (line 408) gives `--this-part with --partial | usage error | 1`. The create table (line 123) gives usage errors status 2, which is also argparse's status for `aiar extract`'s existing usage errors.
- **Problem:**
  - The same class of error gets different statuses depending on the subcommand.
  - An argparse-based `aiar extract` with a mutually exclusive group would naturally exit 2, so the design either contradicts its own CLI convention or requires custom handling.
  - What a self-extractor does with an unknown argument (`bash part.sh -t`, `--help`) is not stated. Today's extractors ignore arguments.
- **Severity:** P3 rather than P2, because aiar explicitly does not guarantee backward compatibility (directive 8). A later fix does not break any promise.
- **Correction:** Use status 2 for all usage errors, or state why extraction differs. Also state what the self-extractors do with unknown arguments.
- **Closure test:** A table row per case, in the six extraction rows.

### [N-P3-3] The name-encoding rule mixes bytes and code points, which leaves non-UTF-8 names and the deletion comparison unspecified for parity

- **Location:** Lines 296–299, and the deletion rule at lines 207–209 ("names O's basename").
- **Problem:**
  - The rule lists "bytes below 0x20, DEL" next to "U+0085, U+2028, U+2029". Paths are surrogateescape `str` in Python and bytes in Rust (aiar_base.py:585 and 608). For a name that is not valid UTF-8, the rule does not say whether a lone byte 0x85 is encoded, or whether bytes of 0x80 and above are left raw. Python and Rust can therefore emit different headers, which breaks the parity requirement in the Implementations section.
  - Deletion compares the header's encoded `-o` name with O's basename, but the design does not say whether the comparison is made after encoding or after decoding.
  - None of this reopens P1-1. Every character that ends a line in any of the four extractors is covered in either reading.
- **Correction:** Define the encoding over the name's bytes. For example, percent-encode every byte below 0x20, 0x7F and `%`, every byte of 0x80 and above that is not part of valid UTF-8, and the UTF-8 sequences for U+0085, U+2028 and U+2029. State that deletion compares encoded forms.
- **Closure test:** A parity test with a file name containing a lone 0x85 byte and a `%`. Python and Rust headers must be byte-identical, and re-creation to that `-o` must remove the old set.

### [N-P3-4] The transition table has no row for old output at both O and D, which line 205 says can exist

- **Location:**
  - Lines 203–205: the earlier output "may be a single file at O, a set in D, or both".
  - The transition table at lines 232–238 has rows for D, O and none only.
  - Line 245, step 5: "aiar output for this `-o`" is defined only for files in D. It is not defined for a single-file leftover such as `O.old-<u>`.
- **State sequence:** Make a set with 0.3 at `-o release.sh`, then a single file to the same `-o` with 0.2. Both O and D now exist. A 0.3 re-run has no specified steps. Lines 248–252 promise "at most one of O and D holds output", but nothing in the protocol establishes that from this starting state.
- **Correction:** Add a "both" row. For example: rename both aside, rename the new output in, then remove both. Also define the test for a single-file leftover (it is an aiar archive).
- **Closure test:** Fault injection on the "both" transition. It ends with only the new output in place.

## 2. Invariant analysis

| Invariant | Status at bd30ba6 |
|---|---|
| Archived content and paths are never executed | Holds (encoding, data-only reading of other parts). Parity detail in N-P3-3 |
| R4: any part extracts the whole set, or reports missing parts before writing | Holds for byte-exact parts. Broken under CRLF or re-encoding in transit (N-P2-1) |
| R5: a fitting result is one file with records unchanged | Holds. The threshold is shifted by the reserve (N-P3-1) |
| The limit is checked on real bytes, and the header is independent of packing | Holds |
| Only output for the same `-o` is replaced, and a run never leaves a mixture | Holds for the D, O and none cases. The "both" case is unspecified (N-P3-4) |
| Output never archives itself | Holds (Collection) |
| Python/Rust parity | Holds structurally (shared templates, UUID normalisation). Name encoding is underspecified (N-P3-3) |
| Bash 3.2 and BSD/GNU tools | Consistent with the code and with the evidence from macOS 26.6.2 |
| Release and compatibility statements | Consistent with directive 8. The 0.2 behaviour on parts is now disclosed (lines 109–111) |

## 3. Surface

**Cold re-read of the revised Command line, Part names, Messages and exit statuses, and Extraction sections.**

**First-day walkthrough:**

1. **`aiar create -o release.sh ws/` on a large tree.**
   - Standard output shows `aiar set created at 'release.sh.parts' (9 parts)` with status 0, so I can see where the parts went. Closed.
   - `--max-size` has a stated default and grammar. `512k`, `512KiB` and `524288` are equal, and `100KB` is rejected with a hint. No guessing needed.
2. **Without `-o`.** If the result needs more than one part, creation fails with status 1 and a message naming `-o` and `--max-size unlimited`. Findable.
3. **Extraction.** Running any part works, and the options table answers every combination I tried. Remaining guesses:
   - why the usage error is status 1 when creation uses 2 (N-P3-2);
   - what `bash part.sh --help` does (N-P3-2).
4. **The part arrived through a Windows copy-and-paste.** It extracts only itself and prints "Extraction complete." Nothing tells me anything is missing. This is the one point where the interface misleads (N-P2-1).
5. **Re-create to the same `-o`.** Replacement is specified, and refusal is status 1 with the blocking entries listed.
   - A neighbouring `-o release.ps1` set is untouched.
   - The case of both a single file and a set at the same `-o` is unspecified (N-P3-4).
6. **Turn the limit off.** `--max-size unlimited` or `0` gives one file and removes the old set.
   - "There is no setting that changes the default" is now clear, and the ambiguous round-1 wording is gone.
   - The one-file threshold sits slightly below the stated limit (N-P3-1).
7. **Finding which part to run.** Any part. Getting back to one file means re-creating with `unlimited`, as stated.

**Names.** `--max-size`, `--this-part`, `--partial` and the `.parts` suffix say what they do. Placement is consistent: create options sit on `create`, extraction options on every extractor, and `-t` only on `aiar extract`. Every option has a stated default or behaviour.

## 4. Risks and next action

- **Remaining blocker.** N-P2-1. The format exists to survive text transport, and the round-1 remedy made recognition of a part less tolerant than every existing extractor. The result is a silent partial extraction that reports success. The fix is a few lines of text in Part header and Extraction, plus one conformance test.
- **Non-blocking P3s.** N-P3-1 to N-P3-4 can go in the same revision.
- **Next action.** The drafter amends the Part header and Extraction sections for N-P2-1, and preferably for the P3 items too. A targeted re-review of those sections then follows.

I pre-commit to GO on a revision that resolves N-P2-1 as specified: tolerate a trailing CR on line 2 and a BOM on line 1 in all extractors and in discovery, define UTF-16 handling in `aiar extract`, and add the CRLF conformance test.

**Out-of-scope observation, recorded only.** Python self-extractors already fail to compile when an archived *path*, rather than file contents, contains bytes that are not valid UTF-8 and no latin-1 coding line is chosen. The reason is that `_has_non_utf8_text` (aiar_base.py:548–561) inspects only file contents.
- Severity: a pre-existing defect.
- Impact: such archives do not run under Python.
- Suggested improvement: include path bytes in the coding-line decision.
- It does not block this design. The header-line encoding in N-P3-3 neither causes nor fixes it.
