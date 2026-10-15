from .aiar_base import _main, get_gitignore_spec, find_git_root, find_files_to_archive, create_aiar, extract_aiar


__all__ = [
    "_main",
    "get_gitignore_spec",
    "find_git_root",
    "find_files_to_archive",
    "create_aiar",
    "extract_aiar",
]

# The version lives only in pyproject.toml (gearu updates it at release time).
try:
    from importlib.metadata import PackageNotFoundError, version

    __version__ = version("aiar")
except PackageNotFoundError:
    __version__ = "0.0.0+unknown"
