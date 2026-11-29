"""Pure track-name logic: parsing RA names and deciding if a Spotify hit matches."""
import re
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher

MIN_YEAR = 2006
FIELD_MAX = 120  # chars per artist/title in a search query
FUZZY = 0.8      # SequenceMatcher ratio for typos ('Peace Divison', 'Woemer')

_NOISE = re.compile(r"\b(feat|ft|featuring|vs|and|dj|mc|original mix|original|mix|remix|edit|the|ep)\b")
_ARTIST_SEP = re.compile(
    r"\s*(?:&|\+|,|/|\b(?:feat|ft|f|featuring|vs|pres|presents|and|with|x)\b\.?)\s*", re.I)
_VERSION = re.compile(r"[(\[]([^)\]]*)[)\]]")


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
    if len(parts) != 2 or not parts[0].strip('? ') or not parts[1].strip('? '):
        return None
    return parts[0], parts[1]


def ascii_lower(s):
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()


def compact(s):
    """'DJ T.' -> 't', 'Harley & Muscle' -> 'harleymuscle'."""
    return re.sub(r"[^a-z0-9]+", "", re.sub(r"\b(dj|mc|the)\b", " ", ascii_lower(s)))


def words(s):
    return {str(int(w)) if w.isdigit() else w   # '06' == '6'
            for w in re.sub(r"[^a-z0-9]+", " ", _NOISE.sub(" ", ascii_lower(s))).split()}


def artist_names(artist):
    """Each credited artist plus the whole credit, compacted:
    'Henrik Schwarz, Âme & Dixon' -> {'henrikschwarz', 'ame', 'dixon', 'henrikschwarzamedixon'}"""
    names = {compact(p) for p in _ARTIST_SEP.split(artist)} | {compact(artist)}
    return {n for n in names if n}


def base_title(title):
    """Title without its version part: 'Track (X remix)' / 'Track - X Remix' -> 'Track'."""
    return _VERSION.sub(" ", title).split(" - ", 1)[0]


def version_words(title):
    """Words naming a version: inside ()/[] or after ' - ', e.g. the remixer
    in 'Track (Johnny Fiasco remix)' or 'Track - Dario D'Attis Dub Remix'."""
    parts = _VERSION.findall(title)
    if " - " in title:
        parts.append(title.split(" - ", 1)[1])
    return words(" ".join(parts))


def numbers(ws):
    return {w for w in ws if w.isdigit()}


def similar(a, b):
    if a == b:
        return True
    short, long_ = sorted((a, b), key=len)
    # a surname alone ('Hamilton Bohannon' ~ 'Bohannon'), or a long name
    # without its suffix ('Kamisshake Insert' ~ 'Kamisshake'); a short
    # prefix is usually a first name ('Honey Brown' isn't 'Honey')
    if (len(short) >= 4 and long_.endswith(short)) or (len(short) >= 8 and long_.startswith(short)):
        return True
    return SequenceMatcher(None, a, b).ratio() >= FUZZY


def same_artist(artist, sp_artists):
    """One RA artist (or the whole credit) is one Spotify artist (or all of them)."""
    sp = {compact(a) for a in sp_artists} | {compact("".join(sp_artists))}
    return any(similar(r, s) for r in artist_names(artist) for s in sp if r and s)


def same_title(artist, title, candidate):
    """Every word of each base title appears on the other side (title or
    artists, for 'feat. X' written in the title), or the base titles are a
    near-identical spelling. An RA 'A/B' double side matches either side."""
    sp_base = base_title(candidate.name)
    sp_all = words(candidate.name) | words(" ".join(candidate.artists))
    ra_all = words(title) | words(artist)
    for part in re.split(r"\s*/\s*", base_title(title)):
        ra_base = words(part)
        if not ra_base:
            continue
        if ra_base <= sp_all and words(sp_base) <= ra_all:
            return True
        if similar(compact(part), compact(sp_base)):
            return True
    return False


def is_same_track(artist, title, candidate):
    """Same artist, same title, same version:
    - an RA artist is a Spotify artist (fuzzy, so typos pass but
      'Justin Hayward' isn't 'Justin P. Slaughter')
    - the base titles agree word for word ('Stay With Me' isn't 'Ride With Me')
    - the same numbers ('Rilis 7' isn't 'Rilis 06')
    - each side's version words appear on the other side, so a remix doesn't
      match the original mix or a different remix ('Original Mix' is noise)"""
    if not same_artist(artist, candidate.artists):
        return False
    t_ra, t_sp = words(title), words(candidate.name)
    if numbers(t_ra) != numbers(t_sp) or not same_title(artist, title, candidate):
        return False
    a_ra, a_sp = words(artist), words(" ".join(candidate.artists))
    return version_words(title) <= t_sp | a_sp and version_words(candidate.name) <= t_ra | a_ra


def best_match(artist, title, candidates):
    return next((c for c in candidates if is_same_track(artist, title, c)), None)


def search_query(artist, title):
    """Field-filtered: Spotify then only returns tracks whose title and artist
    match, instead of a fuzzy top 5 that can include other artists. The
    artist is the first credited one ('A & B' credits are often split)."""
    first = _ARTIST_SEP.split(artist)[0] or artist
    return 'track:"%s" artist:"%s"' % (_field(base_title(title)), _field(first))


def plain_query(artist, title):
    return "%s %s" % (_field(artist), _field(title))


def _field(s):
    return " ".join(s.replace('"', ' ').split())[:FIELD_MAX]


def playlist_year(track):
    """Earliest of release and first-charted year, floored at MIN_YEAR."""
    years = [int(track[k]) for k in ('release_date_year', 'first_charted_year') if k in track]
    return max(min(years), MIN_YEAR) if years else MIN_YEAR
