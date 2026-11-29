import pytest

from ra_sync.matching import (MIN_YEAR, Candidate, best_match, is_same_track,
                              playlist_year, search_query, split_artist_title)


@pytest.mark.parametrize('name, expected', [
    ("Zander VT - Then & Before", ("Zander VT", "Then & Before")),
    ("A & B - Title - Part 2", ("A B", "Title - Part 2")),
    ("Artist feat. Guest - Song", ("Artist Guest", "Song")),
    ("  Spaced \t out\n - Name\x00 ", ("Spaced out", "Name")),
    ("No separator", None),
    ("??? - Title", None),
    ("Artist - ???", None),
    ("Artist - ", None),
])
def test_split_artist_title(name, expected):
    assert split_artist_title(name) == expected


def test_search_query_is_plain_text_and_truncated():
    assert search_query("Zander VT", "Then & Before") == "Zander VT Then & Before"
    assert len(search_query("a" * 500, "b" * 500)) == 241


def hit(name, *artists):
    return Candidate(uri='spotify:track:x', name=name, artists=artists)


@pytest.mark.parametrize('artist, title, candidate, same', [
    ("Zander VT", "Then & Before", hit("Then and Before", "Zander VT"), True),
    ("Dani Köenig", "Hard South Americans (Loco Dice remix)",
     hit("Hard South Americans - Loco Dice Remix", "Dani Koenig"), True),
    ("DJ Ra", "Track", hit("Track", "Dj Raph"), False),        # dj ignored: ra != raph
    ("Zander VT", "Then & Before", hit("Before Sunset", "Someone"), False),
    ("Zander VT", "Then & Before", hit("Twenty Seventeen", "Zander VT"), False),
    ("Artist", "Remix", hit("Remix", "Artist"), False),         # title is only noise words
    # seen live on 29 Nov 2026: wrong version / wrong part
    ("Santiago & Bushido", "Can't be Wrong (Johnny Fiasco remix)",
     hit("Can't Be Wrong - Original Mix", "Santiago & Bushido"), False),
    ("Rino Cerrone", "Rilis 7 - B3", hit("Rilis 06 B3", "Rino Cerrone"), False),
    ("Artist", "Song", hit("Song - Dario D'Attis Dub Remix", "Artist"), False),
    ("Artist", "Song (Other remix)", hit("Song - Some Remix", "Artist"), False),
    # same version, written differently
    ("Artist", "Song", hit("Song - Original Mix", "Artist"), True),
    ("Artist", "Song (Johnny Fiasco remix)", hit("Song - Johnny Fiasco Remix", "Artist"), True),
    ("Artist", "Song (Johnny Fiasco remix)", hit("Song - Remix", "Artist", "Johnny Fiasco"), True),
    ("Artist", "Rilis 06 - B3", hit("Rilis 6 B3", "Artist"), True),
])
def test_is_same_track(artist, title, candidate, same):
    assert is_same_track(artist, title, candidate) is same


def test_best_match_takes_first_matching_candidate():
    wrong, right, also = hit("Other", "Zander VT"), hit("Then and Before", "Zander VT"), \
        hit("Then & Before", "Zander VT")
    assert best_match("Zander VT", "Then & Before", [wrong, right, also]) is right
    assert best_match("Zander VT", "Then & Before", [wrong]) is None


@pytest.mark.parametrize('track, year', [
    ({'release_date_year': 2010}, 2010),
    ({'release_date_year': 2010, 'first_charted_year': 2008}, 2008),
    ({'release_date_year': 1995}, MIN_YEAR),
    ({}, MIN_YEAR),
])
def test_playlist_year(track, year):
    assert playlist_year(track) == year
