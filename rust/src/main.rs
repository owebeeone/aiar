//! aiar (AI Archive) command-line tool, Rust port.
//!
//! Generates archives that are byte-for-byte identical to the Python `aiar`
//! (apart from the random separator UUID), and extracts any aiar archive.

mod archive;
mod collect;
mod extract;
mod paths;

use std::collections::BTreeMap;
use std::fs;
use std::io::{self, Write};
use std::path::{Path, PathBuf};
use std::process::ExitCode;

use clap::error::ErrorKind;
use clap::{CommandFactory, Parser, Subcommand};

use archive::Lang;
use collect::{find_files_to_archive, GitIgnoreMatcher};
use paths::{
    common_path, fnmatch_regex, glob_paths, is_within, matches_patterns, parse_patterns,
    posix_relative, python_path_cmp, python_path_eq, resolve, resolve_nonstrict,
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
        /// Print filenames as they are added to the archive.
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
    verbose: bool,
}

fn has_magic(p: &str) -> bool {
    p.contains(['*', '?', '['])
}

fn create(args: CreateArgs) -> ExitCode {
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

    // Never archive the output file itself
    if let Some(out) = &args.output {
        unique.remove(&PathKey(resolve_nonstrict(Path::new(out))));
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

    let mut buf = Vec::new();
    if let Err(e) = archive::write_archive(&mut buf, &files, &base_dir, lang, args.binary_all, args.verbose) {
        eprintln!("Error: {e}");
        return ExitCode::from(1);
    }

    match &args.output {
        Some(out) => {
            if let Err(e) = fs::write(out, &buf) {
                eprintln!("Error: cannot write '{out}': {e}");
                return ExitCode::from(1);
            }
            println!("aiar script created at '{out}'");
            make_executable(Path::new(out));
        }
        None => {
            let mut stdout = io::stdout().lock();
            if stdout.write_all(&buf).and_then(|_| stdout.flush()).is_err() {
                return ExitCode::from(1);
            }
        }
    }
    ExitCode::SUCCESS
}

#[cfg(unix)]
fn make_executable(path: &Path) {
    use std::os::unix::fs::PermissionsExt;
    let _ = fs::set_permissions(path, fs::Permissions::from_mode(0o755));
}

#[cfg(not(unix))]
fn make_executable(_path: &Path) {}

/// Orders and compares paths like Python's `Path` (component-wise; case-insensitive on Windows).
struct PathKey(PathBuf);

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

fn main() -> ExitCode {
    let cli = Cli::parse();
    match cli.command {
        None => {
            let _ = Cli::command().print_help();
            ExitCode::SUCCESS
        }
        Some(Command::Create { paths, output, no_gitignore, binary_all, lang, include, exclude, verbose }) => {
            create(CreateArgs { paths, output, no_gitignore, binary_all, lang, include, exclude, verbose })
        }
        Some(Command::Extract { aiar_file, test, directory, include, exclude, verbose }) => {
            let opts = extract::ExtractOptions {
                test_mode: test,
                output_dir: directory,
                include: parse_patterns(&include).iter().map(|p| fnmatch_regex(p)).collect(),
                exclude: parse_patterns(&exclude).iter().map(|p| fnmatch_regex(p)).collect(),
                verbose,
            };
            match extract::extract_aiar(Path::new(&aiar_file), &opts) {
                Ok(_) => {
                    if !test {
                        println!("Extraction complete.");
                    }
                    ExitCode::SUCCESS
                }
                Err(e) => {
                    eprintln!("Error extracting aiar file: {e}");
                    ExitCode::from(1)
                }
            }
        }
    }
}
