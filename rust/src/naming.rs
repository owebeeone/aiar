//! Names of parts, parts directories and staging entries, matching
//! `aiar/naming.py`.
//!
//! See "Part names", "A directory for a set" and "Replacing earlier output for
//! the same `-o`" in dev-docs/SIZE_LIMIT_DESIGN.md.

// The CLI uses this from Phase 2 of the size-limit plan.
#![allow(dead_code)]

use std::path::{Path, PathBuf};
use std::sync::OnceLock;

use regex::Regex;

/// Suffixes that select a self-extractor language (as `Lang::from_extension`
/// knows them), apart from `.aiar`, which is handled by its own rules.
const LANGUAGE_SUFFIXES: [&str; 7] = ["py", "js", "sh", "bash", "zsh", "ps1", "psm1"];

pub const PARTS_DIRECTORY_SUFFIX: &str = ".parts";

const CANONICAL_UUID: &str = "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}";

fn uuid_re() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| Regex::new(&format!("^{CANONICAL_UUID}$")).expect("uuid regex"))
}

fn staging_re() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| Regex::new(&format!(r"^\.(new|old)-({CANONICAL_UUID})$")).expect("staging regex"))
}

fn is_language_suffix(s: &str) -> bool {
    LANGUAGE_SUFFIXES.contains(&s)
}

/// `NNofMM`, with NN zero-padded to the width of MM.
pub fn part_tag(n: usize, total: usize) -> Result<String, String> {
    if total < 1 || n < 1 || n > total {
        return Err(format!("part {n} of {total} is out of range"));
    }
    let width = total.to_string().len();
    Ok(format!("{n:0width$}of{total}"))
}

fn file_name(output: &Path) -> String {
    match output.file_name() {
        Some(name) => name.to_string_lossy().into_owned(),
        None => output.to_string_lossy().into_owned(),
    }
}

/// The file name of part `n` of `total` for the `-o` path `output`.
pub fn part_name(output: &Path, n: usize, total: usize) -> Result<String, String> {
    let name = file_name(output);
    let tag = part_tag(n, total)?;
    let components: Vec<&str> = name.split('.').collect();
    let (stem, suffixes) = (components[0], &components[1..]);
    let lowered: Vec<String> = suffixes.iter().map(|s| s.to_lowercase()).collect();
    let join = |parts: Vec<&str>| parts.join(".");

    // Rule 1: a `.aiar` component followed by more suffixes; the tag goes right after it.
    if suffixes.len() >= 2 {
        for i in (0..suffixes.len() - 1).rev() {
            if lowered[i] == "aiar" {
                let mut parts = vec![stem];
                parts.extend(&suffixes[..=i]);
                parts.push(&tag);
                parts.extend(&suffixes[i + 1..]);
                return Ok(join(parts));
            }
        }
    }

    // Rule 2: the last suffix is `.aiar` (bare); the tag goes before it.
    if lowered.last().map(String::as_str) == Some("aiar") {
        let mut parts = vec![stem];
        parts.extend(&suffixes[..suffixes.len() - 1]);
        parts.push(&tag);
        parts.push(suffixes[suffixes.len() - 1]);
        return Ok(join(parts));
    }

    // Rule 3: `.aiar.NNofMM` before the language suffix and any `.txt` after it,
    // failing that before a final `.txt`, failing that at the end.
    let len = lowered.len();
    let insert_at = if len >= 1 && is_language_suffix(&lowered[len - 1]) {
        len - 1
    } else if len >= 2 && lowered[len - 1] == "txt" && is_language_suffix(&lowered[len - 2]) {
        len - 2
    } else if len >= 1 && lowered[len - 1] == "txt" {
        len - 1
    } else {
        len
    };
    let mut parts = vec![stem];
    parts.extend(&suffixes[..insert_at]);
    parts.push("aiar");
    parts.push(&tag);
    parts.extend(&suffixes[insert_at..]);
    Ok(join(parts))
}

fn with_name(path: &Path, name: String) -> PathBuf {
    match path.parent() {
        Some(parent) => parent.join(name),
        None => PathBuf::from(name),
    }
}

