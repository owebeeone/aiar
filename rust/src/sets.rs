//! Set lines, their recognition, and part headers, matching `aiar/sets.py`.
//!
//! See "Part header" in dev-docs/SIZE_LIMIT_DESIGN.md. Line 2 of every part
//! is its set line, in an exact per-format form; the lines after it say what
//! the part holds. A single archive has no set line.

use std::path::Path;
use std::sync::OnceLock;

use regex::bytes::Regex;

use crate::archive::Lang;
use crate::packing::{Plan, DESCRIPTION_BUDGET};
use crate::paths::posix_relative;

const UUID: &str = "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}";
const BOM_UTF8: &[u8] = b"\xef\xbb\xbf";
const ELLIPSIS: &str = "\u{2026}";

/// The prefix of every header line: `// ` for Node.js, `# ` otherwise.
pub fn comment_prefix(lang: Lang) -> &'static str {
    if lang == Lang::NodeJs {
        "// "
    } else {
        "# "
    }
}

fn tail(lang: Lang) -> &'static str {
    if lang == Lang::Bash {
        " #"
    } else {
        ""
    }
}

/// One header line in its exact form, with its newline.
fn line(lang: Lang, text: &str) -> String {
    format!("{}{text}{}\n", comment_prefix(lang), tail(lang))
}

fn number(n: usize, total: usize) -> String {
    let width = total.to_string().len();
    format!("{n:0width$}")
}

/// Line 2 of part `n` of `total`, with its newline.
pub fn set_line(set_id: &str, n: usize, total: usize, lang: Lang) -> String {
    line(lang, &format!("aiar-set: {set_id} part {} of {total}", number(n, total)))
}

// --- Recognition ---------------------------------------------------------------

/// A recognised set line. `lang` is the format, from line 1 and line 2.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct SetLine {
    pub set_id: String,
    pub number: usize,
    pub total: usize,
    pub lang: Lang,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Recognised {
    Part(SetLine),
    /// No set line: a single archive, or not aiar at all.
    None,
    /// Line 2 starts with a set-line prefix but does not match its form exactly.
    Malformed,
}

fn first_line_formats() -> &'static [(Lang, Regex)] {
    static FORMATS: OnceLock<Vec<(Lang, Regex)>> = OnceLock::new();
    FORMATS.get_or_init(|| {
        let re = |p: &str| Regex::new(&format!("(?-u)^(?:{p})$")).expect("line 1 regex");
        vec![
            (Lang::Bash, re("#!/bin/bash")),
            (Lang::NodeJs, re("#!/usr/bin/env node")),
            (Lang::PowerShell, re("#Requires -Version .*")),
            (Lang::Bare, re("SEPARATOR=\".*\"")),
            (Lang::Python, re("(?:# -\\*- coding: latin-1 -\\*-)?")),
        ]
    })
}

fn format_of(first_line: &[u8]) -> Option<Lang> {
    first_line_formats().iter().find(|(_, re)| re.is_match(first_line)).map(|(lang, _)| *lang)
}

fn set_pattern(lang: Lang) -> Regex {
    Regex::new(&format!(
        "(?-u)^{}aiar-set: ({UUID}) part ([0-9]+) of ([0-9]+){}$",
        regex::escape(comment_prefix(lang)),
        regex::escape(tail(lang))
    ))
    .expect("set line regex")
}

pub fn is_utf16(first_bytes: &[u8]) -> bool {
    first_bytes.starts_with(b"\xff\xfe") || first_bytes.starts_with(b"\xfe\xff")
}

fn strip_cr(line: &[u8]) -> &[u8] {
    line.strip_suffix(b"\r").unwrap_or(line)
}

/// Decode UTF-16 with a BOM into UTF-8 bytes (unpaired surrogates as U+FFFD).
fn decode_utf16(data: &[u8]) -> Vec<u8> {
    let little = data.starts_with(b"\xff\xfe");
    let body = &data[2..];
    let units = body.chunks_exact(2).map(|c| if little { u16::from_le_bytes([c[0], c[1]]) } else { u16::from_be_bytes([c[0], c[1]]) });
    char::decode_utf16(units)
        .map(|r| r.unwrap_or(char::REPLACEMENT_CHARACTER))
        .collect::<String>()
        .into_bytes()
}

