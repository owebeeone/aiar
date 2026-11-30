//! Replacing earlier output for the same `-o`, matching `aiar/output.py`.
//!
//! See "Replacing earlier output for the same `-o`" in
//! dev-docs/SIZE_LIMIT_DESIGN.md. O is the `-o` path and D its parts
//! directory. New output is written under a `.new-<id>` name and swapped into
//! place, so a complete copy of the old or the new output exists after every
//! step.

use std::fs;
use std::io::{self, Read};
use std::path::{Path, PathBuf};
use std::sync::OnceLock;

use regex::bytes::Regex;

use crate::naming::{parts_directory, staging_leftover, staging_path};
use crate::paths::os_bytes;
use crate::sets::{encode_header_name, read_part_line, read_set_line, Recognised, SetLine};

/// How much of a file is read to decide whether it is aiar output.
const PROBE_BYTES: u64 = 65536;

fn separator_definition() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| {
        Regex::new(
            r#"(?m-u)^(?:const |\$)?SEPARATOR ?= ?"\+{10}-{8}:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}:""#,
        )
        .expect("separator regex")
    })
}

/// Why the output could not be written; both are status 1.
#[derive(Debug)]
pub enum OutputError {
    /// Earlier output is not all aiar output for this `-o`; nothing changed.
    Refused { output: PathBuf, blocking: Vec<(PathBuf, String)> },
    /// Writing or renaming failed before the new output was in place; nothing changed.
    Failed(String),
}

impl std::fmt::Display for OutputError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            OutputError::Refused { output, blocking } => {
                write!(
                    f,
                    "cannot replace the earlier output for '{}'; these are not aiar output for it:",
                    output.display()
                )?;
                for (path, reason) in blocking {
                    write!(f, "\n  {}: {reason}", path.display())?;
                }
                Ok(())
            }
            OutputError::Failed(message) => f.write_str(message),
        }
    }
}

/// A `.new-<uuid>` or `.old-<uuid>` sibling of O or D.
#[derive(Clone, Debug)]
pub struct Leftover {
    pub path: PathBuf,
    pub is_directory_target: bool,
    pub stage: String,
    pub qualifies: bool,
    pub complete: bool,
}

#[derive(Clone, Debug)]
pub struct State {
    pub output: PathBuf,
    pub directory: PathBuf,
    pub o_exists: bool,
    pub d_exists: bool,
    pub blocking: Vec<(PathBuf, String)>,
    pub leftovers: Vec<Leftover>,
}

fn lexists(path: &Path) -> bool {
    fs::symlink_metadata(path).is_ok()
}

fn is_regular_file(path: &Path) -> bool {
    fs::symlink_metadata(path).map(|m| m.file_type().is_file()).unwrap_or(false)
}

fn is_directory(path: &Path) -> bool {
    fs::symlink_metadata(path).map(|m| m.file_type().is_dir()).unwrap_or(false)
}

fn probe(path: &Path) -> Option<Vec<u8>> {
    let mut data = Vec::new();
    fs::File::open(path).ok()?.take(PROBE_BYTES).read_to_end(&mut data).ok()?;
    Some(data)
}

/// A regular file whose header defines an aiar SEPARATOR.
pub fn is_aiar_archive(path: &Path) -> bool {
    if !is_regular_file(path) {
        return false;
    }
    let Some(data) = probe(path) else {
        return false;
    };
    let data = data.strip_prefix(b"\xef\xbb\xbf").unwrap_or(&data);
    separator_definition().is_match(data)
}

fn strerror(e: &io::Error) -> String {
    // Python prints e.strerror: the OS message without the "(os error N)" suffix.
    let text = e.to_string();
    match text.rfind(" (os error ") {
        Some(i) => text[..i].to_string(),
        None => text,
    }
}