/// The parts directory for `output`: the whole `-o` name plus `.parts`.
pub fn parts_directory(output: &Path) -> PathBuf {
    with_name(output, format!("{}{PARTS_DIRECTORY_SUFFIX}", file_name(output)))
}

/// `<path>.new-<id>` or `<path>.old-<id>`.
pub fn staging_path(path: &Path, kind: &str, set_id: &str) -> Result<PathBuf, String> {
    if kind != "new" && kind != "old" {
        return Err(format!("unknown staging kind '{kind}'"));
    }
    if !uuid_re().is_match(set_id) {
        return Err(format!("'{set_id}' is not a canonical lower-case UUID"));
    }
    Ok(with_name(path, format!("{}.{kind}-{set_id}", file_name(path))))
}

/// If `name` is `<base>.new-<uuid>` or `<base>.old-<uuid>`, the kind and UUID.
///
/// Only an exact canonical lower-case UUID suffix matches, so `<base>.old-keep`
/// is never taken for a leftover.
pub fn staging_leftover(name: &str, base: &str) -> Option<(String, String)> {
    let rest = name.strip_prefix(base)?;
    let caps = staging_re().captures(rest)?;
    Some((caps[1].to_string(), caps[2].to_string()))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::archive::Lang;
    use serde_json::Value;

    const SET_ID: &str = "6f1c2a9e-0b7d-4e3a-9a51-2d8c4f7e1b30";

    fn fixture() -> Value {
        let path = concat!(env!("CARGO_MANIFEST_DIR"), "/../tests/fixtures/naming.json");
        serde_json::from_str(&std::fs::read_to_string(path).expect("naming.json")).expect("valid JSON")
    }

    fn part_cases() -> Vec<(String, usize, usize, String)> {
        fixture()["parts"]
            .as_array()
            .unwrap()
            .iter()
            .map(|c| {
                (
                    c[0].as_str().unwrap().to_string(),
                    c[1].as_u64().unwrap() as usize,
                    c[2].as_u64().unwrap() as usize,
                    c[3].as_str().unwrap().to_string(),
                )
            })
            .collect()
    }

    #[test]
    fn part_names() {
        for (output, n, total, expected) in part_cases() {
            assert_eq!(part_name(Path::new(&output), n, total).unwrap(), expected, "{output} {n} {total}");
        }
    }

    #[test]
    fn detection_matches_output() {
        for (output, _, total, _) in part_cases() {
            for n in [1, total] {
                let name = part_name(Path::new(&output), n, total).unwrap();
                assert_eq!(Lang::from_extension(&name), Lang::from_extension(&output), "{name} from {output}");
            }
        }
    }

    #[test]
    fn part_tag_range() {
        assert_eq!(part_tag(1, 1).unwrap(), "1of1");
        for (n, total) in [(0, 3), (4, 3), (1, 0)] {
            assert!(part_tag(n, total).is_err(), "{n} of {total}");
        }
    }

    #[test]
    fn parts_directories() {
        for case in fixture()["directories"].as_array().unwrap() {
            let output = case[0].as_str().unwrap();
            let expected = case[1].as_str().unwrap();
            assert_eq!(parts_directory(Path::new(output)), PathBuf::from(expected), "{output}");
        }
    }

    #[test]
    fn staging_paths() {
        assert_eq!(
            staging_path(Path::new("out/release.sh"), "new", SET_ID).unwrap(),
            Path::new("out").join(format!("release.sh.new-{SET_ID}"))
        );
        assert_eq!(
            staging_path(Path::new("out/release.sh.parts"), "old", SET_ID).unwrap(),
            Path::new("out").join(format!("release.sh.parts.old-{SET_ID}"))
        );
        assert!(staging_path(Path::new("release.sh"), "old", "keep").is_err());
        assert!(staging_path(Path::new("release.sh"), "tmp", SET_ID).is_err());
    }

    #[test]
    fn staging_leftovers() {
        for case in fixture()["leftovers"].as_array().unwrap() {
            let name = case[0].as_str().unwrap();
            let base = case[1].as_str().unwrap();
            let expected = case[2]
                .as_array()
                .map(|e| (e[0].as_str().unwrap().to_string(), e[1].as_str().unwrap().to_string()));
            assert_eq!(staging_leftover(name, base), expected, "{name} against {base}");
        }
    }
}
