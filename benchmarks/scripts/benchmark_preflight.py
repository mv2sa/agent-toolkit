"""Storage checks shared by offline setup and live benchmark drivers."""

from pathlib import Path
import shutil
import tempfile


def check_scratch(path: str | Path = "/var/tmp", *, required_mib: int = 1024) -> Path:
    """Probe an existing scratch parent. The caller must choose persistent storage."""
    if type(required_mib) is not int or required_mib <= 0:
        raise ValueError("scratch: required MiB must be a positive integer")
    parent = Path(path)
    try:
        free_mib = shutil.disk_usage(parent).free // (1024 * 1024)
    except OSError:
        raise RuntimeError("scratch: cannot determine free space") from None
    if free_mib < required_mib:
        raise RuntimeError(f"scratch: {free_mib} MiB free, need {required_mib} MiB")
    try:
        # A real write also checks directory traversal, creation and cleanup.
        with tempfile.TemporaryDirectory(dir=parent) as probe:
            (Path(probe) / "probe").write_bytes(b"ok")
    except OSError:
        raise RuntimeError("scratch: directory is not writable or cleanup failed") from None
    return parent
