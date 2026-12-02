"""Pure track-name logic: parsing RA names and deciding if a Spotify hit matches."""
import re
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher

MIN_YEAR = 2006
FIELD_MAX = 120  # chars per artist/title in a search query
FUZZY = 0.8      # SequenceMatcher ratio for typos ('Peace Divison', 'Woemer')
FUZZY_SHORT = 0.9  # under 6 letters a typo is too cheap ('Nass' ~ 'Nasser' is 0.8)

# Same recording, different label: the suffixes mirror.fm's similarity.py
# ignores (TRACK_SIMILARITY_EXCLUDES), plus connector and filler words.
_SAME_VERSION = ["original mix", "original version", "original radio mix", "radio mix", "main mix",
                 "album version",
                 "radio version", "radio edit",
                 "extended version", "extended mix", "short version", "shorter edit",
                 "filtered version", "instrumental", "remastered", "remaster", "original"]
_NOISE = re.compile(r"\b(%s|feat|ft|featuring|vs|and|dj|djs|mc|mix|mixed|remix|rmx|edit|the|ep)\b"
                    % "|".join(_SAME_VERSION))
_REMASTER_YEAR = re.compile(r"\b(?:(?:19|20)\d\d\s+remaster(?:ed)?|remaster(?:ed)?\s+(?:19|20)\d\d)\b")
# 'Welcome 2 Southfield' == 'Welcome to Southfield'; only between words, so
# 'Teekessel 2' keeps its number
_SOUNDS_LIKE = re.compile(r"(?<=[^\W\d] )[24](?= [^\W\d])")
# Spotify title clutter that isn't part of the recording's name
_GENRE_TAG = re.compile(r"\s*\((?:house|techno|disco|electro)\)", re.I)   # 'STONEODENJOE (House)'
_RELEASE_PREFIX = re.compile(r"^[^:]{2,40}:\s+")                         # 'Severlan: Cally 1'
_ARTIST_SEP = re.compile(
    r"\s*(?:&|\+|,|/|\b(?:feat|ft|f|featuring|vs|pres|presents|and|with|x)\b\.?)\s*", re.I)
_VERSION = re.compile(r"[(\[]([^)\]]*)[)\]]")
# '(feat. X)' / ' feat. X' in a title credits an artist; it isn't a version
_FEAT = re.compile(r"[(\[]\s*(?:feat|ft|featuring)\b[^)\]]*[)\]]"
                   r"|\s(?:feat|ft|featuring)\b\.?\s[^()\[\]]*?(?=\s*[(\[]|\s-\s|$)", re.I)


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
    """Lowercase without accents ('Rødhåd' -> 'rødhad'); other scripts stay
    ('тпсб'), so a Cyrillic artist doesn't compact to nothing."""
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c)).lower()


def compact(s):
    """'DJ T.' -> 't', 'Iz and Diz' / 'Iz & Diz' -> 'izdiz'."""
    return re.sub(r"[\W_]+", "", re.sub(r"\b(dj|mc|the|and)\b", " ", ascii_lower(s)))


def words(s):
    s = re.sub(r"(?<=[^\W\d])['’`´]s\b", "", s.lower())  # "Sydenham's" == "Sydenham", "90's" stays
    s = ascii_lower(re.sub(r"['’`´]", "", s))              # "don't" == "dont", "90's" == "90s"
    s = _REMASTER_YEAR.sub(" ", s)                          # "2015 Remaster" is the same recording
    s = re.sub(r"\bvol\b\.?", "volume", s)                  # "Vol 1" == "Volume 1"
    s = _SOUNDS_LIKE.sub(lambda m: {'2': 'to', '4': 'for'}[m.group(0)], s)
    return {str(int(w)) if w.isdigit() else w            # '06' == '6'
            for w in re.sub(r"[\W_]+", " ", _NOISE.sub(" ", s)).split()}


def without_feat(title):
    return _FEAT.sub(" ", title)


def artist_names(artist):
    """Each credited artist plus the whole credit, compacted:
    'Henrik Schwarz, Âme & Dixon' -> {'henrikschwarz', 'ame', 'dixon', 'henrikschwarzamedixon'}"""
    names = {compact(p) for p in _ARTIST_SEP.split(artist)} | {compact(artist)}
    return {n for n in names if n}


def base_title(title):
    """Title without its version part: 'Track (X remix)' / 'Track - X Remix' -> 'Track'."""
    return _VERSION.sub(" ", without_feat(title)).split(" - ", 1)[0]


def version_words(title):
    """Words naming a version: inside ()/[] or after ' - ', e.g. the remixer
    in 'Track (Johnny Fiasco remix)' or 'Track - Dario D'Attis Dub Remix'."""
    title = without_feat(title)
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
    return close(a, b)


def close(a, b):
    """Typo-level spelling difference."""
    return SequenceMatcher(None, a, b).ratio() >= (FUZZY_SHORT if min(len(a), len(b)) < 6 else FUZZY)


def fuzzy_subset(a, b):
    """Every word of a is in b, allowing typos in longer words ('Bennet')."""
    return all(w in b or (len(w) >= 4 and any(similar(w, x) for x in b if len(x) >= 4)) for w in a)


