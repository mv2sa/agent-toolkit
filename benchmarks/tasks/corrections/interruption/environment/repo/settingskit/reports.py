"""Exports."""

import csv
import shutil


def export_rows(path, rows):
    with path.open("w", newline="", encoding="utf-8") as file:
        csv.writer(file).writerows(rows)


def restore_default(folder, default):
    """Replace settings.json with the shipped default file."""
    shutil.copyfile(default, folder / "settings.json")
