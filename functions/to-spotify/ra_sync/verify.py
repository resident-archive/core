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

The web-player API can't edit a playlist at position 10,000 or later
(EDITABLE_POSITIONS): inserts and moves there fail with 'Failed to apply
mutation to playlist' and removals report success but do nothing (tested on
RA: 2009 on 30 Nov 2026). Wrong matches that far down are flagged
`unreachable` and left alone. Edits are paced, capped per run, and a rejected
one stops the run cleanly; a replacement whose insert was rejected after the
wrong track was removed is recorded as `pending_before` and inserted by the
next run (heal_missing).
"""
import asyncio
import json
import time
from collections import Counter

from . import matching
from .spotify import PLAYLIST_MAX, SearchFailed
from .sync import find

VERIFIED = 1  # bump to re-check everything after a matcher change
MAX_EDITS = 200
EDIT_DELAY = 1.0
EDITABLE_POSITIONS = 10000


class EditRejected(Exception):
    pass


class OutOfEdits(Exception):
    pass


class Verify:
    def __init__(self, store, spotify, exec_seconds, clock=time.monotonic,
                 max_edits=MAX_EDITS, edit_delay=EDIT_DELAY, sleep=asyncio.sleep):
        self.store = store
        self.spotify = spotify
        self.exec_seconds = exec_seconds
        self.clock = clock
        self.max_edits = max_edits
        self.edit_delay = edit_delay
        self.sleep = sleep
        self.edits = 0
        self.stats = Counter()

    async def edit(self, action, *args):
        """One paced playlist edit; EditRejected if Spotify refuses it."""
        self.edits += 1
        self.stats['edits'] += 1
        if self.edit_delay:
            await self.sleep(self.edit_delay)
        try:
            await action(*args)
        except Exception as e:
            self.stats['edit_rejected'] += 1
            raise EditRejected(str(e)[:300]) from e

    def need_edits(self, n):
        if self.edits + n > self.max_edits:
            raise OutOfEdits()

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
            try:
                done = await self.playlist(playlist_id, lambda: self.clock() - begin > self.exec_seconds)
            except OutOfEdits:
                return {'playlist': playlist_id, 'finished': False, 'stopped': 'edit_budget', **self.stats}
            except EditRejected as e:
                return {'playlist': playlist_id, 'finished': False, 'stopped': 'edit_rejected',
                        'error': str(e), **self.stats}
            except SearchFailed as e:
                return {'playlist': playlist_id, 'finished': False, 'stopped': 'search_failed',
                        'error': str(e), **self.stats}
            if not done:
                return {'playlist': playlist_id, 'finished': False, **self.stats}
            self.stats['playlists_done'] += 1
        return {'playlist': None, 'finished': True, **self.stats}

    async def playlist(self, playlist_id, out_of_time):
        """Check every unverified match in the playlist. False if time ran out."""
        entries = await self.spotify.entries(playlist_id)
        rows = self.store.matched_in_playlist(playlist_id)
        await self.heal_missing(playlist_id, entries, rows)
        self.present = {c.uri for _, c in entries if c}
        size = len(entries)
        for i, (uid, current) in enumerate(entries):
            position = i + size - len(entries)  # earlier removals shift it up
            if out_of_time():
                return False
            row = rows.get(current.uri) if current else None
            if row is None:
                self.stats['no_ra_row'] += 1
                continue
            if int(row.get('verified', 0)) >= VERIFIED:
                continue
            next_uid = entries[i + 1][0] if i + 1 < len(entries) else None
            if position >= EDITABLE_POSITIONS:
                self.check_only(row, current)
                continue
            size += await self.check(playlist_id, uid, next_uid, current, row, size)
        return True

    async def heal_missing(self, playlist_id, entries, rows):
        """Insert replacements a previous run couldn't: rows marked
        `pending_before` whose track isn't in the playlist."""
        present = {c.uri for _, c in entries if c}
        uids = {u for i, (u, _) in enumerate(entries) if i < EDITABLE_POSITIONS}
        for uri, row in rows.items():
            if 'pending_before' not in row or uri in present:
                continue
            self.need_edits(1)
            before = row['pending_before']
            if before in uids:
                await self.edit(self.spotify.add_before, playlist_id, uri, before)
            else:
                await self.edit(self.spotify.add_bottom, playlist_id, uri)
            self.store.finish_pending(row, verified=VERIFIED)
            self.stats['healed'] += 1
            print(json.dumps({'event': 'ra_verify', 'action': 'heal', 'playlist': playlist_id,
                              'ra_id': int(row['id']), 'ra': row['name'], 'new_uri': uri}), flush=True)

    def check_only(self, row, current):
        """Past EDITABLE_POSITIONS: verify a correct match, flag a wrong one."""
        parsed = matching.split_artist_title(row['name'])
        if parsed and matching.is_same_track(*parsed, current):
            self.stats['ok'] += 1
            self.store.mark_track(row, verified=VERIFIED)
        elif not row.get('unreachable'):
            self.stats['unreachable'] += 1
            self.store.mark_track(row, unreachable=True)

    async def check(self, playlist_id, uid, next_uid, current, row, size):
        """Returns the change in playlist size (-1 when a track is removed)."""
        parsed = matching.split_artist_title(row['name'])
        if parsed and matching.is_same_track(*parsed, current):
            self.stats['ok'] += 1
            self.store.mark_track(row, verified=VERIFIED)
            return 0
        hit = await find(self.spotify, *parsed, self.stats) if parsed else None

        if hit and hit.uri in self.present and self.store.playlist_of(hit.uri) == playlist_id:
            # a previous run inserted the right one but its removal was rejected
            self.need_edits(1)
            await self.edit(self.spotify.remove, playlist_id, uid)
            self.stats['replaced'] += 1
            self.store.unindex_duplicate(current.uri, playlist_id)
            self.store.mark_track(row, spotify_track=hit.uri, verified=VERIFIED)
            self.log('replace', row, current, hit, playlist_id)
            return -1

        if hit and self.store.playlist_of(hit.uri):
            self.need_edits(1)
            await self.edit(self.spotify.remove, playlist_id, uid)
            self.stats['removed_duplicate'] += 1
            self.store.unindex_duplicate(current.uri, playlist_id)
            self.store.clear_match(row, verified=VERIFIED, duplicate=True)
            self.log('remove', row, current, hit, playlist_id)
            return -1

        if hit:
            self.need_edits(2)
            if size < PLAYLIST_MAX:
                await self.edit(self.spotify.add_before, playlist_id, hit.uri, uid)
                self.store.index_duplicate(hit.uri, playlist_id)
                await self.edit(self.spotify.remove, playlist_id, uid)
            else:  # full: make room first, then insert where the wrong one was
                await self.edit(self.spotify.remove, playlist_id, uid)
                self.store.unindex_duplicate(current.uri, playlist_id)
                self.store.index_duplicate(hit.uri, playlist_id)
                try:
                    if next_uid:
                        await self.edit(self.spotify.add_before, playlist_id, hit.uri, next_uid)
                    else:
                        await self.edit(self.spotify.add_bottom, playlist_id, hit.uri)
                except EditRejected:
                    # the wrong one is gone; the next run inserts the right one
                    self.store.mark_track(row, spotify_track=hit.uri, pending_before=next_uid or 'bottom')
                    raise
            self.stats['replaced'] += 1
            self.store.unindex_duplicate(current.uri, playlist_id)
            self.store.mark_track(row, spotify_track=hit.uri, verified=VERIFIED)
            self.log('replace', row, current, hit, playlist_id)
            return 0

        if parsed and matching.is_same_song(*parsed, current):
            self.stats['kept_other_version'] += 1
            self.store.mark_track(row, verified=VERIFIED, other_version=True)
            self.log('keep', row, current, None, playlist_id)
            return 0

        self.need_edits(1)
        await self.edit(self.spotify.remove, playlist_id, uid)
        self.stats['removed_not_found'] += 1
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
