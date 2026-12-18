"""MODE=readd: re-add songs that were recorded as added but never reached the
playlist (the add failed after the old code had already indexed them)."""
import asyncio

from ra_sync.matching import Candidate
from ra_sync.readd import Readd
from test_sync import ZANDER, ZANDER_Q, FakeSpotify, FakeStore, track


class Store(FakeStore):
    def get_track(self, id):
        return next((t for t in self.tracks if t['id'] == id), None)


class Spotify(FakeSpotify):
    def __init__(self, *args, entries=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.playlist_entries = entries or {}  # playlist id -> [uri]
        self.read = []

    async def entries(self, playlist_id):
        self.read.append(playlist_id)
        return [('uid-%d' % i, Candidate(u, '', ())) for i, u in
                enumerate(self.playlist_entries.get(playlist_id, []))]


def readd(store, spotify, ids):
    async def no_sleep(_):
        pass
    return asyncio.run(Readd(store, spotify, sleep=no_sleep).run(ids))


def lost_track():
    """Indexed in 'p' by a crashed run, then flagged duplicate by the next one."""
    return track(1, 'Zander VT - Then & Before', 2010, duplicate=True)


def test_song_indexed_but_missing_from_playlist_is_added_and_marked():
    store = Store([lost_track()], duplicates={ZANDER.uri: 'p'}, playlists={(2010, 1): 'p'})
    spotify = Spotify({ZANDER_Q: [ZANDER]}, entries={'p': ['spotify:track:other']})
    summary = readd(store, spotify, [1])
    assert spotify.added == [('p', ZANDER.uri)]
    assert store.duplicates == {ZANDER.uri: 'p'}
    assert store.marks == [(1, {'spotify_track': ZANDER.uri, 'spotify_playlist': 'p'})]
    assert summary['readded'] == 1


def test_song_really_in_playlist_is_left_alone():
    store = Store([lost_track()], duplicates={ZANDER.uri: 'p'}, playlists={(2010, 1): 'p'})
    spotify = Spotify({ZANDER_Q: [ZANDER]}, entries={'p': [ZANDER.uri]})
    summary = readd(store, spotify, [1])
    assert spotify.added == [] and store.marks == []
    assert summary['present'] == 1


def test_playlist_read_once_for_several_tracks():
    store = Store([lost_track(), track(2, 'Zander VT - Then & Before', duplicate=True)],
                  duplicates={ZANDER.uri: 'p'}, playlists={(2010, 1): 'p'})
    spotify = Spotify({ZANDER_Q: [ZANDER]}, entries={'p': []})
    summary = readd(store, spotify, [1, 2])
    assert spotify.read == ['p']
    assert summary['readded'] == 1 and summary['present'] == 1  # 2nd: 1 just added it


def test_already_matched_missing_or_unfound_tracks_are_skipped():
    store = Store([track(1, 'A - B', spotify_track='done'), track(2, 'Nobody - Nothing')])
    spotify = Spotify()
    summary = readd(store, spotify, [1, 2, 3])
    assert spotify.added == [] and store.marks == []
    assert summary == {'already_matched': 1, 'no_match': 1, 'not_found': 1,
                       'searched': 1, 'plain_searched': 1, 'no_results': 1}
