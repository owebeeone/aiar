//! Archive writer. Output matches the Python implementation byte for byte
//! (apart from the random separator UUID).

use std::fs;
use std::io::{self, Write};
use std::path::{Path, PathBuf};

use base64::engine::general_purpose::STANDARD;
use base64::Engine;

use crate::paths::posix_relative;

const PLACEHOLDER: &str = "@@AIAR_SEPARATOR@@";
const BASH: &str = include_str!("templates/bash.txt");
const BASH_BINARY: &str = include_str!("templates/bash_binary.txt");
const PYTHON: &str = include_str!("templates/python.txt");
const PYTHON_LATIN1: &str = include_str!("templates/python_latin1.txt");
const NODEJS: &str = include_str!("templates/nodejs.txt");
const POWERSHELL: &str = include_str!("templates/powershell.txt");
const BARE: &str = include_str!("templates/bare.txt");

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Lang {
    Bash,
    Python,
    NodeJs,
    PowerShell,
    Bare,
}

impl Lang {
    /// Map a `--lang` value (as accepted by the Python CLI) to a format.
    pub fn from_name(name: &str) -> Option<Lang> {
        match name {
            "bash" => Some(Lang::Bash),
            "py" => Some(Lang::Python),
            "nodejs" => Some(Lang::NodeJs),
            "powershell" | "ps1" => Some(Lang::PowerShell),
            "bare" | "aiar" => Some(Lang::Bare),
            _ => None,
        }
    }

    /// Detect the format from an output file extension.
    pub fn from_extension(filename: &str) -> Option<Lang> {
        let ext = Path::new(filename).extension()?.to_string_lossy().to_lowercase();
        match ext.as_str() {
            "py" => Some(Lang::Python),
            "js" => Some(Lang::NodeJs),
            "sh" | "bash" | "zsh" => Some(Lang::Bash),
            "ps1" | "psm1" => Some(Lang::PowerShell),
            "aiar" => Some(Lang::Bare),
            _ => None,
        }
    }

    fn comment_prefix(self) -> &'static str {
        match self {
            Lang::Python | Lang::PowerShell => "# ",
            Lang::NodeJs => "// ",
            Lang::Bash | Lang::Bare => "",
        }
    }
}

/// Bytes allowed in a text file: tab, LF, FF, CR, printable ASCII, and every byte
/// >= 0x80. Any other control byte (NUL, BEL, ESC, DEL, ...) makes a file binary.
pub fn is_binary(data: &[u8]) -> bool {
    data.iter()
        .any(|&b| !(matches!(b, 9 | 10 | 12 | 13) || (0x20..0x7f).contains(&b) || b >= 0x80))
}

fn is_binary_file(path: &Path) -> bool {
    fs::read(path).map(|d| is_binary(&d)).unwrap_or(false)
}

fn has_binary_file(files: &[PathBuf]) -> bool {
    files.iter().any(|f| is_binary_file(f))
}

fn has_non_utf8_text(files: &[PathBuf], binary_all: bool) -> bool {
    if binary_all {
        return false;
    }
    files.iter().any(|f| match fs::read(f) {
        Ok(data) => !is_binary(&data) && std::str::from_utf8(&data).is_err(),
        Err(_) => false,
    })
}

fn new_separator() -> String {
    format!("++++++++++--------:{}:", uuid::Uuid::new_v4())
}

/// Write an archive of `files` (already sorted and de-duplicated) to `out`.
pub fn write_archive(
    out: &mut dyn Write,
    files: &[PathBuf],
    base_dir: &Path,
    lang: Lang,
    binary_all: bool,
    verbose: bool,
) -> io::Result<()> {
    let separator = new_separator();
    let header = match lang {
        Lang::Bash if binary_all || has_binary_file(files) => BASH_BINARY,
        Lang::Bash => BASH,
        Lang::Python if has_non_utf8_text(files, binary_all) => PYTHON_LATIN1,
        Lang::Python => PYTHON,
        Lang::NodeJs => NODEJS,
        Lang::PowerShell => POWERSHELL,
        Lang::Bare => BARE,
    };
    out.write_all(header.replace(PLACEHOLDER, &separator).as_bytes())?;
    write_data_section(out, files, base_dir, &separator, binary_all, lang.comment_prefix(), verbose)
}

