# Release Process

<!-- gearu:release:start -->
## Gearu Release Process

Gearu prepares and verifies the repository, creates an immutable tag, and can
create the GitHub Release that starts this repository's publication workflow.
It does not publish directly to package registries.

Full documentation: <https://owebeeone.github.io/gearu/>

### Install

Install the released tool with:

```sh
uv tool install gearu
```

Upgrade an existing installation with:

```sh
uv tool upgrade gearu
```

To test the unreleased `main` branch, install it directly from its repository:

```sh
uv tool install git+https://github.com/owebeeone/gearu.git
```

Verify the installation with `gearu --version`.

### Preconditions

- Read `gearu.toml` and this repository's release workflow.
- Choose an explicit release version or an explicit major, minor, or patch bump.
  Gearu does not infer release intent from commits.
- Use a clean checkout on the branch configured by `project.branch`.
- Synchronize configured release and source branches with their remote.
- Release required cross-repository dependencies first.
- Install and authenticate `gh` before requesting GitHub Release creation.

### Plan

Always inspect the read-only plan first:

```sh
gearu plan VERSION
```

Or ask Gearu to select the next version:

```sh
gearu plan --bump patch
gearu plan --bump minor
gearu plan --bump major
```

Gearu compares configured package versions with valid local and remote release
tags, then bumps the highest version. It reads remote tags directly and does not
fetch or create local tags while planning.

For a release candidate, use a numbered version such as `1.2.3-rc.1`.

Override a configured dependency tag only when the release intentionally uses a
different version:

```sh
gearu plan VERSION --dependency-tag DEPENDENCY=TAG
```

### Prepare the Local Release

After reviewing the plan:

```sh
gearu release VERSION
```

The release command can select the version itself:

```sh
gearu release --bump minor
```

This recalculates the next version at release time. To lock the version reviewed
in a prior bump plan, pass that plan's reported `VERSION` explicitly.

Gearu builds and tests in a temporary worktree. Only a successful candidate is
applied to the local release branch and tagged. This step does not change a
remote repository.

### Push and Create the GitHub Release

Push the exact release commit and tag atomically:

```sh
gearu release VERSION --push
```

Create the GitHub Release after that push:

```sh
gearu release VERSION --push --github-release
```

The final command starts workflows listening for `release.published`, including
package publication and documentation deployment where configured.

### Recovery

- If candidate checks fail, fix the problem and rerun; the normal checkout is
  left unchanged.
- If local preparation succeeds, rerun the same version with `--push`.
- If the push succeeds but GitHub Release creation fails, rerun with
  `--push --github-release`.
- If released contents must change, use a new patch or release-candidate version.
  Never move or replace the existing tag.
- If only a publication workflow fails, repair and rerun that workflow for the
  same GitHub Release.
<!-- gearu:release:end -->

## This repository: two independent release lines

| Line | Version lives in | Tag | Released by | Publishes |
|---|---|---|---|---|
| Python package | `pyproject.toml` | `vX.Y.Z` | gearu (this file's guide above) | PyPI, via `.github/workflows/publish.yml` |
| Rust CLI | `rust/Cargo.toml` | `rust/vX.Y.Z` | gearu with `--config rust/gearu.toml` (or the manual steps below) | binaries + `aiar-installer.sh`/`.ps1` on the GitHub Release, via `.github/workflows/rust-release.yml` |

Each release line has its own gearu configuration: `gearu.toml` (Python, `v`
prefix) and `rust/gearu.toml` (Rust, `rust/v` prefix). Each only considers tags
with its own prefix, and each GitHub workflow skips the other line's releases.

### Releasing the Rust CLI

With a gearu that supports `--config` (owebeeone/gearu#1, newer than 0.1.1):

```sh
gearu plan --config rust/gearu.toml --bump patch
gearu release --config rust/gearu.toml --bump patch --push --github-release
```

For the first release, use the explicit version already in `rust/Cargo.toml`:
`gearu release --config rust/gearu.toml 0.1.0 --push --github-release`.

Without `--config` support, do the same steps by hand from a clean `main` that
matches `origin/main`:

```sh
# 1. Set the new version in rust/Cargo.toml, then refresh only aiar's lock entry
cargo update --workspace --manifest-path rust/Cargo.toml

# 2. Verify: Rust tests, release build, and the Python suite (its parity tests
#    compare the Rust and Python CLIs byte for byte)
cargo test --locked --manifest-path rust/Cargo.toml
cargo build --release --locked --manifest-path rust/Cargo.toml
python -m pytest -q
dist plan --tag=rust/vX.Y.Z

# 3. Commit, tag, push, and publish the GitHub Release (this starts rust-release.yml)
git commit -am "Release aiar Rust CLI X.Y.Z"
git tag rust/vX.Y.Z
git push --atomic origin main rust/vX.Y.Z
gh release create rust/vX.Y.Z --verify-tag --title "aiar (Rust) X.Y.Z" --notes "aiar Rust CLI X.Y.Z"
```

`rust-release.yml` builds macOS (arm64, x86_64), Linux (arm64, x86_64) and Windows
x86_64 binaries with cargo-dist, uploads them with `aiar-installer.sh`,
`aiar-installer.ps1` and checksums to the release, and marks it as the latest
GitHub Release so the installer URLs below always serve the newest Rust build
(`publish.yml` restores this after each Python release):

```sh
curl --proto '=https' --tlsv1.2 -LsSf https://github.com/owebeeone/aiar/releases/latest/download/aiar-installer.sh | sh
powershell -ExecutionPolicy Bypass -c "irm https://github.com/owebeeone/aiar/releases/latest/download/aiar-installer.ps1 | iex"
```

If the workflow fails, fix it and rerun it for the same tag with
`gh workflow run rust-release.yml -f tag=rust/vX.Y.Z`. Never move a published tag.
