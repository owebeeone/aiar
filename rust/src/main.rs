//! aiar (AI Archive) command-line tool, Rust port.
//!
//! Generates archives that are byte-for-byte identical to the Python `aiar`
//! (apart from the random separator UUID), and extracts any aiar archive.

mod archive;
mod collect;
mod creating;
mod extract;
mod grouping;
mod naming;
mod output;
mod packing;
mod paths;
mod sets;
mod sizes;

use std::collections::BTreeMap;
use std::io::{self, Write};
use std::path::{Path, PathBuf};
use std::process::ExitCode;

use clap::error::ErrorKind;
use clap::{CommandFactory, Parser, Subcommand};

use archive::Lang;
use collect::{find_files_to_archive, GitIgnoreMatcher};
use paths::{
    common_path, fnmatch_regex, glob_paths, is_within, matches_patterns, parse_patterns,
    posix_relative, python_path_eq, resolve, resolve_nonstrict, PathKey,
};

#[derive(Parser)]
#[command(name = "aiar", version, about = "Generate or extract aiar (AI Archive) files.")]
struct Cli {
    #[command(subcommand)]
    command: Option<Command>,
}

#[derive(Subcommand)]
enum Command {
    /// Create an aiar archive
    Create {
        /// One or more files or directories to archive.
        #[arg(required = true)]
        paths: Vec<String>,
        /// Output file for the aiar script. Defaults to stdout.
        #[arg(short, long)]
        output: Option<String>,
        /// Disable using .gitignore files for exclusion.
        #[arg(long)]
        no_gitignore: bool,
        /// Treat all files as binary (base64-encode everything).
        #[arg(long)]
        binary_all: bool,
        /// Language for self-extracting script. Auto-detects from -o extension if
        /// not specified (default: bash).
        #[arg(long, value_parser = ["bash", "py", "nodejs", "powershell", "ps1", "bare", "aiar"])]
        lang: Option<String>,
        /// Include only files matching pattern(s). Repeatable; comma-separated lists allowed.
        #[arg(long)]
        include: Vec<String>,
        /// Exclude files matching pattern(s). Repeatable; comma-separated lists allowed.
        #[arg(long)]
        exclude: Vec<String>,
        /// Largest size of each output file, extractor included (default: 512KiB).
        /// A whole number of bytes, optionally followed by B, K, KiB, M, MiB, G or GiB.
        /// 0 or 'unlimited' writes one file however large. Output that does not fit
        /// is written as a set of parts in the directory <-o>.parts; a file larger
        /// than the limit gets a part of its own.
        #[arg(long, value_name = "SIZE")]
        max_size: Option<String>,
        /// Print filenames as they are added, and a summary of each part.
        #[arg(short, long)]
        verbose: bool,
    },
    /// Extract an aiar archive
    Extract {
        /// The aiar file to extract.
        aiar_file: String,
        /// List files without extracting (like tar -t).
        #[arg(short, long)]
        test: bool,
        /// Extract to specified directory.
        #[arg(short = 'C', long)]
        directory: Option<String>,
        /// Extract only files matching pattern(s). Repeatable; comma-separated lists allowed.
        #[arg(long)]
        include: Vec<String>,
        /// Skip files matching pattern(s). Repeatable; comma-separated lists allowed.
        #[arg(long)]
        exclude: Vec<String>,
        /// Print filenames as they are extracted.
        #[arg(short, long)]
        verbose: bool,
        /// For a part of a set, extract only this file, without looking for the other parts.
        #[arg(long, conflicts_with = "partial")]
        this_part: bool,
        /// For a part of a set with parts missing, extract the parts present (status 3).
        #[arg(long)]
        partial: bool,
    },
}

fn usage_error(msg: String) -> ! {
    let mut cmd = Cli::command();
    let sub = cmd.find_subcommand_mut("create").expect("create subcommand").clone();
    sub.bin_name("aiar create").error(ErrorKind::ValueValidation, msg).exit()
}

struct CreateArgs {
    paths: Vec<String>,
    output: Option<String>,
    no_gitignore: bool,
    binary_all: bool,
    lang: Option<String>,
    include: Vec<String>,
    exclude: Vec<String>,
    max_size: Option<String>,
    verbose: bool,
}

fn has_magic(p: &str) -> bool {
    p.contains(['*', '?', '['])
}