fn write_data_section(
    out: &mut dyn Write,
    files: &[PathBuf],
    base_dir: &Path,
    separator: &str,
    binary_all: bool,
    prefix: &str,
    verbose: bool,
) -> io::Result<()> {
    let prefix = prefix.as_bytes();
    for filepath in files {
        let warn = |e: &dyn std::fmt::Display| {
            eprintln!(
                "Warning: Could not read file '{}'. Skipping. Error: {}",
                filepath.display(),
                e
            )
        };
        let Some(relative) = posix_relative(filepath, base_dir) else {
            warn(&format!("{} is not under {}", filepath.display(), base_dir.display()));
            continue;
        };
        if verbose {
            // stderr, so verbose output never ends up inside an archive written to stdout
            eprintln!("Adding: {}", String::from_utf8_lossy(&relative));
        }

        if binary_all || is_binary_file(filepath) {
            write_marker(out, prefix, separator, b'b', &relative)?;
            let data = match fs::read(filepath) {
                Ok(d) => d,
                Err(e) => {
                    warn(&e);
                    continue;
                }
            };
            let encoded = STANDARD.encode(data);
            for chunk in encoded.as_bytes().chunks(76) {
                out.write_all(prefix)?;
                out.write_all(chunk)?;
                out.write_all(b"\n")?;
            }
        } else {
            // Text is copied byte-for-byte in whatever encoding it uses.
            let mut content = match fs::read(filepath) {
                Ok(d) => d,
                Err(e) => {
                    warn(&e);
                    continue;
                }
            };
            if !content.is_empty() && !content.ends_with(b"\n") {
                content.push(b'\n');
            }
            let mut entry = Vec::with_capacity(content.len() + 128);
            entry.extend_from_slice(prefix);
            entry.extend_from_slice(separator.as_bytes());
            entry.extend_from_slice(b"t:");
            entry.extend_from_slice(&relative);
            entry.push(b'\n');
            if prefix.is_empty() || content.is_empty() {
                entry.extend_from_slice(&content);
            } else {
                // Comment each line; split only on LF so CR/FF stay inside their line
                entry.extend_from_slice(prefix);
                for &b in &content[..content.len() - 1] {
                    entry.push(b);
                    if b == b'\n' {
                        entry.extend_from_slice(prefix);
                    }
                }
                entry.push(b'\n');
            }
            out.write_all(&entry)?;
        }
    }
    Ok(())
}

fn write_marker(
    out: &mut dyn Write,
    prefix: &[u8],
    separator: &str,
    kind: u8,
    relative: &[u8],
) -> io::Result<()> {
    out.write_all(prefix)?;
    out.write_all(separator.as_bytes())?;
    out.write_all(&[kind, b':'])?;
    out.write_all(relative)?;
    out.write_all(b"\n")
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn binary_detection_matches_python_rule() {
        assert!(!is_binary(b"plain\ttext\r\n\x0cpage\n"));
        assert!(!is_binary("caf\u{e9}".as_bytes()));
        assert!(!is_binary(b"caf\xe9 latin-1"));
        assert!(is_binary(b"nul\x00"));
        assert!(is_binary(b"bell\x07"));
        assert!(is_binary(b"\x1b[31m"));
        assert!(is_binary(b"del\x7f"));
    }

    #[test]
    fn extension_detection() {
        assert_eq!(Lang::from_extension("x.PS1"), Some(Lang::PowerShell));
        assert_eq!(Lang::from_extension("x.aiar"), Some(Lang::Bare));
        assert_eq!(Lang::from_extension("x.txt"), None);
    }
}
