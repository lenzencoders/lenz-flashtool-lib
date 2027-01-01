# Configuration file for the Sphinx documentation builder.
# https://www.sphinx-doc.org/en/master/usage/configuration.html

import re
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))  # autodoc documents this copy of the library, not an installed one
sys.path.insert(0, str(ROOT / 'docs' / '_ext'))

# -- Project information -----------------------------------------------------

project = 'lenz-flashtool'
copyright = f'{date.today().year}, LENZ Encoders'
author = 'LENZ Encoders'
# The version is only in lenz_flashtool/__init__.py. Read as text, so that the library is not imported here.
release = re.search(r'^__version__ = "([^"]+)"', (ROOT / 'lenz_flashtool' / '__init__.py').read_text(encoding='utf-8'), re.M).group(1)

# -- General configuration ---------------------------------------------------

extensions = [
    'sphinx.ext.autodoc',
    'sphinx.ext.napoleon',
    'sphinx_autodoc_typehints',
    'sphinx_copybutton',
    'sphinx_design',
    'biss_tables',  # docs/_ext
    'site_files',  # docs/_ext
]
templates_path = ['_templates']
exclude_patterns = ['_build', 'Thumbs.db', '.DS_Store']
language = 'en'

sys.setrecursionlimit(2000)  # avoids theme errors

# -- Options for HTML output -------------------------------------------------

html_theme = 'pydata_sphinx_theme'
html_static_path = ['_static']
html_css_files = ['custom.css']
html_js_files = ['custom.js']
html_favicon = '_static/favicon.ico'
html_baseurl = 'https://flashtool.lenzencoders.com/'  # for search engines
html_show_sourcelink = False
html_copy_source = False

# Code highlighting (overridden by custom.css token colors)
pygments_style = 'default'
pygments_dark_style = 'github-dark'

html_theme_options = {
    'logo': {
        'text': 'lenz-flashtool',
        'alt_text': 'lenz-flashtool',
    },
    'navbar_start': ['navbar-logo', 'version'],  # version: docs/_templates
    'navbar_center': ['section-nav'],  # docs/_templates
    'navbar_end': ['theme-switcher', 'navbar-icon-links'],
    'use_edit_page_button': False,
    'icon_links': [
        {'name': 'GitHub', 'url': 'https://github.com/lenzencoders/lenz-flashtool-lib', 'icon': 'fa-brands fa-github'},
        {'name': 'PyPI', 'url': 'https://pypi.org/project/lenz-flashtool/', 'icon': 'fa-brands fa-python'},
    ],
}

html_sidebars = {
    '**': ['globaltoc.html'],  # the whole tree, with the sections of the present page
}

# -- Old addresses -----------------------------------------------------------

# The pages that were online until 2026, so that old links and search results still work.
# old page: (new page, {old section: new page#section}). A section that is not listed keeps its name.
site_redirects = {
    'getting_started': ('start/quickstart', {
        'what-is-lenz-flashtool': 'index#what-is-lenz-flashtool',
        'about-lenz-encoders': 'index#about-lenz-encoders',
        'contributing': 'help/contact#contributing',
        'license': 'help/contact#license',
        'contact': 'help/contact#contact',
    }),
    'installation': ('start/installation', {
        'connecting-an-encoder': 'start/connecting',
        'channel-2-lenz-encoder': 'start/connecting#channel-2-lenz-encoder',
        'channel-1-reference-encoder': 'start/connecting#channel-1-reference-encoder',
        'troubleshooting': 'help/troubleshooting',
    }),
    'usage': ('index#guides', {
        'usage': 'index#guides',
        'firmware-update': 'guides/firmware_update',
        'calibration': 'guides/calibration',
        'zeroing': 'guides/settings#zeroing',
        'change-the-encoder-direction-sensing': 'guides/settings#change-the-encoder-direction-sensing',
        'set-the-encoder-resolution-to-24-bits': 'guides/settings#set-the-encoder-resolution',
    }),
    'api': ('reference/api/library', {}),
    'FlashTool': ('reference/api/flashtool', {}),
    'BiSS': ('reference/api/biss', {}),
    'EncProc': ('reference/api/encproc', {}),
    'utils': ('reference/api/utils', {}),
    'testing': ('reference/api/testing', {}),
    'BiSS CLI': ('reference/api/cli', {}),
}
