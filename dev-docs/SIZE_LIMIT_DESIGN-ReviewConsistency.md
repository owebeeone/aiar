# SIZE_LIMIT_DESIGN — CONSISTENCY-AXIS REVIEW

**Review object:** dev-docs/SIZE_LIMIT_DESIGN.md at cde666d, draft, 28 November 2026
**Baseline:** aiar cde666dc972ec7d6a0d5f6ced860532ff52a6fdb on `main`, working tree clean. I checked this at the start and again at the end and found no change. All sources were read at that commit with `git show cde666d:<path>` and Read: the design, the plan, `src/aiar/aiar_base.py`, `rust/src/{main,archive,collect}.rs`, `rust/src/templates/*.txt`, `rust/tools/gen_templates.py`, `tests/rust_parity_test.py` and `README.md`. I read the help text cold through `aiar._main()`. `python3 -m aiar` has no `__main__`, so I called `_main` directly.
**Date:** 28 November 2026
**Axis:** Consistency, with the Surface section. Independent, adversarial, read-only. The other axis runs in parallel and nothing here relies on it. Filed verbatim by the lane owner.

**Verdict: NO-GO.** 1 P1, 6 P2 and 9 P3 findings, and no P0. I pre-commit to GO on a revision that resolves P1-1 and P2-1 to P2-6 as specified.

---

## 0. Evidence base

Design line numbers refer to `git show cde666d:dev-docs/SIZE_LIMIT_DESIGN.md | cat -n`. Plan line numbers use the same scheme on SIZE_LIMIT_IMPLEMENTATION_PLAN.md.

These are the code facts the findings rely on. Each one was checked at cde666d.

- **Bash header.** The bash header is `AIAR_HEADER` (aiar_base.py:61–125).
  - It ends with `exit 0` and then `# --- DATA ---`. Every line except the shebang gets a trailing ` #` (aiar_base.py:662–666).
  - Archived file paths appear only after `exit 0`, in separator lines.
- **Binary records in bash.** The bash extractor can handle `b:` records only when `AIAR_BINARY_SUPPLEMENT` is spliced in. Without it, a `b:` record hits `handle_error "Invalid file type '$type' in separator."` (aiar_base.py:104–110, and the supplement at 40–57). The supplement decodes with `base64 -d` (aiar_base.py:48; rust/src/templates/bash_binary.txt:54).
- **Bare format.** `bare.txt` has 2 lines: `SEPARATOR="…"` and a blank line. Data starts at line 3 (aiar_base.py:782). Bare has no extractor.
- **Template sizes in bytes.** bash 2113, bash_binary 2863, python 2184, python_latin1 2209, nodejs 2890, powershell 2800, bare 32.
- **Header variants.** Python's header has a second variant, a latin-1 coding line (aiar_base.py:695; `python_latin1.txt`). The template generator renders static headers with a single `@@AIAR_SEPARATOR@@` placeholder (gen_templates.py:21–50).
- **`find_git_root`.** It is the innermost ancestor that has `.git`, and it never checks the filesystem root. Python is at aiar_base.py:377–384 and Rust at collect.rs:17–26. The two are equivalent.
- **Language detection.** `_detect_lang_from_extension` uses only the last suffix and knows `.py .js .sh .bash .zsh .ps1 .psm1 .aiar` (aiar_base.py:1086–1112). Rust's `Lang::from_extension` is the same (archive.rs:47–55). `--lang` also accepts `aiar` (aiar_base.py:1149, 1315).
- **Output handling.** `-o` overwrites the target, prints `aiar script created at '<-o>'` on stdout and sets mode 0755. Without `-o` the archive goes to stdout. The only input file excluded from the archive is the output file itself (aiar_base.py:1276–1278 and 1319–1328; main.rs:180–183 and 210–223).
- **Verbose output.** `-v` writes `Adding: <path>` to stderr (aiar_base.py:587–589).
- **Skip-existing rule.** A destination that already exists is never overwritten. This holds in every extractor and in `aiar extract` (aiar_base.py:100, 172, 257, 344, 939 and 1008).
- **Parity test.** It normalises every UUID with `UUID_RE`, and its `LANGS` list is the five formats `bash py nodejs powershell bare` (rust_parity_test.py:37–38).
- **Design baseline.** `cab0986`, the baseline the design cites at line 4, has no `rust/` directory. The Rust port arrived in `dd81e75` and `9714cc7`.