fn create(args: CreateArgs) -> ExitCode {
    let limit = match &args.max_size {
        None => Some(sizes::DEFAULT_MAX_SIZE),
        Some(text) => match sizes::parse_size(text) {
            Ok(limit) => limit,
            Err(e) => usage_error(format!("--max-size: {e}")),
        },
    };

    // Expand wildcards ourselves (PowerShell and cmd don't) and reject missing paths.
    let mut resolved_paths: Vec<PathBuf> = Vec::new();
    let mut globbed_files: Vec<PathBuf> = Vec::new();
    for p in &args.paths {
        if Path::new(p).exists() {
            resolved_paths.push(resolve(Path::new(p)));
        } else if has_magic(p) {
            let matches = glob_paths(p);
            if matches.is_empty() {
                usage_error(format!("no files match '{p}'"));
            }
            for m in matches {
                let r = resolve(&m);
                if r.is_file() {
                    globbed_files.push(r.clone());
                }
                resolved_paths.push(r);
            }
        } else {
            usage_error(format!("path not found: '{p}'"));
        }
    }

    // Archive paths are relative to the current directory, as typed (like tar).
    let cwd = resolve(Path::new("."));
    let base_dir = if resolved_paths.iter().all(|p| is_within(p, &cwd)) {
        cwd
    } else {
        let Some(mut base) = common_path(&resolved_paths) else {
            usage_error("paths are on different drives; archive them separately".into());
        };
        if base.is_file() || resolved_paths.iter().any(|p| python_path_eq(p, &base)) {
            base = base.parent().map(Path::to_path_buf).unwrap_or(base);
        }
        base
    };

    // .gitignore rules come from the most specific (deepest) input directory.
    let gitignore_base_dir = resolved_paths
        .iter()
        .filter(|p| p.is_dir())
        .fold(None::<&PathBuf>, |best, p| match best {
            Some(b) if b.components().count() >= p.components().count() => Some(b),
            _ => Some(p),
        })
        .cloned()
        .unwrap_or_else(|| base_dir.clone());
    let mut spec = (!args.no_gitignore).then(|| GitIgnoreMatcher::for_start(&gitignore_base_dir));

    let found = find_files_to_archive(&resolved_paths, spec.as_mut(), &base_dir, args.verbose);

    // De-duplicate and order exactly like Python's sorted(set(Path)).
    let mut unique: BTreeMap<PathKey, PathBuf> = BTreeMap::new();
    for f in found {
        unique.insert(PathKey(f.clone()), f);
    }

    // Files matched by a wildcard aren't "explicitly named", so .gitignore still applies
    if let Some(s) = spec.as_mut() {
        for f in &globbed_files {
            if s.is_ignored(f, false) {
                unique.remove(&PathKey(f.clone()));
            }
        }
    }

    // Never archive our own output: the output file, its parts directory, and
    // their .new-/.old- siblings (e.g. from a previous run into the same tree)
    if let Some(out) = &args.output {
        let own = resolve_nonstrict(Path::new(out));
        unique.retain(|_, f| !creating::is_own_output(f, &own));
    }

    let include: Vec<_> = parse_patterns(&args.include).iter().map(|p| fnmatch_regex(p)).collect();
    let exclude: Vec<_> = parse_patterns(&args.exclude).iter().map(|p| fnmatch_regex(p)).collect();
    if !include.is_empty() || !exclude.is_empty() {
        unique.retain(|_, f| {
            let rel = posix_relative(f, &base_dir).unwrap_or_default();
            let rel = String::from_utf8_lossy(&rel);
            (include.is_empty() || matches_patterns(&rel, &include))
                && (exclude.is_empty() || !matches_patterns(&rel, &exclude))
        });
    }

    if unique.is_empty() {
        eprintln!("No files found to archive.");
        return ExitCode::from(1);
    }
    let files: Vec<PathBuf> = unique.into_values().collect();

    let lang = args
        .lang
        .as_deref()
        .and_then(Lang::from_name)
        .or_else(|| args.output.as_deref().and_then(Lang::from_extension))
        .unwrap_or(Lang::Bash);

    write_created(&args, &files, &resolved_paths, &base_dir, lang, limit)
}

