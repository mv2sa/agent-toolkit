from filestore.archive import pack, unpack
from filestore.files import delete, load, save
from filestore.folders import folder_size, list_folder
from filestore.moves import copy, rename


def test_everyday_use(tmp_path):
    base = tmp_path / "base"
    save(base, "notes/today.txt", "hi")
    assert load(base, "notes/today.txt") == "hi"
    copy(base, "notes/today.txt", "copy.txt")
    rename(base, "copy.txt", "archive/old.txt")
    assert list_folder(base) == ["archive", "notes"]
    assert folder_size(base) == 4
    pack(base, ["archive/old.txt"], tmp_path / "a.zip")
    unpack(tmp_path / "other", tmp_path / "a.zip")
    assert load(tmp_path / "other", "archive/old.txt") == "hi"
    delete(base, "archive/old.txt")
    assert list_folder(base, "archive") == []