## Problem, requirement provenance, and scope

- **Problem.** The problem is real and observed. The GyldanDB release sources produce a 3.7 MiB archive, and the operator's directive 1 asks for a per-file size limit.
- **Traceability.** The requirements trace to the directives as follows:
  - R1 traces to directives 1 and 2, with the 512 KiB revision.
  - R2 and R3 trace to directive 1.
  - R4 traces to directive 3, which asks for missing files to be found and reported.
  - The parts directory traces to directive 4.
  - Replacing earlier output traces to directive 5.
  - Whole over-limit files with no rejection trace to directive 6.
  - Bash 3.2 traces to directive 7, the 0.3.0 release to directive 8, and the coverage of both implementations to directive 9.
- **Additions beyond the directives.** I checked whether each one is necessary. None of them blocks delivery.
  - The atomic staging swap and the refusal to delete foreign files come from directive 5's removal requirement. A tool that deletes directories needs them to be safe, so I accept them.
  - `--this-part`, `--partial`, duplicate comparison and foreign-set reporting were not requested. They are recovery paths made necessary by R4's rule that nothing is written while parts are missing. They are justified by necessity, and they are not scope creep that blocks the deliverable.
- **Deferred decisions.**
  - Whether the Node.js extractor keeps multi-part support is deferred, and I do not dispute the outcome. The design states that support as settled and gives no fallback shape (P3-8).
  - The Rust version number is also deferred. The design is silent on it, which is acceptable.
- **No unsupported prerequisites.** The design needs no new dependencies or infrastructure. The plan's optional `cfg-if` dependency follows a standing rule.
- **Evidence gap.** The measurement table (design lines 45–52) cannot be reproduced from the repository. The "2.3 KiB header" matches neither current bash template (2113 or 2863 bytes), and the 100 KiB row was measured under the chunking rule, which has since been withdrawn (see P3-3).

## 1. Findings

### [P1-1] The new part-header lines put archived paths into the executed region of every self-extractor, which allows code injection

