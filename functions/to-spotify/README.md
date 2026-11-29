# to-spotify

Walks the RA tracks in DynamoDB (`any_tracks`) from a cursor, searches each on
Spotify, and adds new matches to the year's playlist (`RA: 2009`, `RA: 2009 (2)`
once one reaches Spotify's 10,000-track cap). Each successful run also rewrites
`s3://resident-archive/ra-stats.json`, which residentarchive.com reads.

```
ra_sync/
  matching.py   parse "Artist - Title", decide if a Spotify hit is the same track
  store.py      DynamoDB + S3 (all writes skipped with DRY_RUN=1)
  spotify.py    SpotAPI: search, create playlist, add track
  sync.py       the run loop (store and spotify injected, so tests use fakes)
  __main__.py   env config, one JSON summary line per run
```

Spotify is reached through [SpotAPI](https://github.com/Aran404/SpotAPI) with
the RA account's web-player cookie (`sp_dc`), not a developer app: since 2026
Spotify blocks Development Mode apps whose owner has no Premium.

## Run

```
pip install -r requirements-dev.txt
pytest -q
SPOTIFY_DC=... DRY_RUN=1 MAX_ITEMS=20 python -m ra_sync   # needs AWS credentials
```

Env vars are listed at the top of `ra_sync/__main__.py`. In production it runs
as the `to-spotify` CronJob in namespace `resident-archive` (`../../k8s/`).

## Renewing the cookie

Alerts: `RaSpotifyCookieExpiringSoon` (under 30 days left) and
`RaSpotifyLoginExpired` (Spotify rejected it).

1. Open open.spotify.com in an incognito window and log in as the RA account.
2. DevTools → Application → Cookies → `https://open.spotify.com`: copy the
   `sp_dc` value and its Expires date.
3. Close the window **without logging out** (that would invalidate the cookie).
4. Store both:

```
aws ssm put-parameter --region eu-west-1 --overwrite --type SecureString \
  --name /homeplane/resident-archive/SPOTIFY_DC --value '<sp_dc>'
aws ssm put-parameter --region eu-west-1 --overwrite --type String \
  --name /homeplane/resident-archive/SPOTIFY_DC_EXPIRES --value 'YYYY-MM-DD'
```

The ExternalSecret refreshes hourly; the next run uses the new cookie.
