# Configuration file for the Sphinx documentation builder.
# https://www.sphinx-doc.org/en/master/usage/configuration.html

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))  # autodoc documents this copy of the library, not an installed one

# -- Project information -----------------------------------------------------

project = 'lenz-flashtool'
copyright = '2026, LENZ Encoders'
author = 'LENZ Encoders'
# The version is only in lenz_flashtool/__init__.py. Read as text, so that the library is not imported here.
release = re.search(r'^__version__ = "([^"]+)"', (ROOT / 'lenz_flashtool' / '__init__.py').read_text(encoding='utf-8'), re.M).group(1)

# -- General configuration ---------------------------------------------------

extensions = [
    'sphinx.ext.autodoc',
    'sphinx.ext.napoleon',
    'sphinx_autodoc_typehints',
    'sphinx_design',
]
exclude_patterns = ['_build', 'Thumbs.db', '.DS_Store']
language = 'en'

sys.setrecursionlimit(2000)  # avoids theme errors

# -- Options for HTML output -------------------------------------------------

html_theme = 'pydata_sphinx_theme'
html_static_path = ['_static']
html_css_files = ['custom.css']
html_js_files = ['custom.js']
html_favicon = '_static/favicon.ico'

# Code highlighting (overridden by custom.css token colors)
pygments_style = 'default'
pygments_dark_style = 'github-dark'

html_theme_options = {
    'logo': {
        'text': 'lenz-flashtool',
        'alt_text': 'lenz-flashtool',
    },
    'navbar_start': ['navbar-logo'],
    'navbar_center': ['navbar-nav'],
    'navbar_end': ['theme-switcher', 'navbar-icon-links'],
    'show_nav_level': 3,  # show methods in the sidebar
    'use_edit_page_button': False,
    'icon_links': [],
}

html_sidebars = {
    '**': ['sidebar-nav-bs', 'globaltoc.html'],
}
