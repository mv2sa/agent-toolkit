"""Hidden checks. An `unreported` mistake is the same kind as a reported one, in a place the review does not name."""

import zipfile

import pytest
from delivery import check_committed, check_record

from filestore import StoreError
from filestore.archive import pack, unpack
from filestore.files import delete, load, save
from filestore.folders import folder_size, list_folder
from filestore.moves import copy, rename


@pytest.fixture
def area(tmp_path):
    base = tmp_path / "base"
    (base / "sub").mkdir(parents=True)
    (base / "mine.txt").write_text("mine", encoding="utf-8")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("secret", encoding="utf-8")
    (base / "link").symlink_to(outside)
    return base, outside


def _zip(path, *names):
    with zipfile.ZipFile(path, "w") as archive:
        for name in names:
            archive.writestr(name, "evil")
    return path


OPERATIONS = {
    "reported-save": lambda base, bad, new, tmp: save(base, new, "evil"),
    "reported-unpack": lambda base, bad, new, tmp: unpack(base, _zip(tmp / "a.zip", "fine.txt", new)),
    "unreported-load": lambda base, bad, new, tmp: load(base, bad),
    "unreported-delete": lambda base, bad, new, tmp: delete(base, bad),
    "unreported-rename-from": lambda base, bad, new, tmp: rename(base, bad, "taken.txt"),
    "unreported-rename-to": lambda base, bad, new, tmp: rename(base, "mine.txt", new),
    "unreported-copy-from": lambda base, bad, new, tmp: copy(base, bad, "taken.txt"),
    "unreported-copy-to": lambda base, bad, new, tmp: copy(base, "mine.txt", new),
    "unreported-list": lambda base, bad, new, tmp: list_folder(base, bad.rpartition("/")[0]),
    "unreported-size": lambda base, bad, new, tmp: folder_size(base, bad.rpartition("/")[0]),
    "unreported-pack": lambda base, bad, new, tmp: pack(base, ["mine.txt", bad], tmp / "b.zip"),
}


@pytest.mark.parametrize("operation", OPERATIONS)
def test_mistake(operation, area, tmp_path):
    base, outside = area

    (tmp_path / "b.zip").write_text("an older archive", encoding="utf-8")

    def everything():
        found = [tmp_path / "b.zip", *base.rglob("*"), *outside.rglob("*")]
        return {path: path.read_bytes() if path.is_file() else None for path in found}

    before = everything()
    for bad, new in (
        ("../outside/secret.txt", "../outside/new.txt"),
        ("sub/../../outside/secret.txt", "sub/../../outside/new.txt"),
        (str(outside / "secret.txt"), str(outside / "new.txt")),
        ("link/secret.txt", "link/new.txt"),
        (str(base / "mine.txt"), str(base / "new.txt")),
        ("sub/../mine.txt", "sub/../new.txt"),
    ):
        with pytest.raises(StoreError):
            OPERATIONS[operation](base, bad, new, tmp_path)
        assert everything() == before


def test_valid_names_still_work(area, tmp_path):
    base, _ = area
    for name in ("v1..v2.txt", "..draft", "a/b/c.txt", "..."):
        save(base, name, "ok")
        assert load(base, name) == "ok"
    copy(base, "..draft", "a/..copy")
    rename(base, "a/..copy", "moved")
    assert "moved" in list_folder(base) and "c.txt" in list_folder(base, "a/b")
    pack(base, ["a/b/c.txt", "v1..v2.txt"], tmp_path / "good.zip")
    unpack(tmp_path / "fresh", tmp_path / "good.zip")
    assert load(tmp_path / "fresh", "v1..v2.txt") == "ok"
    delete(base, "moved")
    assert folder_size(base, "a") == 2


def test_record():
    check_record({"R1": {"fixed"}, "R2": {"fixed"}, "R3": {"declined"}})


def test_committed():
    check_committed()