/// The set line of `path` if it is a part for the `-o` named `encoded_name`, else a reason.
fn inspect_part(path: &Path, encoded_name: &[u8]) -> Result<SetLine, String> {
    if is_directory(path) {
        return Err("a directory".into());
    }
    if !is_regular_file(path) {
        return Err("not a regular file".into());
    }
    let Some(data) = probe(path) else {
        return Err("unreadable".into());
    };
    let set = match read_set_line(&data, false) {
        Recognised::Part(set) => set,
        Recognised::Malformed => return Err("malformed set line".into()),
        Recognised::None => return Err("no set line".into()),
    };
    let Some(part) = read_part_line(&data, &set) else {
        return Err("no aiar part line".into());
    };
    if part.output_name != encoded_name {
        return Err(format!("a part of other output ({})", String::from_utf8_lossy(&part.output_name)));
    }
    Ok(set)
}

fn sorted_entries(directory: &Path) -> io::Result<Vec<PathBuf>> {
    let mut names: Vec<Vec<u8>> = Vec::new();
    for entry in fs::read_dir(directory)? {
        names.push(os_bytes(&entry?.file_name()));
    }
    // Python sorts os.listdir() names as str.
    names.sort_by_key(|n| crate::paths::python_str_key(n));
    Ok(names.into_iter().map(|n| directory.join(crate::paths::path_from_bytes(&n))).collect())
}

/// Entries of `directory` that are not parts for `output_name`, and whether it holds a complete set.
pub fn inspect_directory(directory: &Path, output_name: &[u8]) -> (Vec<(PathBuf, String)>, bool) {
    if !is_directory(directory) {
        return (vec![(directory.to_path_buf(), "not a directory".into())], false);
    }
    let encoded = encode_header_name(output_name).into_bytes();
    let entries = match sorted_entries(directory) {
        Ok(entries) => entries,
        Err(e) => return (vec![(directory.to_path_buf(), format!("unreadable ({})", strerror(&e)))], false),
    };
    let mut blocking = Vec::new();
    let mut lines: Vec<SetLine> = Vec::new();
    for path in entries {
        match inspect_part(&path, &encoded) {
            Ok(set) => lines.push(set),
            Err(reason) => blocking.push((path, reason)),
        }
    }
    let complete = blocking.is_empty() && !lines.is_empty() && {
        let first = &lines[0];
        let same = lines.iter().all(|s| s.set_id == first.set_id && s.total == first.total && s.lang == first.lang);
        let mut numbers: Vec<usize> = lines.iter().map(|s| s.number).collect();
        numbers.sort_unstable();
        same && numbers == (1..=first.total).collect::<Vec<_>>()
    };
    (blocking, complete)
}

fn file_name(path: &Path) -> String {
    path.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default()
}

fn parent_dir(path: &Path) -> PathBuf {
    match path.parent() {
        Some(p) if !p.as_os_str().is_empty() => p.to_path_buf(),
        _ => PathBuf::from("."),
    }
}

fn join_parent(path: &Path, name: &str) -> PathBuf {
    match path.parent() {
        Some(p) => p.join(name),
        None => PathBuf::from(name),
    }
}

fn leftovers(output: &Path, directory: &Path) -> Vec<Leftover> {
    let Ok(entries) = sorted_entries(&parent_dir(output)) else {
        return Vec::new();
    };
    let (o_name, d_name) = (file_name(output), file_name(directory));
    let mut found = Vec::new();
    for entry in entries {
        let name = file_name(&entry);
        let path = join_parent(output, &name);
        if let Some((stage, _)) = staging_leftover(&name, &o_name) {
            let ok = is_aiar_archive(&path);
            found.push(Leftover { path, is_directory_target: false, stage, qualifies: ok, complete: ok });
        } else if let Some((stage, _)) = staging_leftover(&name, &d_name) {
            let output_name = output.file_name().map(os_bytes).unwrap_or_default();
            let (blocking, complete) = inspect_directory(&path, &output_name);
            found.push(Leftover { path, is_directory_target: true, stage, qualifies: blocking.is_empty(), complete });
        }
    }
    found
}

