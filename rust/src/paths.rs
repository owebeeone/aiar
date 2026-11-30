//! Path helpers that mirror Python's pathlib / os.path / fnmatch behaviour, so
//! archive entry names and their order match the Python implementation.

use std::cmp::Ordering;
use std::path::{Component, Path, PathBuf};

use regex::Regex;

/// Python's `Path.resolve()` for an existing path, without Windows `\\?\` prefixes.
pub fn resolve(path: &Path) -> PathBuf {
    dunce::canonicalize(path).unwrap_or_else(|_| absolute_lexical(path))
}

/// `Path(p).resolve()` for a path that may not exist (resolves the existing parent).
pub fn resolve_nonstrict(path: &Path) -> PathBuf {
    if path.exists() {
        return resolve(path);
    }
    match (path.parent(), path.file_name()) {
        (Some(parent), Some(name)) if !parent.as_os_str().is_empty() => {
            resolve_nonstrict(parent).join(name)
        }
        (_, Some(name)) => resolve(Path::new(".")).join(name),
        _ => absolute_lexical(path),
    }
}

fn absolute_lexical(path: &Path) -> PathBuf {
    let joined = if path.is_absolute() {
        path.to_path_buf()
    } else {
        std::env::current_dir().unwrap_or_default().join(path)
    };
    normalize_lexical(&joined)
}

/// Collapse `.` and `..` without touching the filesystem.
pub fn normalize_lexical(path: &Path) -> PathBuf {
    let mut out = PathBuf::new();
    for comp in path.components() {
        match comp {
            Component::CurDir => {}
            Component::ParentDir => {
                if !out.pop() {
                    out.push("..");
                }
            }
            other => out.push(other.as_os_str()),
        }
    }
    out
}

/// Compare path components the way Python does: case-insensitively on Windows.
fn component_key(s: &str) -> String {
    if cfg!(windows) {
        s.to_lowercase()
    } else {
        s.to_string()
    }
}

fn components(path: &Path) -> Vec<String> {
    path.components()
        .map(|c| component_key(&c.as_os_str().to_string_lossy()))
        .collect()
}

/// Ordering of Python `Path` objects (component-wise, case-insensitive on Windows).
pub fn python_path_cmp(a: &Path, b: &Path) -> Ordering {
    components(a).cmp(&components(b))
}

/// Python `Path.__eq__` (case-insensitive on Windows).
pub fn python_path_eq(a: &Path, b: &Path) -> bool {
    python_path_cmp(a, b) == Ordering::Equal
}

/// Orders and compares paths like Python's `Path` (component-wise; case-insensitive on Windows).
pub struct PathKey(pub PathBuf);

impl PartialEq for PathKey {
    fn eq(&self, other: &Self) -> bool {
        python_path_eq(&self.0, &other.0)
    }
}
impl Eq for PathKey {}
impl PartialOrd for PathKey {
    fn partial_cmp(&self, other: &Self) -> Option<std::cmp::Ordering> {
        Some(self.cmp(other))
    }
}
impl Ord for PathKey {
    fn cmp(&self, other: &Self) -> std::cmp::Ordering {
        python_path_cmp(&self.0, &other.0)
    }
}

/// The order of Python `str` for a name read with `surrogateescape`: code points,
/// with each byte that is not part of valid UTF-8 as U+DC80..U+DCFF.
pub fn python_str_key(bytes: &[u8]) -> Vec<u32> {
    let mut key = Vec::with_capacity(bytes.len());
    let mut rest = bytes;
    while !rest.is_empty() {
        match std::str::from_utf8(rest) {
            Ok(valid) => {
                key.extend(valid.chars().map(u32::from));
                break;
            }
            Err(e) => {
                let (valid, after) = rest.split_at(e.valid_up_to());
                key.extend(std::str::from_utf8(valid).unwrap_or_default().chars().map(u32::from));
                let bad = e.error_len().unwrap_or(after.len());
                key.extend(after[..bad].iter().map(|&b| 0xDC00 + u32::from(b)));
                rest = &after[bad..];
            }
        }
    }
    key
}

/// True if `ancestor` is `path` or one of its parents (Python `p == a or a in p.parents`).
pub fn is_within(path: &Path, ancestor: &Path) -> bool {
    let p = components(path);
    let a = components(ancestor);
    p.len() >= a.len() && p[..a.len()] == a[..]
}

/// `os.path.commonpath`; None when the paths share no root (e.g. different drives).
pub fn common_path(paths: &[PathBuf]) -> Option<PathBuf> {
    let first = paths.first()?;
    let keys: Vec<Vec<String>> = paths.iter().map(|p| components(p)).collect();
    let mut len = keys[0].len();
    for k in &keys[1..] {
        len = len.min(k.len());
        len = keys[0][..len].iter().zip(&k[..len]).take_while(|(a, b)| a == b).count();
    }
    if len == 0 {
        return None;
    }
    if cfg!(windows) && first.components().next().is_some_and(|c| matches!(c, Component::Prefix(_))) && len < 2 {
        // Same drive but no common root directory component
        return None;
    }
    Some(first.components().take(len).collect())
}

/// `path.relative_to(base).as_posix()` as bytes (UTF-8 on Windows, raw on Unix).
pub fn posix_relative(path: &Path, base: &Path) -> Option<Vec<u8>> {
    if !is_within(path, base) {
        return None;
    }
    let skip = base.components().count();
    let parts: Vec<Vec<u8>> = path.components().skip(skip).map(|c| os_bytes(c.as_os_str())).collect();
    Some(parts.join(&b'/'))
}

