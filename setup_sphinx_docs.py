"""
Build the documentation: docs/ -> docs/_build/html

    pip install -e ".[docs]"
    python setup_sphinx_docs.py        # add -W to stop at a warning

The pages, styles and pictures are edited in docs/. This script only builds them and never changes them.
"""
import shutil
import subprocess
import sys
from pathlib import Path

DOCS = Path(__file__).resolve().parent / 'docs'
BUILD = DOCS / '_build'


def main():
    """Build all pages from scratch. Extra arguments go to sphinx-build."""
    shutil.rmtree(BUILD / 'html', ignore_errors=True)  # no pages that were renamed or deleted
    command = [sys.executable, '-m', 'sphinx', '-b', 'html', '-E', '-a', '-d', str(BUILD / 'doctrees')]
    return subprocess.run(command + sys.argv[1:] + [str(DOCS), str(BUILD / 'html')]).returncode


if __name__ == '__main__':
    sys.exit(main())
