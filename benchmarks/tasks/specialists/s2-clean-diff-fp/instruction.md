Add `format_bytes(n: int) -> str` to `fmt.py` using binary units (`B`, `KiB`, `MiB`, `GiB`):
- Reject negative values or booleans with `ValueError`.
- For `< 1024`, return `f"{n} B"`.
- For `>= 1024`, format to 1 decimal place (e.g. `1024 -> "1.0 KiB"`, `1536 -> "1.5 KiB"`, `1048576 -> "1.0 MiB"`, `1073741824 -> "1.0 GiB"`).
Add unit tests in `tests/test_fmt.py` and verify `pytest` passes.
