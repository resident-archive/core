"""Year recaps from RA tracks for residentarchive.com/<year>/: pure
functions on Track rows, no I/O."""
import random
import re
from collections import Counter, defaultdict
from dataclasses import dataclass

FIRST_YEAR = 2006
LAST_YEAR = 2020       # 2021's 250 tracks are counted on the 2020 page
LAST_RICH_YEAR = 2009  # RA chart details (times charted, label, DJs) stop here

_CREDIT_SEP = re.compile(r'\s*,\s*|\s+(?:feat\.?|ft\.?|featuring|vs\.?|pres\.|presents)\s+', re.I)
_PLACEHOLDERS = {'variousartists', 'variousartist', 'various', 'va', 'unknownartists', 'unknownartist',
                 'artistunknown', 'unknown', 'zzzdel'}  # compared without spaces or punctuation: V/A, V.A.
_LABEL = re.compile(r'\b(?:records|recordings|music)$', re.I)


@dataclass(frozen=True)
class Track:
    id: int
    name: str            # RA's 'Artist - Title'
    year: int            # playlist year, see playlist_year
    spotify: str | None  # Spotify track id, when matched
    times_charted: int = 0
    label: str | None = None
    djs: tuple[str, ...] = ()

    @property
    def title(self):
        parts = split_name(self.name)
        return parts[1] if parts else ''

    @property
    def artists(self):
        parts = split_name(self.name)
        return credited_artists(parts[0]) if parts else []


def playlist_year(release, first_charted):
    """Copy of ra_sync.matching.playlist_year: the earlier year, floored at 2006."""
    years = [y for y in (release, first_charted) if y]
    return max(min(years), FIRST_YEAR) if years else FIRST_YEAR


def split_name(name):
    """'Artist - Title' -> (artist, title), split as ra_sync.matching.split_artist_title does."""
    artist, sep, title = ' '.join(name.split()).partition(' - ')
    return (artist, title) if sep and artist and title else None


def credited_artists(artist_part):
    """Artists credited on a track; '&' is kept, it usually names a duo."""
    out, seen = [], set()
    for name in _CREDIT_SEP.split(artist_part):
        name = name.strip()
        key = name.casefold()
        if not name or re.sub(r'[\W_]', '', key) in _PLACEHOLDERS or '?' in name or _LABEL.search(name) or key in seen:
            continue
        seen.add(key)
        out.append(name)
    return out


_REMIX = re.compile(r'\b(?:remix|remixes|rmx|rework|re-edit|reedit|edit|bootleg|refix|dub)\b', re.I)
_BRACKETS = re.compile(r'[(\[]([^)\]]*)[)\]]')
_PLAIN_MIX = re.compile(r'^(?:original|extended|club|radio|album|main|vocal|instrumental)\s+mix$', re.I)
TOP, BREAKTHROUGHS, BREAKTHROUGH_MIN, PICKS, PICK_MIN_CHARTED = 20, 10, 5, 10, 3


@dataclass
class YearRecap:
    year: int
    total: int
    on_spotify: int
    folded: int                          # 2021 tracks counted on this page
    playlists: list[tuple[str, str]]     # (name, playlist id)
    top_artists: list[tuple[str, int]]
    breakthroughs: list[tuple[str, int]]
    remix_share: float                   # percent
    remix_share_before: float | None
    picks: list[Track]
    most_charted: list[Track]
    labels: list[tuple[str, int]]
    djs: list[tuple[str, int]]


def playlist_name(year, num):
    return 'RA: %d' % year + (' (%d)' % num if num > 1 else '')


def build(tracks, playlists, seed):
    """One recap per page year that has tracks, oldest first. `seed` (the
    build date) makes the random picks reproducible for one build."""
    pages = defaultdict(list)
    for track in tracks:
        pages[min(track.year, LAST_YEAR)].append(track)

    counts, spellings, first_year = defaultdict(Counter), defaultdict(Counter), {}
    for year, page in pages.items():
        for track in page:
            for name in track.artists:
                key = name.casefold()
                counts[year][key] += 1
                spellings[key][name] += 1
                first_year[key] = min(first_year.get(key, year), year)

    def shown(key):
        return min(spellings[key].items(), key=lambda kv: (-kv[1], kv[0]))[0]

    def ranked(counter, n, keep=lambda key: True):
        best = sorted(((k, c) for k, c in counter.items() if keep(k)), key=lambda kc: (-kc[1], kc[0]))
        return best[:n]

    recaps, shares = [], {}
    for year in sorted(pages):
        page = pages[year]
        share = 100 * sum(is_remix(t.title) for t in page) / len(page)
        rich = year <= LAST_RICH_YEAR
        recaps.append(YearRecap(
            year=year,
            total=len(page),
            on_spotify=sum(bool(t.spotify) for t in page),
            folded=sum(t.year > LAST_YEAR for t in page),
            playlists=[(playlist_name(y, n), p) for y, n, p in sorted(playlists)
                       if min(y, LAST_YEAR) == year],
            top_artists=[(shown(k), c) for k, c in ranked(counts[year], TOP)],
            breakthroughs=[] if year == FIRST_YEAR else [
                (shown(k), c) for k, c in ranked(
                    counts[year], BREAKTHROUGHS,
                    lambda k: first_year[k] == year and counts[year][k] >= BREAKTHROUGH_MIN)],
            remix_share=share,
            remix_share_before=shares.get(year - 1),
            picks=random_picks(page, year, seed),
            most_charted=sorted((t for t in page if t.times_charted),
                                key=lambda t: (-t.times_charted, t.name))[:TOP] if rich else [],
            labels=ranked(Counter(t.label for t in page if t.label), BREAKTHROUGHS) if rich else [],
            djs=ranked(Counter(d for t in page for d in t.djs), BREAKTHROUGHS) if rich else [],
        ))
        shares[year] = share
    return recaps


def is_remix(title):
    """A remix word anywhere, or '(Someone Mix)' in brackets; '(Original Mix)' and the like are not."""
    return bool(_REMIX.search(title)) or any(
        re.search(r'\bmix\b', inner, re.I) and not _PLAIN_MIX.match(inner.strip())
        for inner in _BRACKETS.findall(title))


def random_picks(page, year, seed):
    pool = sorted((t for t in page if t.spotify), key=lambda t: t.id)
    if year <= LAST_RICH_YEAR:
        charted = [t for t in pool if t.times_charted >= PICK_MIN_CHARTED]
        if len(charted) >= PICKS:
            pool = charted
    return random.Random('%d-%s' % (year, seed)).sample(pool, min(PICKS, len(pool)))
