# SIZE_LIMIT_DESIGN — SAFETY-AXIS REVIEW, ROUND 3 (FINAL)

**Review object:** dev-docs/SIZE_LIMIT_DESIGN.md at d5f25cb, revised after the round-2 reviews, 28 November 2026
**Baseline:** aiar d5f25cbc58b26083e6ad32b0055ed540427f4264 on main, working tree clean.
- I verified the tuple at the start and at the end of this review.
- I read `dev-docs/SIZE_LIMIT_DESIGN-RemPlan-2.md` and `git diff bd30ba6 d5f25cb -- dev-docs/SIZE_LIMIT_DESIGN.md`.
- I re-checked that each round-1 remedy is still present in the full text.
- Code under `src/`, `rust/` and `tests/` is unchanged since cde666d.
- I did not read the other axis's reports. Where the RemPlan states one of its dispositions, I assessed that disposition for safety only.

**Date:** 28 November 2026
**Axis:** Safety. Independent, adversarial, read-only. The other axis runs in parallel; nothing here relies on it. Filed verbatim by the lane owner.

**Verdict: GO.** 0 P0, 0 P1, 0 P2, 0 P3 open. All round-1 and round-2 findings are closed. No architectural root cause.

---

## Prior-finding closure table

| ID | Disposition claimed | Verified on corrected tree | Status |
|---|---|---|---|
| P2-4 | R1. Before line 2 is compared: ignore a UTF-8 BOM, remove one trailing CR, and let `aiar extract` decode UTF-16 first. A line 2 that has the set-line prefix but is otherwise malformed is an error with status 1. Discovery uses the same rule ("Part header", Recognition; "Extraction" step 1). | Re-traced the original case. I took `bash release.aiar.01of09.sh.txt` with CRLF line endings. Its line 2 reads `# aiar-set: … part 01 of 09 #\r`. After the CR is removed it matches exactly, so the file is a part, and discovery normalises its siblings the same way. The run therefore extracts the whole set or reports what is missing; it never extracts one part with status 0. A truncated or edited prefix now exits 1 instead of falling back to a single archive. A CRLF + BOM three-part set is tested in all six extraction rows. | Closed |
| P3-5 | R2 and the rest of S-P3-5. Adds rows for "both O and D", and makes any failed rename undo this run's earlier renames, so a failure of the first rename is covered. A removal failure after the swap is a warning with status 0. Single-file leftovers count as aiar output only if they are aiar archives. | Re-traced, with details below this table. | Closed |
| P1-1 | Unchanged ("Collection", lines 134-143). | Still holds. The parts directory and all `.new-`/`.old-` siblings are excluded. | Closed (holds) |
| P2-1 | Extended by R2 and S-P3-5. | Still holds. The invariant now reads "a complete copy of the old or the new output exists under a canonical or `.old-` name", and every sequence in rounds 1 to 3 satisfies it. | Closed (holds) |
| P2-2 | Unchanged `.parts` naming. The deletion comparison is now made between encoded forms. | Still holds. Comparing encoded forms also closes a mismatch for a basename that contains `%`. | Closed (holds) |
| P2-3 | Line-2 rule, now with normalisation. | Re-traced Probe 2. In `outer.aiar`, line 2 is empty, so the file stays a single archive. The normalisation removes only a BOM on line 1 and one CR on line 2. It cannot promote line 5, or any other line, to a set line. No current single-archive template has `# aiar-set: ` or `// aiar-set: ` on line 2: in bash, line 2 is `# aiar: AI Archive…`. So the new malformed-prefix error cannot fire on a single archive. | Closed (holds) |
| P3-1 | Unchanged: discovery reads at most 4096 bytes and skips links, non-regular files and unreadable files. Normalisation happens within that limit. | Still holds. | Closed (holds) |
| P3-2 | Unchanged rule for archive-relative names. Encoding is now defined over the name's bytes. | Still holds, and the byte-level definition is stricter. | Closed (holds) |
| P3-3 | Unchanged: other parts are read as data only. | Still holds. | Closed (holds) |
| P3-4 | Unchanged note on aiar 0.2 behaviour (line 110). | Still holds. | Closed (holds) |

P3-5 re-traced, case by case:

- **First rename fails** (D to `D.old-<id>`, with a file held open on Windows). Step 3 has no earlier renames to undo. It removes `D.new-<id>` and exits 1, so the old output is exactly as it was.
- **Both O and D, new output is a set: crash after both "old" renames.** Neither O nor D exists, and complete copies `D.old-<id>` and `O.old-<id>` both remain. Recovery acts only when exactly one copy remains, so it does not restore either. The copies are kept until a later run commits. The invariant (a complete copy under an `.old-` name) holds, and a next run that fails while writing loses nothing.
- **Both O and D, new output is one file: crash between the two renames.** The old O remains and so does `D.old-<id>`. The next run takes the "O to one file" path, and its step 5 removes `D.old-<id>`.
- **Removing `D.old-<id>` fails after the swap.** The run warns and exits 0 with the new output in place. Collection excludes the leftover. It is a separate directory with a different set identifier, so discovery never mixes it into the new set. The next run's step 5 removes it.

## Changed-range analysis

The diff `bd30ba6..d5f25cb` touches only the design text.

