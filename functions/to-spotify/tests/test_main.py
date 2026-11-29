import datetime

from ra_sync.__main__ import cookie_days_left


def test_cookie_days_left():
    today = datetime.date(2026, 11, 29)
    assert cookie_days_left('2027-05-28', today) == 180
    assert cookie_days_left('2026-11-28', today) == -1
    assert cookie_days_left(None, today) is None
