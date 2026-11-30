//! Packing of records into size-limited parts, matching `aiar/packing.py`.
//!
//! See "Packing" in dev-docs/SIZE_LIMIT_DESIGN.md. Everything here works on
//! byte counts measured by `archive::render_record`; nothing is written.
//!
//! 0. One file if the single-file output fits (or there is no limit).
//! 1. Every part of a set has the same header size, which depends only on the
//!    widest part number (see `plan_archive`).
//! 2. A group that fits in one part is one unit; one that does not is divided
//!    by directory level until every piece fits or is a single file.
//! 3. Units are placed first fit, in path order. A file larger than the limit
//!    gets a part of its own that nothing else joins.
//! 4. A packing result of one part is written as one file.

use std::collections::{BTreeMap, HashMap};
use std::path::{Path, PathBuf};

use crate::grouping::Group;
use crate::paths::{is_within, python_path_cmp, python_path_eq, python_str_key, PathKey};

/// The bytes reserved for the `complete:`, `partial:` and `over limit:` header lines.
pub const DESCRIPTION_BUDGET: u64 = 1024;

/// Files that are always placed in the same part.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Unit {
    pub group: Vec<u8>,
    pub files: Vec<PathBuf>,
    pub size: u64,
}

impl Unit {
    pub fn key(&self) -> &Path {
        &self.files[0]
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Part {
    pub number: usize,
    pub header_size: u64,
    pub units: Vec<Unit>,
    /// Holds one file that is larger than the limit.
    pub over_limit: bool,
}

impl Part {
    pub fn size(&self) -> u64 {
        self.header_size + self.units.iter().map(|u| u.size).sum::<u64>()
    }

    pub fn files(&self) -> Vec<PathBuf> {
        let mut files: Vec<PathBuf> = self.units.iter().flat_map(|u| u.files.iter().cloned()).collect();
        files.sort_by(|a, b| python_path_cmp(a, b));
        files
    }
}

/// The result of packing.
///
/// `single` is true when the output is one file: everything fits, the limit
/// is off, or the input is one file over the limit (`over_limit` then names
/// it). Otherwise `parts` holds two or more parts.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Plan {
    pub limit: Option<u64>,
    pub single: bool,
    pub single_size: u64,
    pub parts: Vec<Part>,
    pub over_limit: Option<PathBuf>,
    pub part_width: usize,
}

/// A group partial in a part, with the other parts it is in.
pub type Partial = (Vec<u8>, Vec<usize>);

impl Plan {
    /// The groups complete in part `number`, and the partial ones with their other parts.
    ///
    /// Groups are in Python `str` order of their names.
    pub fn groups_in(&self, number: usize) -> (Vec<Vec<u8>>, Vec<Partial>) {
        let mut wherein: BTreeMap<(Vec<u32>, &[u8]), Vec<usize>> = BTreeMap::new();
        for part in &self.parts {
            for unit in &part.units {
                let key = (python_str_key(&unit.group), unit.group.as_slice());
                let numbers = wherein.entry(key).or_default();
                if !numbers.contains(&part.number) {
                    numbers.push(part.number);
                }
            }
        }
        let mut complete = Vec::new();
        let mut partial = Vec::new();
        for ((_, group), mut numbers) in wherein {
            numbers.sort_unstable();
            if !numbers.contains(&number) {
                continue;
            }
            if numbers == [number] {
                complete.push(group.to_vec());
            } else {
                partial.push((group.to_vec(), numbers.into_iter().filter(|&n| n != number).collect()));
            }
        }
        (complete, partial)
    }
}

/// Divide `group` into units that each fit in `capacity` bytes where possible.
///
/// A group that fits is one unit. Otherwise it is divided by its next
/// directory level: the files directly in a directory form one piece and each
/// subdirectory another, and each piece is divided again until it fits or is
/// a single file. A single file that does not fit is a unit of its own.
pub fn make_units(group: &Group, record_sizes: &HashMap<PathBuf, u64>, capacity: i128) -> Result<Vec<Unit>, String> {
    let size_of = |files: &[PathBuf]| -> u64 { files.iter().map(|f| record_sizes[f]).sum() };
    let unit = |files: Vec<PathBuf>| -> Unit {
        let mut files = files;
        files.sort_by(|a, b| python_path_cmp(a, b));
        let size = size_of(&files);
        Unit { group: group.name.clone(), files, size }
    };

    fn divide(
        directory: &Path,
        files: Vec<PathBuf>,
        capacity: i128,
        size_of: &dyn Fn(&[PathBuf]) -> u64,
        unit: &dyn Fn(Vec<PathBuf>) -> Unit,
    ) -> Vec<Unit> {
        if i128::from(size_of(&files)) <= capacity || files.len() == 1 {
            return vec![unit(files)];
        }
        let depth = directory.components().count();
        let mut direct = Vec::new();
        let mut below: BTreeMap<PathKey, Vec<PathBuf>> = BTreeMap::new();
        for f in files {
            let parent = f.parent().unwrap_or(&f);
            if python_path_eq(parent, directory) {
                direct.push(f);
            } else {
                let child: PathBuf = f.components().take(depth + 1).collect();
                below.entry(PathKey(child)).or_default().push(f);
            }
        }
        let mut units = Vec::new();
        if !direct.is_empty() {
            if i128::from(size_of(&direct)) <= capacity {
                units.push(unit(direct));
            } else {
                units.extend(direct.into_iter().map(|f| unit(vec![f])));
            }
        }
        for (PathKey(child), members) in below {
            units.extend(divide(&child, members, capacity, size_of, unit));
        }
        units
    }

    let files = group.files.clone();
    if files.is_empty() {
        return Ok(Vec::new());
    }
    // A file operand outside any repository is its own group, with itself as root.
    let root_is_file = files.iter().any(|f| python_path_eq(f, &group.root));
    let start = if root_is_file { group.root.parent().unwrap_or(&group.root) } else { &group.root };
    if files.iter().any(|f| !is_within(f, start) || python_path_eq(f, start)) {
        return Err(format!(
            "group '{}' has files outside its root {}",
            String::from_utf8_lossy(&group.name),
            group.root.display()
        ));
    }
    Ok(divide(start, files, capacity, &size_of, &unit))
}

/// Place `units` first fit, in path order, into parts of at most `limit` bytes.
///
/// A unit that cannot fit on its own (a single file larger than the limit)
/// opens a part that nothing else joins.
pub fn pack(units: &[Unit], header_size: u64, limit: u64) -> Vec<Part> {
    let mut sorted: Vec<&Unit> = units.iter().collect();
    sorted.sort_by(|a, b| python_path_cmp(a.key(), b.key()));
    let mut parts: Vec<Part> = Vec::new();
    for u in sorted {
        if header_size + u.size > limit {
            let number = parts.len() + 1;
            parts.push(Part { number, header_size, units: vec![u.clone()], over_limit: true });
            continue;
        }
        match parts.iter_mut().find(|p| !p.over_limit && p.size() + u.size <= limit) {
            Some(part) => part.units.push(u.clone()),
            None => {
                let number = parts.len() + 1;
                parts.push(Part { number, header_size, units: vec![u.clone()], over_limit: false });
            }
        }
    }
    parts
}

pub fn digits(n: usize) -> usize {
    n.max(1).to_string().len()
}

/// Plan one file or a set.
///
/// `single_size` is the whole single-file output (header with no set line or
/// descriptive lines, plus every record). `set_header_size(width)` is the
/// header size of every part of a set whose part numbers are `width` digits
/// wide, including the set line, the `aiar part` line and DESCRIPTION_BUDGET.
///
/// The width is the widest part number possible, the number of units. It
/// starts from the number of files (every file a unit) and is narrowed until
/// it matches the number of units; a smaller header never gives more units,
/// so this settles.
pub fn plan_archive(
    groups: &[Group],
    record_sizes: &HashMap<PathBuf, u64>,
    single_size: u64,
    set_header_size: &dyn Fn(usize) -> u64,
    limit: Option<u64>,
) -> Result<Plan, String> {
    let single = |over_limit: Option<PathBuf>| Plan {
        limit,
        single: true,
        single_size,
        parts: Vec::new(),
        over_limit,
        part_width: 0,
    };
    let Some(limit) = limit.filter(|&l| single_size > l) else {
        return Ok(single(None));
    };

    let mut width = digits(groups.iter().map(|g| g.files.len()).sum());
    let (header_size, units) = loop {
        let header_size = set_header_size(width);
        let capacity = i128::from(limit) - i128::from(header_size);
        let mut units = Vec::new();
        for g in groups {
            units.extend(make_units(g, record_sizes, capacity)?);
        }
        if digits(units.len()) >= width || width == 1 {
            break (header_size, units);
        }
        width = digits(units.len());
    };

    let parts = pack(&units, header_size, limit);
    if parts.len() == 1 {
        let only = &parts[0];
        let files = only.files();
        let over = (only.over_limit && files.len() == 1).then(|| files[0].clone());
        return Ok(single(over));
    }
    Ok(Plan { limit: Some(limit), single: false, single_size, parts, over_limit: None, part_width: width })
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::archive::{render_header, HeaderVariant, Lang};
    use serde_json::Value;
    use std::collections::BTreeSet;

    fn root() -> PathBuf {
        PathBuf::from("/t")
    }

    /// A group `name` holding files `name/<rel>` with the given record sizes.
    fn group(name: &str, sizes: &[(&str, u64)]) -> (Group, HashMap<PathBuf, u64>) {
        let mut files = HashMap::new();
        for (rel, size) in sizes {
            let mut path = root().join(name);
            for c in rel.split('/') {
                path.push(c);
            }
            files.insert(path, *size);
        }
        let mut paths: Vec<PathBuf> = files.keys().cloned().collect();
        paths.sort_by(|a, b| python_path_cmp(a, b));
        (Group { root: root().join(name), name: name.as_bytes().to_vec(), files: paths }, files)
    }

    fn plan_of(gs: &[(Group, HashMap<PathBuf, u64>)], limit: Option<u64>, single_header: u64, set_header: u64) -> Plan {
        let groups: Vec<Group> = gs.iter().map(|(g, _)| g.clone()).collect();
        let mut sizes = HashMap::new();
        for (_, s) in gs {
            sizes.extend(s.iter().map(|(k, v)| (k.clone(), *v)));
        }
        let single = single_header + sizes.values().sum::<u64>();
        plan_archive(&groups, &sizes, single, &|_| set_header, limit).unwrap()
    }

    fn plan_default(gs: &[(Group, HashMap<PathBuf, u64>)], limit: u64) -> Plan {
        plan_of(gs, Some(limit), 100, 200)
    }

    fn assert_within_limit(plan: &Plan) {
        for part in &plan.parts {
            if part.over_limit {
                assert_eq!(part.files().len(), 1);
            } else {
                assert!(part.size() <= plan.limit.unwrap(), "part {}", part.number);
            }
        }
    }

    #[test]
    fn single_file_boundaries() {
        assert!(plan_default(&[group("a", &[("x", 400), ("y", 500)])], 1000).single);
        let over = plan_default(&[group("a", &[("x", 400), ("y", 501)])], 1000);
        assert!(!over.single);
        assert_eq!(over.parts.len(), 2);
        // Fits as one file, though it would not fit in one part of a set.
        assert!(plan_of(&[group("a", &[("x", 850)])], Some(1000), 100, 300).single);
        let unlimited = plan_of(&[group("a", &[("x", 1_000_000_000)])], None, 100, 200);
        assert!(unlimited.single && unlimited.over_limit.is_none());
    }

    #[test]
    fn one_file_over_the_limit_is_one_file() {
        let plan = plan_default(&[group("a", &[("big", 5000)])], 1000);
        assert!(plan.single);
        assert_eq!(plan.over_limit, Some(root().join("a").join("big")));
        assert!(plan.parts.is_empty());
    }

    #[test]
    fn every_file_is_placed_once() {
        let rels: Vec<String> = (0..5).flat_map(|i| (0..4).map(move |j| format!("d{i}/f{j}"))).collect();
        let a_sizes: Vec<(&str, u64)> = rels.iter().map(|r| (r.as_str(), 70)).collect();
        let gs = [group("a", &a_sizes), group("b", &[("x", 300), ("y", 10)])];
        let plan = plan_default(&gs, 1000);
        let mut placed: Vec<PathBuf> = plan.parts.iter().flat_map(|p| p.files()).collect();
        placed.sort();
        let mut all: Vec<PathBuf> = gs.iter().flat_map(|(_, s)| s.keys().cloned()).collect();
        all.sort();
        assert_eq!(placed, all);
        assert_within_limit(&plan);
    }

    #[test]
    fn units_that_fill_parts_exactly() {
        let gs: Vec<_> = ["a", "b", "c", "d"].iter().map(|n| group(n, &[("f", 400)])).collect();
        let plan = plan_default(&gs, 1000);
        assert_eq!(plan.parts.iter().map(Part::size).collect::<Vec<_>>(), [1000, 1000]);
    }

    #[test]
    fn over_limit_file_gets_a_part_nothing_joins() {
        let plan = plan_default(&[group("a", &[("big", 2000), ("small", 10)]), group("b", &[("z", 10)])], 1000);
        let over: Vec<&Part> = plan.parts.iter().filter(|p| p.over_limit).collect();
        assert_eq!(over.len(), 1);
        assert_eq!(over[0].files(), [root().join("a").join("big")]);
        assert_within_limit(&plan);
    }

    #[test]
    fn limit_below_header_and_smallest_record() {
        let plan = plan_of(&[group("a", &[("x", 50), ("y", 60), ("z", 70)])], Some(150), 100, 200);
        assert!(!plan.single);
        assert_eq!(plan.parts.len(), 3);
        assert!(plan.parts.iter().all(|p| p.over_limit && p.files().len() == 1));
    }

    #[test]
    fn first_fit_fills_earlier_parts() {
        let plan = plan_default(&[group("a", &[("f", 700)]), group("b", &[("f", 500)]), group("c", &[("f", 100)])], 1000);
        let layout: Vec<Vec<&[u8]>> =
            plan.parts.iter().map(|p| p.units.iter().map(|u| u.group.as_slice()).collect()).collect();
        assert_eq!(layout, [vec![&b"a"[..], b"c"], vec![b"b"]]);
    }

    #[test]
    fn split_only_at_directories() {
        let mut rels: Vec<String> = (0..3).flat_map(|i| (0..5).map(move |j| format!("src/m{i}/f{j}"))).collect();
        rels.extend(["README", "LICENSE", "src/top.c"].map(String::from));
        let sizes: Vec<(&str, u64)> = rels
            .iter()
            .map(|r| (r.as_str(), if r == "src/top.c" { 60 } else if r.contains('/') { 100 } else { 50 }))
            .collect();
        let (g, s) = group("repo", &sizes);
        let units = make_units(&g, &s, 600).unwrap();
        let top_names: Vec<Vec<String>> = units
            .iter()
            .map(|u| u.files.iter().map(|f| f.strip_prefix(root().join("repo")).unwrap().to_string_lossy().replace('\\', "/")).collect())
            .collect();
        assert_eq!(
            top_names,
            [
                vec!["LICENSE".to_string(), "README".to_string()],
                vec!["src/top.c".to_string()],
                (0..5).map(|j| format!("src/m0/f{j}")).collect(),
                (0..5).map(|j| format!("src/m1/f{j}")).collect(),
                (0..5).map(|j| format!("src/m2/f{j}")).collect(),
            ]
        );
    }

    #[test]
    fn groups_in_reports_partial_groups() {
        let rels: Vec<String> = (0..4).map(|i| format!("d{i}/f")).collect();
        let a_sizes: Vec<(&str, u64)> = rels.iter().map(|r| (r.as_str(), 300)).collect();
        let plan = plan_default(&[group("a", &a_sizes), group("b", &[("x", 100)])], 1000);
        let mut seen_partial = false;
        for p in &plan.parts {
            let (complete, partial) = plan.groups_in(p.number);
            for (name, others) in partial {
                seen_partial = true;
                assert_eq!(name, b"a");
                assert!(!others.contains(&p.number) && !others.is_empty());
            }
            assert!(!complete.contains(&b"a".to_vec()));
        }
        assert!(seen_partial);
    }

    #[test]
    fn width_narrows_to_the_number_of_units() {
        let rels: Vec<String> = (0..4).flat_map(|i| (0..30).map(move |j| format!("d{i}/f{j}"))).collect();
        let sizes: Vec<(&str, u64)> = rels.iter().map(|r| (r.as_str(), 1)).collect();
        let (g, s) = group("a", &sizes);
        let widths = std::cell::RefCell::new(Vec::new());
        let header = |w: usize| {
            widths.borrow_mut().push(w);
            200
        };
        let plan = plan_archive(&[g], &s, 1_000_000, &header, Some(230)).unwrap();
        assert_eq!(widths.borrow()[0], 3);
        let units: usize = plan.parts.iter().map(|p| p.units.len()).sum();
        assert_eq!(plan.part_width, digits(units));
    }

    // The GyldanDB release sources pack exactly as Python packs them: the
    // fixture records each file's part, for every format and limit, in POSIX
    // and in Windows path order.

    const SEPARATOR: &str = "++++++++++--------:00000000-0000-4000-8000-000000000000:";
    const SET_ID: &str = "00000000-0000-4000-8000-000000000000";

    fn gyldan() -> Value {
        let path = concat!(env!("CARGO_MANIFEST_DIR"), "/../tests/fixtures/gyldan-release-sizes.json");
        serde_json::from_str(&std::fs::read_to_string(path).expect("gyldan fixture")).expect("valid JSON")
    }

    fn output_name(lang: &str) -> &'static str {
        match lang {
            "bash" => "gyldan-release-sources.aiar.sh.txt",
            "py" => "gyldan-release-sources.aiar.py",
            "nodejs" => "gyldan-release-sources.aiar.js",
            "powershell" => "gyldan-release-sources.aiar.ps1",
            _ => "gyldan-release-sources.aiar",
        }
    }