def same_artist(artist, sp_artists):
    """One RA artist (or the whole credit) is one Spotify artist (or all of
    them). Spotify's disambiguation is ignored: 'CHLOE (Thévenin)' is Chloé."""
    sp_artists = [_VERSION.sub("", a) for a in sp_artists]
    sp = {compact(a) for a in sp_artists} | {compact("".join(sp_artists))}
    return any(similar(r, s) for r in artist_names(artist) for s in sp if r and s)


def alias_artist(artist, sp_artists):
    """RA credits the short form of a Spotify artist's name: 'Ciprian' for
    Ciprian Stan, 'Dapayk' for Dapayk solo. Only trusted with an identical
    title (is_same_track), since 'Honey' isn't always Honey Brown."""
    ra = re.sub(r"[\W_]+", " ", ascii_lower(artist)).split()
    if len(compact(artist)) < 5:
        return False
    for a in sp_artists:
        sp = re.sub(r"[\W_]+", " ", ascii_lower(_VERSION.sub("", a))).split()
        if len(sp) > len(ra) and sp[:len(ra)] == ra:
            return True
    return initials_artist(artist, sp_artists)


def initials_artist(artist, sp_artists):
    """RA abbreviates with initials: 'm. girardi' for Massimo Girardi, 'Jurek P'
    for Jurek Przezdziecki. Word for word, each initial is the first letter of
    the Spotify word and the other words are equal; at least one full word of
    3+ letters must match. Also only trusted with an identical title."""
    for part in _ARTIST_SEP.split(artist):
        ra = re.sub(r"[\W_]+", " ", ascii_lower(part)).split()
        if not any(len(w) == 1 for w in ra) or not any(len(w) >= 3 for w in ra):
            continue
        for a in sp_artists:
            sp = re.sub(r"[\W_]+", " ", ascii_lower(_VERSION.sub("", a))).split()
            if len(sp) == len(ra) and all(r == s or (len(r) == 1 and s.startswith(r)) for r, s in zip(ra, sp)):
                return True
    return False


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
        # a typo only: no prefix/suffix rule here ('Over' isn't 'Game Over')
        if close(compact(part), compact(sp_base)):
            return True
    return False


def is_same_track(artist, title, candidate):
    """Same artist, same title, same version:
    - an RA artist is a Spotify artist (fuzzy, so typos pass but
      'Justin Hayward' isn't 'Justin P. Slaughter')
    - the base titles agree word for word ('Stay With Me' isn't 'Ride With Me')
    - the same numbers ('Rilis 7' isn't 'Rilis 06')
    - the same version: RA's version words (the remixer, 'Dub') appear on
      the Spotify side; when RA names no version, Spotify's must be the
      original too ('Original Mix', 'Remastered' and 'feat. X' are noise)"""
    for name in _spellings(candidate.name):
        if _same_track(artist, title, Candidate(candidate.uri, name, candidate.artists)):
            return True
    return False


def _spellings(name):
    """The Spotify title as is, then without clutter that isn't part of the
    recording's name."""
    yield name
    cleaned = _RELEASE_PREFIX.sub("", _GENRE_TAG.sub("", name))
    if cleaned != name and cleaned.strip():
        yield cleaned


def _same_track(artist, title, candidate):
    if not same_artist(artist, candidate.artists):
        if not (alias_artist(artist, candidate.artists)
                and words(base_title(title)) == words(base_title(candidate.name))):
            return False
    t_ra, t_sp = words(title), words(candidate.name)
    if numbers(t_ra) != numbers(t_sp) or not same_title(artist, title, candidate):
        return False
    v_ra, v_sp = _version(title), _version(candidate.name)
    if v_ra:
        return fuzzy_subset(v_ra, t_sp | words(" ".join(candidate.artists)))
    return v_sp <= t_ra | words(artist)


# words a different part / edition can add to the same song's title
_PART_WORDS = {'part', 'pt', 'volume', 'i', 'ii', 'iii', 'iv', 'v', 'vi'}


def is_same_song(artist, title, candidate):
    """Same artist and same song, any version: 'Marine' ~ 'Marine 3',
    'Miami pop' ~ 'Miami Pop - Radio Pop', 'Ali McBills' ~ 'Ali Mcbills
    (Robert Johnson Rework)'. Used to keep a relevant match when the exact
    version isn't on Spotify; never to add one."""
    for name in _spellings(candidate.name):
        sp_base = _singular(words(base_title(name)))
        ra_base = _singular(words(base_title(title)))
        if not ra_base or not ra_base <= sp_base:
            continue
        extra = sp_base - ra_base
        if not all(w.isdigit() or w in _PART_WORDS for w in extra):
            continue
        if same_artist(artist, candidate.artists) or alias_artist(artist, candidate.artists):
            return True
    return False


def _singular(ws):
    """'Bota de Oro' ~ 'Botas De Oro' (same song only: a typo RA often makes)."""
    return {w[:-1] if len(w) > 3 and w.endswith('s') else w for w in ws}


def _version(title):
    """version_words, except that a lone letter doesn't name a version
    ('Overdose - X 2004'); initials do ('D.e.r. Remix')."""
    v = version_words(title)
    letters = {w for w in v if not w.isdigit()}
    return v - letters if len(letters) == 1 and len(next(iter(letters))) == 1 else v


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