/// Lines 1 and 2 after undoing transport changes; None if UTF-16 is not decoded.
fn first_two_lines(data: &[u8], utf16: bool) -> Option<(Vec<u8>, Vec<u8>)> {
    let owned;
    let mut data = data;
    if is_utf16(data) {
        if !utf16 {
            return None;
        }
        owned = decode_utf16(data);
        data = &owned;
    } else if let Some(rest) = data.strip_prefix(BOM_UTF8) {
        data = rest;
    }
    let mut lines = data.splitn(3, |&b| b == b'\n');
    let first = lines.next().unwrap_or_default();
    let second = lines.next().unwrap_or_default();
    Some((strip_cr(first).to_vec(), strip_cr(second).to_vec()))
}

/// Recognise the set line in the first bytes of a file.
pub fn read_set_line(first_bytes: &[u8], utf16: bool) -> Recognised {
    let Some((first, second)) = first_two_lines(first_bytes, utf16) else {
        return Recognised::None;
    };
    if !(second.starts_with(b"# aiar-set: ") || second.starts_with(b"// aiar-set: ")) {
        return Recognised::None;
    }
    let Some(lang) = format_of(&first) else {
        return Recognised::Malformed;
    };
    let Some(caps) = set_pattern(lang).captures(&second) else {
        return Recognised::Malformed;
    };
    let text = |i: usize| String::from_utf8_lossy(&caps[i]).into_owned();
    let (set_id, number, total) = (text(1), text(2), text(3));
    let (Ok(n), Ok(m)) = (number.parse::<usize>(), total.parse::<usize>()) else {
        return Recognised::Malformed;
    };
    if number.len() != total.len() || total.len() != m.to_string().len() || !(1..=m).contains(&n) || m < 2 {
        return Recognised::Malformed;
    }
    Recognised::Part(SetLine { set_id, number: n, total: m, lang })
}

/// The `aiar part NN of MM of <name>, limit <bytes>` line (line 3).
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct PartLine {
    pub number: usize,
    pub total: usize,
    /// Encoded, as written.
    pub output_name: Vec<u8>,
    pub limit: u64,
}

/// Line 3 of a part whose set line is `set`, or None if it does not match.
pub fn read_part_line(first_bytes: &[u8], set: &SetLine) -> Option<PartLine> {
    let data = first_bytes.strip_prefix(BOM_UTF8).unwrap_or(first_bytes);
    let mut lines = data.splitn(4, |&b| b == b'\n');
    let (_, _, third) = (lines.next()?, lines.next()?, lines.next()?);
    lines.next()?; // line 3 must be complete
    let third = strip_cr(third);
    let re = Regex::new(&format!(
        "(?-u)^{}aiar part ([0-9]+) of ([0-9]+) of (.*), limit ([0-9]+) bytes{}$",
        regex::escape(comment_prefix(set.lang)),
        regex::escape(tail(set.lang))
    ))
    .expect("part line regex");
    let caps = re.captures(third)?;
    let int = |i: usize| String::from_utf8_lossy(&caps[i]).parse::<u64>().ok();
    let (number, total, limit) = (int(1)? as usize, int(2)? as usize, int(4)?);
    if (number, total) != (set.number, set.total) {
        return None;
    }
    Some(PartLine { number, total, output_name: caps[3].to_vec(), limit })
}

// --- Names in headers ----------------------------------------------------------