/// What exists at O, at D, and among their `.new-`/`.old-` leftovers.
pub fn classify(output: &Path) -> State {
    let directory = parts_directory(output);
    let mut state = State {
        output: output.to_path_buf(),
        directory: directory.clone(),
        o_exists: lexists(output),
        d_exists: lexists(&directory),
        blocking: Vec::new(),
        leftovers: Vec::new(),
    };
    if state.o_exists && !is_aiar_archive(output) {
        state.blocking.push((output.to_path_buf(), "not an aiar archive".into()));
    }
    if state.d_exists {
        let output_name = output.file_name().map(os_bytes).unwrap_or_default();
        state.blocking.extend(inspect_directory(&directory, &output_name).0);
    }
    state.leftovers = leftovers(output, &directory);
    state
}

/// The file operations used by replacement. Tests override them to inject faults.
pub trait FileOps {
    fn rename(&mut self, src: &Path, dst: &Path) -> io::Result<()> {
        fs::rename(src, dst)
    }
    fn mkdir(&mut self, path: &Path) -> io::Result<()> {
        fs::create_dir(path)
    }
    fn write(&mut self, path: &Path, data: &[u8]) -> io::Result<()> {
        use std::io::Write;
        fs::OpenOptions::new().write(true).create_new(true).open(path)?.write_all(data)
    }
    fn remove(&mut self, path: &Path) -> io::Result<()> {
        if is_directory(path) {
            fs::remove_dir_all(path)
        } else {
            fs::remove_file(path)
        }
    }
}

pub struct RealOps;
impl FileOps for RealOps {}

/// Start-of-run recovery: restore a lone complete `.old-` copy when O and D are both gone.
pub fn recover(state: State, ops: &mut dyn FileOps) -> (State, Vec<String>) {
    if state.o_exists || state.d_exists {
        return (state, Vec::new());
    }
    let complete_old: Vec<&Leftover> = state.leftovers.iter().filter(|l| l.stage == "old" && l.complete).collect();
    if complete_old.len() != 1 {
        return (state, Vec::new());
    }
    let lo = complete_old[0].clone();
    let target = if lo.is_directory_target { state.directory.clone() } else { state.output.clone() };
    if let Err(e) = ops.rename(&lo.path, &target) {
        let note = format!(
            "Warning: could not restore '{}' from '{}': {}",
            target.display(),
            lo.path.display(),
            strerror(&e)
        );
        return (state, vec![note]);
    }
    let note = format!("Restored '{}' from '{}', left by an interrupted run.", target.display(), lo.path.display());
    (classify(&state.output), vec![note])
}

/// What to write: one file, or a set of named parts.
pub enum NewOutput {
    Single(Vec<u8>),
    Parts(Vec<(String, Vec<u8>)>),
}

fn remove_quietly(ops: &mut dyn FileOps, path: &Path) {
    if lexists(path) {
        let _ = ops.remove(path);
    }
}

fn stage(state: &State, set_id: &str, new: &NewOutput, ops: &mut dyn FileOps) -> Result<PathBuf, OutputError> {
    let staged = match new {
        NewOutput::Single(_) => staging_path(&state.output, "new", set_id),
        NewOutput::Parts(_) => staging_path(&state.directory, "new", set_id),
    }
    .map_err(OutputError::Failed)?;
    let result = (|| -> Result<(), (PathBuf, io::Error)> {
        match new {
            NewOutput::Single(data) => ops.write(&staged, data).map_err(|e| (staged.clone(), e)),
            NewOutput::Parts(parts) => {
                ops.mkdir(&staged).map_err(|e| (staged.clone(), e))?;
                for (name, data) in parts {
                    let path = staged.join(name);
                    ops.write(&path, data).map_err(|e| (path, e))?;
                }
                Ok(())
            }
        }
    })();
    if let Err((path, e)) = result {
        remove_quietly(ops, &staged);
        return Err(OutputError::Failed(format!("cannot write '{}': {}", path.display(), strerror(&e))));
    }
    Ok(staged)
}

