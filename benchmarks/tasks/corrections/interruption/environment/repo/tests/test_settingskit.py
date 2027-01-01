import json

from settingskit.counters import count_launch, write_cache
from settingskit.keys import rotate_key
from settingskit.profiles import rename_profile, save_profile
from settingskit.reports import export_rows, restore_default
from settingskit.upgrade import merge_history, upgrade_settings


def test_everyday_use(tmp_path):
    save_profile(tmp_path, "ann", {"name": "ann", "theme": "dark"})
    rename_profile(tmp_path, "ann", "bea")
    assert json.loads((tmp_path / "bea.json").read_text()) == {"name": "bea", "theme": "dark"}
    rotate_key(tmp_path, "abcd1")
    rotate_key(tmp_path, "efgh2")
    assert [path.name for path in tmp_path.glob("key-*")] == ["key-efgh.txt"]
    assert [count_launch(tmp_path), count_launch(tmp_path)] == [1, 2]
    write_cache(tmp_path, {"a": 1})
    export_rows(tmp_path / "rows.csv", [["a", 1]])
    assert (tmp_path / "rows.csv").read_text() in ("a,1\n", "a,1\r\n")
    (tmp_path / "settings.ini").write_text("theme=dark\n")
    upgrade_settings(tmp_path)
    assert json.loads((tmp_path / "settings.json").read_text()) == {"theme": "dark"}
    (tmp_path / "default.json").write_text("{}")
    restore_default(tmp_path, tmp_path / "default.json")
    assert (tmp_path / "settings.json").read_text() == "{}"
    (tmp_path / "history-1.txt").write_text("one\n")
    (tmp_path / "history-2.txt").write_text("two\n")
    merge_history(tmp_path)
    assert (tmp_path / "history.txt").read_text() == "one\ntwo\n"