/// Length of the valid UTF-8 sequence starting at `i`, or 0.
fn utf8_length(data: &[u8], i: usize) -> usize {
    let b = data[i];
    let (n, lo, hi) = match b {
        0xC2..=0xDF => (2, 0x80, 0xBF),
        0xE0 => (3, 0xA0, 0xBF),
        0xE1..=0xEC | 0xEE..=0xEF => (3, 0x80, 0xBF),
        0xED => (3, 0x80, 0x9F),
        0xF0 => (4, 0x90, 0xBF),
        0xF1..=0xF3 => (4, 0x80, 0xBF),
        0xF4 => (4, 0x80, 0x8F),
        _ => return 0,
    };
    if i + n > data.len() || !(lo..=hi).contains(&data[i + 1]) {
        return 0;
    }
    if data[i + 2..i + n].iter().any(|c| !(0x80..=0xBF).contains(c)) {
        return 0;
    }
    n
}

/// A name as written in a part header, with unsafe bytes as upper-case %XX.
///
/// Encoded: bytes below 0x20, 0x7F, `%`, bytes of 0x80 or above outside valid
/// UTF-8, and the UTF-8 sequences of U+0085, U+2028 and U+2029.
pub fn encode_header_name(data: &[u8]) -> String {
    const LINE_BREAKS: [&[u8]; 3] = [b"\xc2\x85", b"\xe2\x80\xa8", b"\xe2\x80\xa9"];
    let mut out = String::with_capacity(data.len());
    let mut i = 0;
    while i < data.len() {
        let b = data[i];
        if b < 0x80 {
            if b < 0x20 || b == 0x25 || b == 0x7F {
                out.push_str(&format!("%{b:02X}"));
            } else {
                out.push(char::from(b));
            }
            i += 1;
            continue;
        }
        let n = utf8_length(data, i);
        if n == 0 {
            out.push_str(&format!("%{b:02X}"));
            i += 1;
            continue;
        }
        let sequence = &data[i..i + n];
        if LINE_BREAKS.contains(&sequence) {
            for c in sequence {
                out.push_str(&format!("%{c:02X}"));
            }
        } else {
            out.push_str(std::str::from_utf8(sequence).expect("valid UTF-8 sequence"));
        }
        i += n;
    }
    out
}

// --- Part headers --------------------------------------------------------------

/// `04-06, 09`: runs of consecutive part numbers.
fn ranges(numbers: &[usize], total: usize) -> String {
    let mut sorted = numbers.to_vec();
    sorted.sort_unstable();
    let mut runs: Vec<(usize, usize)> = Vec::new();
    for n in sorted {
        match runs.last_mut() {
            Some(last) if n == last.1 + 1 => last.1 = n,
            _ => runs.push((n, n)),
        }
    }
    runs.iter()
        .map(|&(a, b)| if a == b { number(a, total) } else { format!("{}-{}", number(a, total), number(b, total)) })
        .collect::<Vec<_>>()
        .join(", ")
}

/// The `complete:`, `partial:` and `over limit:` lines within `budget` bytes.
fn description_lines(lang: Lang, items: &[(&str, String)], budget: u64) -> String {
    let render = |kept: usize| -> String {
        let mut lines: Vec<(&str, Vec<String>)> = Vec::new();
        for (label, text) in &items[..kept] {
            if lines.last().map(|l| l.0) != Some(*label) {
                lines.push((label, Vec::new()));
            }
            lines.last_mut().expect("a line").1.push(text.clone());
        }
        let omitted = items.len() - kept;
        if omitted > 0 {
            let label = items[kept].0;
            if lines.last().map(|l| l.0) != Some(label) {
                lines.push((label, Vec::new()));
            }
            lines.last_mut().expect("a line").1.push(format!("{ELLIPSIS} and {omitted} more"));
        }
        lines.iter().map(|(label, texts)| line(lang, &format!("{label}: {}", texts.join(" ")))).collect()
    };
    for kept in (0..=items.len()).rev() {
        let text = render(kept);
        if text.len() as u64 <= budget {
            return text;
        }
    }
    String::new()
}

