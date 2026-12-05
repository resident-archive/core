import pytest

from recap.stats import Track, credited_artists, playlist_year, split_name


@pytest.mark.parametrize('release, first, year', [
    (2010, 2008, 2008),      # earlier of the two
    (2012, None, 2012),
    (1999, None, 2006),      # floored at 2006
    (None, None, 2006),
    (2021, 2021, 2021),      # not folded here: the page does that
])
def test_playlist_year(release, first, year):
    assert playlist_year(release, first) == year


@pytest.mark.parametrize('name, parts', [
    ('Zander VT - Then & Before', ('Zander VT', 'Then & Before')),
    ('A & B - Title - Part 2', ('A & B', 'Title - Part 2')),
    ('  Spaced \t out - Name ', ('Spaced out', 'Name')),
    ('No separator', None),
    ('Artist - ', None),
])
def test_split_name(name, parts):
    assert split_name(name) == parts


@pytest.mark.parametrize('credit, artists', [
    ('Keith Jars, Temudo', ['Keith Jars', 'Temudo']),
    ('Jamie Jones feat. Ost & Kjex', ['Jamie Jones', 'Ost & Kjex']),
    ('Artist ft. Guest', ['Artist', 'Guest']),
    ('Artist featuring Guest', ['Artist', 'Guest']),
    ('A vs. B', ['A', 'B']),
    ('A vs B', ['A', 'B']),
    ('Rob Tex presents The Red Method', ['Rob Tex', 'The Red Method']),
    ('Rob Tex pres. The Red Method', ['Rob Tex', 'The Red Method']),
    ('Pig&Dan', ['Pig&Dan']),                     # & kept: duo names
    ('Loco & Jam', ['Loco & Jam']),
    ('Various Artists', []),
    ('VA', []),
    ('Unknown Artist', []),
    ('zzz_del', []),
    ('??? , Real', ['Real']),
    ('Dispendia Records', []),                    # labels credited as artists
    ('Great Stuff Recordings', []),
    ('Get Physical Music', []),
    ('Slam, slam', ['Slam']),                     # once per track
])
def test_credited_artists(credit, artists):
    assert credited_artists(credit) == artists


def test_track_title_and_artists():
    t = Track(1, 'Keith Jars, Temudo - Dub (Original Mix)', 2019, None)
    assert t.title == 'Dub (Original Mix)'
    assert t.artists == ['Keith Jars', 'Temudo']
    assert Track(2, 'No separator', 2019, None).artists == []
    assert Track(2, 'No separator', 2019, None).title == ''


@pytest.mark.parametrize('credit', ['V/A', 'V.A.', 'Various Artist', 'artist unknown', 'Unknown Artists', 'ZZZ_DEL'])
def test_placeholder_spellings_are_skipped(credit):
    assert credited_artists(credit) == []
