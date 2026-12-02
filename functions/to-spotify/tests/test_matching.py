import json
from pathlib import Path

import pytest

from ra_sync.matching import (MIN_YEAR, Candidate, best_match, is_same_song, is_same_track,
                              playlist_year, plain_query, search_query,
                              split_artist_title)


@pytest.mark.parametrize('name, expected', [
    ("Zander VT - Then & Before", ("Zander VT", "Then & Before")),
    ("A & B - Title - Part 2", ("A & B", "Title - Part 2")),
    ("Artist feat. Guest - Song", ("Artist feat. Guest", "Song")),
    ("  Spaced \t out\n - Name\x00 ", ("Spaced out", "Name")),
    ("No separator", None),
    ("??? - Title", None),
    ("Artist - ???", None),
    ("Artist - ", None),
])
def test_split_artist_title(name, expected):
    assert split_artist_title(name) == expected


def test_search_query_filters_base_title_and_first_artist():
    assert search_query("Zander VT", "Then & Before") == 'track:"Then & Before" artist:"Zander VT"'
    assert search_query('Santiago & Bushido', 'Can\'t be "Wrong" (Johnny Fiasco remix)') == \
        'track:"Can\'t be Wrong" artist:"Santiago"'
    assert plain_query("Zander VT", "Then & Before") == "Zander VT Then & Before"
    assert len(plain_query("a" * 500, "b" * 500)) == 241


@pytest.mark.parametrize('fixture, max_rejected_right', [
    # 100 matches the 29 Nov 2026 run made (18 wrong); 3 aliases RA spells
    # differently ('Riz MC' for Riz Ahmed) and 'Doctor Who' vs 'Doctor Who
    # Opening Credits' may be rejected
    ('labelled_matches.json', 4),
    # 132 of the 2019-2021 matches that the first strict matcher rejected,
    # sampled at random; 127 really are another artist, song or remix
    ('labelled_old_matches.json', 0),
])
def test_labelled_matches(fixture, max_rejected_right):
    """Hand-labelled real matches: no wrong one may pass."""
    cases = json.load(open(Path(__file__).with_name(fixture)))
    accepted_wrong, rejected_right = [], []
    for c in cases:
        got = is_same_track(*split_artist_title(c['ra']),
                            Candidate('u', c['sp_name'], tuple(c['sp_artists'])))
        if got != c['same']:
            (accepted_wrong if got else rejected_right).append(c['ra'])
    assert accepted_wrong == []
    assert len(rejected_right) <= max_rejected_right, rejected_right


def hit(name, *artists):
    return Candidate(uri='spotify:track:x', name=name, artists=artists)