    fn set_header_size(lang: &str, base: u64, width: usize, limit: u64) -> u64 {
        let comment = if lang == "nodejs" { "// " } else { "# " };
        let tail = if lang == "bash" { " #" } else { "" };
        let widest = "9".repeat(width);
        let set_line = format!("{comment}aiar-set: {SET_ID} part {widest} of {widest}{tail}\n");
        let part_line =
            format!("{comment}aiar part {widest} of {widest} of {}, limit {limit} bytes{tail}\n", output_name(lang));
        base + set_line.len() as u64 + part_line.len() as u64 + DESCRIPTION_BUDGET
    }

    fn gyldan_plan(fixture: &Value, lang: &str, limit: u64) -> (Plan, Vec<PathBuf>) {
        let gyldan_root = PathBuf::from("/gyldan");
        let files = fixture["files"].as_array().unwrap();
        let mut paths = Vec::new();
        let mut sizes = HashMap::new();
        let mut members: BTreeMap<String, Vec<PathBuf>> = BTreeMap::new();
        for f in files {
            let mut path = gyldan_root.clone();
            for c in f["path"].as_str().unwrap().split('/') {
                path.push(c);
            }
            sizes.insert(path.clone(), f["record"][lang].as_u64().unwrap());
            members.entry(f["group"].as_str().unwrap().to_string()).or_default().push(path.clone());
            paths.push(path);
        }
        let groups: Vec<Group> = members
            .into_iter()
            .map(|(name, mut files)| {
                files.sort_by(|a, b| python_path_cmp(a, b));
                Group { root: gyldan_root.join(&name), name: name.into_bytes(), files }
            })
            .collect();
        let any = |key: &str| files.iter().any(|f| f[key].as_bool().unwrap());
        let variant = HeaderVariant { binary_supplement: lang == "bash" && any("binary"), latin1: lang == "py" && any("latin1") };
        let base = render_header(Lang::from_name(lang).unwrap(), SEPARATOR, variant, "").len() as u64;
        let single = base + sizes.values().sum::<u64>();
        let header = |w: usize| set_header_size(lang, base, w, limit);
        (plan_archive(&groups, &sizes, single, &header, Some(limit)).unwrap(), paths)
    }