**Changes within the round-2 dispositions:**
- The Recognition paragraph (R1) and the matching sentence in Extraction step 1.
- The two "both" rows, the generalised step 3, the new step 6, and the reworded invariant (R2 and S-P3-5).
- The leftover clause under "What may be removed".
- Two rows in the create messages table.
- Matching tests for all of these.

**Other-axis dispositions, assessed here for safety only:**

| Change | Assessment |
|---|---|
| Packing step 0 (N-P3-1): one file whenever the single-file output fits | Restores requirement 5 at the boundary. It cannot turn a fitting archive into a set, and nothing is written differently except at that boundary. No safety effect. |
| Status 2 is a usage error everywhere; `--partial` with parts missing exits 3; self-extractors reject unknown arguments (N-P3-2) | Safety-neutral to positive. A mistyped option, such as `bash part.sh -C out`, used to be ignored; the extraction then went to the current directory. It is now refused with nothing written. This is a deliberate visible change, allowed by directive 8 ("We don't guarantee backwards compatibility"), and the design states it. |
| Byte-level percent-encoding with upper-case hex; comparisons between encoded forms (N-P3-3) | Stricter than round 2. Header names can no longer carry bytes that are invalid UTF-8, so they can neither break a comment nor stop the Python extractor from compiling. Bytes 0x80 and above that form valid UTF-8 pass through. None of them is a line terminator in the four extractors' comment syntax once U+0085, U+2028 and U+2029 are encoded. |

**Scope check.** Every addition is either a correction of a reviewed finding or a narrowing of behaviour:
- Rejecting unknown arguments needs only the argument parsing that `--this-part` and `--partial` already require.
- Status 0 with a warning after a cleanup failure follows from directive 5: the replacement it asks for has already succeeded.
- The renumbered exit statuses are an interface correction within the existing options. No component outside aiar is touched and no dependency is added.

**No architectural root cause.** Nothing in the range changes the structure of the design: the output model, set identification, discovery scope, or the swap model.

---

## 0. Evidence base

- I read the round-2 to round-3 diff in full.
- I spot-checked that each round-1 remedy remains in the full text, by grep at d5f25cb: Collection lines 134-143, `.parts` at 182, recovery at 223-225, the archive-relative `.` rule at 312, the 4096-byte read at 409, the no-execute test at 515, and the 0.2 note at 110.
- I checked the single-archive templates in `src/aiar/aiar_base.py`, which are unchanged since cde666d. None has a set-line prefix on line 2.

## Problem, requirement provenance, and scope

The assessment from rounds 1 and 2 stands.
- The requested outcome is size-limited sets that extract from any part and replace earlier output safely. It traces to operator directives 1 to 10.
- The design is confined to aiar, Python and Rust. Gearu, the release workflows and GyldanDB remain reference-only.
- The deferred outcomes are the Node.js multi-part decision and the Rust version. They stay deferred, and the design states only their shape.
- I found no unsupported prerequisite and no unauthorised expansion.

## 1. Findings

None open.

## 2. Invariant analysis

| Invariant | Status at d5f25cb |
|---|---|
| Earlier output never reaches a new archive | Holds. |
| Only output for the same `-o` is replaced | Holds. The comparison is between encoded forms. |
| A complete copy of the old or the new output always exists; a completed run leaves only the new output | Holds across the six transition rows, rename failures (rolled back), crashes, and removal failures after the swap (status 0 with a leftover). |
| Leftovers are identified exactly and removed only when they are aiar output | Holds. Directories need set lines naming O. Single files must be aiar archives. Suffixes must be canonical UUIDs. |
| A part is never silently treated as a single archive | Holds. CR and BOM are normalised, and a malformed prefix is an error. |
| A single archive extracts as today | Holds. No single-archive template has a set-line prefix on line 2. |
| Nothing is written before the set is checked; other parts are read as data only | Holds. |
| Discovery cost is bounded | Holds. |
| Header text cannot become code; no local paths are disclosed | Holds. |
| Path traversal is not widened | Holds. The pre-existing checks are recorded as a separate change. |

## 3. Out-of-scope observations

Neither observation below blocks this design.

1. **Recovery does not restore after a crash in the "both" row.** A crash between the two old-output renames leaves two complete `.old-` copies, and recovery acts only on exactly one. The old output then stays under `.old-` names, preserved but not at the canonical paths, until the next run commits. This is a bounded recovery limitation, not a loss. A possible follow-up is to restore an `O.old`/`D.old` pair that shares one `<id>`.
2. **A malformed set-line prefix in a sibling can block extraction.** Under the rule's "used by discovery" clause, an unrelated file in the parts directory or in Downloads whose line 2 starts with `# aiar-set: ` but is malformed may stop a valid set from extracting. The failure is loud, with status 1, and `--this-part` or moving the file gets past it. A possible follow-up is to make a malformed prefix fatal only for the part being run, and report siblings with a malformed prefix as ignored.

The round-1 and round-2 out-of-scope items are already recorded in the design and the RemPlans, and are unchanged: the pre-existing path checks, concurrent `create` runs, and recovery of an older set the user had deleted.

## 4. Risks and next action

- **Remaining risk is in implementation.** It lies in the fault-injection and Windows file-locking tests for the replacement protocol, and in normalising CR, BOM and UTF-16 identically in all six extraction rows. The design's test list covers both.
- **Next action:** take the design to acceptance, then bring the implementation plan into line with it, as already decided.
