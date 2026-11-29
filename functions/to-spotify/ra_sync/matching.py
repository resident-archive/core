"""Pure track-name logic: parsing RA names and deciding if a Spotify hit matches."""
import re
import unicodedata
from dataclasses import dataclass

MIN_YEAR = 2006
FIELD_MAX = 120  # chars per artist/title in a search query

_NOISE = re.compile(r"\b(feat|ft|featuring|vs|and|dj|mc|original mix|original|mix|remix|edit|the)\b")


@dataclass(frozen=True)
class Candidate:
    """A Spotify search hit, reduced to what matching needs."""
    uri: str
    name: str
    artists: tuple


def clean(name):
    """Collapse whitespace and drop null bytes."""
    return ' '.join(name.split()).replace('\x00', '')


def split_artist_title(name):
    """'Artist - Title' -> (artist, title), or None if it can't be split or
    either side is only question marks (RA's placeholder for unknown)."""
    parts = clean(name).split(" - ", 1)
    if len(parts) != 2:
        return None
    artist, title = parts
    for s in ('&', 'feat', 'feat.', 'vs', 'vs.'):
        artist = artist.replace(' %s ' % s, ' ')
    if not artist.strip('? ') or not title.strip('? '):
        return None
    return artist, title


def search_query(artist, title):
    # Plain text: the web-player search ignores field filters such as track:"x".
    return "%s %s" % (artist[:FIELD_MAX], title[:FIELD_MAX])


def words(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return set(re.sub(r"[^a-z0-9]+", " ", _NOISE.sub(" ", s)).split())


def is_same_track(artist, title, candidate):
    """At least one artist word in common and >= 50% title-word overlap."""
    a_ra, t_ra = words(artist), words(title)
    a_sp, t_sp = words(" ".join(candidate.artists)), words(candidate.name)
    if not (a_ra & a_sp) or not t_ra or not t_sp:
        return False
    return len(t_ra & t_sp) / len(t_ra | t_sp) >= 0.5


def best_match(artist, title, candidates):
    return next((c for c in candidates if is_same_track(artist, title, c)), None)


def playlist_year(track):
    """Earliest of release and first-charted year, floored at MIN_YEAR."""
    years = [int(track[k]) for k in ('release_date_year', 'first_charted_year') if k in track]
    return max(min(years), MIN_YEAR) if years else MIN_YEAR
