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

    def finish_pending(self, row, **flags):
        row.pop('pending_before', None)
        row.update(flags)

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
    return store, spotify, asyncio.run(Verify(store, spotify, exec_seconds=60, edit_delay=0).run())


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


def test_full_playlist_last_track_is_out_of_reach():
    filler = [('f%d' % i, cand('f%d' % i, 'x', 'y')) for i in range(PLAYLIST_MAX - 1)]
    store, spotify, summary = setup(filler + [('b', WRONG)], rows(), {FILTERED: [RIGHT]})
    assert uris(spotify)[-1] == 'wrong' and summary['unreachable'] == 1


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
    summary = asyncio.run(Verify(store, spotify, exec_seconds=150, clock=lambda: next(ticks), edit_delay=0).run())
    assert summary['finished'] is False and store.cursor == 'p1'
    assert summary['ok'] == 1 and uris(spotify) == ['good', 'wrong']


def test_tracks_without_ra_row_are_left_alone():
    store, spotify, summary = setup([('x', cand('unknown', 'a', 'b'))], {})
    assert uris(spotify) == ['unknown'] and summary['no_ra_row'] == 1


class Throttled(FakeSpotify):
    """Rejects every edit after the first `ok` ones, like Spotify after a burst."""

    def __init__(self, entries, results=None, ok=0):
        super().__init__(entries, results)
        self.ok = ok

    def _gate(self):
        if self.ok <= 0:
            raise RuntimeError('Failed to apply mutation to playlist')
        self.ok -= 1

    async def add_before(self, *a):
        self._gate()
        await super().add_before(*a)

    async def add_bottom(self, *a):
        self._gate()
        await super().add_bottom(*a)

    async def remove(self, *a):
        self._gate()
        await super().remove(*a)


def run_verify(store, spotify, **kw):
    return asyncio.run(Verify(store, spotify, exec_seconds=60, edit_delay=0, **kw).run())


def test_rejected_insert_stops_run_and_leaves_no_ghost():
    store = FakeStore(rows())
    spotify = Throttled([('a', GOOD), ('b', WRONG)], {FILTERED: [RIGHT]}, ok=0)
    summary = run_verify(store, spotify)
    assert summary['stopped'] == 'edit_rejected' and summary['finished'] is False
    assert uris(spotify) == ['good', 'wrong']              # nothing changed
    assert 'right' not in store.duplicates                 # no ghost index entry
    assert 'verified' not in store.rows['wrong']           # retried next run


def test_full_playlist_rejected_insert_is_healed_next_run():
    filler = [('f%d' % i, cand('f%d' % i, 'x', 'y')) for i in range(PLAYLIST_MAX - 2)]
    store = FakeStore(rows())
    spotify = Throttled([('a', GOOD), ('b', WRONG)] + filler, {FILTERED: [RIGHT]}, ok=1)  # remove ok, insert rejected
    summary = run_verify(store, spotify)
    assert summary['stopped'] == 'edit_rejected'
    assert 'wrong' not in uris(spotify) and 'right' not in uris(spotify)
    row = store.rows['wrong']
    assert row['spotify_track'] == 'right' and row['pending_before'] == 'f0'

    # next run: the store now finds that row under its new track
    store.rows = {'good': store.rows['good'], 'right': row}
    store.finish_pending = lambda r, **f: (r.pop('pending_before'), r.update(f))
    spotify.ok = 10
    summary = run_verify(store, spotify)
    assert uris(spotify)[:3] == ['good', 'right', 'f0'] and summary['healed'] == 1
    assert row['verified'] == VERIFIED and 'pending_before' not in row


def test_rejected_removal_after_insert_is_finished_next_run():
    store = FakeStore(rows())
    spotify = Throttled([('a', GOOD), ('b', WRONG)], {FILTERED: [RIGHT]}, ok=1)  # insert ok, removal rejected
    run_verify(store, spotify)
    assert uris(spotify) == ['good', 'right', 'wrong'] and store.duplicates.get('right') == 'p1'
    spotify.ok = 10
    summary = run_verify(store, spotify)
    assert uris(spotify) == ['good', 'right'] and summary['replaced'] == 1
    assert store.rows['wrong']['spotify_track'] == 'right'


def test_edit_budget_stops_before_starting_a_change():
    r = rows()
    r['wrong2'] = {'id': 3, 'name': 'Rob Tex presents The Red Method - How High'}
    store = FakeStore(r)
    spotify = FakeSpotify([('a', GOOD), ('b', WRONG), ('c', cand('wrong2', 'How High', 'Redman'))])
    summary = run_verify(store, spotify, max_edits=1)
    assert summary['stopped'] == 'edit_budget' and summary['edits'] == 1
    assert uris(spotify) == ['good', 'wrong2']             # one removal, then stopped


def test_positions_past_10000_are_never_edited():
    from ra_sync.verify import EDITABLE_POSITIONS
    filler = [('f%d' % i, cand('f%d' % i, 'x', 'y')) for i in range(EDITABLE_POSITIONS)]
    r = rows()
    store = FakeStore(r)
    spotify = FakeSpotify(filler + [('a', GOOD), ('b', WRONG)], {FILTERED: [RIGHT]})
    summary = run_verify(store, spotify)
    assert uris(spotify)[-2:] == ['good', 'wrong']           # nothing touched
    assert r['good']['verified'] == VERIFIED                  # still verified when correct
    assert r['wrong'].get('unreachable') is True and 'verified' not in r['wrong']
    assert summary['unreachable'] == 1 and 'searched' not in summary


def test_removals_bring_tracks_back_within_reach():
    from ra_sync.verify import EDITABLE_POSITIONS
    # a removal near the top shifts the last wrong track to position 9,999
    r = rows()
    r['junk'] = {'id': 9, 'name': 'Pan-Pot - Over'}
    filler = [('f%d' % i, cand('f%d' % i, 'x', 'y')) for i in range(EDITABLE_POSITIONS - 1)]
    entries = [('j', cand('junk', "I'm Over You", 'Lee San'))] + filler + [('b', WRONG)]
    store = FakeStore(r)
    spotify = FakeSpotify(entries, {FILTERED: [RIGHT]})
    summary = run_verify(store, spotify)
    assert summary['removed_not_found'] == 1 and summary['replaced'] == 1
    assert uris(spotify)[-1] == 'right'


def test_broken_search_stops_run_without_removing_anything():
    from ra_sync.spotify import SearchFailed

    class Flaky(FakeSpotify):
        async def search(self, query, limit=10):
            raise SearchFailed('searchDesktop: missing searchV2 response')
    store = FakeStore(rows())
    spotify = Flaky([('a', GOOD), ('b', WRONG)])
    summary = run_verify(store, spotify)
    assert summary['stopped'] == 'search_failed' and summary['finished'] is False
    assert uris(spotify) == ['good', 'wrong'] and store.cleared == []
    assert 'verified' not in store.rows['wrong']
