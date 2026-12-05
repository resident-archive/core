"""Build residentarchive.com/<year>/ into a checkout of the site repo.

    python -m recap --site ../../../resident-archive.github.io [--date 2026-12-04] [--from-backup DIR]

Reads DynamoDB with the AWS credentials of whoever runs it, unless
--from-backup points at the DynamoDB JSON exports. Writes files only;
review and commit the site repo by hand.
"""
import argparse
import datetime
from pathlib import Path

from . import data, render, stats


def main(argv=None):
    parser = argparse.ArgumentParser(prog='python -m recap', description=__doc__.splitlines()[0])
    parser.add_argument('--site', required=True, help='checkout of resident-archive.github.io')
    parser.add_argument('--date', default=datetime.date.today().isoformat(),
                        help='build date: seeds the random picks, dates changed pages')
    parser.add_argument('--from-backup', help='folder with any_tracks.jsonl.gz and ra_playlists.jsonl.gz')
    args = parser.parse_args(argv)
    site = Path(args.site)

    tracks, playlists = data.from_backup(args.from_backup) if args.from_backup else data.from_dynamodb()
    recaps = stats.build(tracks, playlists, seed=args.date)
    years = [r.year for r in recaps]

    sitemap_path = site / 'sitemap.xml'
    old = render.old_lastmods(sitemap_path.read_text()) if sitemap_path.exists() else {}
    home = site / 'index.html'
    lastmods = {'/': _write(home, render.with_year_links(home.read_text(), years), old.get('/'), args.date)}
    for r in recaps:
        path = f'/{r.year}/'
        lastmods[path] = _write(site / str(r.year) / 'index.html', render.year_page(r, years),
                                old.get(path), args.date)
    sitemap_path.write_text(render.sitemap(lastmods))
    llms = site / 'llms.txt'
    llms.write_text(render.with_llms_years(llms.read_text(), years))
    print(f'{len(recaps)} year pages ({years[0]}–{years[-1]}) written to {site}')


def _write(path, html, old_lastmod, today):
    """Write the page if it changed; return its sitemap lastmod."""
    if old_lastmod and path.exists() and path.read_text() == html:
        return old_lastmod
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(html)
    return today


if __name__ == '__main__':
    main()