/// Every header line of part `number`: set line, `aiar part` line, descriptions.
///
/// `output_name` is the `-o` basename. Names are archive-relative and encoded.
pub fn part_header(plan: &Plan, number: usize, set_id: &str, lang: Lang, output_name: &[u8], base_dir: &Path) -> String {
    let total = plan.parts.len();
    let part = &plan.parts[number - 1];
    let mut text = set_line(set_id, number, total, lang);
    text += &line(
        lang,
        &format!(
            "aiar part {} of {total} of {}, limit {} bytes",
            self::number(number, total),
            encode_header_name(output_name),
            plan.limit.unwrap_or(0)
        ),
    );
    let (complete, partial) = plan.groups_in(number);
    let mut items: Vec<(&str, String)> = complete.iter().map(|g| ("complete", encode_header_name(g))).collect();
    for (group, others) in &partial {
        let word = if others.len() == 1 { "part" } else { "parts" };
        items.push(("partial", format!("{} (also in {word} {})", encode_header_name(group), ranges(others, total))));
    }
    if part.over_limit {
        let files = part.files();
        let relative = posix_relative(&files[0], base_dir).unwrap_or_default();
        items.push((
            "over limit",
            format!("{} ({} bytes, one file)", encode_header_name(&relative), part.size() - part.header_size),
        ));
    }
    text + &description_lines(lang, &items, DESCRIPTION_BUDGET)
}

/// The header size of every part of a set whose part numbers are `width` digits.
pub fn reserved_header_size(lang: Lang, base_header_size: u64, width: usize, output_name: &[u8], limit: u64) -> u64 {
    let widest = "9".repeat(width);
    let set_id = "00000000-0000-0000-0000-000000000000";
    let mut lines = line(lang, &format!("aiar-set: {set_id} part {widest} of {widest}"));
    lines += &line(
        lang,
        &format!("aiar part {widest} of {widest} of {}, limit {limit} bytes", encode_header_name(output_name)),
    );
    base_header_size + lines.len() as u64 + DESCRIPTION_BUDGET
}

// --- Discovery and checking (aiar extract) -------------------------------------

/// How much of each candidate is read to recognise it.
pub const CANDIDATE_BYTES: u64 = 4096;
/// How much of a present part is read for its `aiar part` and `partial:` lines.
const HEADER_BYTES: u64 = 65536;

/// The parts of the run part's set found beside it, after checking.
pub struct Discovery {
    pub parts: std::collections::BTreeMap<usize, std::path::PathBuf>,
    pub missing: Vec<usize>,
    pub errors: usize,
}

pub fn read_head(path: &Path, size: u64) -> Option<Vec<u8>> {
    use std::io::Read;
    let mut data = Vec::new();
    std::fs::File::open(path).ok()?.take(size).read_to_end(&mut data).ok()?;
    Some(data)
}

fn same_content(a: &Path, b: &Path) -> bool {
    use std::io::Read;
    let (Ok(mut fa), Ok(mut fb)) = (std::fs::File::open(a), std::fs::File::open(b)) else {
        return false;
    };
    let (mut ba, mut bb) = (vec![0u8; 1 << 20], vec![0u8; 1 << 20]);
    loop {
        let (Ok(na), Ok(nb)) = (read_full(&mut fa, &mut ba), read_full(&mut fb, &mut bb)) else {
            return false;
        };
        if ba[..na] != bb[..nb] {
            return false;
        }
        if na == 0 {
            return true;
        }
    }
    fn read_full(f: &mut std::fs::File, buf: &mut [u8]) -> std::io::Result<usize> {
        let mut total = 0;
        while total < buf.len() {
            let n = f.read(&mut buf[total..])?;
            if n == 0 {
                break;
            }
            total += n;
        }
        Ok(total)
    }
}

fn file_name_of(path: &Path) -> String {
    path.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default()
}

