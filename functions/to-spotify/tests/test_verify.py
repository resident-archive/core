import asyncio
import itertools

from ra_sync.matching import Candidate
from ra_sync.spotify import PLAYLIST_MAX
from ra_sync.verify import VERIFIED, Verify


class FakeStore:
    def __init__(self, rows, duplicates=None, playlists=(('p1',),)):
        self.rows = rows                    # uri -> RA row
        self.duplicates = dict(duplicates or {})
        self.playlists = [p[0] for p in playlists]
        self.marks, self.cleared = [], []
        self.cursor = None

    def all_playlists(self):
        return [(2006, i + 1, p) for i, p in enumerate(self.playlists)]

    def get_verify_cursor(self):
        return self.cursor

    def set_verify_cursor(self, playlist_id):
        self.cursor = playlist_id

    def matched_in_playlist(self, playlist_id):
        return self.rows

    def mark_track(self, row, **fields):
        row.update(fields)
        self.marks.append((row['id'], fields))

    def clear_match(self, row, **flags):
        self.cleared.append((row['id'], flags))

    def playlist_of(self, uri):
        return self.duplicates.get(uri)

    def index_duplicate(self, uri, playlist_id):
        self.duplicates[uri] = playlist_id

    def unindex_duplicate(self, uri, playlist_id):
        if self.duplicates.get(uri) == playlist_id:
            del self.duplicates[uri]


class FakeSpotify:
    """A playlist as a list of (uid, Candidate); search results by query."""

    def __init__(self, entries, results=None):
        self.items = list(entries)
        self.results = results or {}
        self.uids = itertools.count(100)

    async def entries(self, playlist_id):
        return list(self.items)

    async def search(self, query, limit=10):
        return self.results.get(query, [])

    def _index(self, uid):
        return next(i for i, (u, _) in enumerate(self.items) if u == uid)

    async def add_before(self, playlist_id, uri, before_uid):
        assert len(self.items) < PLAYLIST_MAX, 'playlist is full'
        self.items.insert(self._index(before_uid), ('u%d' % next(self.uids), Candidate(uri, 'new', ())))

    async def add_bottom(self, playlist_id, uri):
        assert len(self.items) < PLAYLIST_MAX, 'playlist is full'
        self.items.append(('u%d' % next(self.uids), Candidate(uri, 'new', ())))

    async def remove(self, playlist_id, uid):
        del self.items[self._index(uid)]


def cand(uri, name, *artists):
    return Candidate(uri, name, artists)


GOOD = cand('good', 'Then and Before', 'Zander VT')
WRONG = cand('wrong', 'How High', 'Redman', 'Method Man')
RIGHT = cand('right', 'How High', 'The Red Method')
FILTERED = 'track:"How High" artist:"Rob Tex"'


def setup(entries, rows, results=None, duplicates=None):
    store = FakeStore(rows, duplicates={'wrong': 'p1', **(duplicates or {})})
    spotify = FakeSpotify(entries, results)
    return store, spotify, asyncio.run(Verify(store, spotify, exec_seconds=60).run())


def rows():
    return {'good': {'id': 1, 'name': 'Zander VT - Then & Before'},
            'wrong': {'id': 2, 'name': 'Rob Tex presents The Red Method - How High'}}


def uris(spotify):
    return [c.uri for _, c in spotify.items]


def test_correct_match_is_only_marked_verified():
    store, spotify, summary = setup([('a', GOOD)], {'good': {'id': 1, 'name': 'Zander VT - Then & Before'}})
    assert store.marks == [(1, {'verified': VERIFIED})]
    assert uris(spotify) == ['good'] and summary['ok'] == 1 and summary['finished']


def test_wrong_match_replaced_at_same_position():
    store, spotify, summary = setup([('a', GOOD), ('b', WRONG), ('c', GOOD)], rows(), {FILTERED: [RIGHT]})
    assert uris(spotify) == ['good', 'right', 'good']
    assert store.duplicates == {'right': 'p1'}
    assert (2, {'spotify_track': 'right', 'verified': VERIFIED}) in store.marks
    assert summary['replaced'] == 1


def test_full_playlist_removes_first_then_inserts_before_next():
    filler = [('f%d' % i, cand('f%d' % i, 'x', 'y')) for i in range(PLAYLIST_MAX - 2)]
    entries = [('a', GOOD), ('b', WRONG)] + filler
    store, spotify, _ = setup(entries, rows(), {FILTERED: [RIGHT]})
    assert uris(spotify)[:3] == ['good', 'right', 'f0'] and len(spotify.items) == PLAYLIST_MAX


def test_full_playlist_wrong_track_last_goes_to_bottom():
    filler = [('f%d' % i, cand('f%d' % i, 'x', 'y')) for i in range(PLAYLIST_MAX - 1)]
    store, spotify, _ = setup(filler + [('b', WRONG)], rows(), {FILTERED: [RIGHT]})
    assert uris(spotify)[-1] == 'right' and len(spotify.items) == PLAYLIST_MAX


def test_not_found_is_removed_and_flagged():
    store, spotify, summary = setup([('a', GOOD), ('b', WRONG)], rows())
    assert uris(spotify) == ['good']
    assert store.cleared == [(2, {'verified': VERIFIED, 'verify_removed': True})]
    assert 'wrong' not in store.duplicates and summary['removed_not_found'] == 1


def test_other_version_of_same_song_is_kept_when_exact_not_found():
    remix = cand('remix', 'Then and Before - Someone Remix', 'Zander VT', 'Someone')
    store, spotify, summary = setup([('a', remix)], {'remix': {'id': 1, 'name': 'Zander VT - Then & Before'}})
    assert uris(spotify) == ['remix']
    assert store.marks == [(1, {'verified': VERIFIED, 'other_version': True})]
    assert summary['kept_other_version'] == 1


def test_right_track_already_elsewhere_just_removes_wrong_one():
    store, spotify, summary = setup([('b', WRONG)], rows(), {FILTERED: [RIGHT]}, duplicates={'right': 'p9'})
    assert uris(spotify) == []
    assert store.cleared == [(2, {'verified': VERIFIED, 'duplicate': True})]
    assert summary['removed_duplicate'] == 1


def test_verified_rows_are_skipped():
    r = rows()
    r['wrong']['verified'] = VERIFIED
    store, spotify, summary = setup([('b', WRONG)], r)
    assert uris(spotify) == ['wrong'] and store.marks == [] and 'searched' not in summary


def test_out_of_time_keeps_cursor_on_playlist():
    store = FakeStore(rows())
    spotify = FakeSpotify([('a', GOOD), ('b', WRONG)])
    ticks = itertools.count(step=100)
    summary = asyncio.run(Verify(store, spotify, exec_seconds=150, clock=lambda: next(ticks)).run())
    assert summary['finished'] is False and store.cursor == 'p1'
    assert summary['ok'] == 1 and uris(spotify) == ['good', 'wrong']


def test_tracks_without_ra_row_are_left_alone():
    store, spotify, summary = setup([('x', cand('unknown', 'a', 'b'))], {})
    assert uris(spotify) == ['unknown'] and summary['no_ra_row'] == 1
