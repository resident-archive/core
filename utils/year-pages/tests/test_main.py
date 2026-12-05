import gzip
import json

from recap.__main__ import main

HOME = '<html><body class="site">\n    <p>of those songs … sorted by year.</p>\n</body></html>'


def make_site(tmp_path):
    site = tmp_path / 'site'
    site.mkdir()
    (site / 'index.html').write_text(HOME)
    (site / 'sitemap.xml').write_text(
        '<urlset><url><loc>https://residentarchive.com/</loc><lastmod>2026-12-01</lastmod></url></urlset>')
    (site / 'llms.txt').write_text('# RA\n\n## Playlists\n\n- p\n')
    data = tmp_path / 'data'
    data.mkdir()
    with gzip.open(data / 'any_tracks.jsonl.gz', 'wt') as f:
        for i, year in enumerate([2006, 2007, 2007, 2021]):
            f.write(json.dumps({'id': {'N': str(i)}, 'name': {'S': f'Artist {i} - Song'},
                                'release_date_year': {'N': str(year)},
                                'spotify_track': {'S': f'spotify:track:t{i}'}}) + '\n')
    with gzip.open(data / 'ra_playlists.jsonl.gz', 'wt') as f:
        f.write(json.dumps({'year': {'N': '2007'}, 'num': {'N': '1'}, 'spotify_playlist': {'S': 'p7'}}) + '\n')
    return site, data


def test_build_then_rerun_changes_nothing(tmp_path):
    site, data = make_site(tmp_path)
    main(['--site', str(site), '--from-backup', str(data), '--date', '2026-12-04'])
    assert sorted(p.name for p in site.iterdir() if p.is_dir()) == ['2006', '2007', '2020']
    home = (site / 'index.html').read_text()
    assert home.count('<!-- years -->') == 1 and 'href="/2020/"' in home
    xml = (site / 'sitemap.xml').read_text()
    assert '<loc>https://residentarchive.com/2007/</loc>\n    <lastmod>2026-12-04</lastmod>' in xml
    assert '## Years' in (site / 'llms.txt').read_text()
    before = {p: p.read_text() for p in site.rglob('*') if p.is_file()}

    main(['--site', str(site), '--from-backup', str(data), '--date', '2026-12-04'])
    assert {p: p.read_text() for p in site.rglob('*') if p.is_file()} == before


def test_rebuild_next_day_keeps_unchanged_dates(tmp_path):
    site, data = make_site(tmp_path)
    main(['--site', str(site), '--from-backup', str(data), '--date', '2026-12-04'])
    main(['--site', str(site), '--from-backup', str(data), '--date', '2026-12-05'])
    xml = (site / 'sitemap.xml').read_text()
    # the homepage did not change on the second run; year pages did (new random picks)
    assert '<loc>https://residentarchive.com/</loc>\n    <lastmod>2026-12-04</lastmod>' in xml
