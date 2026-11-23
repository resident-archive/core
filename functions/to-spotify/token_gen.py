"""One-off: authorise the RA Spotify user on the app and store the token in
DynamoDB ra_cursors/token. Add http://127.0.0.1:8080/ as a redirect URI on the
app, and the RA user to the app's allowlist (Development Mode) first."""
import os

import spotipy.oauth2 as oauth2

from main import DynamoCacheHandler, SPOTIPY_REDIRECT_URI, scope

auth = oauth2.SpotifyOAuth(os.environ['SPOTIPY_CLIENT_ID'],
                           os.environ['SPOTIPY_CLIENT_SECRET'],
                           SPOTIPY_REDIRECT_URI,
                           scope=scope,
                           cache_handler=DynamoCacheHandler(),
                           open_browser=True)

if __name__ == "__main__":
    auth.get_access_token(as_dict=False)  # browser login, then saved via cache handler
    print("Stored token in ra_cursors/token")
