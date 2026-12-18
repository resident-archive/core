"""Spotify through SpotAPI's web-player session (sp_dc cookie of the RA
account). No developer app, so Spotify's Premium-owner rule doesn't apply.
Writes are skipped when dry_run is set."""
import asyncio
from contextlib import aclosing

from spotapi import AsyncClient, Catalogue, Playlist, PlaylistHandler
from spotapi.operations import Operations

from .matching import Candidate

SEARCH_LIMIT = 10
PLAYLIST_MAX = 11000  # Spotify per-playlist cap: adds failed at exactly 11,000 on 29 Nov 2026
DESCRIPTION = "Resident Advisor Archive www.residentarchive.com @residentarchive"


class SearchFailed(Exception):
    """Spotify returned a broken search response ('missing searchV2
    response'). Never read as 'not found': callers stop instead, so a flaky
    search can't remove a correct track."""


class TotpFailed(Exception):
    """SpotAPI couldn't find the TOTP secret in Spotify's web-player bundle
    (16 Dec 2026), usually after a Spotify release; fixed by a SpotAPI update."""


class Spotify:
    def __init__(self, client, username, dry_run=False, search_delay=0.0):
        self.client = client
        self.dry_run = dry_run
        self.search_delay = search_delay
        self.catalogue = Catalogue(client)
        self.handler = PlaylistHandler(client)
        # SpotAPI 2.1.3 can't parse the RA profile (avatar isn't a str) when it
        # looks the username up itself; it only needs it for the rootlist URL.
        self.handler._username = username
        self.username = username

    @classmethod
    async def connect(cls, cookie, username, **kwargs):
        """Raises spotapi.LoginExpired when the cookie is no longer valid,
        TotpFailed when SpotAPI can't build its login TOTP."""
        if not cookie.startswith('sp_dc='):
            cookie = 'sp_dc=' + cookie
        try:
            client = await AsyncClient.from_cookies(cookie)
        except RuntimeError as e:
            if 'TOTP' not in str(e):
                raise
            raise TotpFailed(str(e)[:200]) from e
        return cls(client, username, **kwargs)

    async def __aenter__(self):
        await self.catalogue.__aenter__()
        return self

    async def __aexit__(self, *exc):
        try:
            await self.catalogue.__aexit__(*exc)
        finally:
            await self.client.close()

    async def search(self, query, limit=SEARCH_LIMIT):
        if self.search_delay:
            await asyncio.sleep(self.search_delay)
        try:
            async with aclosing(self.catalogue.search_tracks(query, limit=limit)) as pages:
                async for page in pages:
                    return [_candidate(t) for t in page]
        except Exception as e:
            raise SearchFailed('%s: %s' % (type(e).__name__, str(e)[:200])) from e
        return []

    async def followers(self):
        """RA profile follower count for the site; None if Spotify won't say."""
        try:
            return (await self.catalogue.get_profile(self.username)).followers_count
        except Exception:
            return None

    async def create_playlist(self, name):
        if self.dry_run:
            return 'dry-run:' + name
        playlist = await self.handler.create_playlist(name)
        await self.handler.edit_playlist(playlist.playlist_id, description=DESCRIPTION)
        await self.handler.set_playlist_published(playlist.playlist_id, True)
        return playlist.playlist_id.removeprefix('spotify:playlist:')

    async def is_full(self, playlist_id):
        details = await self._playlist(playlist_id).get()
        return (details.total_count or 0) >= PLAYLIST_MAX

    async def add_track(self, playlist_id, uri):
        if not self.dry_run:
            await self._playlist(playlist_id).add_tracks(uri, move_type="TOP_OF_PLAYLIST")

    async def entries(self, playlist_id):
        """Every occurrence in playlist order: (uid, Candidate); unavailable
        tracks come back with candidate None."""
        out = []
        async for e in self._playlist(playlist_id).items():
            out.append((e.uid, _candidate(e.item) if e.item else None))
        return out

    async def add_before(self, playlist_id, uri, before_uid):
        """Insert at a given position (before an existing occurrence)."""
        if self.dry_run:
            return
        playlist = self._playlist(playlist_id)
        res = await playlist.ph.qc.pathfinder_query(
            {"playlistItemUris": [uri], "playlistUri": playlist.playlist_id,
             "newPosition": {"moveType": "BEFORE_UID", "fromUid": before_uid}},
            Operations.ADD_TO_PLAYLIST, max_attempts=1)
        if res.get('addItemsToPlaylist', {}).get('__typename') != 'AddItemsToPlaylistPayload':
            raise RuntimeError('Spotify rejected add before %s: %r' % (before_uid, res))

    async def add_bottom(self, playlist_id, uri):
        if not self.dry_run:
            await self._playlist(playlist_id).add_tracks(uri, move_type="BOTTOM_OF_PLAYLIST")

    async def remove(self, playlist_id, uid):
        if not self.dry_run:
            await self._playlist(playlist_id).remove_occurrences(uid)

    def _playlist(self, playlist_id):
        return Playlist(self.client, playlist_id, handler=self.handler)


def _candidate(track):
    items = track.artists.items if track.artists else ()
    return Candidate(uri=track.uri, name=track.name,
                     artists=tuple(a.profile.name for a in items if a.profile))
