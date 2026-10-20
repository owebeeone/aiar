//! `aiar extract`, mirroring the Python extract_aiar.

use std::fs;
use std::path::{Path, PathBuf};

use base64::engine::general_purpose::STANDARD;
use base64::Engine;
use regex::bytes::Regex;

use crate::paths::{matches_patterns, normalize_lexical, path_from_bytes, resolve};

pub struct ExtractOptions {
    pub test_mode: bool,
    pub output_dir: Option<String>,
    pub include: Vec<regex::Regex>,
    pub exclude: Vec<regex::Regex>,
    pub verbose: bool,
}

/// Undo encodings picked up in transit, e.g. PowerShell's `>` writes UTF-16 or a BOM.
fn normalize_encoding(raw: Vec<u8>) -> Vec<u8> {
    let utf16 = |le: bool| {
        let units: Vec<u16> = raw[2..]
            .chunks_exact(2)
            .map(|c| if le { u16::from_le_bytes([c[0], c[1]]) } else { u16::from_be_bytes([c[0], c[1]]) })
            .collect();
        String::from_utf16_lossy(&units).into_bytes()
    };
    if raw.starts_with(b"\xff\xfe") {
        utf16(true)
    } else if raw.starts_with(b"\xfe\xff") {
        utf16(false)
    } else if raw.starts_with(b"\xef\xbb\xbf") {
        raw[3..].to_vec()
    } else {
        raw
    }
}

fn contains(haystack: &[u8], needle: &[u8]) -> bool {
    !needle.is_empty() && haystack.windows(needle.len()).any(|w| w == needle)
}

/// Python str.strip() on latin-1 text.
fn py_strip(b: &[u8]) -> &[u8] {
    let ws = |c: &u8| matches!(c, b' ' | b'\t' | b'\n' | b'\r' | 0x0b | 0x0c | 0x1c..=0x1f | 0x85 | 0xa0);
    let start = b.iter().position(|c| !ws(c)).unwrap_or(b.len());
    let end = b.iter().rposition(|c| !ws(c)).map_or(start, |e| e + 1);
    &b[start..end]
}

/// base64.b64decode(..., validate=False): drop non-alphabet bytes, then decode.
fn b64decode_lenient(body: &[u8]) -> Result<Vec<u8>, String> {
    let clean: Vec<u8> = body
        .iter()
        .copied()
        .filter(|c| c.is_ascii_alphanumeric() || matches!(c, b'+' | b'/' | b'='))
        .collect();
    STANDARD.decode(clean).map_err(|e| e.to_string())
}

struct Entry {
    kind: u8,
    path: Vec<u8>,
    body: Vec<u8>,
}

/// Find `header` matches and their bodies, which run to the next `next` match
/// (Python's lazy `(.*?)(?=^...|\Z)` without lookahead support).
fn find_entries(content: &[u8], header: &Regex, next: &Regex) -> Vec<Entry> {
    let mut entries = Vec::new();
    let mut pos = 0;
    while let Some(caps) = header.captures_at(content, pos) {
        let whole = caps.get(0).unwrap();
        let body_start = whole.end();
        let body_end = next.find_at(content, body_start).map_or(content.len(), |m| m.start());
        entries.push(Entry {
            kind: caps[1][0],
            path: caps[2].to_vec(),
            body: content[body_start..body_end].to_vec(),
        });
        pos = body_end.max(whole.start() + 1);
    }
    entries
}

/// Python prints the stored path as-is, or `str(Path(output_dir) / path)` with -C
/// (which uses backslashes on Windows).
fn display_path(output_dir: &Option<String>, path: &str) -> String {
    match output_dir {
        Some(dir) => {
            let joined = Path::new(dir).join(path).to_string_lossy().into_owned();
            if cfg!(windows) {
                joined.replace('/', "\\")
            } else {
                joined
            }
        }
        None => path.to_string(),
    }
}

/// Validate that a relative path doesn't escape `root`.
fn safe_dest(root: &Path, rel: &Path) -> Result<PathBuf, String> {
    if rel.is_absolute() {
        return Err(format!("Absolute path not allowed: {}", rel.display()));
    }
    let dest = normalize_lexical(&root.join(rel));
    if !dest.starts_with(root) {
        return Err(format!("Path escapes output root: {}", rel.display()));
    }
    Ok(dest)
}

