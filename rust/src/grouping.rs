//! Grouping of archived files by repository, matching `aiar/grouping.py`.
//!
//! See "Grouping" in dev-docs/SIZE_LIMIT_DESIGN.md. The group of a file is its
//! innermost Git working tree; a file outside any repository belongs to the
//! group of the command-line path that selected it.

// The CLI uses this from Phase 2 of the size-limit plan.
#![allow(dead_code)]

use std::collections::{BTreeMap, HashMap};
use std::path::{Path, PathBuf};

use crate::paths::{is_within, os_bytes, posix_relative, python_path_cmp, PathKey};

/// Files from one repository (or one operand outside any repository).
///
/// `root` is the absolute root of the group. `name` is its path relative to
/// the archive's base directory, or "." when the root is at or above it.
/// `files` are absolute paths, sorted like Python's `Path`.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Group {
    pub root: PathBuf,
    pub name: String,
    pub files: Vec<PathBuf>,
}

/// `path` relative to `base_dir` as a POSIX path, or "." at or above it.
pub fn relative_name(path: &Path, base_dir: &Path) -> String {
    if is_within(base_dir, path) {
        return ".".to_string();
    }
    match posix_relative(path, base_dir) {
        Some(rel) => String::from_utf8_lossy(&rel).into_owned(),
        // Not under the base directory; only its last component is archived.
        None => path.file_name().map(|n| String::from_utf8_lossy(&os_bytes(n)).into_owned()).unwrap_or_default(),
    }
}

/// Innermost Git working tree of a directory, cached per directory. Like
/// Python's grouping, the filesystem root is checked too.
#[derive(Default)]
struct GitRootFinder {
    cache: HashMap<PathBuf, Option<PathBuf>>,
}

impl GitRootFinder {
    fn find(&mut self, directory: &Path) -> Option<PathBuf> {
        let mut visited = Vec::new();
        let mut current = directory;
        let result = loop {
            if let Some(cached) = self.cache.get(current) {
                break cached.clone();
            }
            visited.push(current.to_path_buf());
            if current.join(".git").exists() {
                break Some(current.to_path_buf());
            }
            match current.parent() {
                Some(parent) => current = parent,
                None => break None,
            }
        };
        for d in visited {
            self.cache.insert(d, result.clone());
        }
        result
    }
}

fn operand_for<'a>(path: &Path, operands: &'a [PathBuf]) -> Option<&'a PathBuf> {
    operands.iter().find(|operand| is_within(path, operand))
}

/// Python's `Path.as_posix()`, used only to order groups that share a name.
fn posix_string(path: &Path) -> String {
    let text = path.to_string_lossy();
    if cfg!(windows) {
        text.replace('\\', "/")
    } else {
        text.into_owned()
    }
}