    #[test]
    fn gyldan_release_packs_like_python() {
        let fixture = gyldan();
        let mut checked = 0;
        for (lang, by_limit) in fixture["assignments"].as_object().unwrap() {
            for (limit, expected) in by_limit.as_object().unwrap() {
                let limit: u64 = limit.parse().unwrap();
                let (plan, paths) = gyldan_plan(&fixture, lang, limit);
                assert!(!plan.single, "{lang} {limit}");
                assert_eq!(
                    plan.parts.len() as u64,
                    fixture["parts"][lang][limit.to_string()].as_u64().unwrap(),
                    "{lang} {limit}"
                );
                assert_eq!(
                    plan.parts[0].header_size,
                    fixture["header_size"][lang][limit.to_string()].as_u64().unwrap(),
                    "{lang} {limit}"
                );
                let mut part_of: HashMap<&PathBuf, u64> = HashMap::new();
                for part in &plan.parts {
                    assert!(part.over_limit || part.size() <= limit, "{lang} {limit} part {}", part.number);
                    for unit in &part.units {
                        for f in &unit.files {
                            part_of.insert(f, part.number as u64);
                        }
                    }
                }
                let actual: Vec<u64> = paths.iter().map(|p| part_of[p]).collect();
                // Windows orders paths without regard to case, like Python there.
                let order = if cfg!(windows) { "windows" } else { "posix" };
                let expected: Vec<u64> =
                    expected[order].as_array().unwrap().iter().map(|n| n.as_u64().unwrap()).collect();
                assert_eq!(actual, expected, "{lang} {limit}");
                checked += 1;
            }
        }
        assert_eq!(checked, 10);
    }