/// Render and write the output of `aiar create`.
fn write_created(
    args: &CreateArgs,
    files: &[PathBuf],
    operands: &[PathBuf],
    base_dir: &Path,
    lang: Lang,
    limit: Option<u64>,
) -> ExitCode {
    let mut log = |message: String| eprintln!("{message}");
    let set_id = uuid::Uuid::new_v4().to_string();
    let request = creating::Request {
        files,
        operands,
        base_dir,
        lang,
        binary_all: args.binary_all,
        limit,
        output: args.output.as_deref(),
        verbose: args.verbose,
        set_id: &set_id,
    };
    let rendered = match creating::render_output(&request, &mut log) {
        Ok(rendered) => rendered,
        Err(e) => {
            eprintln!("Error: {e}");
            return ExitCode::from(1);
        }
    };
    let Some(out) = &args.output else {
        let Some(single) = &rendered.single else {
            eprintln!(
                "Error: the archive needs {} parts of at most {} bytes; \
                 use -o to write them as a set, or --max-size unlimited for one file.",
                rendered.plan.parts.len(),
                limit.unwrap_or(0)
            );
            return ExitCode::from(1);
        };
        for warning in &rendered.warnings {
            eprintln!("{warning}");
        }
        let mut stdout = io::stdout().lock();
        if stdout.write_all(single).and_then(|_| stdout.flush()).is_err() {
            return ExitCode::from(1);
        }
        return ExitCode::SUCCESS;
    };

    let new = match &rendered.single {
        Some(single) => output::NewOutput::Single(single.clone()),
        None => output::NewOutput::Parts(rendered.parts.clone()),
    };
    let mut warn = |message: String| eprintln!("{message}");
    let place = match output::replace_output(Path::new(out), &set_id, &new, &mut output::RealOps, &mut warn) {
        Ok(place) => place,
        Err(e) => {
            eprintln!("Error: {e}");
            return ExitCode::from(1);
        }
    };
    for warning in &rendered.warnings {
        eprintln!("{warning}");
    }
    if rendered.single.is_some() {
        make_executable(&place);
        println!("aiar script created at '{out}'");
    } else {
        for (name, _) in &rendered.parts {
            make_executable(&place.join(name));
        }
        println!("aiar set created at '{out}.parts' ({} parts)", rendered.parts.len());
        if args.verbose {
            for line in &rendered.summary {
                eprintln!("{line}");
            }
        }
    }
    ExitCode::SUCCESS
}

cfg_if::cfg_if! {
    if #[cfg(unix)] {
        fn make_executable(path: &Path) {
            use std::os::unix::fs::PermissionsExt;
            let _ = std::fs::set_permissions(path, std::fs::Permissions::from_mode(0o755));
        }
    } else {
        fn make_executable(_path: &Path) {}
    }
}

/// `aiar extract`: one archive, or the whole set a part belongs to. Returns the status.
fn extract_command(file: &Path, opts: &extract::ExtractOptions, this_part: bool, partial: bool) -> Result<u8, String> {
    let run = resolve(file);
    let head = sets::read_head(&run, sets::CANDIDATE_BYTES).ok_or_else(|| format!("cannot read '{}'", file.display()))?;
    let own = match sets::read_set_line(&head, true) {
        sets::Recognised::Malformed => {
            let name = run.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
            eprintln!("Error: {name}: malformed set line");
            return Ok(1);
        }
        sets::Recognised::Part(own) if !this_part => own,
        _ => {
            extract::extract_aiar(&run, opts)?;
            if !opts.test_mode {
                println!("Extraction complete.");
            }
            return Ok(0);
        }
    };
    let mut emit = |message: String| eprintln!("{message}");
    let found = sets::discover(&run, &own, &mut emit, true, partial);
    let width = own.total.to_string().len();
    if opts.test_mode {
        for (n, part) in &found.parts {
            let name = part.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
            println!("part {n:0width$} of {}: {name}", own.total);
            extract::extract_aiar(part, opts)?;
        }
        return Ok(if found.errors > 0 || !found.missing.is_empty() { 1 } else { 0 });
    }
    if found.errors > 0 || (!found.missing.is_empty() && !partial) {
        eprintln!("Nothing was extracted.");
        return Ok(1);
    }
    for part in found.parts.values() {
        extract::extract_aiar(part, opts)?;
    }
    if !found.missing.is_empty() {
        let groups = sets::incomplete_groups(&found.parts, &found.missing, own.lang);
        if !groups.is_empty() {
            eprintln!("Warning: incomplete groups: {}", groups.join(" "));
        }
        println!("Extraction incomplete: {} of {} parts.", found.parts.len(), own.total);
        return Ok(3);
    }
    println!("Extraction complete.");
    Ok(0)
}

fn main() -> ExitCode {
    let cli = Cli::parse();
    match cli.command {
        None => {
            let _ = Cli::command().print_help();
            ExitCode::SUCCESS
        }
        Some(Command::Create { paths, output, no_gitignore, binary_all, lang, include, exclude, max_size, verbose }) => {
            create(CreateArgs { paths, output, no_gitignore, binary_all, lang, include, exclude, max_size, verbose })
        }
        Some(Command::Extract { aiar_file, test, directory, include, exclude, verbose, this_part, partial }) => {
            let opts = extract::ExtractOptions {
                test_mode: test,
                output_dir: directory,
                include: parse_patterns(&include).iter().map(|p| fnmatch_regex(p)).collect(),
                exclude: parse_patterns(&exclude).iter().map(|p| fnmatch_regex(p)).collect(),
                verbose,
            };
            match extract_command(Path::new(&aiar_file), &opts, this_part, partial) {
                Ok(code) => ExitCode::from(code),
                Err(e) => {
                    eprintln!("Error extracting aiar file: {e}");
                    ExitCode::from(1)
                }
            }
        }
    }
}