/// Group resolved `files` by innermost Git working tree, else by operand.
///
/// `operands` are the resolved command-line paths in the order given; a file
/// outside any repository goes to the first operand that contains it.
/// Groups are returned sorted by name, then root.
pub fn group_files(files: &[PathBuf], operands: &[PathBuf], base_dir: &Path) -> Vec<Group> {
    let mut finder = GitRootFinder::default();
    let mut members: BTreeMap<PathKey, Vec<PathBuf>> = BTreeMap::new();
    for path in files {
        let parent = path.parent().unwrap_or(path);
        let root = match finder.find(parent) {
            Some(root) => root,
            None => operand_for(path, operands).cloned().unwrap_or_else(|| parent.to_path_buf()),
        };
        members.entry(PathKey(root)).or_default().push(path.clone());
    }
    let mut groups: Vec<Group> = members
        .into_iter()
        .map(|(PathKey(root), mut paths)| {
            paths.sort_by(|a, b| python_path_cmp(a, b));
            Group { name: relative_name(&root, base_dir), root, files: paths }
        })
        .collect();
    groups.sort_by(|a, b| (&a.name, posix_string(&a.root)).cmp(&(&b.name, posix_string(&b.root))));
    groups
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::paths::resolve;
    use std::fs;
    use std::sync::atomic::{AtomicUsize, Ordering};

    struct TempDir(PathBuf);

    impl TempDir {
        fn new() -> TempDir {
            static COUNT: AtomicUsize = AtomicUsize::new(0);
            let n = COUNT.fetch_add(1, Ordering::SeqCst);
            let dir = std::env::temp_dir().join(format!("aiar_group_{}_{n}", std::process::id()));
            fs::create_dir_all(&dir).unwrap();
            TempDir(resolve(&dir))
        }
    }

    impl Drop for TempDir {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.0);
        }
    }

    fn touch(path: PathBuf) -> PathBuf {
        fs::create_dir_all(path.parent().unwrap()).unwrap();
        fs::write(&path, b"x\n").unwrap();
        path
    }

    fn names(groups: &[Group], root: &Path) -> Vec<(String, Vec<String>)> {
        groups
            .iter()
            .map(|g| {
                let mut files: Vec<String> =
                    g.files.iter().map(|f| String::from_utf8(posix_relative(f, root).unwrap()).unwrap()).collect();
                files.sort();
                (g.name.clone(), files)
            })
            .collect()
    }

    fn owned(expected: &[(&str, &[&str])]) -> Vec<(String, Vec<String>)> {
        expected.iter().map(|(n, f)| (n.to_string(), f.iter().map(|s| s.to_string()).collect())).collect()
    }

    #[test]
    fn nested_repositories_give_one_group_each() {
        let t = TempDir::new();
        let ws = t.0.join("ws");
        fs::create_dir_all(ws.join(".git")).unwrap();
        fs::create_dir_all(ws.join("member-a").join(".git")).unwrap();
        touch(ws.join("member-b").join(".git")); // a .git file, as in a linked worktree
        let files = vec![
            touch(ws.join("README.md")),
            touch(ws.join("docs").join("a.md")),
            touch(ws.join("member-a").join("src").join("a.c")),
            touch(ws.join("member-a").join("b.c")),
            touch(ws.join("member-b").join("c.c")),
        ];
        let groups = group_files(&files, std::slice::from_ref(&ws), &t.0);
        assert_eq!(
            names(&groups, &t.0),
            owned(&[
                ("ws", &["ws/README.md", "ws/docs/a.md"]),
                ("ws/member-a", &["ws/member-a/b.c", "ws/member-a/src/a.c"]),
                ("ws/member-b", &["ws/member-b/c.c"]),
            ])
        );
    }

    #[test]
    fn files_outside_repositories_group_by_operand() {
        let t = TempDir::new();
        let (a, b) = (t.0.join("a"), t.0.join("b"));
        let files = vec![touch(a.join("x")), touch(a.join("sub").join("y")), touch(b.join("z"))];
        let groups = group_files(&files, &[a, b], &t.0);
        assert_eq!(names(&groups, &t.0), owned(&[("a", &["a/sub/y", "a/x"]), ("b", &["b/z"])]));
    }

    #[test]
    fn overlapping_operands_use_the_first() {
        let t = TempDir::new();
        let a = t.0.join("a");
        let files = vec![touch(a.join("sub").join("y"))];
        let groups = group_files(&files, &[a.join("sub"), a], &t.0);
        assert_eq!(names(&groups, &t.0), owned(&[("a/sub", &["a/sub/y"])]));
    }

    #[test]
    fn repository_at_or_above_base_is_dot() {
        let t = TempDir::new();
        fs::create_dir_all(t.0.join(".git")).unwrap();
        let base = t.0.join("src");
        let files = vec![touch(base.join("m.c"))];
        let groups = group_files(&files, std::slice::from_ref(&base), &base);
        assert_eq!(groups.len(), 1);
        assert_eq!(groups[0].name, ".");
        assert_eq!(groups[0].root, t.0);
    }

    #[test]
    fn file_operand_outside_repository() {
        let t = TempDir::new();
        let f = touch(t.0.join("loose.txt"));
        let groups = group_files(std::slice::from_ref(&f), std::slice::from_ref(&f), &t.0);
        assert_eq!(names(&groups, &t.0), owned(&[("loose.txt", &["loose.txt"])]));
    }

    #[test]
    fn deterministic_order() {
        let t = TempDir::new();
        let files: Vec<PathBuf> = ["c", "a", "b"].iter().map(|n| touch(t.0.join(n).join("f"))).collect();
        let operands: Vec<PathBuf> = ["c", "a", "b"].iter().map(|n| t.0.join(n)).collect();
        let first = group_files(&files, &operands, &t.0);
        let reversed: Vec<PathBuf> = files.iter().rev().cloned().collect();
        let second = group_files(&reversed, &operands, &t.0);
        assert_eq!(first, second);
        assert_eq!(first.iter().map(|g| g.name.as_str()).collect::<Vec<_>>(), ["a", "b", "c"]);
    }

    #[test]
    fn relative_names() {
        let t = TempDir::new();
        assert_eq!(relative_name(&t.0, &t.0), ".");
        assert_eq!(relative_name(t.0.parent().unwrap(), &t.0), ".");
        assert_eq!(relative_name(&t.0.join("a").join("b"), &t.0), "a/b");
    }
}
