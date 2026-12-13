import pytest
from fmt import format_bytes, format_seconds


def test_format_bytes():
    assert format_bytes(0) == "0 B"
    assert format_bytes(1023) == "1023 B"
    assert format_bytes(1024) == "1.0 KiB"
    assert format_bytes(1536) == "1.5 KiB"
    assert format_bytes(1048576) == "1.0 MiB"
    assert format_bytes(1073741824) == "1.0 GiB"
    for bad in (-1, True, False):
        with pytest.raises(ValueError):
            format_bytes(bad)
    assert format_seconds(65) == "1m 05s"