/// `missing part(s) NN, NN of MM (expected <name>, <name>)`.
pub fn missing_message(missing: &[usize], total: usize, output_name: Option<&str>) -> String {
    let word = if missing.len() == 1 { "part" } else { "parts" };
    let numbers: Vec<String> = missing.iter().map(|&n| number(n, total)).collect();
    let mut text = format!("missing {word} {} of {total}", numbers.join(", "));
    if let Some(name) = output_name {
        let names: Vec<String> = missing
            .iter()
            .filter_map(|&n| crate::naming::part_name(Path::new(name), n, total).ok())
            .collect();
        text += &format!(" (expected {})", names.join(", "));
    }
    text
}

/// Find and check the other parts of `run`'s set in its directory, passing each
/// message for standard error to `emit` as it is met.
pub fn discover(run: &Path, own: &SetLine, emit: &mut dyn FnMut(String), utf16: bool, partial: bool) -> Discovery {
    use std::collections::{BTreeMap, BTreeSet};
    let directory = run.parent().map(Path::to_path_buf).unwrap_or_else(|| std::path::PathBuf::from("."));
    let run_name = run.file_name().map(crate::paths::os_bytes).unwrap_or_default();
    let mut candidates: BTreeMap<usize, Vec<std::path::PathBuf>> = BTreeMap::new();
    candidates.insert(own.number, vec![run.to_path_buf()]);
    let mut errors = 0;
    let mut other_ids: BTreeSet<String> = BTreeSet::new();
    let mut other_parts = 0;
    let mut names: Vec<Vec<u8>> = std::fs::read_dir(&directory)
        .map(|entries| entries.filter_map(|e| e.ok()).map(|e| crate::paths::os_bytes(&e.file_name())).collect())
        .unwrap_or_default();
    names.sort();
    for raw in names {
        if raw == run_name {
            continue;
        }
        let path = directory.join(crate::paths::path_from_bytes(&raw));
        let name = file_name_of(&path);
        let regular = std::fs::symlink_metadata(&path).map(|m| m.file_type().is_file()).unwrap_or(false);
        if !regular {
            continue;
        }
        let Some(data) = read_head(&path, CANDIDATE_BYTES) else {
            continue;
        };
        if is_utf16(&data) && !utf16 {
            emit(format!("{name}: UTF-16, re-save as UTF-8 or use aiar extract"));
            continue;
        }
        let found = match read_set_line(&data, utf16) {
            Recognised::Part(found) => found,
            Recognised::Malformed => {
                emit(format!("{name}: malformed set line, ignored"));
                continue;
            }
            Recognised::None => continue,
        };
        if found.set_id != own.set_id {
            other_ids.insert(found.set_id);
            other_parts += 1;
            continue;
        }
        if found.lang != own.lang {
            emit(format!("Error: {name} is a part of this set in another format"));
            errors += 1;
            continue;
        }
        if found.total != own.total {
            emit(format!("Error: {name} says this set has {} parts, not {}", found.total, own.total));
            errors += 1;
            continue;
        }
        candidates.entry(found.number).or_default().push(path);
    }

    let total = own.total;
    let mut parts = BTreeMap::new();
    for (n, files) in candidates {
        let first = files[0].clone();
        for other in &files[1..] {
            let (a, b) = (file_name_of(&first), file_name_of(other));
            if same_content(&first, other) {
                emit(format!("{a} and {b} are identical copies of part {}; using {a}", number(n, total)));
            } else {
                emit(format!("Error: {a} and {b} are different files for part {}", number(n, total)));
                errors += 1;
            }
        }
        parts.insert(n, first);
    }
    if other_parts > 0 {
        let word_parts = if other_parts == 1 { "part" } else { "parts" };
        let word_sets = if other_ids.len() == 1 { "set" } else { "sets" };
        emit(format!("ignored {other_parts} {word_parts} of {} other {word_sets}", other_ids.len()));
    }

    let head = read_head(run, HEADER_BYTES).unwrap_or_default();
    let output_name = read_part_line(&head, own).map(|p| String::from_utf8_lossy(&p.output_name).into_owned());
    let missing: Vec<usize> = (1..=total).filter(|n| !parts.contains_key(n)).collect();
    if !missing.is_empty() {
        let prefix = if partial { "Warning: " } else { "Error: " };
        emit(format!("{prefix}{}", missing_message(&missing, total, output_name.as_deref())));
    }
    Discovery { parts, missing, errors }
}

