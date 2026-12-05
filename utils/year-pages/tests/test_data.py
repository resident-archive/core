import gzip
import json
from decimal import Decimal

from recap.data import from_backup, to_track


def test_to_track_full_row():
    t = to_track({'id': Decimal(5916), 'name': 'Bernard Badie, Dajae - Tonight',
                  'release_date_year': Decimal(2008), 'first_charted_year': Decimal(2007),
                  'spotify_track': 'spotify:track:abc',
                  'extra_fields': {'times_charted': '4', 'label': 'Tony Records',
                                   'charted_by': 'Bodj.',
                                   'also_charted_by': 'James Priestley, Ryan Crosson and Burnski.'}})
    assert (t.id, t.year, t.spotify, t.times_charted, t.label) == (5916, 2007, 'abc', 4, 'Tony Records')
    assert t.djs == ('Bodj', 'James Priestley', 'Ryan Crosson', 'Burnski')


def test_to_track_missing_and_junk_fields():
    t = to_track({'id': 1, 'name': 'A - B', 'extra_fields': {'times_charted': 'n/a', 'label': ''}})
    assert (t.year, t.spotify, t.times_charted, t.label, t.djs) == (2006, None, 0, None, ())
    assert to_track({'id': 2, 'name': 'A - B', 'release_date_year': 2015}).year == 2015


def test_from_backup_reads_dynamodb_json(tmp_path):
    with gzip.open(tmp_path / 'any_tracks.jsonl.gz', 'wt') as f:
        f.write(json.dumps({'id': {'N': '1'}, 'name': {'S': 'A - B'}, 'release_date_year': {'N': '2012'},
                            'spotify_track': {'S': 'spotify:track:x'}}) + '\n')
    with gzip.open(tmp_path / 'ra_playlists.jsonl.gz', 'wt') as f:
        f.write(json.dumps({'year': {'N': '2012'}, 'num': {'N': '2'}, 'spotify_playlist': {'S': 'p'}}) + '\n')
    tracks, playlists = from_backup(tmp_path)
    assert [(t.id, t.year, t.spotify) for t in tracks] == [(1, 2012, 'x')]
    assert playlists == [(2012, 2, 'p')]