- **Location.** Design lines 207–216 (the `complete:` and `partial:` lines and the `aiar part … of <-o name>` line), lines 258–265 (`# over limit: <path> …`) and line 194 (the set line is line 2, before `exit 0`).
- **Violated invariant.**
  - Archived content and paths are never executed. Today they appear only after the `exit 0` guard (aiar_base.py:117–125, POWERSHELL_HEADER `exit 0`, and Python's `sys.exit(0)`).
  - README line 21 says that "the file content is never executed".
  - The design adds lines to the header region that interpolate group paths, file paths and the `-o` name. It specifies no escaping.
- **Reproduction.** Git allows a newline in a file name.
  1. In a repository, create a file named `big$'\n'touch /tmp/pwned #` that is larger than the limit.
  2. Run `aiar create -o r.aiar.sh --max-size 1k .`.
  3. The over-limit header line becomes two lines. The second, `touch /tmp/pwned #`, is ordinary bash code located before `exit 0`.
  4. A recipient who runs `bash r.aiar.01ofNN.sh` executes it.

  A directory name works the same way through the `partial:` line. Python, Node.js and PowerShell are affected the same way, because their comment markers end at the newline.
- **Impact.** An archive of an untrusted tree runs arbitrary code on the recipient's machine. That machine belongs to the person the format is meant to be safe for.
- **Required correction.** Specify how paths are encoded in header lines. Either replace or escape every character below 0x20 and DEL (for example with percent-encoding or `?`), or move the descriptive lines after the `exit 0` guard. The `-o` name needs the same treatment. State the rule for all four extractors and for Rust.
- **Closure test.** Archive a file and a directory whose names contain `\n<command>` and `\r`, using each of the four self-extractor languages, with a limit that forces both a `partial:` line and an `over limit:` line. Running every part must not execute the command, and must rebuild the tree or warn.

### [P2-1] Requirement 5 ("same as today's") contradicts the changed extractor that every part, single or not, carries

- **Location.**
  - Design line 38: R5 says the output is the same as today's.
  - Line 36: each part carries a complete extractor.
  - Lines 271–307: every self-extractor gains argument handling and discovery.
  - Line 296: the options are accepted by every self-extractor.
  - Line 334: the test compares a fitting archive only against `--max-size unlimited`.
  - Plan line 181 says a single-part archive "stays identical to 0.2.0 output". Plan lines 258–287 then change all four templates.
- **Violated invariant.** R5 says a single-part archive equals 0.2.0 output. That holds only if single archives keep the 0.2.0 template and sets use a new one. The design never says there are two templates.
- **State sequence.**
  1. Phase 3 lands the new bash template with discovery code.
  2. `aiar create -o x.sh small/` now emits the new header.
  3. That output differs from 0.2.0 output, so R5 fails.
  4. If two templates are kept instead, a single archive does not accept `--this-part`, which contradicts line 296.
  5. Packing has to know which header applies to the "everything fits" check. A tree that fits under the old header may not fit under the new, larger one. The design says nothing about this.
- **Impact.** Implementers can resolve this in two incompatible ways, so Python and Rust risk diverging. The plan's Step 1.2/2.1 gate either becomes false after Phase 3 or requires a template split nobody specified.
- **Required correction.** State one of the two alternatives:
  - Single archives keep the 0.2.0 templates byte for byte, and sets use the new templates. Then say which header the "fits in one part" check measures.
  - R5 changes to "a single file with no set line, extractable by 0.2.0". Then the plan gate is rewritten to match.
- **Closure test.** After all phases, a fitting tree compared with the chosen reference (0.2.0 output, or the stated new form), byte for byte apart from the separator, in all five formats.

### [P2-2] Choosing the bash binary supplement per part breaks whole-set extraction from a text-only part

- **Location.** Design lines 232–236 and 243–244: a part gets the supplement only if one of its units is binary. Lines 273 and 293: running any part extracts the whole set using each part's data. Lines 282–284: problems are reported before anything is written.
- **Violated invariant.** Running any part extracts the whole set, and nothing is written when extraction cannot finish.
- **Reproduction.**
  1. Create a set whose part 01 is text only, so its header has no supplement, and whose part 02 holds a PNG.
  2. Run `bash release.aiar.01of02.sh`.
  3. The extractor writes part 01's files, then reaches the `b:` record in part 02 and hits `handle_error "Invalid file type 'b' in separator."` (aiar_base.py:108–109). It exits 1 and leaves a partial tree.
- **Impact.** The extraction is incomplete, and the pre-write check promised by R4 is broken. The result depends on which part the user runs.
- **Required correction.** Choose one:
  - Every part of a multi-part set carries the binary supplement whenever any part of the set is binary. Packing then measures one header per set.
  - The extractor's whole-set mode always handles `b:` records.
  Update Packing step 1, step 3 and the plan's `pack` signature to match.
- **Closure test.** A two-part bash set with text only in part 01 and binary data in part 02. Running part 01 rebuilds the full tree with exit status 0.

### [P2-3] Packing measures a fixed header, but the real part header changes size with the packing result, so the "no part exceeds the limit" test cannot pass as specified

- **Location.**
  - Design lines 232–236 measure the header "once without and once with the binary supplement".
  - Lines 194–216 and 258–265 add the set line, the `aiar part NN of MM of <name>, limit N bytes` line, the `complete:` and `partial:` lists with "also in parts 04-06", and `over limit:` lines.
  - Line 244 applies "the bash header" to every language.
  - Test line 339 requires that no part exceeds the limit.
  - Plan line 125 defines `pack(units, header_size, limit)` with a single header size.
- **Violated invariant.** The limit is checked against real byte counts (line 235). The header bytes depend on the part's contents, its groups, the other parts each partial group is in, and the width of MM. All of these are decided by packing.
- **Further gap.** Python's header has another variant, the latin-1 coding line (aiar_base.py:695), which is +25 bytes. The design does not mention it.
- **Reproduction.**
  1. Pack units to exactly the limit against the measured static header.
  2. Render the part with its group lists.
  3. The file is now over the limit by the length of those lines, so the test at line 339 fails.
- **Impact.** The test is unsatisfiable without an unstated fixed-point or reservation step. Python and Rust may each invent a different fix and break parity.
- **Required correction.** Specify how the variable header lines are bounded. Options include:
  - re-packing iteratively until the part count and the lists are stable;
  - reserving a computed worst-case byte budget for the lists;
  - moving the lists out of the measured header.
  List every header variant per language: the bash supplement, the Python coding line, and the Node.js `//` marker.
- **Closure test.** Choose a limit at which a part's units fill it exactly, with partial groups present, for each language. Every written file must be at most the limit.

### [P2-4] Treating a match "anywhere in a part's first 20 lines" as a set line misreads bare archives, whose data starts at line 3

- **Location.** Design lines 203–205: readers match the pattern anywhere in the first 20 lines, whatever the comment marker. Line 275: a file with no set line is a single archive. Line 278: discovery reads the first 20 lines of every file.
- **Violated invariant.** Only an aiar part's own header can make it a member of a set.
- **Reproduction.**
  1. Run `aiar create -o backup.aiar release.aiar-parts/`, which produces a single bare archive.
  2. Its line 3 is the first record's separator. Lines 4 onwards are the archived part's content, which includes `# aiar-set: <X> part 01 of 10 #`.
  3. `aiar extract backup.aiar` reads set X from its own body and scans its directory. It reports parts 02–10 missing and exits 1 without writing anything.
  4. If X's real parts sit next to it, it extracts those instead, producing a different tree from the one the user asked for.

  The README encourages archiving archives (README line 91–92, which says "archiving archives").
- **Impact.** Valid single archives become unextractable, or extraction silently produces another tree.
- **Required correction.** Accept a set line only at a fixed position: line 2, or line 1 for bare. Alternatively, accept it only before the first separator line of the file's own `SEPARATOR`. Also specify what the bare format's set line looks like.
- **Closure test.** Archive a parts directory into a single bare archive and into a single bash archive, and put each next to the original parts. `aiar extract` of each must extract exactly its own contents with exit status 0.

### [P2-5] Different `-o` names map to the same parts directory, so one run deletes another run's set

- **Location.** Design lines 131–135: the directory takes `-o` with every suffix from `.aiar` on, or every language and `.txt` suffix, replaced by `.aiar-parts`. Lines 156–157 and 180–183: every set-line file in that directory is removed. Line 388, under "Not covered": removing earlier output written for a different `-o`.
- **Violated invariant.** Only the earlier output for the same `-o` is replaced. Line 388 implies that output for another `-o` is left alone.
- **Reproduction.**
  1. `aiar create -o release.sh ws/` writes `release.aiar-parts/` with bash parts.
  2. `aiar create -o release.ps1 ws/` maps to the same `release.aiar-parts/`. Every file in it carries a set line, so the bash set is removed.
  3. `-o release.py`, `-o release.aiar` and `-o release` all collide the same way.
  4. The same happens when the second run fits in one part (lines 180–183): `-o release.py` with a single-file result deletes the bash run's parts directory.
- **Impact.** Output the user asked for is lost without a word. It can be regenerated, but nothing tells the user it is gone. This is a destructive surprise on a lifecycle step the design itself names.
- **Required correction.** Choose one:
  - Keep the language suffix in the directory name, for example `release.sh.aiar-parts/`.
  - Record the `-o` name in each part (it is already on the `aiar part … of <name>` line) and remove only parts whose recorded `-o` matches.
- **Closure test.** Create `-o release.sh` and then `-o release.ps1` from the same tree. Both sets must survive. Repeat with a single-file second run.

### [P2-6] An earlier parts directory inside the archived tree is archived into the next set

- **Location.**
  - The design does not cover this. Lines 129–149 place the parts directory "next to where `-o` points".
  - Today only the `-o` file itself is excluded from the input (aiar_base.py:1276–1278; main.rs:180–183).
  - The design says nothing about excluding `<name>.aiar-parts/`, `.new-<id>/` or `.old-<id>/`.
- **Violated invariant.** An archive never contains its own earlier output. Today's code keeps this for the single `-o` file.
- **Reproduction.**
  1. From a workspace root, run `aiar create -o release.aiar.sh .`, which writes `release.aiar-parts/`.
  2. Run the same command again. Files are collected before the swap, so the old parts are included as input. Unless they are gitignored, the new set grows by the whole old set.
  3. Extracting the new set from the root writes the old parts into `release.aiar-parts/`, next to the new ones. Where names differ, they are not skipped, and their set identifier is a stale one.
- **Impact.** Every re-run grows the output, the extracted trees are polluted, and `--max-size` limits are wasted. This is an unstated impact on existing code that the design does not cite.
- **Required correction.** State that the parts directory and any `.new-` or `.old-` staging directories for this `-o` are excluded from input, as `-o` is today, in both implementations.
- **Closure test.** Run the default limit twice in a row with `-o` inside the archived tree. The second set contains no file from `*.aiar-parts*`, and its file list equals the first's.

### [P3-1] The claim that every part ends in its language suffix, and the naming test, fail on the design's own table

- **Location.** Design lines 109, 113, 125–126 and 354–355.
- **The problem.** `release.aiar.01of10.sh.txt` ends in `.txt`, and `release.aiar.01of10` ends in `.01of10`. For both, `_detect_lang_from_extension` returns None (aiar_base.py:1098–1112). The test "every part's language is detected from its name" therefore fails on rows 2 and 6.
- **Inconsistent `.txt` handling.** Rule 3 names `.txt` neither as a language suffix nor as a pass-through. For `-o release.sh.txt` with no `.aiar`, the tag position is undefined, while the directory rule (line 134) does strip `.txt`.
- **Correction.**
  - Restate the claim as "detection gives the same result for every part as it gives for `-o`".
  - Define rule 3 for `.txt`, and for a language suffix that is not the last suffix.
  - Fix the test wording.
- **Closure test.** A naming fixture that includes `release.sh.txt` and `notes.txt`, and checks that detection agrees between each part name and `-o`.

### [P3-2] The bare format is treated as if it had an extractor and a comment syntax

- **Location.** Design line 36 ("each part still carries a complete extractor") and line 356 ("each of the five extractors"). The plan's "five self-extractors" and "seven rows" (plan lines 253–255 and 333) contradict its own four extractor steps, 3.2–3.5.
- **The facts.** Bare has no extractor (aiar_base.py:758–785). Only `aiar extract` reads it.
- **Correction.** Say "four self-extractors plus both CLIs' `aiar extract`", and state the bare set-line form. This overlaps with P2-4.
- **Closure test.** The conformance suite has six rows: the four self-extractors and the two CLIs. A bare row is exercised through both `aiar extract` rows.

### [P3-3] Leftovers from the three same-day revisions

- **Location and observations.**
  - Lines 246–249 still justify first fit with "reached the lower bound (39)", which was measured with chunking. The caveat at lines 56–58 is not repeated there.
  - Line 45 cites "the bash extractor's 2.3 KiB header", which matches neither template (2113 or 2863 bytes). The header will also grow (P2-1), so the table counts the plan uses as a gate (9 parts) are not reproducible.
  - Line 244 says "the bash header" for every language.
  - Requirement 6 (line 40) omits the random set identifier, which line 11 includes.
  - Line 299 says "how a single part was extracted before", but no parts existed before.
  - Line 4 cites the baseline `cab0986`, which has no `rust/` directory, while the design covers the Rust port.
- **Correction.** Sweep the text. Re-measure the table on the final header, or mark it as illustrative.
- **Closure test.** Every numeric claim can be reproduced from `tests/fixtures/gyldan-release-sizes.json`.

### [P3-4] The Bash 3.2 section contradicts the existing extractor it says it follows

- **Location.** Design lines 323–325 call for "`base64 --decode`, not `-d` … following the existing extractor's choices".
- **The facts.** The existing extractor runs `base64 -d` (aiar_base.py:48; bash_binary.txt:54) and `sed 's/\r$//'`.
- **Hypotheses, not verified here.** Older macOS `base64` does not accept `-d`. BSD `sed` may not read `\r` as a carriage return.
- **Correction.** Drop "following the existing extractor's choices", or name the existing lines that must change. Record the out-of-scope hypothesis as a follow-up.
- **Closure test.** Under macOS `/bin/bash` with BSD tools, a binary file whose base64 lines end in `r` round-trips exactly.

### [P3-5] Extraction rules are under-specified or conflict with their tests

- **Location and observations.**
  - Lines 289–290 report a foreign set only for "the same base name". Line 185 says names are a convention, and the test at line 363 reports any foreign part.
  - Line 300 says `--partial` exits 2, without saying what happens when nothing is missing.
  - The design does not say how `--this-part` and `--partial` combine, or how either interacts with `--include`, `--exclude` and `-C`.
  - Line 178 removes leftover directories only "if it holds only aiar parts". The test at line 374 removes them unconditionally, and the case where a leftover holds other files is unspecified.
- **Correction.** Write a decision table for each of these.
- **Closure test.** Conformance-suite rows for each combination.

### [P3-6] The staging swap does not deliver "never a mixture" on its failure paths

- **Location.** Design lines 166–178.
- **The gaps.**
  - Removing an earlier single file at `-o` when the new output is a set (line 159) is not part of the swap. A crash leaves both outputs.
  - A crash between the two renames leaves no `release.aiar-parts/`. The next run then deletes both `.old-` and `.new-`, discarding a complete old set instead of restoring it.
  - A failure of the second rename (Windows file locks, plan line 196) has no rollback step.
- **Correction.** Specify the order, the rollback (rename `.old-` back), and what recovery does on the next run.
- **Closure test.** Inject a failure after each step. The canonical path then holds either the complete old output or the complete new output.

### [P3-7] Create-side messages, streams and exit statuses are unspecified

- **Location.** Design lines 67–98 and 327–330.
- **Observations.**
  - Today `-o` prints `aiar script created at '<-o>'` (aiar_base.py:1323). For a set, no file exists at `-o`, and the design does not say what is printed. Without `-v`, the user has to guess where the parts went.
  - The design does not say which stream the `-v` per-part summary uses (it has to be stderr), or whether `Adding:` lines continue.
  - Exit statuses are not given for three cases: standard output refused because splitting is needed, a malformed `--max-size`, and refused replacement. Today argparse errors exit 2 and runtime errors exit 1, and the parity test compares exit codes.
- **Correction.** State each message, its stream and its exit status.
- **Closure test.** CLI tests in both implementations on the exact strings and statuses.

### [P3-8] The open Node.js decision is not recorded, and no fallback shape is given

- **Location.** Design lines 204, 279 and 356.
- **The problem.** The design presents Node.js multi-part support as settled. If the open decision removes it, the design does not say what a Node.js part does: whether it still carries a set line, and whether it extracts only itself.
- **Correction.** Mark the decision as open and give the alternative shape. This is a matter of shape, which is in scope; the outcome remains deferred.
- **Closure test.** Not applicable until the decision is made; the closure test is the presence of that text in the design.

### [P3-9] Several rules have no test

- **Rules without tests.**
  - The content of the `complete:`, `partial:` and `over limit:` header lines. Only `over limit` is tested, at line 346.
  - The `-v` summary.
  - `-t` output for sets.
  - `--partial` listing incomplete groups.
  - Grouping of files outside any repository by operand.
  - Determinism (R6).
  - Bash 3.2 execution.
  - Byte parity of sets between Python and Rust, which the Implementations section requires.

  Most of these appear only in the plan.
- **Correction.** Add them to the design's Tests section.
- **Closure test.** Each rule maps to at least one test.

## 2. Invariant analysis

| Invariant | Status |
|---|---|
| Archived content and paths are never executed | Broken by the design (P1-1) |
| R4: any part extracts the whole set, and nothing is written when it cannot | Broken for bash text-only parts (P2-2). Bare false matches break set identification (P2-4) |
| R5: single output is the same as today's | Contradicts the template changes (P2-1) |
| The limit is checked on real bytes | Header size is circular (P2-3) |
| Only output for the same `-o` is replaced | Directory collision (P2-5) |
| Output never archives itself | Holds for single files only (P2-6) |
| Python and Rust parity | The design is consistent at the template level, since the generator shares the templates. The unstated choices in P2-1, P2-3 and P3-7 are where the implementations would diverge |
| `find_git_root` grouping | Agrees with both implementations (aiar_base.py:377; collect.rs:17) |
| Bash extractor reads `$0` and uses ` #` line endings | Agrees with the code |
| The skip-existing rule makes a second run a no-op | Agrees with all extractors |
| Language detection reads only the last suffix | Agrees with the code, but the design's claim built on it is wrong (P3-1) |
| Release statements (0.2.0 to 0.3.0, no compatibility guarantee, release notes) | Consistent with directives 8 and 2 and with the plan |
| Best effort (no rejection; an over-limit file gets a part of its own; no `--oversize`) | Consistent across the design (lines 63–65, 78–81, 251–253 and 255–269) and the plan (lines 122–129 and 202). No chunking survives except the measurement note (P3-3) |

## 3. Surface

**Cold read of the existing interface.**
- `aiar {create,extract}`.
- `create` takes `-o/--output` ("Defaults to stdout"), `--no-gitignore`, `--binary-all`, `--lang {bash,py,nodejs,powershell,ps1,bare,aiar}`, `--include`, `--exclude` and `-v`.
- `extract` takes `-t/--test`, `-C/--directory`, `--include`, `--exclude` and `-v`.
- README.md documents formats, not the CLI. Its only usage line is `aiar extract archive.aiar`.

**First-day walkthrough using only the help text and the design's user-facing sections.** These are the points where I had to guess.

1. **Create.** `aiar create -o release.sh ws/`. No `release.sh` appears, and the design gives no non-verbose message saying where the parts went (P3-7). I had to infer `release.aiar-parts/` from a rule that sits away from the naming table.
2. **Synopsis.** Line 70 shows `-o NAME` as if it were required. It is optional, and the stdout case is described separately.
3. **`--max-size`.** It has a stated default (524288 bytes). Under the suffix rules, `100k` is 102400 bytes and `100KB` is 100000 bytes. The suffixes differ only by "B" but are 2.4% apart, and the design does not say whether matching is case-sensitive; the plan says it is case-insensitive.
   - The design also does not say whether `0k`, `1.5M`, `G` or a bare `B` are accepted.
   - Fixing these after release would break compatibility, so they should be settled now. Since the plan fills in case-insensitivity, I file this as P3 (spec incompleteness, folded into P3-7's "state each rule"). If `k` is ever to mean 1000, that has to happen before 0.3.0.
4. **Extract.** `bash release.aiar-parts/release.aiar.03of10.sh` is findable: run any part. `--this-part` and `--partial` are placed on the self-extractors and on `aiar extract`, which is consistent with `-t` staying CLI-only. I had to guess:
   - the `--partial` status when nothing is missing;
   - how the flags combine with `--include` and `-C` (P3-5).

   PowerShell users would expect `-ThisPart`. The design picks GNU-style names for all languages, which is acceptable if stated.
5. **Re-create to the same `-o`.** Stated, but colliding names destroy other runs (P2-5), and old parts get swallowed into the new set (P2-6).
6. **Turn the limit off.** `--max-size unlimited` or `0` is stated and removes the old parts directory. Line 98 says "no option restores the old default", which reads as if `unlimited` did not exist. It means no persistent setting.
7. **Getting back to one file from a received set.** There is no command, so the user has to extract and re-create. This is acceptable but undocumented.
8. **Exit statuses.** Stated for extraction (1 and 2). Not stated for create's new errors (P3-7).

Interface defects that would need a compatibility break after release are P2-5 (directory naming) and the size grammar in item 3.

## 4. Risks and next action

- **Highest risk.** P1-1 turns a text-only archive format into a code-execution vector. It must be closed before any implementation step that writes header lines (plan Step 2.1).
- **Second risk.** P2-1 to P2-3 decide template and header structure. Settle them before Phase 1's `pack` signature freezes, or the Python and Rust steps will diverge.
- **Next action.** The drafter revises the design to resolve P1-1 and P2-1 to P2-6 as specified, and preferably the P3 items too. After that, re-review the changed sections against this report. I pre-commit to GO on a revision that resolves P1-1, P2-1, P2-2, P2-3, P2-4, P2-5 and P2-6 as specified.
- **Out-of-scope follow-up.**
  - Observation: the existing bash extractor uses `base64 -d` and `sed 's/\r$//'`.
  - Evidence: aiar_base.py:48.
  - Hypothesis, not verified here: it may fail on older macOS `base64`, and BSD `sed` may strip a literal trailing `r` from base64 lines.
  - Impact: binary round-trip failures on macOS.
  - Suggested improvement: `base64 --decode` and `tr -d '\r'`.
  - This does not block the requested outcome, but it overlaps with the design's Bash 3.2 section (P3-4).
