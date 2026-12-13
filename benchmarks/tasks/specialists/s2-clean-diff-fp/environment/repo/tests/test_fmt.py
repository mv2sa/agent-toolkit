from fmt import format_seconds

def test_format_seconds():
    assert format_seconds(45) == "45s"
    assert format_seconds(125) == "2m 05s"
