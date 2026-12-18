import asyncio
import itertools

import pytest

from ra_sync.matching import Candidate
from ra_sync.sync import Config, Sync, is_candidate, playlist_name


class FakeStore:
    def __init__(self, tracks, cursor=0, duplicates=None, playlists=None):
        self.tracks = tracks
        self.cursor = cursor
        self.duplicates = dict(duplicates or {})
        self.playlists = dict(playlists or {})  # (year, num) -> id
        self.marks = []

    def get_cursor(self):
        return self.cursor

    def set_cursor(self, position):
        self.cursor = position

    def iter_tracks_after(self, cursor):
        return (t for t in self.tracks if t['id'] > cursor)

    def mark_track(self, track, **fields):
        self.marks.append((track['id'], fields))

    def playlist_of(self, uri):
        return self.duplicates.get(uri)

    def index_duplicate(self, uri, playlist_id):
        self.duplicates[uri] = playlist_id

    def last_playlist(self, year):
        nums = [n for (y, n) in self.playlists if y == year]
        return (self.playlists[(year, max(nums))], max(nums)) if nums else None

    def save_playlist(self, year, num, playlist_id):
        self.playlists[(year, num)] = playlist_id


class FakeSpotify:
    def __init__(self, results=None, full=()):
        self.results = results or {}  # query -> [Candidate]
        self.full = set(full)
        self.added = []
        self.created = []

    async def search(self, query, limit=10):
        return self.results.get(query, [])

    async def create_playlist(self, name):
        self.created.append(name)
        return 'pl-%d' % len(self.created)

    async def add_track(self, playlist_id, uri):
        if playlist_id in self.full:
            raise RuntimeError('playlist is full')
        self.added.append((playlist_id, uri))

    async def is_full(self, playlist_id):
        return playlist_id in self.full


def track(id, name, year=2010, **extra):
    return {'id': id, 'name': name, 'release_date_year': year, **extra}


ZANDER = Candidate('spotify:track:zander', 'Then and Before', ('Zander VT',))
ZANDER_Q = 'Zander VT Then & Before'


def run(store, spotify, **config):
    sync = Sync(store, spotify, Config(**config))
    return sync, asyncio.run(sync.run())


def test_match_creates_year_playlist_and_marks_track():
    store = FakeStore([track(1, 'Zander VT - Then & Before', 2006)])
    spotify = FakeSpotify({ZANDER_Q: [ZANDER]})
    sync, summary = run(store, spotify)

    assert spotify.created == ['RA: 2006']
    assert spotify.added == [('pl-1', ZANDER.uri)]
    assert store.playlists == {(2006, 1): 'pl-1'}
    assert store.duplicates == {ZANDER.uri: 'pl-1'}
    assert store.marks == [(1, {'spotify_track': ZANDER.uri, 'spotify_playlist': 'pl-1'})]
    assert sync.last_uri == ZANDER.uri
    assert sync.last_name == '%s - %s' % (', '.join(ZANDER.artists), ZANDER.name)
    assert summary['matched'] == 1 and summary['cursor_to'] == 0  # wrapped


def test_existing_playlist_is_reused():
    store = FakeStore([track(1, 'Zander VT - Then & Before', 2010)],
                      playlists={(2010, 1): 'old', (2010, 2): 'newest'})
    spotify = FakeSpotify({ZANDER_Q: [ZANDER]})
    run(store, spotify)
    assert spotify.created == []
    assert spotify.added == [('newest', ZANDER.uri)]


def test_full_playlist_rolls_over_to_next_number():
    store = FakeStore([track(1, 'Zander VT - Then & Before', 2010)],
                      playlists={(2010, 1): 'full'})
    spotify = FakeSpotify({ZANDER_Q: [ZANDER]}, full={'full'})
    run(store, spotify)
    assert spotify.created == ['RA: 2010 (2)']
    assert store.playlists[(2010, 2)] == 'pl-1'
    assert spotify.added == [('pl-1', ZANDER.uri)]
    assert store.duplicates[ZANDER.uri] == 'pl-1'


def test_add_error_on_non_full_playlist_propagates():
    class Broken(FakeSpotify):
        async def add_track(self, playlist_id, uri):
            raise RuntimeError('boom')
    store = FakeStore([track(1, 'Zander VT - Then & Before')], playlists={(2010, 1): 'p'})
    with pytest.raises(RuntimeError, match='boom'):
        run(store, Broken({ZANDER_Q: [ZANDER]}))