/// The groups in a part's `partial:` line, with the other parts each is in.
fn partial_groups(path: &Path, lang: Lang) -> Vec<(String, Vec<usize>)> {
    let head = read_head(path, HEADER_BYTES).unwrap_or_default();
    let head = head.strip_prefix(BOM_UTF8).unwrap_or(&head);
    let text = String::from_utf8_lossy(head);
    let prefix = format!("{}partial: ", comment_prefix(lang));
    let item = regex::Regex::new(r"(.+?) \(also in parts? ([0-9, -]+)\)(?: |$)").expect("item regex");
    for raw in text.split('\n').skip(2) {
        let line = raw.strip_suffix('\r').unwrap_or(raw);
        let Some(mut body) = line.strip_prefix(prefix.as_str()) else {
            continue;
        };
        body = body.strip_suffix(tail(lang)).filter(|_| !tail(lang).is_empty()).unwrap_or(body);
        let mut groups = Vec::new();
        for caps in item.captures_iter(body) {
            let mut numbers = Vec::new();
            for piece in caps[2].split(", ") {
                let (a, b) = piece.split_once('-').unwrap_or((piece, piece));
                if let (Ok(a), Ok(b)) = (a.parse::<usize>(), b.parse::<usize>()) {
                    numbers.extend(a..=b);
                }
            }
            groups.push((caps[1].to_string(), numbers));
        }
        return groups;
    }
    Vec::new()
}

