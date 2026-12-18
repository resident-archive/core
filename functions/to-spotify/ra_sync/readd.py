"""MODE=readd: re-add RA tracks whose song was recorded in any_duplicates but
never reached the playlist. Before the record-after-add fix, a failed add
(Spotify 500) left the index behind, so the next run flagged the track
`duplicate` and skipped it (RA ids 1868, 2684, 5331, 23945, 75930, 88559,
98735 on 14-15 Dec 2026).

For each id (READD_IDS): search again; if the hit is really in the playlist
its index names, leave it; otherwise add it like a normal sync and record it.
DRY_RUN=1 reads the playlists and prints the plan without writing."""
import asyncio
import json

from . import matching
from .sync import Config, Sync


class Readd:
    def __init__(self, store, spotify, sleep=asyncio.sleep):
        self.store = store
        self.spotify = spotify
        self.sync = Sync(store, spotify, Config(), sleep=sleep)
        self.stats = self.sync.stats
        self.entries = {}  # playlist id -> uris in it, read once

    async def present(self, playlist_id):
        if playlist_id not in self.entries:
            self.entries[playlist_id] = {c.uri for _, c in await self.spotify.entries(playlist_id) if c}
        return self.entries[playlist_id]

    async def run(self, ids):
        for id in ids:
            self.stats[await self.one(id)] += 1
        return dict(self.stats)

    async def one(self, id):
        row = self.store.get_track(id)
        if row is None:
            return 'not_found'
        if 'spotify_track' in row:
            return 'already_matched'
        parsed = matching.split_artist_title(row['name'])
        hit = await self.sync.find(*parsed) if parsed else None
        if not hit:
            return 'no_match'
        indexed = self.store.playlist_of(hit.uri)
        if indexed and hit.uri in await self.present(indexed):
            self.log(row, 'present', hit, indexed)
            return 'present'
        playlist_id = await self.sync.add_match(row, matching.playlist_year(row), hit)
        if playlist_id in self.entries:
            self.entries[playlist_id].add(hit.uri)
        self.log(row, 'readded', hit, playlist_id, was_indexed_in=indexed)
        return 'readded'

    def log(self, row, action, hit, playlist_id, **extra):
        print(json.dumps({'event': 'ra_readd', 'action': action, 'ra_id': int(row['id']),
                          'ra': row['name'], 'uri': hit.uri, 'playlist': playlist_id, **extra},
                         ensure_ascii=False), flush=True)