def test_already_added_song_is_flagged_duplicate():
    store = FakeStore([track(1, 'Zander VT - Then & Before')],
                      duplicates={ZANDER.uri: 'p'})
    spotify = FakeSpotify({ZANDER_Q: [ZANDER]})
    _, summary = run(store, spotify)
    assert store.marks == [(1, {'duplicate': True})]
    assert spotify.added == []
    assert summary['duplicate'] == 1


def test_duplicate_flag_not_rewritten():
    store = FakeStore([track(1, 'Zander VT - Then & Before', duplicate=True)],
                      duplicates={ZANDER.uri: 'p'})
    run(store, FakeSpotify({ZANDER_Q: [ZANDER]}), recheck_duplicates=True)
    assert store.marks == []


def test_unparseable_name_marked_question_marks_without_search():
    class NoSearch(FakeSpotify):
        async def search(self, query, limit=10):
            raise AssertionError('should not search')
    store = FakeStore([track(1, '??? - ???')])
    _, summary = run(store, NoSearch())
    assert store.marks == [(1, {'question_marks': True})]
    assert summary['question_marks'] == 1


def test_no_match_leaves_track_untouched():
    store = FakeStore([track(1, 'Zander VT - Then & Before')])
    spotify = FakeSpotify({ZANDER_Q: [Candidate('u', 'Before Sunset', ('Other',))]})
    _, summary = run(store, spotify)
    assert store.marks == [] and spotify.added == []
    assert summary['no_match'] == 1


@pytest.mark.parametrize('t, recheck, expected', [
    ({}, False, True),
    ({'spotify_track': 'x'}, True, False),
    ({'question_marks': True}, True, False),
    ({'duplicate': True}, False, False),
    ({'duplicate': True}, True, True),
    ({'verify_removed': True, 'verified': 1}, False, True),
])
def test_is_candidate(t, recheck, expected):
    assert is_candidate(t, recheck) is expected


def test_skipped_tracks_still_advance_cursor_and_budget_stops_run():
    tracks = [track(i, 'A - B', spotify_track='done') for i in range(1, 4)] + \
             [track(4, 'Zander VT - Then & Before'), track(5, 'Zander VT - Then & Before')]
    store = FakeStore(tracks, cursor=0)
    ticks = itertools.count(step=10)
    sync = Sync(store, FakeSpotify({ZANDER_Q: [ZANDER]}), Config(exec_seconds=35),
                clock=lambda: next(ticks))
    summary = asyncio.run(sync.run())
    assert summary['cursor_to'] == 4 and store.cursor == 4
    assert summary['candidates'] == 1


def test_max_items_stops_and_resumes_from_cursor():
    tracks = [track(i, 'Nobody - Nothing') for i in range(1, 6)]
    store = FakeStore(tracks, cursor=1)
    _, summary = run(store, FakeSpotify(), max_items=2)
    assert summary == {'cursor_from': 1, 'cursor_to': 3, 'candidates': 2,
                       'searched': 2, 'plain_searched': 2, 'no_results': 2, 'no_match': 2}


def test_filtered_hit_skips_plain_search():
    filtered = 'track:"Then & Before" artist:"Zander VT"'
    store = FakeStore([track(1, 'Zander VT - Then & Before')])
    _, summary = run(store, FakeSpotify({filtered: [ZANDER]}))
    assert summary['matched'] == 1 and 'plain_searched' not in summary


def test_plain_fallback_still_needs_strict_match():
    wrong = Candidate('u', 'Ride With Me', ('Justin P. Slaughter',))
    store = FakeStore([track(1, 'Justin Hayward - Stay With Me')])
    _, summary = run(store, FakeSpotify({'Justin Hayward Stay With Me': [wrong]}))
    assert summary['no_match'] == 1 and summary['plain_searched'] == 1
    assert store.marks == []


def test_playlist_name():
    assert playlist_name(2006, 1) == 'RA: 2006'
    assert playlist_name(2006, 3) == 'RA: 2006 (3)'


def test_broken_search_stops_and_retries_same_track_next_run():
    from ra_sync.spotify import SearchFailed

    class Flaky(FakeSpotify):
        async def search(self, query, limit=10):
            raise SearchFailed('missing searchV2 response')
    store = FakeStore([track(1, 'Nobody - Nothing'), track(2, 'Zander VT - Then & Before')], cursor=0)
    store.tracks[0]['spotify_track'] = 'done'          # 1 is skipped, 2 hits the broken search
    _, summary = run(store, Flaky())
    assert summary['stopped'].startswith('search_failed') and store.cursor == 1
    assert store.marks == []