/// Groups named in a present part's `partial:` line that reach into a missing part.
pub fn incomplete_groups(parts: &std::collections::BTreeMap<usize, std::path::PathBuf>, missing: &[usize], lang: Lang) -> Vec<String> {
    let mut names: Vec<String> = Vec::new();
    for path in parts.values() {
        for (name, others) in partial_groups(path, lang) {
            if others.iter().any(|n| missing.contains(n)) && !names.contains(&name) {
                names.push(name);
            }
        }
    }
    names
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::archive::{render_header, HeaderVariant};
    use serde_json::Value;

    const SET_ID: &str = "6f1c2a9e-0b7d-4e3a-9a51-2d8c4f7e1b30";
    const SEP: &str = "++++++++++--------:11111111-2222-4333-8444-555555555555:";
    const LANGS: [Lang; 5] = [Lang::Bash, Lang::Python, Lang::NodeJs, Lang::PowerShell, Lang::Bare];

    fn header(lang: Lang, text: &str, variant: HeaderVariant) -> Vec<u8> {
        render_header(lang, SEP, variant, text)
    }

    #[test]
    fn exact_forms() {
        assert_eq!(set_line(SET_ID, 3, 10, Lang::Bash), format!("# aiar-set: {SET_ID} part 03 of 10 #\n"));
        for lang in [Lang::Python, Lang::PowerShell, Lang::Bare] {
            assert_eq!(set_line(SET_ID, 3, 10, lang), format!("# aiar-set: {SET_ID} part 03 of 10\n"));
        }
        assert_eq!(set_line(SET_ID, 3, 10, Lang::NodeJs), format!("// aiar-set: {SET_ID} part 03 of 10\n"));
        assert_eq!(set_line(SET_ID, 7, 100, Lang::Python), format!("# aiar-set: {SET_ID} part 007 of 100\n"));
    }

    #[test]
    fn round_trip_with_transport_changes() {
        for lang in LANGS {
            for latin1 in [false, true] {
                let variant = HeaderVariant { binary_supplement: latin1, latin1 };
                let data = header(lang, &set_line(SET_ID, 2, 3, lang), variant);
                let crlf: Vec<u8> = data.iter().flat_map(|&b| if b == b'\n' { vec![b'\r', b'\n'] } else { vec![b] }).collect();
                let bom: Vec<u8> = [BOM_UTF8, &crlf].concat();
                for form in [&data, &crlf, &bom] {
                    let expected = SetLine { set_id: SET_ID.into(), number: 2, total: 3, lang };
                    assert_eq!(read_set_line(&form[..form.len().min(4096)], false), Recognised::Part(expected), "{lang:?}");
                }
            }
        }
    }

    #[test]
    fn utf16_only_when_asked() {
        let text = String::from_utf8(header(Lang::Python, &set_line(SET_ID, 1, 2, Lang::Python), HeaderVariant::default())).unwrap();
        let mut le = vec![0xff, 0xfe];
        le.extend(text.encode_utf16().flat_map(u16::to_le_bytes));
        let mut be = vec![0xfe, 0xff];
        be.extend(text.encode_utf16().flat_map(u16::to_be_bytes));
        for data in [le, be] {
            assert_eq!(read_set_line(&data[..4096], false), Recognised::None);
            assert!(matches!(read_set_line(&data[..4096], true), Recognised::Part(SetLine { number: 1, .. })));
        }
    }

    #[test]
    fn single_archives_and_malformed_lines() {
        for lang in LANGS {
            assert_eq!(read_set_line(&header(lang, "", HeaderVariant::default()), false), Recognised::None);
        }
        let good = format!("# aiar-set: {SET_ID} part 02 of 03");
        let cases = [
            ("#!/bin/bash", good.clone()),
            ("#!/bin/bash", format!("{good} # x")),
            ("", good.replace(SET_ID, &SET_ID.to_uppercase())),
            ("", "# aiar-set: 1234 part 02 of 03".into()),
            ("", format!("# aiar-set: {SET_ID} part 04 of 03")),
            ("", format!("# aiar-set: {SET_ID} part 00 of 03")),
            ("", format!("# aiar-set: {SET_ID} part 2 of 03")),
            ("", format!("# aiar-set: {SET_ID} part 002 of 003")),
            ("", format!("# aiar-set: {SET_ID} part 1 of 1")),
            ("", format!("// {}", &good[2..])),
            ("#!/usr/bin/env node", good.clone()),
            ("", format!("{good} ")),
            ("#!/bin/zsh", format!("{good} #")),
        ];
        for (first, second) in cases {
            assert_eq!(read_set_line(format!("{first}\n{second}\nrest\n").as_bytes(), false), Recognised::Malformed, "{second}");
        }
        let line = set_line(SET_ID, 1, 2, Lang::Python);
        assert_eq!(read_set_line(format!("\n\n{line}").as_bytes(), false), Recognised::None);
    }

    #[test]
    fn header_name_fixture() {
        let path = concat!(env!("CARGO_MANIFEST_DIR"), "/../tests/fixtures/header-names.json");
        let fixture: Value = serde_json::from_str(&std::fs::read_to_string(path).unwrap()).unwrap();
        for case in fixture["cases"].as_array().unwrap() {
            let hex = case[0].as_str().unwrap();
            let bytes: Vec<u8> = (0..hex.len()).step_by(2).map(|i| u8::from_str_radix(&hex[i..i + 2], 16).unwrap()).collect();
            assert_eq!(encode_header_name(&bytes), case[1].as_str().unwrap(), "{hex}");
        }
    }

    #[test]
    fn part_line_round_trip() {
        let text = set_line(SET_ID, 1, 2, Lang::Bash) + &line(Lang::Bash, "aiar part 1 of 2 of out%25.sh, limit 1000 bytes");
        let data = header(Lang::Bash, &text, HeaderVariant::default());
        let Recognised::Part(set) = read_set_line(&data, false) else { panic!("no set line") };
        let part = read_part_line(&data, &set).unwrap();
        assert_eq!(part.output_name, b"out%25.sh");
        assert_eq!(part.limit, 1000);
    }

    #[test]
    fn ranges_are_compact() {
        assert_eq!(ranges(&[4, 5, 6, 9], 10), "04-06, 09");
        assert_eq!(ranges(&[2], 3), "2");
    }
}
