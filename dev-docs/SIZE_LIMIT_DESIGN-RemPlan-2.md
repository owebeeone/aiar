# Remediation plan: size-limit design, round 2 (final)

28 November 2026. Answers [SIZE_LIMIT_DESIGN-ReviewSafety-2.md](SIZE_LIMIT_DESIGN-ReviewSafety-2.md)
and [SIZE_LIMIT_DESIGN-ReviewConsistency-2.md](SIZE_LIMIT_DESIGN-ReviewConsistency-2.md),
both of the design at `bd30ba6`. Both closed every round-1 finding and found no
new architectural root cause. The operator authorised this third, final round,
confined to non-architectural corrections. All findings are resolved in one
revision of [SIZE_LIMIT_DESIGN.md](SIZE_LIMIT_DESIGN.md).

## Blind convergence

| Merged | Safety | Consistency | Root cause |
|---|---|---|---|
| R1 (P2) | P2-4 | N-P2-1 | Exact line-2 match rejects a part converted to CRLF, which then extracts alone with status 0 |
| R2 (P3) | P3-5 | N-P3-4 | The transition table has no row for old output at both O and D |

## Dispositions

| ID | Disposition | Design section | Closure test |
|---|---|---|---|
| R1 | Before line 2 is compared: ignore a UTF-8 BOM on line 1, remove one trailing CR, and in `aiar extract` decode UTF-16 first as today. A line 2 with the set-line prefix that does not otherwise match is an error (status 1), never a single archive. Discovery applies the same normalisation. | Part header; Extraction | CRLF and BOM copies of a three-part set extract fully from any part in all six rows; a UTF-16 sibling is found by `aiar extract` and reported as unreadable, never missing, by the self-extractors; a malformed prefix exits 1 |
| R2 | Rows added for "both O and D" to a set and to one file. Single-file leftovers are aiar output only if they are aiar archives. | Replacing earlier output | Both-present re-runs end with only the new output, including under fault injection |
| S-P3-5 (rest) | Any failed rename undoes this run's earlier renames and exits 1 with the old output as it was, covering the first rename. A failure removing old output or leftovers after the new output is in place is a warning with status 0, cleaned by a later run. | Replacing earlier output; Messages and exit statuses | First-rename failure and post-swap removal failure rows |
| N-P3-1 | Packing step 0: write one file whenever the single-file output (no set line, no descriptive lines) fits; the reserve applies only to sets. | Packing | A tree a few bytes under 524288 gives one file; a few bytes over gives a set |
| N-P3-2 | Status 2 is a usage error everywhere. `--partial` with parts missing now exits 3. Self-extractors reject unknown arguments with status 2 and print usage for `--help` with status 0. | Extraction | Table rows for each case |
| N-P3-3 | Encoding is defined over the name's bytes, upper-case `%XX`, covering bytes below 0x20, 0x7F, `%`, bytes of 0x80 or above outside valid UTF-8, and the UTF-8 sequences of U+0085, U+2028 and U+2029. Comparisons are between encoded forms. | Part header | Parity with a name holding a lone 0x85 and a `%`; re-creation removes the old set |

## Recorded, not changed

- Consistency: the Python self-extractor already fails to compile when an
  archived path (not its contents) is not valid UTF-8 and no latin-1 line is
  chosen. Pre-existing; a separate change.
- Safety: recovery can restore an older set that survived a failed removal
  after the user deleted O and D by hand. It is reported, and the next
  successful run replaces it.
