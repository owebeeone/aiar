# SIZE_LIMIT_DESIGN — SAFETY-AXIS REVIEW

**Review object:** dev-docs/SIZE_LIMIT_DESIGN.md at cde666d, draft, 28 November 2026
**Baseline:** aiar cde666dc972ec7d6a0d5f6ced860532ff52a6fdb (main, working tree clean, verified at the start and at the end of the review). I read the sources directly from the working tree at that HEAD: `src/aiar/aiar_base.py`, `rust/src/main.rs`, the design and, as context, the implementation plan. I probed behaviour with the aiar 0.2 Python CLI from `src/`, run in a fresh `$TMPDIR` directory outside the repository and removed afterwards.
**Date:** 28 November 2026
**Axis:** Safety. Independent, adversarial, read-only. The other axis runs in parallel; nothing here relies on it. Filed verbatim by the lane owner.

**Verdict: NO-GO.** 1 P1, 3 P2, 4 P3. I pre-commit to GO on a revision that resolves P1-1, P2-1, P2-2 and P2-3 as specified.

---

## 0. Evidence base

- **Design text read in full** (389 lines): "Replacing earlier output", the parts directory rule, the set line, discovery, the bash 3.2 rules and the test list. Line numbers below refer to the design at cde666d.
- **Plan read as context only** (367 lines). It is not cited as authority for anything the design leaves out.
- **Code at cde666d:**
  - `aiar_base.py:1276-1278` and `rust/src/main.rs:174-177`: today's "never archive the output file itself" rule. It excludes only the single path `-o`.
  - `aiar_base.py:499-528`: collection walks every operand directory. It has no aiar-specific exclusions.
  - `aiar_base.py:758-785`: the bare format writes `SEPARATOR=` on line 1 and starts records on line 3.
  - `aiar_base.py:61-125`: the bash extractor reads `$0`, checks only "does not exist", and has no traversal check.
  - `aiar_base.py:143-150`, `212-222` and `295-309`: the Python, Node and PowerShell path guards.
  - `aiar_base.py:1319-1324`: `-o` is written in place.
