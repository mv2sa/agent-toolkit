"""The signing key."""


def rotate_key(folder, new_key):
    """Replace every key-*.txt with one new key file."""
    for old in folder.glob("key-*.txt"):
        old.unlink()
    (folder / f"key-{new_key[:4]}.txt").write_text(new_key, encoding="utf-8")