    #[test]
    fn gyldan_over_limit_files_at_100_kib() {
        // Exactly the files whose record does not fit beside the header are
        // alone in over-limit parts, among them database.h and native_open.h.
        let fixture = gyldan();
        let limit = 102_400;
        let (plan, paths) = gyldan_plan(&fixture, "bash", limit);
        let header = plan.parts[0].header_size;
        let files = fixture["files"].as_array().unwrap();
        let expected: BTreeSet<&PathBuf> = paths
            .iter()
            .zip(files)
            .filter(|(_, f)| header + f["record"]["bash"].as_u64().unwrap() > limit)
            .map(|(p, _)| p)
            .collect();
        let over: Vec<Vec<PathBuf>> = plan.parts.iter().filter(|p| p.over_limit).map(Part::files).collect();
        assert!(over.iter().all(|f| f.len() == 1));
        let got: BTreeSet<&PathBuf> = over.iter().map(|f| &f[0]).collect();
        assert_eq!(got.len(), over.len());
        let got_owned: BTreeSet<PathBuf> = got.into_iter().cloned().collect();
        let expected_owned: BTreeSet<PathBuf> = expected.into_iter().cloned().collect();
        assert_eq!(got_owned, expected_owned);
        let names: BTreeSet<String> =
            got_owned.iter().map(|p| p.file_name().unwrap().to_string_lossy().into_owned()).collect();
        assert!(names.contains("database.h") && names.contains("native_open.h"));
    }
}
