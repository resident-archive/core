"""HTML for residentarchive.com/<year>/, and the edits that link the pages
from the homepage, sitemap.xml and llms.txt."""
import json
import re
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

SITE = 'https://residentarchive.com'
YEARS_START, YEARS_END = '<!-- years -->', '<!-- /years -->'
_BODY = '<body class="site">\n'

_env = Environment(loader=FileSystemLoader(Path(__file__).with_name('templates')),
                   autoescape=select_autoescape(['html']), trim_blocks=True, lstrip_blocks=True)
_env.filters['n'] = lambda x: f'{x:,}'


def description(r):
    top = ', '.join(name for name, _ in r.top_artists[:3])
    return (f'{r.total:,} tracks charted on Resident Advisor in {r.year}, '
            f'{r.on_spotify:,} on Spotify. Top artists: {top}.')


def year_page(r, years):
    i = years.index(r.year)
    return _env.get_template('year.html').render(
        r=r, site=SITE, description=description(r), jsonld=_jsonld(r), banner=years_banner(years, r.year),
        share=round(100 * r.on_spotify / r.total),
        prev=years[i - 1] if i else None, next=years[i + 1] if i + 1 < len(years) else None)


def _jsonld(r):
    data = {'@context': 'https://schema.org', '@type': 'CollectionPage',
            'name': f'RA: {r.year} in review', 'url': f'{SITE}/{r.year}/', 'description': description(r),
            'isPartOf': {'@id': f'{SITE}/#website'},
            'hasPart': [{'@type': 'MusicPlaylist', 'name': name, 'url': f'https://open.spotify.com/playlist/{pid}'}
                        for name, pid in r.playlists]}
    return json.dumps(data, ensure_ascii=False).replace('<', '\\u003c')  # never closes the <script>


def years_banner(years, current=None):
    """The strip of year links across the top of every page."""
    links = ''.join(f'<a href="/{y}/" aria-current="page">{y}</a>' if y == current else f'<a href="/{y}/">{y}</a>'
                    for y in years)
    return f'<nav class="years-banner"><span>Years in review</span>{links}</nav>'


def with_year_links(index_html, years):
    """Put the year banner first in the homepage body, replacing (or moving) the one already there."""
    block = f'{YEARS_START}{years_banner(years)}{YEARS_END}'
    pattern = r'[ \t]*' + re.escape(YEARS_START) + '.*?' + re.escape(YEARS_END) + r'\n?'
    index_html = re.sub(pattern, '', index_html, flags=re.S)
    if index_html.count(_BODY) != 1:
        raise ValueError('homepage changed: cannot find where to add the year links')
    return index_html.replace(_BODY, _BODY + '    ' + block + '\n')


def old_lastmods(sitemap_xml):
    return dict(re.findall(r'<loc>' + re.escape(SITE) + r'(\S*?)</loc>\s*<lastmod>([\d-]+)</lastmod>',
                           sitemap_xml))


def sitemap(lastmods):
    urls = ''.join(f'  <url>\n    <loc>{SITE}{path}</loc>\n    <lastmod>{day}</lastmod>\n  </url>\n'
                   for path, day in lastmods.items())
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' + urls + '</urlset>\n')


def with_llms_years(text, years):
    section = ('## Years\n\nOne recap page per year: top artists, breakthrough artists, remix share '
               'and random picks.\n\n' + ''.join(f'- [RA: {y} in review]({SITE}/{y}/)\n' for y in years) + '\n')
    start = text.find('## Years\n')
    if start == -1:
        start = end = text.index('## Playlists')
    else:
        end = text.index('## ', start + 3)
    return text[:start] + section + text[end:]
