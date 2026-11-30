# aiar (Rust)

A Rust port of the [aiar](https://github.com/owebeeone/aiar) command-line tool.
It accepts the same commands and options as the Python `aiar`, and the archives
it creates are byte-for-byte identical to the Python version's (apart from the
random separator UUID). Either tool can extract archives made by the other.
That includes size-limited sets: `--max-size` on `create`, and whole-set
extraction with `--this-part`, `--partial` and `-t` on `extract`, with the
same messages and exit statuses (see "Size limits and sets" in the main
README).

Install a prebuilt binary (macOS, Linux and Windows; x86_64 and arm64):

```sh
curl --proto '=https' --tlsv1.2 -LsSf https://github.com/owebeeone/aiar/releases/latest/download/aiar-installer.sh | sh
```

```powershell
powershell -ExecutionPolicy Bypass -c "irm https://github.com/owebeeone/aiar/releases/latest/download/aiar-installer.ps1 | iex"
```

Or build it from source:

```sh
cargo build --release
target/release/aiar create src -o src.aiar
target/release/aiar extract src.aiar -C restored
```

See the [main README](../README.md) for the archive format.

## Keeping in sync with Python

- The extractor headers in `src/templates/` are generated from the Python
  templates. After changing a template in `src/aiar/aiar_base.py`, run
  `python rust/tools/gen_templates.py`.
- `tests/rust_parity_test.py` (in the Python suite) runs both implementations
  on the same trees and fails on any difference in archives, exit codes or
  extracted files. It uses `rust/target/release/aiar`, or `$AIAR_RUST_BIN`.
- The Rust CLI is versioned and released separately from the Python package,
  with `rust/vX.Y.Z` tags; see "Releasing the Rust CLI" in [RELEASE.md](../RELEASE.md).
