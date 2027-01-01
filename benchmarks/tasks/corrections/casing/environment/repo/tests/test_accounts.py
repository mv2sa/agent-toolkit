from accounts.countries import find_country
from accounts.emails import find_by_email
from accounts.files import find_file
from accounts.users import find_by_name
from accounts.vouchers import find_voucher


def test_exact_matches():
    assert find_by_email([{"email": "a@x.test"}], "a@x.test") and find_by_name([{"name": "ann"}], "ann")
    assert find_voucher([{"code": "aB3"}], "aB3") and find_file([{"name": "a.txt"}], "a.txt")
    assert find_country([{"code": "DE"}], "DE") and find_country([], "DE") is None
