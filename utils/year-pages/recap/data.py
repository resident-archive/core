"""RA tracks and playlists, from DynamoDB (default) or from the backup
folder (DynamoDB JSON exports, ~/projects/resident-archive/data)."""
import gzip
import json
import re
from pathlib import Path

import boto3
from boto3.dynamodb.types import TypeDeserializer

from .stats import Track, playlist_year

REGION = 'eu-west-1'


def to_track(item):
    extra = item.get('extra_fields') or {}
    spotify = item.get('spotify_track')
    return Track(
        id=int(item['id']),
        name=item['name'],
        year=playlist_year(_int(item.get('release_date_year')), _int(item.get('first_charted_year'))),
        spotify=spotify.removeprefix('spotify:track:') if spotify else None,
        times_charted=_int(extra.get('times_charted')) or 0,
        label=extra.get('label') or None,
        djs=tuple(n for k in ('charted_by', 'also_charted_by') for n in _names(extra.get(k))),
    )


def from_dynamodb():
    """A projected scan of ~860k rows: a few cents, a couple of minutes."""
    db = boto3.resource('dynamodb', region_name=REGION)
    items = _scan(db.Table('any_tracks'),
                  ProjectionExpression='#id, #name, release_date_year, first_charted_year, spotify_track, extra_fields',
                  ExpressionAttributeNames={'#id': 'id', '#name': 'name'})
    return [to_track(i) for i in items], _playlists(_scan(db.Table('ra_playlists')))


def from_backup(folder):
    folder = Path(folder)
    return ([to_track(i) for i in _read(folder / 'any_tracks.jsonl.gz')],
            _playlists(_read(folder / 'ra_playlists.jsonl.gz')))


def _playlists(items):
    return [(int(i['year']), int(i['num']), i['spotify_playlist']) for i in items]


def _scan(table, **kwargs):
    while True:
        page = table.scan(**kwargs)
        yield from page['Items']
        if 'LastEvaluatedKey' not in page:
            return
        kwargs['ExclusiveStartKey'] = page['LastEvaluatedKey']


def _read(path):
    deserialize = TypeDeserializer().deserialize
    with gzip.open(path, 'rt') as f:
        for line in f:
            yield {k: deserialize(v) for k, v in json.loads(line).items()}


def _int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _names(text):
    """'James Priestley, Ryan Crosson and Burnski.' -> the three names."""
    return [n.strip() for n in re.split(r',|\band\b', (text or '').rstrip('.')) if n.strip()]
