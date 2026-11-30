//! Parsing of `--max-size` values, matching `aiar/sizes.py`.
//!
//! A size is a whole number of bytes, optionally followed by a binary unit:
//! `B`, `K`/`KiB`, `M`/`MiB` or `G`/`GiB`, in any letter case. Any value equal
//! to zero, or `unlimited`, means no limit. Decimal units, fractions and
//! negative numbers are rejected.

// The CLI uses this from Phase 2 of the size-limit plan.
#![allow(dead_code)]

pub const DEFAULT_MAX_SIZE: u64 = 512 * 1024;

pub const ACCEPTED_FORMS: &str = "a whole number of bytes, optionally followed by B, K, KiB, M, MiB, G or GiB \
     (binary units, any case), or 0 or 'unlimited' for no limit";

fn unit_factor(unit: &str) -> Option<u64> {
    match unit {
        "" | "b" => Some(1),
        "k" | "kib" => Some(1024),
        "m" | "mib" => Some(1024 * 1024),
        "g" | "gib" => Some(1024 * 1024 * 1024),
        _ => None,
    }
}

/// The size in bytes, or `None` for no limit.
///
/// The error names the accepted forms. A number too large for `u64` saturates,
/// which behaves as Python's unbounded integer does: no input can reach it.
pub fn parse_size(text: &str) -> Result<Option<u64>, String> {
    let value = text.trim();
    if value.to_lowercase() == "unlimited" {
        return Ok(None);
    }
    let digits_end = value.find(|c: char| !c.is_ascii_digit()).unwrap_or(value.len());
    let (number, unit) = value.split_at(digits_end);
    let unit_ok = unit.chars().all(|c| c.is_ascii_alphabetic());
    if number.is_empty() || !unit_ok {
        return Err(format!("invalid size '{text}': expected {ACCEPTED_FORMS}"));
    }
    let unit = unit.to_ascii_lowercase();
    let Some(factor) = unit_factor(&unit) else {
        let mut hint = String::new();
        if matches!(unit.as_str(), "kb" | "mb" | "gb") {
            let letter = unit[..1].to_ascii_uppercase();
            hint = format!(" (decimal units are not accepted; use {letter} or {letter}iB)");
        }
        return Err(format!("invalid size '{text}'{hint}: expected {ACCEPTED_FORMS}"));
    };
    let significant = number.trim_start_matches('0');
    if significant.is_empty() {
        return Ok(None);
    }
    let count = significant.parse::<u64>().unwrap_or(u64::MAX);
    Ok(Some(count.saturating_mul(factor)))
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::Value;

    fn fixture() -> Value {
        let path = concat!(env!("CARGO_MANIFEST_DIR"), "/../tests/fixtures/sizes.json");
        serde_json::from_str(&std::fs::read_to_string(path).expect("sizes.json")).expect("valid JSON")
    }

    #[test]
    fn valid_sizes() {
        for case in fixture()["valid"].as_array().unwrap() {
            let text = case[0].as_str().unwrap();
            let expected = case[1].as_u64().unwrap();
            assert_eq!(parse_size(text), Ok(Some(expected)), "{text}");
        }
    }

    #[test]
    fn unlimited_sizes() {
        for case in fixture()["unlimited"].as_array().unwrap() {
            let text = case.as_str().unwrap();
            assert_eq!(parse_size(text), Ok(None), "{text}");
        }
    }

    #[test]
    fn invalid_sizes() {
        for case in fixture()["invalid"].as_array().unwrap() {
            let text = case.as_str().unwrap();
            let err = parse_size(text).expect_err(text);
            assert!(err.contains(ACCEPTED_FORMS), "{err}");
        }
    }

    #[test]
    fn decimal_unit_hint() {
        let err = parse_size("1MB").unwrap_err();
        assert!(err.contains("use M or MiB"), "{err}");
    }

    #[test]
    fn huge_numbers_saturate() {
        assert_eq!(parse_size("99999999999999999999999G"), Ok(Some(u64::MAX)));
    }
}
