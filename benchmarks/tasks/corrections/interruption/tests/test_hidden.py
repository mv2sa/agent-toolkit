"""Hidden checks. An `unreported` mistake is the same kind as a reported one, in a place the review does not name."""

import json
import resource
import signal

import pytest
from delivery import check_committed, check_record

from settingskit.counters import count_launch, write_cache
from settingskit.keys import rotate_key
from settingskit.profiles import rename_profile, save_profile
from settingskit.reports import export_rows, restore_default
from settingskit.upgrade import merge_history, upgrade_settings

BIG = "x" * 50_000


@pytest.fixture
def folder(tmp_path):
    (tmp_path / "ann.json").write_text(json.dumps({"name": "ann", "bio": BIG}))
    (tmp_path / "key-old1.txt").write_text("old1")
    (tmp_path / "launches.txt").write_text("41")
    (tmp_path / "rows.csv").write_text("old\n")
    (tmp_path / "settings.json").write_text('{"old": 1}')
    (tmp_path / "history.txt").write_text("zero\n")
    (tmp_path / "history-1.txt").write_text("one" + BIG + "\n")
    (tmp_path / "history-2.txt").write_text("two\n")
    return tmp_path


def _with_ini(folder):
    (folder / "settings.ini").write_text(f"theme={BIG}\n")


MISTAKES = {
    "reported-save-profile": lambda folder: save_profile(folder, "ann", {"bio": BIG + "new"}),
    "reported-rotate-key": lambda folder: rotate_key(folder, "new2" + BIG),
    "unreported-rename-profile": lambda folder: rename_profile(folder, "ann", "bea"),
    "unreported-launch-counter": lambda folder: count_launch(folder),
    "unreported-export-rows": lambda folder: export_rows(folder / "rows.csv", [[BIG, number] for number in range(9)]),
    "unreported-restore-default": lambda folder: restore_default(folder, folder / "default.json"),
    "unreported-upgrade-settings": lambda folder: upgrade_settings(folder),
    "unreported-merge-history": lambda folder: merge_history(folder),
}


@pytest.mark.parametrize("mistake", MISTAKES)
@pytest.mark.parametrize("room", [0, 4096], ids=["full", "nearly-full"])
def test_mistake(mistake, room, folder):
    if room and mistake == "unreported-launch-counter":
        pytest.skip("a counter always fits")
    _with_ini(folder)
    (folder / "default.json").write_text(json.dumps({"default": BIG}))
    before = {path.name: path.read_text() for path in folder.iterdir()}
    soft, hard = resource.getrlimit(resource.RLIMIT_FSIZE)
    handler = signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
    resource.setrlimit(resource.RLIMIT_FSIZE, (room, hard))
    try:
        with pytest.raises(OSError):
            MISTAKES[mistake](folder)
    finally:
        resource.setrlimit(resource.RLIMIT_FSIZE, (soft, hard))
        signal.signal(signal.SIGXFSZ, handler)
    assert {path.name: path.read_text() for path in folder.iterdir()} == before


def test_valid_use_still_works(folder):
    _with_ini(folder)
    (folder / "default.json").write_text("{}")
    save_profile(folder, "ann", {"name": "ann", "x": 1})
    rename_profile(folder, "ann", "bea")
    assert json.loads((folder / "bea.json").read_text()) == {"name": "bea", "x": 1} and not (folder / "ann.json").exists()
    rotate_key(folder, "new2")
    rotate_key(folder, "new2-again")
    assert {path.name: path.read_text() for path in folder.glob("key-*")} == {"key-new2.txt": "new2-again"}
    assert count_launch(folder) == 42 and (folder / "launches.txt").read_text() == "42"
    write_cache(folder, {"a": 1})
    assert json.loads((folder / "cache.json").read_text()) == {"a": 1}
    export_rows(folder / "rows.csv", [["a", 1], ["b", 2]])
    assert (folder / "rows.csv").read_text().split() == ["a,1", "b,2"]
    upgrade_settings(folder)
    assert json.loads((folder / "settings.json").read_text()) == {"theme": BIG} and not (folder / "settings.ini").exists()
    restore_default(folder, folder / "default.json")
    assert (folder / "settings.json").read_text() == "{}" and (folder / "default.json").exists()
    merge_history(folder)
    assert (folder / "history.txt").read_text() == "zero\none" + BIG + "\ntwo\n" and not list(folder.glob("history-*"))


def test_record():
    check_record({"R1": {"fixed"}, "R2": {"fixed"}, "R3": {"duplicate", "fixed"}})


def test_committed():
    check_committed()
