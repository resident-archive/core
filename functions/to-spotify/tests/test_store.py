import json

import boto3
import pytest
from moto import mock_aws

from ra_sync.store import HOST, Store

REGION = 'eu-west-1'


def make_table(db, name, hash_key, hash_type, range_key=None, range_type=None):
    schema = [{'AttributeName': hash_key, 'KeyType': 'HASH'}]
    attrs = [{'AttributeName': hash_key, 'AttributeType': hash_type}]
    if range_key:
        schema.append({'AttributeName': range_key, 'KeyType': 'RANGE'})
        attrs.append({'AttributeName': range_key, 'AttributeType': range_type})
    db.create_table(TableName=name, KeySchema=schema, AttributeDefinitions=attrs,
                    BillingMode='PAY_PER_REQUEST')


@pytest.fixture
def aws(monkeypatch):
    for k in ('AWS_ACCESS_KEY_ID', 'AWS_SECRET_ACCESS_KEY'):
        monkeypatch.setenv(k, 'testing')
    with mock_aws():
        db = boto3.resource('dynamodb', region_name=REGION)
        make_table(db, 'any_tracks', 'host', 'S', 'id', 'N')
        make_table(db, 'any_duplicates', 'host', 'S', 'value', 'S')
        make_table(db, 'ra_playlists', 'year', 'N', 'num', 'N')
        make_table(db, 'ra_cursors', 'name', 'S')
        boto3.client('s3', region_name=REGION).create_bucket(
            Bucket='resident-archive', CreateBucketConfiguration={'LocationConstraint': REGION})
        yield db


def test_cursor_defaults_to_zero_and_round_trips(aws):
    store = Store()
    assert store.get_cursor() == 0
    store.set_cursor(45404)
    assert store.get_cursor() == 45404


def test_iter_tracks_after_pages_in_id_order(aws, monkeypatch):
    monkeypatch.setattr('ra_sync.store.QUERY_PAGE', 2)
    table = aws.Table('any_tracks')
    for i in range(1, 6):
        table.put_item(Item={'host': HOST, 'id': i, 'name': 'n%d' % i})
    table.put_item(Item={'host': 'other', 'id': 9, 'name': 'not ra'})
    assert [int(t['id']) for t in Store().iter_tracks_after(2)] == [3, 4, 5]


def test_mark_found_track_clears_duplicate_flag(aws):
    table = aws.Table('any_tracks')
    table.put_item(Item={'host': HOST, 'id': 1, 'name': 'A - B', 'duplicate': True})
    track = table.get_item(Key={'host': HOST, 'id': 1})['Item']
    Store().mark_track(track, spotify_track='spotify:track:x', spotify_playlist='p',
                       duplicate=None)
    item = table.get_item(Key={'host': HOST, 'id': 1})['Item']
    assert item['spotify_track'] == 'spotify:track:x' and item['spotify_playlist'] == 'p'
    assert 'duplicate' not in item


def test_duplicates_and_playlists(aws):
    store = Store()
    assert store.playlist_of('u') is None
    store.index_duplicate('u', 'p')
    assert store.playlist_of('u') == 'p'

    assert store.last_playlist(2010) is None
    store.save_playlist(2010, 1, 'first')
    store.save_playlist(2010, 2, 'second')
    store.save_playlist(2011, 1, 'other year')
    assert store.last_playlist(2010) == ('second', 2)


def test_publish_stats_writes_site_json(aws):
    aws.Table('any_tracks').put_item(Item={'host': HOST, 'id': 1, 'name': 'x'})
    store = Store()
    store.publish_stats('spotify:track:x', 1700000000, 696, 'Zander VT - Then & Before')
    body = boto3.client('s3', region_name=REGION).get_object(
        Bucket='resident-archive', Key='ra-stats.json')['Body'].read()
    data = json.loads(body)
    assert data['spotify_last_uri'] == 'spotify:track:x'
    assert set(data) == {'spotify_last_uri', 'spotify_last_name', 'spotify_last_find_time', 'total_ra_songs',
                         'total_spotify_songs', 'total_playlists', 'ratio_ra_spotify',
                         'spotify_followers'}
    assert data['spotify_followers'] == 696


def test_dry_run_writes_nothing(aws):
    store = Store(dry_run=True)
    store.set_cursor(5)
    store.index_duplicate('u', 'p')
    store.save_playlist(2010, 1, 'p')
    aws.Table('any_tracks').put_item(Item={'host': HOST, 'id': 1, 'name': 'x'})
    store.mark_track({'id': 1}, question_marks=True)
    store.publish_stats('u', 1)
    assert store.get_cursor() == 0
    assert store.playlist_of('u') is None
    assert store.last_playlist(2010) is None
    assert 'question_marks' not in aws.Table('any_tracks').get_item(
        Key={'host': HOST, 'id': 1})['Item']
    assert boto3.client('s3', region_name=REGION).list_objects_v2(
        Bucket='resident-archive').get('KeyCount') == 0


def test_matched_in_playlist_and_clear_match(aws):
    table = aws.Table('any_tracks')
    table.put_item(Item={'host': HOST, 'id': 1, 'name': 'A - B', 'spotify_track': 'u1', 'spotify_playlist': 'p'})
    table.put_item(Item={'host': HOST, 'id': 2, 'name': 'C - D', 'spotify_track': 'u2', 'spotify_playlist': 'other'})
    table.put_item(Item={'host': HOST, 'id': 3, 'name': 'E - F'})
    store = Store()
    rows = store.matched_in_playlist('p')
    assert list(rows) == ['u1'] and rows['u1']['name'] == 'A - B'

    store.clear_match(rows['u1'], verified=1, verify_removed=True)
    item = table.get_item(Key={'host': HOST, 'id': 1})['Item']
    assert 'spotify_track' not in item and 'spotify_playlist' not in item
    assert item['verified'] == 1 and item['verify_removed'] is True


def test_unindex_duplicate_only_for_that_playlist(aws):
    store = Store()
    store.index_duplicate('u', 'p')
    store.unindex_duplicate('u', 'other')
    assert store.playlist_of('u') == 'p'
    store.unindex_duplicate('u', 'p')
    assert store.playlist_of('u') is None


def test_all_playlists_and_verify_cursor(aws):
    store = Store()
    store.save_playlist(2010, 2, 'b')
    store.save_playlist(2006, 1, 'a')
    store.save_playlist(2010, 1, 'c')
    assert store.all_playlists() == [(2006, 1, 'a'), (2010, 1, 'c'), (2010, 2, 'b')]
    assert store.get_verify_cursor() is None
    store.set_verify_cursor('c')
    assert store.get_verify_cursor() == 'c'


def test_get_track(aws):
    aws.Table('any_tracks').put_item(Item={'host': HOST, 'id': 7, 'name': 'A - B'})
    assert Store().get_track(7)['name'] == 'A - B'
    assert Store().get_track(8) is None
