import json
import re

from recap.render import old_lastmods, sitemap, with_llms_years, with_year_links, year_page
from recap.stats import Track, YearRecap


def recap(year=2008, **kw):
    base = dict(year=year, total=26084, on_spotify=9677, folded=0, playlists=[('RA: 2008', 'p1')],
                top_artists=[('Lutzenkirchen', 38), ('<b>Bold</b> & Co', 2)], breakthroughs=[('Cesare', 29)],
                remix_share=24.2, remix_share_before=23.4,
                picks=[Track(1, 'Shocking Pinks - "Dressed" <To> Please', 2008, 'sp1')],
                most_charted=[Track(2, 'Axel Boman - Purple Drank', 2008, None, times_charted=192)],
                labels=[('Soma', 92)], djs=[('Bodj', 95)])
    base.update(kw)
    return YearRecap(**base)


def test_year_page_head_and_sections():
    html = year_page(recap(), [2007, 2008, 2009])
    assert '<title>RA: 2008 in review – Resident Archive</title>' in html
    assert '<link rel="canonical" href="https://residentarchive.com/2008/">' in html
    assert 'GTM-5D5J4DLB' in html
    assert '26,084' in html and '9,677' in html and '37%' in html
    assert 'Top artists: Lutzenkirchen' in html                          # meta description
    assert 'href="https://open.spotify.com/track/sp1"' in html
    assert 'Axel Boman - Purple Drank' in html and 'track/None' not in html
    assert '24%' in html and '23% in 2007' in html
    assert 'href="/2007/"' in html and 'href="/2009/"' in html
    assert '<iframe' not in html


def test_year_page_escapes_names():
    html = year_page(recap(), [2008])
    assert '<b>Bold</b>' not in html and '&lt;b&gt;Bold&lt;/b&gt; &amp; Co' in html
    assert '&#34;Dressed&#34; &lt;To&gt;' in html or '&quot;Dressed&quot; &lt;To&gt;' in html
    ld = re.search(r'<script type="application/ld\+json">(.*?)</script>', html, re.S).group(1)
    assert json.loads(ld)['@type'] == 'CollectionPage'


def test_year_page_ends_and_optional_sections():
    html = year_page(recap(year=2006, breakthroughs=[], remix_share_before=None, most_charted=[],
                           labels=[], djs=[], folded=0), [2006, 2007])
    assert 'Breakthrough' not in html and 'Most charted' not in html and 'Top labels' not in html
    assert 'in 2005' not in html and 'href="/2005/"' not in html and 'href="/2007/"' in html
    assert 'early 2021' in year_page(recap(year=2020, folded=250), [2019, 2020])


def test_year_banner_goes_first_in_body_once_then_replaced():
    home = '<body class="site">\n    <a class="github-corner"></a>\n'
    once = with_year_links(home, [2006, 2007])
    assert once.count('<!-- years -->') == 1 and 'href="/2007/"' in once
    assert once.index('<!-- years -->') < once.index('github-corner')
    again = with_year_links(once, [2006, 2007, 2008])
    assert again.count('<!-- years -->') == 1 and 'href="/2008/"' in again
    assert with_year_links(again, [2006, 2007, 2008]) == again


def test_year_banner_moves_an_older_block_to_the_top():
    old = '<body class="site">\n<p>x</p>\n          <!-- years --><p class="years">old</p><!-- /years -->\n</div>'
    moved = with_year_links(old, [2006])
    assert 'old' not in moved and moved.count('<!-- years -->') == 1
    assert moved.index('<!-- years -->') < moved.index('<p>x</p>')


def test_year_page_has_banner_with_current_year_marked():
    html = year_page(recap(), [2007, 2008, 2009])
    assert html.index('class="years-banner"') < html.index('class="crumbs"')
    assert '<a href="/2008/" aria-current="page">2008</a>' in html


def test_sitemap_roundtrip():
    xml = sitemap({'/': '2026-12-04', '/2008/': '2026-12-01'})
    assert old_lastmods(xml) == {'/': '2026-12-04', '/2008/': '2026-12-01'}
    assert '<loc>https://residentarchive.com/2008/</loc>' in xml


def test_llms_years_section_added_then_replaced():
    text = '# RA\n\n## Links\n\n- x\n\n## Playlists\n\n- p\n'
    once = with_llms_years(text, [2006, 2007])
    assert once.index('## Years') < once.index('## Playlists')
    assert '[RA: 2007 in review](https://residentarchive.com/2007/)' in once
    twice = with_llms_years(once, [2006, 2007])
    assert twice == once and twice.count('## Years') == 1