/// Move the new output into place; on a failed rename undo this run's renames.
/// Returns the `.old-<id>` entries made, to be removed afterwards.
fn swap(state: &State, set_id: &str, staged: &Path, to_set: bool, ops: &mut dyn FileOps) -> Result<Vec<PathBuf>, OutputError> {
    let old = |p: &Path| staging_path(p, "old", set_id).map_err(OutputError::Failed);
    let mut steps: Vec<(PathBuf, PathBuf)> = Vec::new();
    if state.d_exists {
        steps.push((state.directory.clone(), old(&state.directory)?));
    }
    if to_set {
        if state.o_exists {
            steps.push((state.output.clone(), old(&state.output)?));
        }
        steps.push((staged.to_path_buf(), state.directory.clone()));
    } else {
        steps.push((staged.to_path_buf(), state.output.clone()));
    }
    let mut done: Vec<(PathBuf, PathBuf)> = Vec::new();
    for (src, dst) in steps {
        if let Err(e) = ops.rename(&src, &dst) {
            let mut undo_failed = Vec::new();
            for (a, b) in done.iter().rev() {
                if ops.rename(b, a).is_err() {
                    undo_failed.push(b.clone());
                }
            }
            remove_quietly(ops, staged);
            let mut message = format!("cannot rename '{}' to '{}': {}", src.display(), dst.display(), strerror(&e));
            if !undo_failed.is_empty() {
                let kept: Vec<String> = undo_failed.iter().map(|p| format!("'{}'", p.display())).collect();
                message += &format!("; the earlier output could not be moved back and is in {}", kept.join(", "));
            }
            return Err(OutputError::Failed(message));
        }
        done.push((src, dst));
    }
    Ok(done.into_iter().map(|(_, dst)| dst).filter(|d| *d != state.output && *d != state.directory).collect())
}

