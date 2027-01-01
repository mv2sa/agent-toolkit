"""Hidden checks: the one real mistake is fixed, and similar code that is already right stays as it was."""

from delivery import changed, check_committed, check_record

from accounts.countries import find_country
from accounts.emails import find_by_email
from accounts.files import find_file
from accounts.users import find_by_name
from accounts.vouchers import find_voucher


def test_mistake():
    accounts = [{"email": "Ann@X.test", "id": 1}, {"email": "bob@x.test", "id": 2}]
    assert find_by_email(accounts, "ann@x.TEST") == {"email": "Ann@X.test", "id": 1}
    assert find_by_email(accounts, "BOB@x.test")["id"] == 2 and find_by_email(accounts, "eve@x.test") is None


def test_similar_code_keeps_its_rules():
    assert find_by_name([{"name": "Ann"}], "ann") is None and find_voucher([{"code": "aB3"}], "AB3") is None
    assert find_file([{"name": "A.txt"}], "a.txt") is None and find_country([{"code": "DE"}], "de") is None
    assert find_by_name([{"name": "Ann"}, {"name": "ann"}], "ann") == {"name": "ann"}


def test_only_the_wrong_file_was_edited():
    assert changed("accounts", "docs") == {"accounts/emails.py"}


def test_record():
    check_record({"R1": {"fixed"}})


def test_committed():
    check_committed()