- **Probe 1 (today's CLI): a sibling directory beside `-o` is archived.**
  - Setup: in `proj/`, I created `release.aiar-parts/release.aiar.01of02.sh` holding a set line, and `src/a.txt`.
  - Command: `aiar create -o release.aiar.sh .`
  - Result: the archive contains the record `t:release.aiar-parts/release.aiar.01of02.sh` (line 65) beside `t:src/a.txt`.
- **Probe 2: a bare archive of a parts directory carries an inner set line in its first lines.**
  - Command: `aiar create -o outer.aiar release.aiar-parts`
  - Result: the inner part's `# aiar-set: 6f1c… part 01 of 02 #` is line 5 of `outer.aiar`.

## Problem, requirement provenance, and scope

- **Observed problem.** Archives are too large to paste or upload. The design measured a 3.7 MiB archive from 402 files. Directive 1 asks for a size limit. Directives 2 and 6 fix the default (100 KiB, revised to 512 KiB) and make `0` or `unlimited` mean one file.
- **Requirements trace to directives.**
  - The size limit and `0`/`unlimited` come from directives 1 and 2.
  - The `NNofMM` names and "report missing files" come from directive 3.
  - The parts directory comes from directive 4.
  - Replacing earlier output comes from directive 5.
  - Writing an over-limit file whole and never rejecting it comes from directive 6.
  - The bash 3.2 floor comes from directive 7, the minor bump with no compatibility guarantee from directive 8, and Rust parity from directive 9.
- **One requirement is relaxed, with evidence.** Requirement 2 ("same repository stays together") is replaced by "a repository that fits is never split". The operator wrote "preferably", and the measurement table shows a split is unavoidable. This is a justified relaxation, not an unauthorised one.
- **Additions not requested.** `--partial` (exit 2), acceptance of duplicates by comparing content, and the `-t` set report were not asked for. They are small, they are inside the editable aiar repository, and they serve the degraded paths that directive 3 implies. `--this-part` is needed to keep today's single-part behaviour. None widens the components touched or adds a dependency.
- **Scope.** The design changes only aiar (Python and Rust). It is not a prerequisite for, and does not touch, Gearu, the release workflows or GyldanDB. I found no unauthorised expansion and no unsupported prerequisite. The deferred items (Node.js multi-part support, the Rust version number) are not assessed.
- **Evidence gap.** The design does not state whether a set mixing extractor languages is possible or must be rejected. It is not possible under correct operation, because one run uses one language. It is relevant only to P3-3.

## 1. Findings

### [P1-1] The parts directory, and the `.new-`/`.old-` leftovers, are not excluded from collection, so later runs re-archive earlier output

- **Location.**
  - Design "A directory for a set" (lines 130-149) places the parts directory "next to where `-o` points".
  - "Replacing earlier output" (lines 150-190) describes the leftovers.
  - Nothing in the design extends today's self-exclusion (`aiar_base.py:1276-1278`; `rust/src/main.rs:174-177`, which excludes only the exact `-o` path) to these directories.
- **Violated invariant.** An archive never contains aiar's own earlier output for the same `-o`. aiar 0.2 guarantees this for its single output file. The design moves that output to a new path and drops the guarantee.
- **Reproduction** (the first step is shown by Probe 1 on today's collection code):
  1. In a repository, `aiar create -o release.aiar.sh .` with more than 512 KiB of sources, under the default limit. This writes `./release.aiar-parts/` (9 parts, about 4.5 MiB).
  2. Run the same command again. Collection walks `.`, and `release.aiar-parts/*.sh` is neither `-o` nor gitignored, so every old part becomes a record. The new set is about the size of the sources plus the old set. Each further run adds another copy, so size grows linearly with the number of runs. This defeats the limit the feature exists for.
  3. A disclosure variant: the user notices a secret file in run 1, deletes it or adds it to `.gitignore`, and runs again. The new set still carries the secret, inside the old part records, and is pasted into a language model.
  4. A crashed run's `release.aiar-parts.old-<id>/` or `.new-<id>/` is swept in the same way.
- **Impact.** Every user whose `-o` lies inside the tree being archived is affected, which the existing code comment calls a normal case. Archives balloon on every run. A file the user removed or gitignored keeps reaching the destination: that is a credential-exposure path. I rate it P1 because it follows from the default (the limit always applies) on the second run.
- **Required correction.** Before packing, collection must exclude:
  - the exact `-o` path, as today;
  - the parts directory derived from `-o`, with all its contents;
  - every `<parts dir>.new-<uuid>` and `<parts dir>.old-<uuid>` sibling.

  State this in both implementations' requirements, and keep it even when the earlier output is about to be replaced.
- **Closure test.**
  1. Create a set with `-o` inside the archived tree.
  2. Run again. No record path starts with `release.aiar-parts`, and the size is unchanged within the separator delta.
  3. Plant `.old-<uuid>/` and `.new-<uuid>/` directories. They are not archived.
  4. Run the same test under the Rust CLI as a parity row.

### [P2-1] The replacement protocol covers only "directory to directory" with a failure at step 1; other failures, file/directory transitions and leftover recovery can destroy the only complete copy or leave a mixture

- **Location.** "Replacing earlier output", lines 158-183, especially steps 1-3 at lines 169-174 and the leftover rule at lines 176-178.
- **Violated invariant.** The design's own claim (lines 166-167): "a failure leaves either the old output or the new one, never a mixture".
- **State sequences that break it:**
  - **(a) The second rename fails or the run is killed after it.**
    - Step 2 has renamed `release.aiar-parts` to `.old-X`, and renaming `.new-X` to `release.aiar-parts` fails. On Windows this is the expected failure when an antivirus scanner or an editor holds a newly written part. Only step-1 failure has a defined rollback (line 173), so nothing at `release.aiar-parts` remains.
    - The next run "removes it if it holds only aiar parts" (line 177). This applies to both `.old-X` (the only complete old output) and `.new-X`, before or after the new write. The order is not specified. If the next run then fails at step 1, through disk full, Ctrl-C or a permission error, neither the old nor the new output exists.
  - **(b) A set replaces a single file.** Lines 158-159 remove `-o`, but steps 1-3 do not say when.
    - If `-o` is removed before the set is in place and creation fails, the old output is gone.
    - If it is removed after the swap and the run is killed in between, the old single archive and the new set coexist: a mixture.
  - **(c) A single file replaces a set.** Lines 180-183 remove the old parts directory "by the same rules", but `-o` is written in place (`aiar_base.py:1321`) and the order is not stated.
    - A kill between the two steps leaves a stale set beside the new archive. Line 183 says this never happens.
    - If the parts directory is removed first and the in-place write then fails, the user is left with a truncated `-o` and no set.
- **Impact.**
  - Earlier output is lost, which is not recoverable if the sources have changed since.
  - Mixed old and new output can be extracted without any warning. Running an old part extracts old content.
  - The Windows failure mode in (a) is the common one on the operator's main development host.
- **Required correction.** Specify the whole protocol as a state machine:
  - If the second rename fails, roll back the first: rename `.old-X` back to `release.aiar-parts`, then remove `.new-X`.
  - At the start of a run, if no `release.aiar-parts` exists and exactly one complete `.old-<uuid>` does, restore it before doing anything else. Never delete the only complete copy before the new output is in place.
  - Remove leftovers only after the new output has been committed.
  - For "set replaces file", stage the set, swap it in, and only then remove `-o`.
  - For "file replaces set", write `-o` to a temporary sibling file, rename it over `-o`, and only then remove the parts directory.
  - State the crash state left after each step and what the next run does with it.
- **Closure tests.** Inject a fault at each step: before rename 1, after rename 1, after rename 2, and before and after each removal. Cover all three transitions (directory to directory, file to directory, directory to file). After each fault, and after a following run that itself fails at step 1, a complete old or new output exists and no mixture is left. Run on Windows with a part held open between the renames.

### [P2-2] Different `-o` names map to one parts directory, so one run deletes another `-o`'s set

- **Location.**
  - The naming rule at lines 131-135: "every suffix from `.aiar` on (or every language and `.txt` suffix …) replaced by `.aiar-parts`".
  - The removal rules at lines 156-157 and 180-183.
  - The design's own exclusion at line 388: "Removing earlier output written for a different `-o`."
- **Violated invariant.** Creation removes only earlier output for the same `-o`. This is what line 388 promises, and it is also today's behaviour: `release.aiar.sh` and `release.aiar.ps1` coexist.
- **Reproduction under the text's own rule.** `-o release.aiar.sh`, `-o release.aiar.ps1`, `-o release.aiar.py`, `-o release.sh`, `-o release.aiar`, `-o release` and `-o release.aiar.sh.txt` all give `release.aiar-parts/`.
  1. `aiar create -o release.aiar.sh .` writes a bash set.
  2. `aiar create -o release.aiar.ps1 .` is run for Windows users. Every file carries a set line, so the bash set is removed (line 156) and replaced by the PowerShell set.
  3. A later `aiar create -o release.aiar.py src/small` fits in one part, and the PowerShell set is removed (line 181).
- **Impact.** Earlier output for another `-o` is deleted silently. Producing several language variants side by side, which today works and which aiar's five formats invite, becomes impossible at the default limit.
- **Required correction.** Either:
  - make the parts directory name injective in `-o`, for example the full `-o` basename plus `.parts` (`release.aiar.sh.parts/`), keeping the rule that it never equals the plain base name; or
  - before removing, check that each existing part's header names the same `-o` basename (line 211 already records it), and fail with no changes otherwise.

  Then align line 388 with the chosen rule.
- **Closure test.** Create bash and PowerShell sets for the same base name in one directory, then a single-file Python archive for it. All three outputs survive, and each extracts.

### [P2-3] The set line is matched anywhere in the first 20 lines, so a single archive that contains an aiar part is misidentified as a part of that part's set

- **Location.** Lines 203-205: "Readers match the pattern … anywhere in a part's first 20 lines". This rule is used by discovery (line 279), by "A file with no set line is a single archive" (line 275), and by the deletion test "carries a set line" (line 156). It contradicts line 194, which places the set line at line 2.
- **Violated invariants.**
  - Requirement 5: the output and behaviour of a single archive are as today.
  - A file belongs to a set only through its own header.
- **Reproduction** (Probe 2 at cde666d):
  1. `aiar create -o outer.aiar release.aiar-parts` writes the bare format. Its line 5 is the inner part's `# aiar-set: 6f1c… part 01 of 02 #`.
  2. Under the design, `aiar extract outer.aiar` reads that as its own set line. It then scans the directory, reports "missing parts 02 of 02", writes nothing, and exits 1, although `outer.aiar` is a complete single archive.
  3. If the real inner set sits in the same directory, `outer.aiar` is taken as a duplicate part 01 with different content. That is an error (line 288), so it also blocks extraction of the legitimate set.
  4. A multi-part bare outer set holds two matches in its first 20 lines, and the design does not say which one wins.
- **Impact.**
  - "Archiving archives", which the bash template's own comment names as supported, breaks: valid archives cannot be extracted without `--this-part`.
  - A stray file can veto extraction of an unrelated legitimate set.
  - The same loose match decides which files creation deletes.
- **Required correction.** Recognise the set line only at its fixed position: line 2, or line 1 for a format with no shebang or coding line (state which for the bare format). It must have the exact comment marker and closing form of that format. Remove "anywhere in the first 20 lines" for discovery, for the single-archive check and for deletion.
- **Closure test.**
  - A bare, single-part archive whose first archived file is an aiar part extracts as a single archive with status 0.
  - The same archive placed beside the inner set neither blocks nor joins that set.
  - The same rows pass for every format and in both CLIs.

### [P3-1] Discovery reads "the first 20 lines" of every regular file with no byte limit

- **Location.** Lines 277-281. Plan step 3.2 implements this with `head -n 20`.
- **Violated invariant.** The cost of discovery is bounded independently of unrelated files in the directory. Lines 189-190 explicitly anticipate "several sets downloaded into one folder".
- **Reproduction.**
  1. In `~/Downloads`, keep a multi-GB file with few or no newlines: a zero-filled disk image or a large single-line JSON or minified dump.
  2. Run a part from that directory. `head -n 20` reads the whole file, and capturing it in a bash variable holds it in memory. On bash 4.4+ it also warns about null bytes. Python's `readline()` likewise reads the whole file into memory.
- **Impact.** The extractor hangs or runs out of memory before reporting anything. Nothing is corrupted.
- **Required correction.** Bound the read per file, for example to the first 4 KiB, and consider only the fixed line position from P2-3. Skip unreadable files silently.
- **Closure test.** Put a 1 GiB zero-filled file beside a set. Extraction completes in about the same time as without it, in every extractor.

### [P3-2] Header content is not limited to archive-relative names, so the `-o` path and group roots can disclose local paths

- **Location.**
  - Line 211: "of release.aiar.sh.txt". The design does not say whether this is the `-o` basename or `-o` as given.
  - Lines 212-213 and 226-228: groups are named after the Git working tree (`find_git_root` returns an absolute resolved path) or "the command-line path that selected it". Arguments are resolved to absolute paths at `aiar_base.py:1222`.
- **Violated invariant.** Today an archive's content names only paths relative to `base_dir` (`aiar_base.py:585`). Nothing absolute enters the text that is pasted into a model.
- **Reproduction.** `cd repo/sub && aiar create -o /Users/<user>/clients/acme/out/x.aiar.sh .` The group root `repo` lies above `base_dir`, so no relative name exists. An implementation that writes the group's root path or `-o` as given puts `/Users/<user>/clients/acme/...` into every part header.
- **Impact.** The user name, client names and directory layout are disclosed to the language model.
- **Required correction.** State that header lines name only the `-o` basename, and groups by their path relative to `base_dir`. For a group root at or above `base_dir`, use `.`, or the common prefix of the group's record paths. Never write an absolute or `..` path into a part.
- **Closure test.** Grep every part for the absolute `base_dir`, `$HOME` and the `-o` directory. Nothing is found, in both CLIs.

### [P3-3] The design does not forbid extractors from executing other parts; discovered files are to be parsed only

- **Location.** Lines 277-294 ("Extract in part order … using each part's own data section and separator").
- **Violated invariant.** Running one part executes only that file's code. Any other file is read as data.
- **State sequence.** The simplest bash implementation runs `bash "$p" --this-part` for each matching file. The Python, Node and PowerShell equivalents are `exec` or `require`. With that implementation, any file in the directory whose header carries the set identifier (the identifier is in clear text in every part and every pasted copy) has its code run. The duplicate check (line 287) limits forgery to the slots of missing parts, which is the `--partial` case.
- **Impact.** It moves the trust boundary from "the file I ran" to "every file in the directory with this identifier". This is bounded, because bash's data path already lacks traversal checks (see section 3).
- **Required correction.** Add one sentence: extractors read other parts as data and never execute, source or import them, and they reject a discovered part whose format differs from the running part's.
- **Closure test.** In the conformance suite, replace part 02's extractor code with a marker command and keep its records intact. Running part 01 extracts part 02's records, and the marker never runs.

### [P3-4] The degraded path for users of older extractors is undocumented: aiar 0.2 `aiar extract` on a part extracts only that part, with status 0

- **Location.** Lines 93-98 ("Consequence for existing use") list only the change of default and the standard-output failure. Plan step 4.2 repeats the same list.
- **Violated invariant.** The design's own requirement 4: a user extracting part of a set learns that the result is incomplete.
- **Reproduction.** With aiar 0.2 installed from PyPI, `aiar extract release.aiar.01of09.sh` parses the part as an ordinary archive (each part is a valid archive). It prints "Extraction complete." and exits 0 with 1/9 of the tree.
- **Impact.** The tree is incomplete with no warning. It looks like a successful extraction.
- **Required correction.** State this behaviour in "Consequence for existing use" and in the release notes. Recommend the part's own self-extractor, or `aiar extract` 0.3 or later.
- **Closure test.** The release notes contain the statement, and the README section on parts names the version needed.

## 2. Invariant analysis

| Invariant | Status |
|---|---|
| Creation never deletes a file without a set line, or a subdirectory | Holds as written (lines 160-164), with the loose set-line test fixed by P2-3. Fail-before-change also protects a user who extracted into the parts directory: the next create refuses. |
| Earlier output never reaches a new archive | Broken by P1-1. |
| Only output for the same `-o` is replaced | Broken by P2-2. |
| Failure leaves old or new output, never a mixture | Broken by P2-1. |
| Leftovers are identified exactly | Weak. `.old-<set id>` should be matched as a UUID suffix, so a user's `release.aiar-parts.old-keep` backup is not swept. Folded into the P2-1 correction. |
| A single archive extracts as today | Broken by P2-3 for archives of archives. Holds otherwise. |
| Nothing is written before the set has been checked | Holds (lines 282-292). |
| Sets are told apart | Holds through the random UUID. Two runs never share an identifier. Renamed parts and parts from different runs in one folder are handled. |
| Discovery cost is bounded | Broken by P3-1. |
| Path traversal is not widened | Holds. Extraction stays relative to the current directory (lines 147-149), each part keeps its existing record handling, and over-limit files use ordinary records (lines 257-259). |
| Stale extracted files | Skip-existing on a re-created set keeps stale files silently, as in 0.2. Not widened. Running a second part after a full extraction is idempotent, and `--partial` followed by a complete run fills the gaps. |
| Best-effort size rule | No silent drop. Over-limit parts are warned about. A limit below the header size gives one file per part. Standard output fails only when several parts are needed, before anything is written (the packer runs first, line 102). |
| Bash 3.2 and BSD/GNU portability | Implementable. `cmp`, `head -n` and `dirname "$0"` exist on macOS, Linux and Git for Windows. A glob over `"$dir"/*` avoids leading-dash and newline problems if quoted. CRLF copies of a duplicate part compare as different, which gives a loud error, not corruption. |
| Disclosure | Record paths are unchanged. Headers can leak (P3-2). `-v` output and warnings go to standard error, not into the archive. |

## 3. Out-of-scope observations (pre-existing in aiar 0.2; not changed or widened by the design)

1. **The bash extractor has no traversal or absolute-path check.**
   - Evidence: `aiar_base.py:100-105` writes any `filepath` that does not exist, including `../x` and `/x`.
   - Impact: a crafted archive can write outside the current directory.
   - Suggested improvement: reject absolute paths and `..` components, matching the other extractors.
   - It does not block this design.
2. **The Node and PowerShell guards use a string-prefix check.**
   - Evidence: `aiar_base.py:218` and `305` use `startsWith(cwd)`, which accepts `../<cwd-name>-evil/x`.
   - Suggested improvement: compare path components, or check the separator after the prefix.
   - It does not block this design.
3. **`-o` is written in place.**
   - Evidence: `aiar_base.py:1321`. An interrupted create leaves a truncated archive.
   - This matters to the P2-1 "file replaces set" transition, whose correction asks for write-then-rename.
4. **Concurrent `aiar create` runs to the same `-o` interfere.** They do today too (interleaved writes). Under the design, one run's leftover sweep can delete another run's staging directory. Consider a lock file in a later change. It does not block this design.

## 4. Risks and next action

- **Blocking: P1-1, P2-1, P2-2 and P2-3.** Each has a bounded remedy that can be fixed in the text:
  - P1-1: one exclusion rule.
  - P2-1: a complete swap state machine with rollback and restore-before-delete.
  - P2-2: an injective parts directory name, or a check that existing parts name the same `-o` basename.
  - P2-3: the set line only at a fixed position.
- **Non-blocking: P3-1 to P3-4.** Each should be fixed in the same revision: a byte bound on discovery, archive-relative header names, a "never execute other parts" sentence, and a release note for older-extractor users.
- **Next action.** Revise the design and add the closure tests above to its test list. I pre-commit to GO on a revision that resolves P1-1, P2-1, P2-2 and P2-3 as specified.
