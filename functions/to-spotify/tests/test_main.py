import datetime

from ra_sync.__main__ import cookie_days_left


def test_cookie_days_left():
    today = datetime.date(2026, 11, 29)
    assert cookie_days_left('2027-05-28', today) == 180
    assert cookie_days_left('2026-11-28', today) == -1
    assert cookie_days_left(None, today) is None


def test_mode_readd_runs_readd_on_the_given_ids(monkeypatch, capsys):
    import asyncio
    import json

    from ra_sync import __main__ as entry
    seen = {}

    class FakeSpotify:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            pass

    class FakeReadd:
        def __init__(self, store, spotify):
            pass

        async def run(self, ids):
            seen['ids'] = ids
            return {'readded': len(ids)}

    async def connect(*args, **kwargs):
        return FakeSpotify()
    monkeypatch.setattr(entry.Spotify, 'connect', connect)
    monkeypatch.setattr(entry, 'Store', lambda dry_run: object())
    monkeypatch.setattr(entry, 'Readd', FakeReadd)
    monkeypatch.setenv('SPOTIFY_DC', 'x')
    monkeypatch.setenv('MODE', 'readd')
    monkeypatch.setenv('READD_IDS', '1868, 2684,98735')
    assert asyncio.run(entry.main()) == 0
    assert seen['ids'] == [1868, 2684, 98735]
    line = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert line['status'] == 'ok' and line['mode'] == 'readd' and line['readded'] == 3