@pytest.mark.parametrize('artist, title, candidate, same', [
    ("Zander VT", "Then & Before", hit("Then and Before", "Zander VT"), True),
    ("Dani Köenig", "Hard South Americans (Loco Dice remix)",
     hit("Hard South Americans - Loco Dice Remix", "Dani Koenig"), True),
    ("DJ Ra", "Track", hit("Track", "Dj Raph"), False),        # dj ignored: ra != raph
    ("Rob Tex presents The Red Method", "How High", hit("How High", "Redman", "Method Man"), False),
    ("Justin Hayward", "Stay With Me", hit("Ride With Me", "Justin P. Slaughter"), False),
    ("Wattie Green", "watties dream", hit("Dream", "Al Green"), False),
    ("S.V.E.N.", "Don't Know", hit("Don't You Know", "Tiko's Groove", "Gosha"), False),
    ("Honey Brown & Sarantis", "Fall In Love", hit("Fall in Love", "Honey", "ROBINS"), False),
    ("Peace Divison", "Beatz in Peacez 03", hit("Beatz in Peacez 03", "Peace Division"), True),
    ("Hamilton Bohannon", "Come Dance With Me", hit("Come Dance With Me", "Bohannon"), True),
    ("Oscar Barila", "Tampa/Utopia", hit("Tampa", "Oscar Barila"), True),
    # seen in the RA: 2006 verify dry run
    ("Chloé", "Over", hit("Game Over", "Chloé M."), False),
    ("Nass", "Nass", hit("Bent nass", "Nassi"), False),
    ("Nass", "Nass", hit("Nasser", "Nasser", "Kay"), False),
    # confirmed the same by hand (RA: 2006 dry run)
    ("Ciprian", "Take off To Amsterdam", hit("Take off to Amsterdam", "Ciprian Stan"), True),
    ("Terrence Parker", "Welcome 2 Southfield", hit("Welcome to Southfield", "Terrence Parker"), True),
    ("Dapayk", "Uma", hit("Uma", "Dapayk solo"), True),
    ("Female", "Cally 1", hit("Severlan: Cally 1", "Female"), True),
    ("Female", "Cally 1", hit("Severlan: Cally 2", "Female"), False),
    ("Moodymann", "Stoneodenjoe", hit("STONEODENJOE (House)", "Moodymann"), True),
    ("Casseopaya", "Overdose 2004", hit("Overdose - X 2004", "Casseopaya"), True),
    # initials (VERIFY on RA: 2009 (2), 30 Nov)
    ("m. girardi", "polar bitch", hit("Polar Bitch", "Massimo Girardi", "Miquell Santos"), True),
    ("Jurek P", "Thirty Hurry.", hit("Thirty Hurry", "Jurek Przezdziecki"), True),
    ("M. Smith", "Home", hit("Home", "Mike Smithson"), False),
    ("m. girardi", "polar bitch", hit("Polar Bear", "Massimo Girardi"), False),
    ("C. Prommer", "Rudiments", hit("Distorted Rudiments", "Christian Prommer"), False),
    # ...and the alias rule needs the same title
    ("Ciprian", "Take off To Amsterdam", hit("Take off", "Ciprian Stan"), False),
    ("Chloé", "Take care", hit("Take Care", "CHLOE (Thévenin)"), True),
    ("Spettro", "I Think I", hit("I Think I - Main Mix", "Spettro"), True),
    ("Arthur Russell", "Instrumentals Vol 1", hit('"Instrumentals" Volume 1', "Arthur Russell"), True),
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


@pytest.mark.parametrize('artist, title, candidate, same_song', [
    ("Jonas Bering", "Marine", hit("Marine 3", "Jonas Bering"), True),
    ("Arthur Russell", "Instrumentals Vol 1", hit('"Instrumentals" Volume 1 - Part 1', "Arthur Russell"), True),
    ("Casseopaya", "Melodies Of Silence", hit("Melodies of Silence - Part I", "Casseopaya"), True),
    ("Phil Fuldner", "Miami pop", hit("Miami Pop - Radio Pop", "Phil Fuldner Works #2"), True),
    ("Jahcoozi", "Ali McBills", hit("Ali Mcbills (Robert Johnson 6am X-ray Italo Rework)", "Jahcoozi"), True),
    ("dapayk solo", "so high the moon", hit("So High the Moon 2010", "Dapayk solo"), True),
    ("Terrestre", "Bota de Oro", hit("Botas De Oro - Botas De Oro", "Terrestre"), True),
    ("Gregor Tresher", "On", hit("Fire On Fire", "Gregor Tresher"), False),
    ("Pan-Pot", "Over", hit("I'm Over You", "Lee San"), False),
    ("Rob Tex presents The Red Method", "How High", hit("How High", "Redman", "Method Man"), False),
])
def test_is_same_song(artist, title, candidate, same_song):
    assert is_same_song(artist, title, candidate) is same_song


def test_featuring_before_a_version_is_stripped():
    # RA: 2017 VERIFY run, 2 Dec: removed because 'Red D & Lady' stayed in the title
    title = "Border 2 Border featuring Red D & Lady (Extended Vocal Mix)"
    c = hit("Border 2 Border", "Fabrice Lig", "Redd", "Lady Linn")
    assert is_same_song("Fabrice Lig", title, c)
    assert not is_same_track("Fabrice Lig", title, c)   # other version: kept, flagged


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
