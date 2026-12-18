"""One sync run: walk RA tracks from the cursor, search each on Spotify and
add new matches to that year's playlist. Store and Spotify are injected, so
tests use fakes."""
import asyncio
import time
from collections import Counter
from dataclasses import dataclass

from . import matching
from .spotify import SearchFailed

FILTERED_LIMIT = 20
PLAIN_LIMIT = 10
ADD_RETRY_DELAY = 5.0


@dataclass
class Config:
    recheck_duplicates: bool = False
    exec_seconds: int = 110
    max_items: int = 0  # 0 = no limit


def is_candidate(track, recheck_duplicates):
    # verify_removed rows are searched again: the strict matcher only re-adds the right track
    if 'spotify_track' in track or 'question_marks' in track:
        return False
    return recheck_duplicates or 'duplicate' not in track


async def find(spotify, artist, title, stats):
    """Field-filtered search first; plain text only when that finds no
    match (RA typos like 'Roland Scharz' defeat the filter). Either way the
    hit must pass the strict matcher. On 100 hand-labelled matches: 76/82
    right ones found, 0/18 wrong ones accepted."""
    stats['searched'] += 1
    results = await spotify.search(matching.search_query(artist, title), limit=FILTERED_LIMIT)
    hit = matching.best_match(artist, title, results)
    if hit:
        return hit
    stats['plain_searched'] += 1
    plain = await spotify.search(matching.plain_query(artist, title), limit=PLAIN_LIMIT)
    if not results and not plain:
        stats['no_results'] += 1  # a spike here means Spotify is throttling
    hit = matching.best_match(artist, title, plain)
    if hit:
        stats['plain_matched'] += 1
    return hit


def is_transient(error):
    """Spotify 5xx, or the 'GenericError' payload it sends for the same outage."""
    status = getattr(error, 'status_code', None)
    return (isinstance(status, int) and status >= 500) or 'GenericError' in str(error)


def playlist_name(year, num):
    return 'RA: %d' % year + (' (%d)' % num if num > 1 else '')


class Sync:
    def __init__(self, store, spotify, config, clock=time.monotonic, sleep=asyncio.sleep):
        self.store = store
        self.spotify = spotify
        self.config = config
        self.clock = clock
        self.sleep = sleep
        self.stats = Counter()
        self.last_uri = None
        self.last_name = None  # 'Artist, Artist - Title', shown on the site

    async def run(self):
        """Process tracks until the time/item budget is spent or the table
        ends (then the cursor wraps to 0). Returns the summary dict."""
        begin = self.clock()
        cursor = self.store.get_cursor()
        position, wrapped = cursor, True
        stopped = None
        for track in self.store.iter_tracks_after(cursor):
            if is_candidate(track, self.config.recheck_duplicates):
                try:
                    await self.handle(track)
                except SearchFailed as e:  # retry this track next run
                    stopped, wrapped = 'search_failed: %s' % e, False
                    break
            position = int(track['id'])
            if self.clock() - begin > self.config.exec_seconds or \
                    (self.config.max_items and self.stats['candidates'] >= self.config.max_items):
                wrapped = False
                break
        next_cursor = 0 if wrapped else position
        self.store.set_cursor(next_cursor)  # one write per run, not per track
        summary = {'cursor_from': cursor, 'cursor_to': next_cursor, **self.stats}
        if stopped:
            summary['stopped'] = stopped
        return summary

    async def handle(self, track):
        self.stats['candidates'] += 1
        year = matching.playlist_year(track)
        parsed = matching.split_artist_title(track['name'])
        if not parsed:
            self.stats['question_marks'] += 1
            self.store.mark_track(track, question_marks=True)
            return self.log(track, year, '??????')

        artist, title = parsed
        hit = await self.find(artist, title)
        if not hit:
            self.stats['no_match'] += 1
            return

        if self.store.playlist_of(hit.uri):
            self.stats['duplicate'] += 1
            if 'duplicate' not in track:
                self.store.mark_track(track, duplicate=True)
            return self.log(track, year, 'duplicate')

        self.stats['matched'] += 1
        await self.add_match(track, year, hit)

    async def add_match(self, track, year, hit):
        """Add the hit to the year's playlist, then record it. Returns the playlist id."""
        playlist_id, num = await self.playlist_for(year)
        if await self.add(playlist_id, hit.uri) is False:
            playlist_id = await self.new_playlist(year, num + 1)
            await self.add(playlist_id, hit.uri)
        # recorded only once Spotify took it: a failed add is retried next run
        # instead of being skipped as a duplicate (7 songs lost 14-15 Dec 2026)
        self.store.index_duplicate(hit.uri, playlist_id)
        self.store.mark_track(track, spotify_track=hit.uri, spotify_playlist=playlist_id)
        self.last_uri = hit.uri
        self.last_name = '%s - %s' % (', '.join(hit.artists), hit.name)
        self.log(track, year, '%s (%s - %s) in %s' % (hit.uri, ', '.join(hit.artists),
                                                       hit.name, playlist_id))
        return playlist_id

    async def find(self, artist, title):
        return await find(self.spotify, artist, title, self.stats)

    async def add(self, playlist_id, uri):
        """Add to the playlist; False if it failed because the playlist is full.
        A transient Spotify error (5xx, GenericError) is retried once."""
        for attempt in range(2):
            try:
                await self.spotify.add_track(playlist_id, uri)
                return True
            except Exception as e:
                if await self.spotify.is_full(playlist_id):
                    return False
                if attempt or not is_transient(e):
                    raise
                self.stats['add_retried'] += 1
                await self.sleep(ADD_RETRY_DELAY)

    async def playlist_for(self, year):
        return self.store.last_playlist(year) or (await self.new_playlist(year, 1), 1)

    async def new_playlist(self, year, num):
        playlist_id = await self.spotify.create_playlist(playlist_name(year, num))
        self.store.save_playlist(year, num, playlist_id)
        self.stats['playlists_created'] += 1
        return playlist_id

    def log(self, track, year, info):
        print("%s - %s (%d) | %s" % (track['id'], track['name'], year, info), flush=True)
