//! `aiar create`: one file, or a size-limited set of parts, matching
//! `aiar/creating.py`.

use std::collections::HashMap;
use std::path::{Path, PathBuf};

use crate::archive::{new_separator, render_header, render_record, HeaderVariant, Lang};
use crate::grouping::group_files;
use crate::naming::{part_name, parts_directory, staging_leftover};
use crate::packing::{plan_archive, Plan};
use crate::paths::{is_within, os_bytes, posix_relative, python_path_eq};
use crate::sets::{encode_header_name, part_header, reserved_header_size};

/// The output of a create run, before anything is written.
pub struct Rendered {
    /// One file, or None for a set (or a set that needs `-o`).
    pub single: Option<Vec<u8>>,
    pub parts: Vec<(String, Vec<u8>)>,
    pub plan: Plan,
    pub warnings: Vec<String>,
    /// The `-v` lines for a set.
    pub summary: Vec<String>,
}

/// True for `output`, its parts directory and everything in it, and their
/// `.new-<uuid>`/`.old-<uuid>` siblings and everything in them.
pub fn is_own_output(path: &Path, output: &Path) -> bool {
    let directory = parts_directory(output);
    if python_path_eq(path, output) || is_within(path, &directory) {
        return true;
    }
    let Some(parent) = output.parent() else {
        return false;
    };
    if !is_within(path, parent) || python_path_eq(path, parent) {
        return false;
    }
    let Some(first) = path.components().nth(parent.components().count()) else {
        return false;
    };
    let first = first.as_os_str().to_string_lossy();
    let name = |p: &Path| p.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
    staging_leftover(&first, &name(output)).is_some() || staging_leftover(&first, &name(&directory)).is_some()
}

fn over_limit_warning(relative: &[u8], size: u64, limit: u64, place: &str) -> String {
    format!(
        "Warning: '{}' needs {size} bytes, more than the limit of {limit} bytes; it is written whole in {place}.",
        String::from_utf8_lossy(relative)
    )
}

/// Everything `render_output` needs about the run.
pub struct Request<'a> {
    pub files: &'a [PathBuf],
    pub operands: &'a [PathBuf],
    pub base_dir: &'a Path,
    pub lang: Lang,
    pub binary_all: bool,
    pub limit: Option<u64>,
    /// The `-o` path as given, or None for standard output.
    pub output: Option<&'a str>,
    pub verbose: bool,
    pub set_id: &'a str,
}

/// Render one file or a set for `files` (resolved, sorted, de-duplicated).
pub fn render_output(req: &Request, log: &mut dyn FnMut(String)) -> Result<Rendered, String> {
    let separator = new_separator();
    let lang = req.lang;

    // Records, in path order, rendered once. An unreadable file is skipped, as before.
    let mut kept: Vec<PathBuf> = Vec::new();
    let mut record_bytes: HashMap<PathBuf, Vec<u8>> = HashMap::new();
    for filepath in req.files {
        if req.verbose {
            if let Some(relative) = posix_relative(filepath, req.base_dir) {
                log(format!("Adding: {}", String::from_utf8_lossy(&relative)));
            }
        }
        match render_record(filepath, req.base_dir, &separator, lang, req.binary_all) {
            Ok(bytes) => {
                kept.push(filepath.clone());
                record_bytes.insert(filepath.clone(), bytes);
            }
            Err(e) => log(format!("Warning: Could not read file '{}'. Skipping. Error: {}", filepath.display(), e)),
        }
    }

    let variant = HeaderVariant::for_files(&kept, lang, req.binary_all);
    let base_header = render_header(lang, &separator, variant, "");
    let sizes: HashMap<PathBuf, u64> = record_bytes.iter().map(|(f, b)| (f.clone(), b.len() as u64)).collect();
    let single_size = base_header.len() as u64 + sizes.values().sum::<u64>();
    let output_name: Vec<u8> = match req.output {
        Some(o) => Path::new(o).file_name().map(os_bytes).unwrap_or_default(),
        None => b"-".to_vec(),
    };
    let limit = req.limit;
    let header_size = |width: usize| {
        reserved_header_size(lang, base_header.len() as u64, width, &output_name, limit.unwrap_or(0))
    };
    let groups = group_files(&kept, req.operands, req.base_dir);
    let plan = plan_archive(&groups, &sizes, single_size, &header_size, limit)?;

    let relative = |f: &Path| posix_relative(f, req.base_dir).unwrap_or_default();
    let mut rendered = Rendered { single: None, parts: Vec::new(), plan, warnings: Vec::new(), summary: Vec::new() };
    if rendered.plan.single {
        let mut data = base_header;
        for f in &kept {
            data.extend_from_slice(&record_bytes[f]);
        }
        if let Some(over) = &rendered.plan.over_limit {
            let place = match req.output {
                Some(o) => format!("'{o}'"),
                None => "standard output".to_string(),
            };
            rendered.warnings.push(over_limit_warning(&relative(over), sizes[over], limit.unwrap_or(0), &place));
        }
        rendered.single = Some(data);
        return Ok(rendered);
    }
    let Some(output) = req.output else {
        return Ok(rendered); // the caller reports that a set needs -o
    };

    let plan = &rendered.plan;
    let total = plan.parts.len();
    let mut parts = Vec::new();
    let mut warnings = Vec::new();
    let mut summary = Vec::new();
    for part in &plan.parts {
        let name = part_name(Path::new(output), part.number, total)?;
        let text = part_header(plan, part.number, req.set_id, lang, &output_name, req.base_dir);
        let mut data = render_header(lang, &separator, variant, &text);
        let files = part.files();
        for f in &files {
            data.extend_from_slice(&record_bytes[f]);
        }
        if part.over_limit {
            let place = format!("part {name} on its own");
            warnings.push(over_limit_warning(&relative(&files[0]), sizes[&files[0]], limit.unwrap_or(0), &place));
        }
        let (complete, partial) = plan.groups_in(part.number);
        let mut line = format!("{name}: {} bytes, {} files", data.len(), files.len());
        if !complete.is_empty() {
            let names: Vec<String> = complete.iter().map(|g| encode_header_name(g)).collect();
            line += &format!("; complete: {}", names.join(" "));
        }
        if !partial.is_empty() {
            let names: Vec<String> = partial.iter().map(|(g, _)| encode_header_name(g)).collect();
            line += &format!("; partial: {}", names.join(" "));
        }
        if part.over_limit {
            line += "; over the limit";
        }
        summary.push(line);
        parts.push((name, data));
    }
    rendered.parts = parts;
    rendered.warnings = warnings;
    rendered.summary = summary;
    Ok(rendered)
}
