"""Spotify through SpotAPI's web-player session (sp_dc cookie of the RA
account). No developer app, so Spotify's Premium-owner rule doesn't apply.
Writes are skipped when dry_run is set."""
import asyncio
from contextlib import aclosing

from spotapi import AsyncClient, Catalogue, Playlist, PlaylistHandler

from .matching import Candidate

SEARCH_LIMIT = 10
PLAYLIST_MAX = 10000  # Spotify's per-playlist cap
DESCRIPTION = "Resident Advisor Archive www.residentarchive.com @residentarchive"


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

    @classmethod
    async def connect(cls, cookie, username, **kwargs):
        """Raises spotapi.LoginExpired when the cookie is no longer valid."""
        if not cookie.startswith('sp_dc='):
            cookie = 'sp_dc=' + cookie
        return cls(await AsyncClient.from_cookies(cookie), username, **kwargs)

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
        async with aclosing(self.catalogue.search_tracks(query, limit=limit)) as pages:
            async for page in pages:
                return [_candidate(t) for t in page]
        return []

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

    def _playlist(self, playlist_id):
        return Playlist(self.client, playlist_id, handler=self.handler)


def _candidate(track):
    items = track.artists.items if track.artists else ()
    return Candidate(uri=track.uri, name=track.name,
                     artists=tuple(a.profile.name for a in items if a.profile))
