from recap.stats import Track, build, playlist_name


def t(id, name, year, spotify='x', **kw):
    return Track(id, name, year, spotify and f'sp{id}', **kw)


def by_year(recaps):
    return {r.year: r for r in recaps}


def test_totals_playlists_and_2021_folding():
    tracks = [t(1, 'A - One', 2019), t(2, 'B - Two', 2020, spotify=None), t(3, 'C - Three', 2021)]
    playlists = [(2020, 1, 'p20'), (2020, 2, 'p20b'), (2021, 1, 'p21'), (2019, 1, 'p19')]
    recaps = by_year(build(tracks, playlists, seed='2026-12-04'))
    assert sorted(recaps) == [2019, 2020]                  # no 2021 page
    r = recaps[2020]
    assert (r.total, r.on_spotify, r.folded) == (2, 1, 1)
    assert r.playlists == [('RA: 2020', 'p20'), ('RA: 2020 (2)', 'p20b'), ('RA: 2021', 'p21')]
    assert recaps[2019].folded == 0


def test_playlist_name():
    assert playlist_name(2014, 1) == 'RA: 2014'
    assert playlist_name(2014, 3) == 'RA: 2014 (3)'


def test_top_artists_counts_ties_and_spelling():
    tracks = [t(1, 'Slam - A', 2017), t(2, 'SLAM - B', 2017), t(3, 'Slam, Tiga - C', 2017),
              t(4, 'Tiga - D', 2017), t(5, 'Adam Port - E', 2017), t(6, 'Adam Port - F', 2017),
              t(7, 'Various Artists - G', 2017)]
    r = build(tracks, [], seed='s')[0]
    # Slam 3 (most common spelling 'Slam'), then the 2-track tie in name order
    assert r.top_artists == [('Slam', 3), ('Adam Port', 2), ('Tiga', 2)]


def test_breakthroughs_first_year_minimum_and_not_on_2006():
    old = [t(i, 'Veteran - Old %d' % i, 2010) for i in range(5)]
    new = [t(10 + i, 'Veteran - New %d' % i, 2012) for i in range(6)] + \
          [t(20 + i, 'Newcomer - N %d' % i, 2012) for i in range(5)] + \
          [t(30 + i, 'Tiny - T %d' % i, 2012) for i in range(4)] + \
          [t(40 + i, 'First - F %d' % i, 2006) for i in range(9)]
    recaps = by_year(build(old + new, [], seed='s'))
    assert recaps[2012].breakthroughs == [('Newcomer', 5)]   # Veteran started 2010; Tiny < 5
    assert recaps[2006].breakthroughs == []


def test_remix_share_and_year_before():
    tracks = [t(1, 'A - Song (Someone Remix)', 2010), t(2, 'A - Song (Original Mix)', 2010),
              t(3, 'A - Song (Dub)', 2011), t(4, 'A - Song (Edit)', 2011), t(5, 'A - Song', 2011),
              t(6, 'A - Editor', 2011)]                       # 'Editor' is not the word 'edit'
    recaps = by_year(build(tracks, [], seed='s'))
    assert recaps[2010].remix_share == 50.0 and recaps[2010].remix_share_before is None
    assert recaps[2011].remix_share == 50.0 and recaps[2011].remix_share_before == 50.0


def test_random_picks_are_seeded_spotify_only_and_short_years_work():
    tracks = [t(i, 'A - S%d' % i, 2015) for i in range(30)] + [t(99, 'A - Off', 2015, spotify=None)]
    a = build(tracks, [], seed='2026-12-04')[0].picks
    b = build(list(reversed(tracks)), [], seed='2026-12-04')[0].picks
    c = build(tracks, [], seed='2026-12-05')[0].picks
    assert len(a) == 10 and a == b and a != c
    assert all(p.spotify for p in a)
    few = build([t(1, 'A - One', 2015), t(2, 'A - Two', 2015)], [], seed='s')[0]
    assert sorted(p.id for p in few.picks) == [1, 2]


def test_rich_years_pick_from_charted_tracks_when_enough():
    strong = [t(i, 'A - S%d' % i, 2008, times_charted=3) for i in range(10)]
    weak = [t(100 + i, 'A - W%d' % i, 2008, times_charted=1) for i in range(40)]
    assert {p.id for p in build(strong + weak, [], seed='s')[0].picks} == {p.id for p in strong}
    # fewer than 10 strong ones: the whole pool is used
    mixed = build(strong[:3] + weak, [], seed='s')[0].picks
    assert len(mixed) == 10


def test_rich_year_extras():
    tracks = [t(1, 'A - Big', 2008, times_charted=192, label='Kompakt', djs=('Bodj', 'Beda')),
              t(2, 'B - Bigger', 2008, spotify=None, times_charted=200, label='Kompakt', djs=('Bodj',)),
              t(3, 'C - Small', 2008, times_charted=0),
              t(4, 'D - Later', 2012, times_charted=50, label='Late', djs=('X',))]
    recaps = by_year(build(tracks, [], seed='s'))
    r = recaps[2008]
    assert [x.id for x in r.most_charted] == [2, 1]           # not on Spotify still listed
    assert r.labels == [('Kompakt', 2)]
    assert r.djs == [('Bodj', 2), ('Beda', 1)]
    assert (recaps[2012].most_charted, recaps[2012].labels, recaps[2012].djs) == ([], [], [])


def test_remix_share_counts_named_mixes_but_not_plain_versions():
    titles = ['Song (Carsten Jost Mix)', 'Song [Dubfire Terror Planet mix]', 'EP (Remixes)',
              'Song (Original Mix)', 'Song (Extended Mix)', 'Song (Club Mix)', 'Song (Radio Mix)',
              'Song (Album Mix)', 'Song (Main Mix)', 'Song (Vocal Mix)', 'Song (Instrumental Mix)',
              'Mixed Feelings']
    r = build([t(i, 'A - ' + x, 2010) for i, x in enumerate(titles)], [], seed='s')[0]
    assert r.remix_share == 100 * 3 / len(titles)
