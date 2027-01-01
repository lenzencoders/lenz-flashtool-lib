"""Files for the web server, written after the pages: redirects from old addresses, sitemap.xml and robots.txt."""
import json
from html import escape
from pathlib import Path

from sphinx.util import logging

logger = logging.getLogger(__name__)

PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>{title}</title>
<link rel="canonical" href="{canonical}">
<script>
const sections = {sections};
const section = location.hash.slice(1);
const page = {page};
location.replace(Object.hasOwn(sections, section) ? sections[section] : section ? page.split('#')[0] + location.hash : page);
</script>
<noscript><meta http-equiv="refresh" content="0; url={href}"></noscript>
</head>
<body><p>This page has moved to <a href="{href}">{title}</a>.</p></body>
</html>
"""


def address(app, target):
    """Returns the address of 'page' or 'page#section', from the main folder."""
    page, _, section = target.partition('#')
    if page not in app.env.found_docs:
        logger.warning('redirect to a page that does not exist: %s', target)
    return app.builder.get_target_uri(page) + (f'#{section}' if section else '')


def write_site_files(app, exception):
    """Writes the files into the finished HTML folder."""
    if exception or app.builder.name != 'html':
        return
    out, base = Path(app.outdir), app.config.html_baseurl
    for old, (new, sections) in app.config.site_redirects.items():
        if old in app.env.found_docs:
            logger.warning('no redirect from %s, because this page exists', old)
            continue
        page = address(app, new)
        (out / f'{old}.html').write_text(PAGE.format(
            title=escape(app.env.titles[new.partition('#')[0]].astext()), href=escape(page), canonical=escape(base + page.partition('#')[0]),
            page=json.dumps(page), sections=json.dumps({name: address(app, target) for name, target in sections.items()})), encoding='utf-8')
    urls = ''.join(f'<url><loc>{escape(base + app.builder.get_target_uri(page))}</loc></url>\n' for page in sorted(app.env.found_docs))
    (out / 'sitemap.xml').write_text('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
                                     f'{urls}</urlset>\n', encoding='utf-8')
    (out / 'robots.txt').write_text(f'User-agent: *\nAllow: /\n\nSitemap: {base}sitemap.xml\n', encoding='utf-8')


def setup(app):
    """Registers the setting site_redirects: {old page: (new page, {old section: new page#section})}."""
    app.add_config_value('site_redirects', {}, 'html')
    app.connect('build-finished', write_site_files)
    return {'parallel_read_safe': True}
