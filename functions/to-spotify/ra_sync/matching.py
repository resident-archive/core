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
    return {str(int(w)) if w.isdigit() else w   # '06' == '6'
            for w in re.sub(r"[^a-z0-9]+", " ", _NOISE.sub(" ", s)).split()}


def version_words(title):
    """Words naming a version: inside ()/[] or after ' - ', e.g. the remixer
    in 'Track (Johnny Fiasco remix)' or 'Track - Dario D'Attis Dub Remix'."""
    parts = re.findall(r"[(\[]([^)\]]*)[)\]]", title)
    if " - " in title:
        parts.append(title.split(" - ", 1)[1])
    return words(" ".join(parts))


def numbers(ws):
    return {int(w) for w in ws if w.isdigit()}


def is_same_track(artist, title, candidate):
    """Same track and same version:
    - at least one artist word in common
    - >= 50% title-word overlap
    - the same numbers ('Rilis 7' is not 'Rilis 06')
    - each side's version words appear on the other side, so a remix doesn't
      match the original mix or a different remix ('Original Mix' is noise)"""
    a_ra, t_ra = words(artist), words(title)
    a_sp, t_sp = words(" ".join(candidate.artists)), words(candidate.name)
    v_ra, v_sp = version_words(title), version_words(candidate.name)
    if not (a_ra & a_sp) or not t_ra or not t_sp:
        return False
    if numbers(t_ra) != numbers(t_sp):
        return False
    base_ra, base_sp = (t_ra - v_ra) or t_ra, (t_sp - v_sp) or t_sp
    if len(base_ra & base_sp) / len(base_ra | base_sp) < 0.5:
        return False
    return v_ra <= t_sp | a_sp and v_sp <= t_ra | a_ra


def best_match(artist, title, candidates):
    return next((c for c in candidates if is_same_track(artist, title, c)), None)


def playlist_year(track):
    """Earliest of release and first-charted year, floored at MIN_YEAR."""
    years = [int(track[k]) for k in ('release_date_year', 'first_charted_year') if k in track]
    return max(min(years), MIN_YEAR) if years else MIN_YEAR