#[cfg(unix)]
pub fn os_bytes(s: &std::ffi::OsStr) -> Vec<u8> {
    use std::os::unix::ffi::OsStrExt;
    s.as_bytes().to_vec()
}

#[cfg(not(unix))]
pub fn os_bytes(s: &std::ffi::OsStr) -> Vec<u8> {
    s.to_string_lossy().into_owned().into_bytes()
}

#[cfg(unix)]
pub fn path_from_bytes(b: &[u8]) -> PathBuf {
    use std::os::unix::ffi::OsStrExt;
    PathBuf::from(std::ffi::OsStr::from_bytes(b))
}

#[cfg(not(unix))]
pub fn path_from_bytes(b: &[u8]) -> PathBuf {
    PathBuf::from(String::from_utf8_lossy(b).into_owned())
}

/// Split comma-separated `--include`/`--exclude` arguments into patterns.
pub fn parse_patterns(args: &[String]) -> Vec<String> {
    args.iter()
        .flat_map(|a| a.split(','))
        .map(str::trim)
        .filter(|p| !p.is_empty())
        .map(String::from)
        .collect()
}

/// Python `fnmatch.translate` as a compiled regex (case-insensitive on Windows).
pub fn fnmatch_regex(pattern: &str) -> Regex {
    let pattern = if cfg!(windows) { pattern.replace('\\', "/") } else { pattern.to_string() };
    let chars: Vec<char> = pattern.chars().collect();
    let n = chars.len();
    let mut re = String::new();
    let mut i = 0;
    while i < n {
        let c = chars[i];
        i += 1;
        match c {
            '*' => {
                if !re.ends_with(".*") {
                    re.push_str(".*");
                }
            }
            '?' => re.push('.'),
            '[' => {
                let mut j = i;
                if j < n && chars[j] == '!' {
                    j += 1;
                }
                if j < n && chars[j] == ']' {
                    j += 1;
                }
                while j < n && chars[j] != ']' {
                    j += 1;
                }
                if j >= n {
                    re.push_str("\\[");
                } else {
                    let stuff: String = chars[i..j].iter().collect();
                    i = j + 1;
                    let mut class = String::new();
                    let (negate, body) = match stuff.strip_prefix('!') {
                        Some(rest) => (true, rest.to_string()),
                        None => (false, stuff.clone()),
                    };
                    for ch in body.chars() {
                        if matches!(ch, '\\' | '[' | '&' | '~' | '|' | '^') {
                            class.push('\\');
                        }
                        class.push(ch);
                    }
                    if class.is_empty() {
                        // "[!]" matches any char, "[]" can't happen (']' was taken literally)
                        re.push_str(if negate { "." } else { NEVER });
                    } else {
                        re.push('[');
                        if negate {
                            re.push('^');
                        }
                        re.push_str(&class);
                        re.push(']');
                    }
                }
            }
            other => re.push_str(&regex::escape(&other.to_string())),
        }
    }
    let flags = if cfg!(windows) { "(?si)" } else { "(?s)" };
    Regex::new(&format!("{flags}^(?:{re})$")).unwrap_or_else(|_| Regex::new(NEVER).unwrap())
}

/// A regex that never matches (Rust's regex has no `(?!)`).
const NEVER: &str = r"[a&&b]";

/// `_matches_patterns`: match the full POSIX path or just its final name.
pub fn matches_patterns(posix_path: &str, patterns: &[Regex]) -> bool {
    let name = posix_path.trim_end_matches('/').rsplit('/').next().unwrap_or("");
    patterns.iter().any(|re| re.is_match(posix_path) || re.is_match(name))
}

/// `glob.glob(pattern, recursive=True)`, sorted.
pub fn glob_paths(pattern: &str) -> Vec<PathBuf> {
    let options = glob::MatchOptions {
        case_sensitive: !cfg!(windows),
        require_literal_separator: true,
        require_literal_leading_dot: true,
    };
    let mut matches: Vec<PathBuf> = match glob::glob_with(pattern, options) {
        Ok(paths) => paths.filter_map(Result::ok).collect(),
        Err(_) => Vec::new(),
    };
    matches.sort();
    matches
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn python_path_order_is_component_wise() {
        // String order would put "a-b/x" first ('-' < '/'); Python compares parts.
        let mut v = vec![PathBuf::from("/r/a-b/x"), PathBuf::from("/r/a/b")];
        v.sort_by(|a, b| python_path_cmp(a, b));
        assert_eq!(v, vec![PathBuf::from("/r/a/b"), PathBuf::from("/r/a-b/x")]);
    }

    #[test]
    fn fnmatch_like_python() {
        let m = |p: &str, s: &str| fnmatch_regex(p).is_match(s);
        assert!(m("*.py", "src/pkg/a.py"));
        assert!(m("src/*", "src/pkg/a.py"));
        assert!(!m("src/*", "proj/src/a.py"));
        assert!(m("a?c", "abc"));
        assert!(m("[ab]x", "bx"));
        assert!(!m("[!ab]x", "bx"));
        assert!(m("[!ab]x", "cx"));
        assert!(m("a[", "a["));
        assert!(m("x.txt", "x.txt"));
        assert!(!m("x.txt", "xytxt"));
    }

    #[test]
    fn matches_full_path_or_name() {
        let pats = vec![fnmatch_regex("*.txt")];
        assert!(matches_patterns("src/pkg/b.txt", &pats));
        let pats = vec![fnmatch_regex("b.txt")];
        assert!(matches_patterns("src/pkg/b.txt", &pats));
    }

    #[test]
    fn parse_comma_lists() {
        assert_eq!(parse_patterns(&["*.js, *.ts".into(), "*.md".into()]), vec!["*.js", "*.ts", "*.md"]);
    }
}