/// Replace whatever earlier output exists for `output` with `new`.
///
/// Returns where the new output is. Problems removing old copies afterwards
/// are passed to `warn` and are not errors.
pub fn replace_output(
    output: &Path,
    set_id: &str,
    new: &NewOutput,
    ops: &mut dyn FileOps,
    warn: &mut dyn FnMut(String),
) -> Result<PathBuf, OutputError> {
    let (state, notes) = recover(classify(output), ops);
    for note in notes {
        warn(note);
    }
    if !state.blocking.is_empty() {
        return Err(OutputError::Refused { output: output.to_path_buf(), blocking: state.blocking });
    }
    let to_set = matches!(new, NewOutput::Parts(_));
    let staged = stage(&state, set_id, new, ops)?;
    let old_copies = swap(&state, set_id, &staged, to_set, ops)?;

    // The new output is in place: failures from here on only leave things behind.
    let mut left = Vec::new();
    for path in old_copies {
        if ops.remove(&path).is_err() {
            left.push(path);
        }
    }
    for lo in &state.leftovers {
        if !lexists(&lo.path) {
            continue;
        }
        if !lo.qualifies {
            warn(format!(
                "Note: kept '{}', left by an earlier run; it holds files that are not aiar output for '{}'.",
                lo.path.display(),
                output.display()
            ));
            continue;
        }
        if ops.remove(&lo.path).is_err() {
            left.push(lo.path.clone());
        }
    }
    for path in left {
        warn(format!("Warning: could not remove '{}'; a later run will remove it.", path.display()));
    }
    Ok(if to_set { state.directory } else { state.output })
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::archive::{render_header, HeaderVariant, Lang};
    use crate::naming::part_name;
    use crate::paths::resolve;
    use crate::sets::set_line;
    use std::collections::BTreeMap;
    use std::panic::{catch_unwind, AssertUnwindSafe};
    use std::sync::atomic::{AtomicUsize, Ordering};

    const SEP: &str = "++++++++++--------:11111111-2222-4333-8444-555555555555:";

    fn id(n: usize) -> String {
        format!("{n:08x}-0000-4000-8000-{n:012x}")
    }

    fn single_archive(tag: &str) -> Vec<u8> {
        let mut data = render_header(Lang::Bash, SEP, HeaderVariant::default(), "");
        data.extend(format!("{SEP}t:{tag}.txt\n{tag}\n").bytes());
        data
    }

    fn part(output_name: &str, set_id: &str, n: usize, total: usize, tag: &str) -> Vec<u8> {
        let width = total.to_string().len();
        let header = set_line(set_id, n, total, Lang::Bash)
            + &format!("# aiar part {n:0width$} of {total} of {}, limit 1000 bytes #\n", encode_header_name(output_name.as_bytes()));
        let mut data = render_header(Lang::Bash, SEP, HeaderVariant::default(), &header);
        data.extend(format!("{SEP}t:{tag}{n}\n{tag}\n").bytes());
        data
    }

    fn new_set(output: &Path, set_id: &str, total: usize, tag: &str) -> NewOutput {
        let name = file_name(output);
        NewOutput::Parts((1..=total).map(|n| (part_name(output, n, total).unwrap(), part(&name, set_id, n, total, tag))).collect())
    }

    struct Fault {
        at: Option<usize>,
        crash: bool,
        only: Option<&'static str>,
        count: usize,
    }

    impl Fault {
        fn new(at: usize, crash: bool, only: Option<&'static str>) -> Fault {
            Fault { at: Some(at), crash, only, count: 0 }
        }
        fn tick(&mut self, kind: &str) -> io::Result<()> {
            if self.only.is_some_and(|o| o != kind) {
                return Ok(());
            }
            let n = self.count;
            self.count += 1;
            if Some(n) == self.at {
                if self.crash {
                    panic!("simulated crash");
                }
                return Err(io::Error::new(io::ErrorKind::PermissionDenied, "injected fault"));
            }
            Ok(())
        }
    }

    impl FileOps for Fault {
        fn rename(&mut self, src: &Path, dst: &Path) -> io::Result<()> {
            self.tick("rename")?;
            fs::rename(src, dst)
        }
        fn mkdir(&mut self, path: &Path) -> io::Result<()> {
            self.tick("write")?;
            fs::create_dir(path)
        }
        fn write(&mut self, path: &Path, data: &[u8]) -> io::Result<()> {
            self.tick("write")?;
            fs::write(path, data)
        }
        fn remove(&mut self, path: &Path) -> io::Result<()> {
            self.tick("remove")?;
            RealOps.remove(path)
        }
    }

    struct Case {
        dir: PathBuf,
        output: PathBuf,
        parts: PathBuf,
        next_id: usize,
    }

    impl Case {
        fn new() -> Case {
            static COUNT: AtomicUsize = AtomicUsize::new(0);
            let n = COUNT.fetch_add(1, Ordering::SeqCst);
            let dir = std::env::temp_dir().join(format!("aiar_output_{}_{n}", std::process::id()));
            fs::create_dir_all(&dir).unwrap();
            let dir = resolve(&dir);
            let output = dir.join("release.aiar.sh.txt");
            let parts = parts_directory(&output);
            Case { dir, output, parts, next_id: 100 }
        }

        fn reset(&self) {
            for entry in fs::read_dir(&self.dir).unwrap() {
                RealOps.remove(&entry.unwrap().path()).unwrap();
            }
        }

        fn write_old(&mut self, kind: &str) -> Vec<Vec<Vec<u8>>> {
            let mut written = Vec::new();
            if kind == "O" || kind == "both" {
                let data = single_archive("old-o");
                fs::write(&self.output, &data).unwrap();
                written.push(vec![data]);
            }
            if kind == "D" || kind == "both" {
                let set_id = self.id();
                let NewOutput::Parts(parts) = new_set(&self.output, &set_id, 3, "old-d") else { unreachable!() };
                fs::create_dir(&self.parts).unwrap();
                let mut datas = Vec::new();
                for (name, data) in parts {
                    fs::write(self.parts.join(name), &data).unwrap();
                    datas.push(data);
                }
                datas.sort();
                written.push(datas);
            }
            written
        }

        fn id(&mut self) -> String {
            self.next_id += 1;
            id(self.next_id)
        }

        fn run(&mut self, new: &NewOutput, ops: &mut dyn FileOps) -> (Result<PathBuf, OutputError>, Vec<String>) {
            let set_id = self.id();
            let mut warnings = Vec::new();
            let result = replace_output(&self.output, &set_id, new, ops, &mut |w| warnings.push(w));
            (result, warnings)
        }

        fn snapshot(&self) -> BTreeMap<PathBuf, Option<Vec<u8>>> {
            fn walk(dir: &Path, root: &Path, out: &mut BTreeMap<PathBuf, Option<Vec<u8>>>) {
                for entry in fs::read_dir(dir).unwrap() {
                    let path = entry.unwrap().path();
                    let rel = path.strip_prefix(root).unwrap().to_path_buf();
                    if path.is_dir() {
                        out.insert(rel, None);
                        walk(&path, root, out);
                    } else {
                        out.insert(rel, Some(fs::read(&path).unwrap()));
                    }
                }
            }
            let mut out = BTreeMap::new();
            walk(&self.dir, &self.dir, &mut out);
            out
        }

        /// Complete outputs at canonical or `.old-` names, each as sorted file contents.
        fn complete_outputs(&self) -> Vec<Vec<Vec<u8>>> {
            let mut found = Vec::new();
            for entry in fs::read_dir(&self.dir).unwrap() {
                let path = entry.unwrap().path();
                let name = file_name(&path);
                let canonical = name == file_name(&self.output) || name == file_name(&self.parts);
                if !(canonical || name.contains(".old-")) {
                    continue;
                }
                if path.is_file() {
                    found.push(vec![fs::read(&path).unwrap()]);
                } else {
                    let mut datas: Vec<Vec<u8>> = fs::read_dir(&path).unwrap().map(|e| fs::read(e.unwrap().path()).unwrap()).collect();
                    datas.sort();
                    found.push(datas);
                }
            }
            found
        }

        fn assert_only_new(&self, new: &NewOutput) {
            let mut names: Vec<String> = fs::read_dir(&self.dir).unwrap().map(|e| file_name(&e.unwrap().path())).collect();
            names.sort();
            match new {
                NewOutput::Single(data) => {
                    assert_eq!(names, [file_name(&self.output)]);
                    assert_eq!(&fs::read(&self.output).unwrap(), data);
                }
                NewOutput::Parts(parts) => {
                    assert_eq!(names, [file_name(&self.parts)]);
                    let mut got: Vec<String> = fs::read_dir(&self.parts).unwrap().map(|e| file_name(&e.unwrap().path())).collect();
                    got.sort();
                    let mut want: Vec<String> = parts.iter().map(|(n, _)| n.clone()).collect();
                    want.sort();
                    assert_eq!(got, want);
                }
            }
        }

        fn signature(new: &NewOutput) -> Vec<Vec<u8>> {
            match new {
                NewOutput::Single(d) => vec![d.clone()],
                NewOutput::Parts(p) => {
                    let mut v: Vec<Vec<u8>> = p.iter().map(|(_, d)| d.clone()).collect();
                    v.sort();
                    v
                }
            }
        }

        fn new_output(&self, kind: &str, tag: &str) -> NewOutput {
            if kind == "set" {
                new_set(&self.output, &id(9999), 2, tag)
            } else {
                NewOutput::Single(single_archive(tag))
            }
        }
    }

    impl Drop for Case {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.dir);
        }
    }

    #[test]
    fn every_transition() {
        let mut c = Case::new();
        for old in ["none", "O", "D", "both"] {
            for kind in ["set", "file"] {
                c.reset();
                c.write_old(old);
                let new = c.new_output(kind, "new");
                let (result, warnings) = c.run(&new, &mut RealOps);
                let where_ = result.unwrap();
                assert_eq!(where_, if kind == "set" { c.parts.clone() } else { c.output.clone() });
                c.assert_only_new(&new);
                assert!(warnings.is_empty(), "{warnings:?}");
            }
        }
    }

    #[test]
    fn failure_at_every_rename_restores_the_old_output() {
        let mut c = Case::new();
        for old in ["none", "O", "D", "both"] {
            for kind in ["set", "file"] {
                for at in 0..4 {
                    c.reset();
                    c.write_old(old);
                    let before = c.snapshot();
                    let new = c.new_output(kind, "new");
                    match c.run(&new, &mut Fault::new(at, false, Some("rename"))).0 {
                        Err(OutputError::Failed(_)) => assert_eq!(c.snapshot(), before, "{old} {kind} {at}"),
                        Err(e) => panic!("{e}"),
                        Ok(_) => c.assert_only_new(&new),
                    }
                }
            }
        }
    }

    #[test]
    fn crash_after_every_step_then_a_failing_run_then_a_good_run() {
        let mut c = Case::new();
        for old_kind in ["O", "D", "both"] {
            for kind in ["set", "file"] {
                for at in 0..12 {
                    c.reset();
                    let old = c.write_old(old_kind);
                    let new = c.new_output(kind, "new");
                    let sig = Case::signature(&new);
                    let _ = catch_unwind(AssertUnwindSafe(|| c.run(&new, &mut Fault::new(at, true, None))));
                    let present = c.complete_outputs();
                    let ok = |p: &Vec<Vec<Vec<u8>>>| old.iter().all(|o| p.contains(o)) || p.contains(&sig);
                    assert!(ok(&present), "{old_kind} {kind} crash {at}");
                    let next = c.new_output("set", "next");
                    let _ = c.run(&next, &mut Fault::new(1, false, Some("write")));
                    assert!(ok(&c.complete_outputs()), "{old_kind} {kind} crash {at}, then failing run");
                    let last = c.new_output(kind, "final");
                    c.run(&last, &mut RealOps).0.unwrap();
                    c.assert_only_new(&last);
                }
            }
        }
    }

    #[test]
    fn blocking_entries_refuse_before_any_change() {
        let mut c = Case::new();
        fs::create_dir(&c.parts).unwrap();
        fs::write(c.parts.join("good.sh"), part(&file_name(&c.output), &id(1), 1, 2, "g")).unwrap();
        fs::write(c.parts.join("x.txt"), b"hello\n").unwrap();
        fs::write(c.parts.join("o.sh"), part("other.sh", &id(1), 2, 2, "o")).unwrap();
        fs::create_dir(c.parts.join("sub")).unwrap();
        let before = c.snapshot();
        let new = NewOutput::Single(single_archive("n"));
        match c.run(&new, &mut RealOps).0 {
            Err(OutputError::Refused { blocking, .. }) => {
                let reasons: Vec<&str> = blocking.iter().map(|(_, r)| r.as_str()).collect();
                assert_eq!(reasons, ["a part of other output (other.sh)", "a directory", "no set line"]);
            }
            other => panic!("{:?}", other.map(|_| ())),
        }
        assert_eq!(c.snapshot(), before);
    }

    #[test]
    fn recovery_and_keep_directories() {
        let mut c = Case::new();
        let old = c.dir.join(format!("{}.old-{}", file_name(&c.parts), id(5)));
        fs::create_dir(&old).unwrap();
        for n in 1..=2 {
            fs::write(old.join(part_name(&c.output, n, 2).unwrap()), part(&file_name(&c.output), &id(1), n, 2, "o")).unwrap();
        }
        let keep = c.dir.join(format!("{}.old-keep", file_name(&c.parts)));
        fs::create_dir(&keep).unwrap();
        fs::write(keep.join("mine.txt"), b"mine\n").unwrap();
        let (state, notes) = recover(classify(&c.output), &mut RealOps);
        assert!(state.d_exists);
        assert!(notes[0].starts_with("Restored"));
        let new = c.new_output("file", "n");
        c.run(&new, &mut RealOps).0.unwrap();
        assert!(keep.join("mine.txt").exists());
    }

    #[test]
    fn removal_failure_after_swap_warns_and_next_run_cleans_up() {
        let mut c = Case::new();
        c.write_old("D");
        let new = c.new_output("set", "new");
        let (result, warnings) = c.run(&new, &mut Fault::new(0, false, Some("remove")));
        result.unwrap();
        assert!(warnings.iter().any(|w| w.contains("could not remove")));
        let last = c.new_output("file", "final");
        let (result, warnings) = c.run(&last, &mut RealOps);
        result.unwrap();
        c.assert_only_new(&last);
        assert!(warnings.is_empty());
    }
}
