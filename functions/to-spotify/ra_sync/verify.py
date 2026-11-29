"""Repair past matches, one playlist at a time.

Each RA track whose match is in the playlist is checked with the strict
matcher. If the match isn't the exact version, the exact version is searched for:
  - found, not in any playlist yet -> replace in place (same position)
  - found, already in a playlist   -> remove the wrong one (it's a duplicate)
  - not found, current is the same song in another version (remix, part,
    edition) -> keep it, flagged other_version: better than nothing
  - not found, current is another artist or song -> remove it
Checked tracks get `verified`, so a run can stop anywhere and the next one
carries on; the `verify` cursor holds the playlist being worked on.
"""
import json
import time
from collections import Counter

from . import matching
from .spotify import PLAYLIST_MAX
from .sync import find

VERIFIED = 1  # bump to re-check everything after a matcher change


class Verify:
    def __init__(self, store, spotify, exec_seconds, clock=time.monotonic):
        self.store = store
        self.spotify = spotify
        self.exec_seconds = exec_seconds
        self.clock = clock
        self.stats = Counter()

    async def run(self, only_playlist=None):
        begin = self.clock()
        playlists = [p for _, _, p in self.store.all_playlists()]
        if only_playlist:
            playlists = [only_playlist]
        else:
            cursor = self.store.get_verify_cursor()
            if cursor in playlists:
                playlists = playlists[playlists.index(cursor):]
        for playlist_id in playlists:
            self.store.set_verify_cursor(playlist_id)
            done = await self.playlist(playlist_id, lambda: self.clock() - begin > self.exec_seconds)
            if not done:
                return {'playlist': playlist_id, 'finished': False, **self.stats}
            self.stats['playlists_done'] += 1
        return {'playlist': None, 'finished': True, **self.stats}

    async def playlist(self, playlist_id, out_of_time):
        """Check every unverified match in the playlist. False if time ran out."""
        entries = await self.spotify.entries(playlist_id)
        rows = self.store.matched_in_playlist(playlist_id)
        size = len(entries)
        for i, (uid, current) in enumerate(entries):
            if out_of_time():
                return False
            row = rows.get(current.uri) if current else None
            if row is None:
                self.stats['no_ra_row'] += 1
                continue
            if int(row.get('verified', 0)) >= VERIFIED:
                continue
            next_uid = entries[i + 1][0] if i + 1 < len(entries) else None
            size += await self.check(playlist_id, uid, next_uid, current, row, size)
        return True

    async def check(self, playlist_id, uid, next_uid, current, row, size):
        """Returns the change in playlist size (-1 when a track is removed)."""
        parsed = matching.split_artist_title(row['name'])
        if parsed and matching.is_same_track(*parsed, current):
            self.stats['ok'] += 1
            self.store.mark_track(row, verified=VERIFIED)
            return 0
        hit = await find(self.spotify, *parsed, self.stats) if parsed else None

        if hit and self.store.playlist_of(hit.uri):
            self.stats['removed_duplicate'] += 1
            await self.spotify.remove(playlist_id, uid)
            self.store.unindex_duplicate(current.uri, playlist_id)
            self.store.clear_match(row, verified=VERIFIED, duplicate=True)
            self.log('remove', row, current, hit, playlist_id)
            return -1

        if hit:
            self.stats['replaced'] += 1
            self.store.index_duplicate(hit.uri, playlist_id)  # first: a crash can't add it twice
            if size < PLAYLIST_MAX:
                await self.spotify.add_before(playlist_id, hit.uri, uid)
                await self.spotify.remove(playlist_id, uid)
            else:  # full: make room first, then insert where the wrong one was
                await self.spotify.remove(playlist_id, uid)
                if next_uid:
                    await self.spotify.add_before(playlist_id, hit.uri, next_uid)
                else:
                    await self.spotify.add_bottom(playlist_id, hit.uri)
            self.store.unindex_duplicate(current.uri, playlist_id)
            self.store.mark_track(row, spotify_track=hit.uri, verified=VERIFIED)
            self.log('replace', row, current, hit, playlist_id)
            return 0

        if parsed and matching.is_same_song(*parsed, current):
            self.stats['kept_other_version'] += 1
            self.store.mark_track(row, verified=VERIFIED, other_version=True)
            self.log('keep', row, current, None, playlist_id)
            return 0

        self.stats['removed_not_found'] += 1
        await self.spotify.remove(playlist_id, uid)
        self.store.unindex_duplicate(current.uri, playlist_id)
        self.store.clear_match(row, verified=VERIFIED, verify_removed=True)
        self.log('remove', row, current, None, playlist_id)
        return -1

    def log(self, action, row, old, new, playlist_id):
        print(json.dumps({
            'event': 'ra_verify', 'action': action, 'playlist': playlist_id, 'ra_id': int(row['id']),
            'ra': row['name'], 'old': '%s - %s' % (', '.join(old.artists), old.name), 'old_uri': old.uri,
            'new': '%s - %s' % (', '.join(new.artists), new.name) if new else None,
            'new_uri': new.uri if new else None}, ensure_ascii=False), flush=True)