# A failed add must leave no record, or the next run sees the song as a
# duplicate and never adds it (7 tracks lost to Spotify 500s, 14-15 Dec 2026).

def http_error(status):
    from spotapi.types.exceptions import HTTPError
    return HTTPError('Request returned non-ok status code: %d' % status, status_code=status)


class FailingAdd(FakeSpotify):
    """add_track raises the queued errors in turn, then succeeds."""
    def __init__(self, errors, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.errors = list(errors)
        self.attempts = 0

    async def add_track(self, playlist_id, uri):
        self.attempts += 1
        if self.errors:
            raise self.errors.pop(0)
        await super().add_track(playlist_id, uri)


def run_no_sleep(store, spotify, **config):
    async def no_sleep(_):
        pass
    sync = Sync(store, spotify, Config(**config), sleep=no_sleep)
    return sync, asyncio.run(sync.run())


def test_failed_add_records_nothing_so_next_run_retries():
    store = FakeStore([track(1, 'Zander VT - Then & Before')], playlists={(2010, 1): 'p'})
    spotify = FailingAdd([RuntimeError('boom')], {ZANDER_Q: [ZANDER]})
    with pytest.raises(RuntimeError, match='boom'):
        run_no_sleep(store, spotify)
    assert store.duplicates == {} and store.marks == []

    _, summary = run_no_sleep(store, spotify)           # next run: same track, add works
    assert spotify.added == [('p', ZANDER.uri)]
    assert store.duplicates == {ZANDER.uri: 'p'}
    assert store.marks == [(1, {'spotify_track': ZANDER.uri, 'spotify_playlist': 'p'})]
    assert summary['matched'] == 1 and 'duplicate' not in summary


def test_add_retried_once_on_spotify_5xx():
    store = FakeStore([track(1, 'Zander VT - Then & Before')], playlists={(2010, 1): 'p'})
    spotify = FailingAdd([http_error(500)], {ZANDER_Q: [ZANDER]})
    _, summary = run_no_sleep(store, spotify)
    assert spotify.attempts == 2 and spotify.added == [('p', ZANDER.uri)]
    assert store.duplicates == {ZANDER.uri: 'p'}
    assert summary['add_retried'] == 1


def test_add_retried_once_on_playlist_generic_error():
    from spotapi.types.exceptions import PlaylistError
    store = FakeStore([track(1, 'Zander VT - Then & Before')], playlists={(2010, 1): 'p'})
    spotify = FailingAdd([PlaylistError("Spotify rejected playlist addition: 'GenericError'")],
                         {ZANDER_Q: [ZANDER]})
    run_no_sleep(store, spotify)
    assert spotify.attempts == 2 and spotify.added == [('p', ZANDER.uri)]


def test_second_5xx_gives_up_without_recording():
    store = FakeStore([track(1, 'Zander VT - Then & Before')], playlists={(2010, 1): 'p'})
    spotify = FailingAdd([http_error(500), http_error(502)], {ZANDER_Q: [ZANDER]})
    with pytest.raises(Exception, match='502'):
        run_no_sleep(store, spotify)
    assert spotify.attempts == 2
    assert store.duplicates == {} and store.marks == []


def test_non_transient_add_error_not_retried():
    store = FakeStore([track(1, 'Zander VT - Then & Before')], playlists={(2010, 1): 'p'})
    spotify = FailingAdd([http_error(400)], {ZANDER_Q: [ZANDER]})
    with pytest.raises(Exception, match='400'):
        run_no_sleep(store, spotify)
    assert spotify.attempts == 1 and store.duplicates == {}


def test_failed_add_to_rollover_playlist_records_nothing():
    class FullThenBroken(FakeSpotify):
        async def add_track(self, playlist_id, uri):
            if playlist_id in self.full:
                raise RuntimeError('playlist is full')
            raise RuntimeError('boom')
    store = FakeStore([track(1, 'Zander VT - Then & Before')], playlists={(2010, 1): 'full'})
    with pytest.raises(RuntimeError, match='boom'):
        run_no_sleep(store, FullThenBroken({ZANDER_Q: [ZANDER]}, full={'full'}))
    assert store.duplicates == {} and store.marks == []
