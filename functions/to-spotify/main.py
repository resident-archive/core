"""
Search RA track names on Spotify and add matches to yearly playlists.

Env:
  SPOTIPY_CLIENT_ID / SPOTIPY_CLIENT_SECRET  Spotify app (its owner needs Premium
                                             since Spotify's 2026 dev-mode rules)
  SPOTIPY_USER        Spotify user owning the RA playlists (must be allowlisted on the app)
  DRY_RUN=1           search only: no playlist, DynamoDB or S3 writes; uses the
                      client-credentials flow, so no user token is needed
  RECHECK_DUPLICATES=1  also re-search tracks flagged `duplicate` (most of those
                      flags came from a broken query that returned one fuzzy
                      result for everything; see README)
  MAX_ITEMS=n         stop after n candidate tracks (local runs)
  EXEC_SECONDS=n      time budget per run (default 110)
"""
import os
import sys

file_path = os.path.dirname(__file__)
module_path = os.path.join(file_path, "env")
sys.path.append(module_path)

import boto3
from boto3.dynamodb.conditions import Key

import json
import decimal
import re
import time
import unicodedata

import spotipy
import spotipy.oauth2 as oauth2


class SpotifyAppBlocked(Exception):
    pass


# Helper class to convert a DynamoDB item to JSON.
class DecimalEncoder(json.JSONEncoder):
    def default(self, o):  # pylint: disable=E0202
        if isinstance(o, decimal.Decimal):
            if o % 1 > 0:
                return float(o)
            else:
                return int(o)
        return super(DecimalEncoder, self).default(o)


class TrackName(str):
    def __new__(cls, content):
        content = ' '.join(content.split())    # sanitize new lines/tabs
        content = content.replace('\x00', '')  # sanitize null bytes
        return str.__new__(cls, content)

    def split_artist_and_track_name(self):
        artist, track = self.split(" - ", 1)
        return TrackName.clean_artist(artist), track

    @staticmethod
    def clean_artist(artist):
        to_remove = ['&', 'feat', 'feat.', 'vs', 'vs.']
        for s in to_remove:
            artist = artist.replace(' %s ' % s, ' ')
        return artist

    @staticmethod
    def has_question_marks_only(text):
        allowed_chars = set('?')
        return set(text).issubset(allowed_chars)

    def has_missing_artist_or_name(self):
        try:
            artist, track_name = self.split_artist_and_track_name()
        except Exception:
            return True
        return TrackName.has_question_marks_only(artist) or \
            TrackName.has_question_marks_only(track_name)


EXEC_SECONDS = int(os.getenv('EXEC_SECONDS', '110'))
DRY_RUN = os.getenv('DRY_RUN') == '1'
RECHECK_DUPLICATES = os.getenv('RECHECK_DUPLICATES') == '1'
MAX_ITEMS = int(os.getenv('MAX_ITEMS', '0'))
PLAYLIST_EXPECTED_MAX_LENGTH = 10000
MIN_YEAR = 2006
DESCRIPTION = "Resident Advisor Archive www.residentarchive.com @residentarchive"
HOST = "ra"
QUERY_PAGE = 500
SEARCH_LIMIT = 5
FIELD_MAX = 120  # chars per artist/track field in the query

# DB
client = boto3.client("dynamodb", region_name='eu-west-1')
dynamodb = boto3.resource("dynamodb", region_name='eu-west-1')
cursors_table = dynamodb.Table('ra_cursors')
tracks_table = dynamodb.Table('any_tracks')
duplicates_table = dynamodb.Table('any_duplicates')
playlists_table = dynamodb.Table('ra_playlists')

# Spotify
SPOTIPY_CLIENT_ID = os.getenv('SPOTIPY_CLIENT_ID')
SPOTIPY_CLIENT_SECRET = os.getenv('SPOTIPY_CLIENT_SECRET')
SPOTIPY_USER = os.getenv('SPOTIPY_USER')
SPOTIPY_REDIRECT_URI = 'http://127.0.0.1:8080/'

scope = 'playlist-read-private playlist-modify-private playlist-modify-public'

stats = {'candidates': 0, 'searched': 0, 'matched': 0, 'duplicate': 0,
         'no_match': 0, 'question_marks': 0}


def write(fn, *args, **kwargs):
    """Every side effect goes through here so DRY_RUN can't leak a write."""
    if DRY_RUN:
        return None
    return fn(*args, **kwargs)


class DynamoCacheHandler(oauth2.CacheHandler):
    """Keeps the user token in ra_cursors/token (refreshed token written back)."""

    def get_cached_token(self):
        res = cursors_table.get_item(Key={'name': 'token'})
        if 'Item' not in res:
            return None
        return json.loads(json.dumps(res['Item']['value'], cls=DecimalEncoder))

    def save_token_to_cache(self, token_info):
        write(cursors_table.put_item, Item={'name': 'token', 'value': token_info})


