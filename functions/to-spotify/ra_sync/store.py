"""DynamoDB + S3 state. All writes are skipped when dry_run is set.

any_tracks      host='ra', id -> RA track; gets spotify_track / spotify_playlist
                when found, `question_marks` when unsearchable, `duplicate`
                when its match is already in a playlist
any_duplicates  host='ra', value=spotify uri -> playlist it was added to
ra_playlists    year, num -> spotify_playlist (num > 1 once a playlist is full)
ra_cursors      name='rediscover' -> position of the last scanned track id
"""
import json

import boto3
from boto3.dynamodb.conditions import Attr, Key

HOST = 'ra'
QUERY_PAGE = 500
STATS_BUCKET = 'resident-archive'
STATS_KEY = 'ra-stats.json'


class Store:
    def __init__(self, dry_run=False, region='eu-west-1'):
        self.dry_run = dry_run
        self.client = boto3.client('dynamodb', region_name=region)
        db = boto3.resource('dynamodb', region_name=region)
        self.tracks = db.Table('any_tracks')
        self.duplicates = db.Table('any_duplicates')
        self.playlists = db.Table('ra_playlists')
        self.cursors = db.Table('ra_cursors')
        self.s3 = boto3.client('s3', region_name=region)

    def _write(self, fn, **kwargs):
        if not self.dry_run:
            fn(**kwargs)

    # cursor
    def get_cursor(self):
        item = self.cursors.get_item(Key={'name': 'rediscover'}).get('Item')
        return int(item['position']) if item else 0

    def set_cursor(self, position):
        self._write(self.cursors.put_item, Item={'name': 'rediscover', 'position': position})

    # tracks
    def iter_tracks_after(self, cursor):
        """RA tracks in id order, one query page at a time."""
        kwargs = {'KeyConditionExpression': Key('host').eq(HOST) & Key('id').gt(cursor),
                  'Limit': QUERY_PAGE}
        while True:
            res = self.tracks.query(**kwargs)
            yield from res['Items']
            if 'LastEvaluatedKey' not in res:
                return
            kwargs['ExclusiveStartKey'] = res['LastEvaluatedKey']

    def get_track(self, id):
        return self.tracks.get_item(Key={'host': HOST, 'id': id}).get('Item')

    def mark_track(self, track, **fields):
        """Set the given attributes (falsy ones are ignored). A found track
        loses any `duplicate` flag left by the old broken search."""
        updates = {k: {'Value': v, 'Action': 'PUT'} for k, v in fields.items() if v}
        if fields.get('spotify_track') and 'duplicate' in track:
            updates['duplicate'] = {'Action': 'DELETE'}
        self._write(self.tracks.update_item, Key={'host': HOST, 'id': track['id']},
                    AttributeUpdates=updates)

    def clear_match(self, track, **flags):
        """Drop a wrong match from an RA track and set flags (verified,
        verify_removed / duplicate)."""
        updates = {'spotify_track': {'Action': 'DELETE'}, 'spotify_playlist': {'Action': 'DELETE'}}
        updates.update({k: {'Value': v, 'Action': 'PUT'} for k, v in flags.items()})
        self._write(self.tracks.update_item, Key={'host': HOST, 'id': track['id']},
                    AttributeUpdates=updates)

    def finish_pending(self, track, **flags):
        """A pending replacement is now in the playlist."""
        updates = {'pending_before': {'Action': 'DELETE'}}
        updates.update({k: {'Value': v, 'Action': 'PUT'} for k, v in flags.items()})
        self._write(self.tracks.update_item, Key={'host': HOST, 'id': track['id']},
                    AttributeUpdates=updates)

    def matched_in_playlist(self, playlist_id):
        """RA tracks whose match is in this playlist, by Spotify uri. A scan
        (no index on spotify_playlist): ~20k RRU, about a cent, per playlist."""
        kwargs = {'FilterExpression': Attr('host').eq(HOST) & Attr('spotify_playlist').eq(playlist_id),
                  'ProjectionExpression': '#h, id, #n, spotify_track, spotify_playlist, verified, #d, pending_before',
                  'ExpressionAttributeNames': {'#h': 'host', '#n': 'name', '#d': 'duplicate'}}
        out = {}
        while True:
            res = self.tracks.scan(**kwargs)
            out.update({t['spotify_track']: t for t in res['Items']})
            if 'LastEvaluatedKey' not in res:
                return out
            kwargs['ExclusiveStartKey'] = res['LastEvaluatedKey']

    # duplicates
    def playlist_of(self, spotify_uri):
        item = self.duplicates.get_item(Key={'host': HOST, 'value': spotify_uri}).get('Item')
        return item['spotify_playlist'] if item else None

    def index_duplicate(self, spotify_uri, playlist_id):
        self._write(self.duplicates.put_item, Item={
            'host': HOST, 'value': spotify_uri, 'spotify_playlist': playlist_id})

    def unindex_duplicate(self, spotify_uri, playlist_id):
        """Forget a wrong match, unless the uri was indexed for another playlist."""
        if self.dry_run:
            return
        try:
            self.duplicates.delete_item(Key={'host': HOST, 'value': spotify_uri},
                                        ConditionExpression=Attr('spotify_playlist').eq(playlist_id))
        except self.client.exceptions.ConditionalCheckFailedException:
            pass

    # playlists
    def all_playlists(self):
        """[(year, num, playlist_id)] in playlist order."""
        items = self.playlists.scan()['Items']
        return sorted((int(i['year']), int(i['num']), i['spotify_playlist']) for i in items)

    def get_verify_cursor(self):
        item = self.cursors.get_item(Key={'name': 'verify'}).get('Item')
        return item['playlist'] if item else None

    def set_verify_cursor(self, playlist_id):
        self._write(self.cursors.put_item, Item={'name': 'verify', 'playlist': playlist_id})

    def last_playlist(self, year):
        """(playlist_id, num) of the newest playlist for a year, or None."""
        items = self.playlists.query(KeyConditionExpression=Key('year').eq(year),
                                     ScanIndexForward=False, Limit=1)['Items']
        return (items[0]['spotify_playlist'], int(items[0]['num'])) if items else None

    def save_playlist(self, year, num, playlist_id):
        self._write(self.playlists.put_item,
                    Item={'year': year, 'num': num, 'spotify_playlist': playlist_id})

    # site stats
    def count(self, table):
        return self.client.describe_table(TableName=table)['Table']['ItemCount']

    def publish_stats(self, last_uri, now, followers=None, last_name=None):
        """Write the numbers residentarchive.com shows. ItemCount is refreshed
        by DynamoDB about every 6 hours, so totals lag a little."""
        data = {
            'spotify_last_uri': last_uri,
            'spotify_last_name': last_name,
            'spotify_last_find_time': now,
            'total_ra_songs': self.count('any_tracks'),
            'total_spotify_songs': self.count('any_duplicates'),
            'total_playlists': self.count('ra_playlists'),
        }
        data['ratio_ra_spotify'] = 100 * data['total_spotify_songs'] / data['total_ra_songs']
        if followers is not None:
            data['spotify_followers'] = followers
        self._write(self.s3.put_object, Bucket=STATS_BUCKET, Key=STATS_KEY,
                    Body=json.dumps(data).encode(), ContentType='application/json')
        return data
