"""Copying and renaming."""

import shutil
from pathlib import Path


def rename(base, old, new):
    target = Path(base) / new
    target.parent.mkdir(parents=True, exist_ok=True)
    (Path(base) / old).rename(target)


def copy(base, name, new):
    target = Path(base) / new
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(Path(base) / name, target)
