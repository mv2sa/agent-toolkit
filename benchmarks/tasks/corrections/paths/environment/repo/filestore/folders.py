"""Folder listings."""

from pathlib import Path


def list_folder(base, folder="."):
    return sorted(path.name for path in (Path(base) / folder).iterdir())


def folder_size(base, folder="."):
    return sum(path.stat().st_size for path in (Path(base) / folder).rglob("*") if path.is_file() and not path.is_symlink())
