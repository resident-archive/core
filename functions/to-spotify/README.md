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
  verify.py     MODE=verify: repair past matches, playlist by playlist
  readd.py      MODE=readd: re-add tracks recorded as added but missing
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

## Matching

A match must be the same artist, title and version as RA's entry
(`is_same_track`): search is `track:"…" artist:"…"` first, plain text only
when that finds nothing. `tests/labelled_*.json` are real matches labelled by
hand; the matcher must accept none of the wrong ones.

## Repairing past matches (MODE=verify)

About 10% of the 2019–2021 matches were another artist, song or remix (the old
search returned a fuzzy top hit). `MODE=verify` checks every match in a
playlist and, when it isn't the exact version, searches for it:

| Exact version | Current match | Action |
|---|---|---|
| found | — | replace at the same position |
| not found | same song, other version | keep, flag `other_version` |
| not found | another song or artist | remove, flag `verify_removed` |

`DRY_RUN=1 MODE=verify VERIFY_PLAYLIST=<id>` prints the plan for one
playlist. It ran as the `to-spotify-verify` CronJob until every playlist was
done (3 Dec 2026); the normal sync then searches `verify_removed` tracks again.

## Re-adding lost tracks (MODE=readd)

A track is recorded (`any_duplicates`, `spotify_track`) only after Spotify
accepted the add; a transient 5xx is retried once. Before 18 Dec 2026 the
record came first, so a failed add left a song indexed but missing, and the
next run flagged the RA track `duplicate`. `MODE=readd READD_IDS=1,2,3`
searches those tracks again and adds any whose song isn't really in the
playlist its index names (`DRY_RUN=1` prints the plan).

## Renewing the cookie

Alerts: `RaSpotifyCookieExpiringSoon` (under 30 days left) and
`RaSpotifyLoginExpired` (Spotify rejected it). `RaSpotifyTotpFailed` is not
the cookie: SpotAPI couldn't read the TOTP secret from Spotify's web player,
fixed by a SpotAPI release.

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