pub fn extract_aiar(aiar_file: &Path, opts: &ExtractOptions) -> Result<Vec<String>, String> {
    let raw = fs::read(aiar_file).map_err(|e| e.to_string())?;
    let content = normalize_encoding(raw);

    let sep_re = Regex::new(r#"(?-u)SEPARATOR\s*=\s*"([^"]+)""#).unwrap();
    let sep_alt = Regex::new(r"(?-u)SEPARATOR=([^\s;]+)").unwrap();
    let separator = sep_re
        .captures(&content)
        .or_else(|| sep_alt.captures(&content))
        .map(|c| c[1].to_vec())
        .ok_or("Could not find SEPARATOR definition in aiar file")?;
    let escaped_sep = regex::escape(&String::from_utf8_lossy(&separator));
    // Separators are ASCII; a lossy conversion only matters for hand-made archives.
    let escaped_sep = escaped_sep.as_str();

    let has = |needle: &[u8]| contains(&content, needle);
    let hash_sep = [b"# ".as_slice(), &separator].concat();
    let slash_sep = [b"// ".as_slice(), &separator].concat();
    let is_python = has(&hash_sep) && has(b"def extract_all():");
    let is_nodejs = has(&slash_sep);
    let is_powershell = has(b"$SEPARATOR=") || (has(&hash_sep) && has(b"function Extract-All"));

    // Commented formats: the optional part of the prefix is only its trailing space.
    let (prefix_re, uncomment) = if is_nodejs {
        ("// ?", Some(Regex::new(r"(?m-u)^// ?").unwrap()))
    } else if is_python || is_powershell {
        ("# ?", Some(Regex::new(r"(?m-u)^# ?").unwrap()))
    } else {
        ("", None)
    };
    let header = Regex::new(&format!(r"(?m-u)^{prefix_re}{escaped_sep}([tb]):([^\r\n]+)\r?\n")).unwrap();
    let next = Regex::new(&format!(r"(?m-u)^{prefix_re}{escaped_sep}[tb]:")).unwrap();
    let entries = find_entries(&content, &header, &next);

    let root = match &opts.output_dir {
        Some(dir) => PathBuf::from(dir),
        None => PathBuf::from("."),
    };
    let mut root_resolved: Option<PathBuf> = None;
    let mut extracted = Vec::new();

    for entry in &entries {
        let path_bytes = py_strip(&entry.path);
        let rel_path = path_from_bytes(path_bytes);
        let path_str = rel_path.to_string_lossy().into_owned();

        if !opts.include.is_empty() && !matches_patterns(&path_str.replace('\\', "/"), &opts.include) {
            continue;
        }
        if !opts.exclude.is_empty() && matches_patterns(&path_str.replace('\\', "/"), &opts.exclude) {
            continue;
        }

        if opts.test_mode {
            println!("{}", display_path(&opts.output_dir, &path_str));
            extracted.push(path_str);
            continue;
        }

        // Create the output directory on the first file to extract.
        let root = match &root_resolved {
            Some(r) => r.clone(),
            None => {
                fs::create_dir_all(&root).map_err(|e| e.to_string())?;
                let r = resolve(&root);
                root_resolved = Some(r.clone());
                r
            }
        };

        let dest = match safe_dest(&root, &rel_path) {
            Ok(d) => d,
            Err(e) => {
                println!("Warning: {e}. Skipping.");
                continue;
            }
        };
        if dest.exists() {
            println!("Skipping already existing file: '{}'", dest.display());
            continue;
        }
        if opts.verbose {
            println!("Extracting: {}", display_path(&opts.output_dir, &path_str));
        }
        if let Some(parent) = dest.parent() {
            fs::create_dir_all(parent).map_err(|e| e.to_string())?;
        }

        let body = match &uncomment {
            Some(re) => re.replace_all(&entry.body, &b""[..]).into_owned(),
            None => entry.body.clone(),
        };
        let data = if entry.kind == b't' { body } else { b64decode_lenient(py_strip(&body))? };
        fs::write(&dest, data).map_err(|e| e.to_string())?;
        extracted.push(dest.to_string_lossy().into_owned());
    }

    if entries.is_empty() {
        println!("Warning: No files found in archive.");
    }
    Ok(extracted)
}