def get_spotify():
    if DRY_RUN:
        auth = oauth2.SpotifyClientCredentials(SPOTIPY_CLIENT_ID,
                                               SPOTIPY_CLIENT_SECRET)
    else:
        auth = oauth2.SpotifyOAuth(SPOTIPY_CLIENT_ID,
                                   SPOTIPY_CLIENT_SECRET,
                                   SPOTIPY_REDIRECT_URI,
                                   scope=scope,
                                   cache_handler=DynamoCacheHandler(),
                                   open_browser=False)
        if not auth.validate_token(auth.cache_handler.get_cached_token()):
            raise Exception('no valid Spotify user token; run token_gen.py')
    # spotipy retries 429 honouring Retry-After
    return spotipy.Spotify(auth_manager=auth, requests_timeout=20, retries=5)


def _norm(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"\b(feat|ft|featuring|vs|and|dj|mc|original mix|original|mix|remix|edit|the)\b",
               " ", s)
    return set(w for w in re.sub(r"[^a-z0-9]+", " ", s).split() if w)


def is_same_track(artist_and_track, item):
    """At least one artist word in common and >= 50% title-word overlap."""
    a_ra, t_ra = _norm(artist_and_track[0]), _norm(artist_and_track[1])
    a_sp = _norm(" ".join(a["name"] for a in item["artists"]))
    t_sp = _norm(item["name"])
    if not (a_ra & a_sp) or not t_ra or not t_sp:
        return False
    return len(t_ra & t_sp) / len(t_ra | t_sp) >= 0.5


def find_on_spotify(sp, artist_and_track):
    # The old query joined the filters with a literal '+'
    # ('track:"x"+artist:"y"'). Spotify now ignores that and returns one fuzzy
    # top hit for everything, so limit=1 without a check matched junk.
    artist, track = artist_and_track
    query = 'track:"%s" artist:"%s"' % (track[:FIELD_MAX].replace('"', ''),
                                        artist[:FIELD_MAX].replace('"', ''))
    try:
        results = sp.search(query, limit=SEARCH_LIMIT, type='track')
    except spotipy.SpotifyException as e:
        if e.http_status == 403:
            raise SpotifyAppBlocked(e.msg)  # e.g. "Active premium subscription required"
        raise
    stats['searched'] += 1
    for t in results['tracks']['items']:
        if is_same_track(artist_and_track, t):
            return t['uri']


def get_last_playlist_for_year(year):
    res = playlists_table.query(
        ScanIndexForward=False,
        KeyConditionExpression=Key('year').eq(year),
        Limit=1
    )
    if res['Count'] == 0:
        return
    return [res['Items'][0]['spotify_playlist'], res['Items'][0]['num']]


def create_playlist_for_year(sp, year, num=1):
    playlist_name = 'RA: %d' % year
    if num > 1:
        playlist_name += ' (%d)' % num
    res = sp.current_user_playlist_create(playlist_name, public=True,
                                          description=DESCRIPTION)
    playlists_table.put_item(
        Item={
            'year': year,
            'num': num,
            'spotify_playlist': res['id']
        }
    )
    return [res['id'], num]


def get_playlist(sp, year):
    return get_last_playlist_for_year(year) or \
        create_playlist_for_year(sp, year)


def playlist_seems_full(sp, spotify_playlist):
    total = sp.playlist(spotify_playlist, fields="tracks.total")["tracks"]["total"]
    return total >= PLAYLIST_EXPECTED_MAX_LENGTH


def add_track_to_spotify_playlist(sp, track_spotify_uri, year):
    spotify_playlist, playlist_num = get_playlist(sp, year)
    try:
        sp.playlist_add_items(spotify_playlist, [track_spotify_uri], position=0)
    except spotipy.SpotifyException:
        if playlist_seems_full(sp, spotify_playlist):
            create_playlist_for_year(sp, year, playlist_num + 1)
            return add_track_to_spotify_playlist(sp, track_spotify_uri, year)
        raise
    return spotify_playlist


def get_cursor():
    res = cursors_table.get_item(Key={'name': 'rediscover'})
    if 'Item' not in res:
        return 0
    return int(res['Item']['position'])


def set_cursor(position):
    write(cursors_table.put_item,
          Item={'name': 'rediscover', 'position': position})


def iter_tracks_after(cursor):
    """Query pages of RA tracks in id order (cheap: ~12 RRU per 500 items,
    vs one get_item per id before). Yields (item, is_last_in_table)."""
    kwargs = {'KeyConditionExpression': Key('host').eq(HOST) & Key('id').gt(cursor),
              'Limit': QUERY_PAGE}
    while True:
        res = tracks_table.query(**kwargs)
        for it in res['Items']:
            yield it
        if 'LastEvaluatedKey' not in res:
            return
        kwargs['ExclusiveStartKey'] = res['LastEvaluatedKey']


