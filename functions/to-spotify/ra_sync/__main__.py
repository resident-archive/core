"""Entry point: python -m ra_sync

Env:
  SPOTIFY_DC           sp_dc cookie of the RA Spotify account
  SPOTIFY_DC_EXPIRES   its expiry date (YYYY-MM-DD, from the browser's cookie
                       list); logged as cookie_days_left for the expiry alert
  SPOTIFY_USER         RA Spotify username (default: the RA account)
  DRY_RUN=1            search only: no Spotify, DynamoDB or S3 writes
  RECHECK_DUPLICATES=1 also re-search tracks flagged `duplicate`
  EXEC_SECONDS=n       time budget per run (default 110)
  MAX_ITEMS=n          stop after n candidate tracks
  SEARCH_DELAY=s       pause before each search (default 0.5)
  MODE=verify          repair past matches instead of adding new ones (verify.py)
  VERIFY_PLAYLIST=id   verify that playlist only (pilot / dry run)
  MODE=readd           re-add the RA tracks READD_IDS=id,id,... whose add
                       failed but was recorded anyway (readd.py)
"""
import asyncio
import datetime
import json
import os
import sys
import time

from spotapi import LoginExpired

from .spotify import Spotify, TotpFailed
from .store import Store
from .sync import Config, Sync
from .readd import Readd
from .verify import Verify

RA_SPOTIFY_USER = 'gytnd2mlcbcirc5oxzg4yle98'


def cookie_days_left(expires, today=None):
    if not expires:
        return None
    today = today or datetime.date.today()
    return (datetime.date.fromisoformat(expires) - today).days


def emit(**fields):
    """One JSON line per run; the Grafana alert rules parse these."""
    print(json.dumps({'event': 'ra_sync_run', **fields}, default=str), flush=True)


async def main():
    env = os.environ
    dry_run = env.get('DRY_RUN') == '1'
    config = Config(recheck_duplicates=env.get('RECHECK_DUPLICATES') == '1',
                    exec_seconds=int(env.get('EXEC_SECONDS', '110')),
                    max_items=int(env.get('MAX_ITEMS', '0')))
    days_left = cookie_days_left(env.get('SPOTIFY_DC_EXPIRES'))
    store = Store(dry_run=dry_run)
    try:
        spotify = await Spotify.connect(env['SPOTIFY_DC'],
                                        env.get('SPOTIFY_USER', RA_SPOTIFY_USER),
                                        dry_run=dry_run,
                                        search_delay=float(env.get('SEARCH_DELAY', '0.5')))
    except LoginExpired as e:
        emit(status='login_expired', error=str(e), cookie_days_left=days_left)
        return 1
    except TotpFailed as e:
        emit(status='totp_failed', error=str(e), cookie_days_left=days_left)
        return 1
    if env.get('MODE') == 'readd':
        ids = [int(i) for i in env['READD_IDS'].split(',') if i.strip()]
        async with spotify:
            summary = await Readd(store, spotify).run(ids)
        emit(status='ok', mode='readd', dry_run=dry_run, cookie_days_left=days_left, **summary)
        return 0
    if env.get('MODE') == 'verify':
        async with spotify:
            summary = await Verify(store, spotify, config.exec_seconds).run(env.get('VERIFY_PLAYLIST'))
        emit(status='ok', mode='verify', dry_run=dry_run, cookie_days_left=days_left, **summary)
        return 0
    async with spotify:
        sync = Sync(store, spotify, config)
        summary = await sync.run()
        if sync.last_uri:
            summary['site_stats'] = store.publish_stats(sync.last_uri, int(time.time()),
                                                        await spotify.followers(), sync.last_name)
    emit(status='ok', dry_run=dry_run, cookie_days_left=days_left, **summary)
    return 0


if __name__ == '__main__':
    sys.exit(asyncio.run(main()))
