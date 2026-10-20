//! .gitignore handling and file collection, mirroring the Python GitIgnoreMatcher.

use std::collections::HashMap;
use std::fs;
use std::path::{Path, PathBuf};

use ignore::gitignore::{Gitignore, GitignoreBuilder};
use ignore::Match;

use crate::paths::is_within;

const GWZ_BLOCK_BEGIN: &str = "# BEGIN GWZ managed member repositories";
const GWZ_BLOCK_END: &str = "# END GWZ managed member repositories";

/// Find the nearest ancestor (or self) containing `.git`; like Python, the
/// filesystem root itself is never checked.
pub fn find_git_root(start: &Path) -> Option<PathBuf> {
    let mut p = start;
    while let Some(parent) = p.parent() {
        if p.join(".git").exists() {
            return Some(p.to_path_buf());
        }
        p = parent;
    }
    None
}

fn read_lines(path: &Path) -> Vec<String> {
    match fs::read(path) {
        Ok(data) => String::from_utf8_lossy(&data).lines().map(|l| l.trim_end_matches('\r').to_string()).collect(),
        Err(_) => Vec::new(),
    }
}

/// Read .git/info/exclude, keeping GWZ member repositories archivable.
///
/// GWZ lists its member repositories in a managed block of the workspace's
/// .git/info/exclude so `git status` doesn't report them. Patterns in that block
/// that name a directory with its own .git are dropped; other entries still apply.
fn read_info_exclude(repo_root: &Path) -> Vec<String> {
    let mut lines = Vec::new();
    let mut in_gwz_block = false;
    for line in read_lines(&repo_root.join(".git").join("info").join("exclude")) {
        let stripped = line.trim();
        if stripped == GWZ_BLOCK_BEGIN {
            in_gwz_block = true;
        } else if stripped == GWZ_BLOCK_END {
            in_gwz_block = false;
        } else if in_gwz_block && !stripped.is_empty() && !stripped.starts_with(['#', '!']) {
            let member_dir = repo_root.join(stripped.trim_matches('/'));
            if member_dir.join(".git").exists() {
                continue;
            }
        }
        lines.push(line);
    }
    lines
}

/// Applies .gitignore rules the way git does (see the Python GitIgnoreMatcher).
pub struct GitIgnoreMatcher {
    root: PathBuf,
    specs: HashMap<PathBuf, Option<Gitignore>>,
    repo_roots: HashMap<PathBuf, Option<PathBuf>>,
}

impl GitIgnoreMatcher {
    /// Matcher anchored at the git repository enclosing `start`, or `start` itself.
    pub fn for_start(start: &Path) -> Self {
        let root = find_git_root(start).unwrap_or_else(|| start.to_path_buf());
        GitIgnoreMatcher { root, specs: HashMap::new(), repo_roots: HashMap::new() }
    }

    fn repo_root_for(&mut self, directory: &Path) -> Option<PathBuf> {
        if let Some(r) = self.repo_roots.get(directory) {
            return r.clone();
        }
        let repo_root = find_git_root(directory)
            .or_else(|| is_within(directory, &self.root).then(|| self.root.clone()));
        self.repo_roots.insert(directory.to_path_buf(), repo_root.clone());
        repo_root
    }

    fn spec_for(&mut self, directory: &Path, repo_root: &Path) -> Option<&Gitignore> {
        if !self.specs.contains_key(directory) {
            let mut lines = Vec::new();
            if directory == repo_root {
                lines.extend(read_info_exclude(repo_root));
            }
            lines.extend(read_lines(&directory.join(".gitignore")));
            let spec = if lines.is_empty() {
                None
            } else {
                let mut builder = GitignoreBuilder::new(directory);
                for line in &lines {
                    let _ = builder.add_line(None, line);
                }
                builder.build().ok()
            };
            self.specs.insert(directory.to_path_buf(), spec);
        }
        self.specs.get(directory).and_then(Option::as_ref)
    }

    /// True if the absolute `path` is excluded by .gitignore rules.
    pub fn is_ignored(&mut self, path: &Path, is_dir: bool) -> bool {
        if path.file_name().is_some_and(|n| n == ".git") {
            return true;
        }
        let Some(parent) = path.parent() else { return false };
        let Some(repo_root) = self.repo_root_for(parent) else { return false };
        let Ok(rel) = parent.strip_prefix(&repo_root) else { return false };
        // Apply .gitignore files from the repository root down to the file's
        // directory; the last one with a matching pattern decides.
        let mut directories = vec![repo_root.clone()];
        let mut d = repo_root.clone();
        for comp in rel.components() {
            d = d.join(comp);
            directories.push(d.clone());
        }
        let mut ignored = false;
        for directory in directories {
            if let Some(spec) = self.spec_for(&directory, &repo_root) {
                match spec.matched_path_or_any_parents(path, is_dir) {
                    Match::Ignore(_) => ignored = true,
                    Match::Whitelist(_) => ignored = false,
                    Match::None => {}
                }
            }
        }
        ignored
    }
}

/// Walk input paths and return files that are not ignored. Explicitly named
/// files bypass .gitignore; ignored directories are pruned (like os.walk).
pub fn find_files_to_archive(
    paths: &[PathBuf],
    mut spec: Option<&mut GitIgnoreMatcher>,
    base_dir: &Path,
    verbose: bool,
) -> Vec<PathBuf> {
    let mut out = Vec::new();
    for path in paths {
        if path.is_file() {
            if verbose {
                if let Some(s) = spec.as_deref_mut() {
                    if s.is_ignored(path, false) {
                        let rel = crate::paths::posix_relative(path, base_dir).unwrap_or_default();
                        eprintln!(
                            "Including '{}' (explicitly specified, overriding .gitignore)",
                            String::from_utf8_lossy(&rel)
                        );
                    }
                }
            }
            out.push(path.clone());
            continue;
        }
        walk(path, spec.as_deref_mut(), &mut out);
    }
    out
}

fn walk(dir: &Path, mut spec: Option<&mut GitIgnoreMatcher>, out: &mut Vec<PathBuf>) {
    let Ok(entries) = fs::read_dir(dir) else { return };
    let mut subdirs = Vec::new();
    for entry in entries.flatten() {
        let path = entry.path();
        let Ok(ft) = entry.file_type() else { continue };
        // os.walk lists symlinks to directories as directories but never descends
        // into them; symlinks to files (and broken symlinks) are files.
        let is_dir = if ft.is_symlink() {
            if fs::metadata(&path).map(|m| m.is_dir()).unwrap_or(false) {
                continue;
            }
            false
        } else {
            ft.is_dir()
        };
        if is_dir {
            if spec.as_deref_mut().is_some_and(|s| s.is_ignored(&path, true)) {
                continue;
            }
            subdirs.push(path);
        } else {
            if spec.as_deref_mut().is_some_and(|s| s.is_ignored(&path, false)) {
                continue;
            }
            out.push(path);
        }
    }
    for sub in subdirs {
        walk(&sub, spec.as_deref_mut(), out);
    }
}
