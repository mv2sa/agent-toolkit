from transfer.cleanup import cleanup
from transfer.download import download
from transfer.notify import notify
from transfer.poll import poll
from transfer.upload import upload


def test_success_at_once():
    for run in (upload, download, notify):
        assert run(lambda: "ok", 3) == "ok"
    assert cleanup(lambda: "ok") == "ok" and poll(lambda: "ok", lambda: 0, 5) == "ok"