def is_candidate(t):
    if 'spotify_track' in t or 'question_marks' in t:
        return False
    if 'duplicate' in t and not RECHECK_DUPLICATES:
        return False
    return True


def persist_track(cur, current_track, year, spotify_track=None,
                  spotify_playlist=None, question_marks=None, duplicate=None):
    updates = {}
    for name, value in (('spotify_track', spotify_track),
                        ('spotify_playlist', spotify_playlist),
                        ('question_marks', question_marks),
                        ('duplicate', duplicate)):
        if value:
            updates[name] = {'Value': value, 'Action': 'PUT'}
    if spotify_track and 'duplicate' in current_track:
        updates['duplicate'] = {'Action': 'DELETE'}  # stale flag from the broken query

    info = ("??????" if question_marks
            else "duplicate" if duplicate
            else "%s in %s" % (spotify_track, spotify_playlist))
    print("%s%s - %s (%d) | %s" % ("[dry-run] " if DRY_RUN else "", cur,
                                   current_track['name'], year, info))
    write(tracks_table.update_item, Key={'host': HOST, 'id': cur},
          AttributeUpdates=updates)


def get_min_year(current_track):
    release_date_year = current_track['release_date_year']
    if 'first_charted_year' not in current_track:
        min_year = release_date_year
    else:
        min_year = min(release_date_year, current_track['first_charted_year'])
    return MIN_YEAR if min_year < MIN_YEAR else int(min_year)


def get_duplicate_track_playlist(spotify_track):
    res = duplicates_table.get_item(Key={'host': HOST, 'value': spotify_track})
    if 'Item' not in res:
        return False
    return res['Item']['spotify_playlist']


def add_track_to_duplicate_index(spotify_track, spotify_playlist):
    write(duplicates_table.put_item, Item={
        'host': HOST,
        'value': spotify_track,
        'spotify_playlist': spotify_playlist
    })


def handle_track(current_track, sp):
    index = int(current_track['id'])
    track = TrackName(current_track['name'])
    year = get_min_year(current_track)
    stats['candidates'] += 1

    if track.has_missing_artist_or_name():
        stats['question_marks'] += 1
        persist_track(index, current_track, year, question_marks=True)
        return
    spotify_track = find_on_spotify(sp, track.split_artist_and_track_name())
    if not spotify_track:
        stats['no_match'] += 1
        return
    if get_duplicate_track_playlist(spotify_track):
        stats['duplicate'] += 1
        if 'duplicate' not in current_track:
            persist_track(index, current_track, year, duplicate=True)
        return
    stats['matched'] += 1
    if DRY_RUN:
        persist_track(index, current_track, year, spotify_track=spotify_track,
                      spotify_playlist='(dry-run)')
        return spotify_track
    # index first so a crash between the two can't add the same song twice
    spotify_playlist = get_playlist(sp, year)[0]
    add_track_to_duplicate_index(spotify_track, spotify_playlist)
    spotify_playlist = add_track_to_spotify_playlist(sp, spotify_track, year)
    persist_track(index, current_track, year, spotify_track=spotify_track,
                  spotify_playlist=spotify_playlist)
    return spotify_track


def get_table_count(table_name):
    return client.describe_table(TableName=table_name)["Table"]["ItemCount"]


def generate_stats(last_spotify_uri, now):
    if not last_spotify_uri or DRY_RUN:
        return
    data = {
        'spotify_last_uri': last_spotify_uri,
        'spotify_last_find_time': now,
        'total_ra_songs': get_table_count("any_tracks"),
        'total_spotify_songs': get_table_count("any_duplicates"),
        'total_playlists': get_table_count("ra_playlists")
    }
    data['ratio_ra_spotify'] = (100 * data['total_spotify_songs']
                                / data['total_ra_songs'])
    print(data)
    s3 = boto3.resource("s3")
    s3.Bucket("resident-archive").put_object(
        Key="ra-stats.json", Body=json.dumps(data).encode('UTF-8'),
        ContentType="application/json")


def handle(event, context):
    sp = get_spotify()
    begin = time.time()
    last_spotify_uri = None
    cursor = get_cursor()
    position = cursor
    wrapped = True
    for t in iter_tracks_after(cursor):
        position = int(t['id'])
        if is_candidate(t):
            last_spotify_uri = handle_track(t, sp) or last_spotify_uri
        if time.time() - begin > EXEC_SECONDS or \
                (MAX_ITEMS and stats['candidates'] >= MAX_ITEMS):
            wrapped = False
            break
    set_cursor(0 if wrapped else position)  # one write per run, not per id
    generate_stats(last_spotify_uri, int(time.time()))
    print(json.dumps({'dry_run': DRY_RUN, 'cursor_from': cursor,
                      'cursor_to': 0 if wrapped else position, **stats}))
    return stats


if __name__ == "__main__":
    handle({}, {})
