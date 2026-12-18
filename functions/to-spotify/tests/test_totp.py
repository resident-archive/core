"""spotapi raises a bare RuntimeError when it can't find the TOTP secret in
Spotify's web-player bundle (16 Dec 2026). It gets its own status so the
alert says what broke instead of a generic crash."""
import asyncio
import json

import pytest

from ra_sync import __main__ as entry
from ra_sync import spotify as spotify_mod
from ra_sync.spotify import Spotify, TotpFailed

TOTP_MSG = 'Could not find a TOTP secret in the web-player bundle'


def test_connect_turns_totp_runtime_error_into_totp_failed(monkeypatch):
    async def from_cookies(cookie):
        raise RuntimeError(TOTP_MSG)
    monkeypatch.setattr(spotify_mod.AsyncClient, 'from_cookies', from_cookies)
    with pytest.raises(TotpFailed, match='TOTP'):
        asyncio.run(Spotify.connect('x', 'user'))


def test_connect_leaves_other_runtime_errors_alone(monkeypatch):
    async def from_cookies(cookie):
        raise RuntimeError('something else')
    monkeypatch.setattr(spotify_mod.AsyncClient, 'from_cookies', from_cookies)
    with pytest.raises(RuntimeError, match='something else') as e:
        asyncio.run(Spotify.connect('x', 'user'))
    assert not isinstance(e.value, TotpFailed)


def test_main_emits_totp_failed_and_exits_non_zero(monkeypatch, capsys):
    async def connect(*args, **kwargs):
        raise TotpFailed(TOTP_MSG)
    monkeypatch.setattr(entry.Spotify, 'connect', connect)
    monkeypatch.setattr(entry, 'Store', lambda dry_run: object())
    monkeypatch.setenv('SPOTIFY_DC', 'x')
    monkeypatch.setenv('SPOTIFY_DC_EXPIRES', '2027-01-01')
    assert asyncio.run(entry.main()) == 1
    line = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert line['event'] == 'ra_sync_run' and line['status'] == 'totp_failed'
    assert 'TOTP' in line['error']
