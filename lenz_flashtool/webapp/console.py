r'''
 _     _____ _   _ _____   _____ _   _  ____ ___  ____  _____ ____  ____
| |   | ____| \ | |__  /  | ____| \ | |/ ___/ _ \|  _ \| ____|  _ \/ ___|
| |   |  _| |  \| | / /   |  _| |  \| | |  | | | | | | |  _| | |_) \___ \
| |___| |___| |\  |/ /_   | |___| |\  | |__| |_| | |_| | |___|  _ < ___) |
|_____|_____|_| \_/____|  |_____|_| \_|\____\___/|____/|_____|_| \_|____/


Terminal output of the ``server`` command: the start screen and one line for every event.

The events are ordinary log records of this package. Colours are used only in a terminal, and not if NO_COLOR is set.

Author:
    LENZ ENCODERS, 2020-2026
'''
import collections
import contextlib
import logging
import sys
import time
from pathlib import Path
from typing import Deque, Dict, Iterator, List, Optional, Sequence, TextIO, Tuple

from .. import __version__
from ..utils.banner import print_banner, use_colour
from ..utils.termcolors import TermColors

_LINK = '\033[38;5;75m' + TermColors.UNDERLINE
_MAX_EVENTS = 200
_ASCII = str.maketrans({'●': '*', '▲': '!', '✕': 'x', '→': '>', '′': "'", '″': '"', '°': ' '})
_MARKS = {
    logging.INFO: ('●', TermColors.LightGreen),
    logging.WARNING: ('▲', TermColors.LightYellow),
    logging.ERROR: ('✕', TermColors.LightRed),
}


def _paint(text: str, colour: str, stream: TextIO) -> str:
    return f'{colour}{text}{TermColors.ENDC}' if use_colour(stream) else text


def _write(text: str, stream: TextIO) -> None:
    try:
        text.encode(stream.encoding or 'ascii')
    except UnicodeEncodeError:  # for example a Windows console with an old code page
        text = text.translate(_ASCII).encode('ascii', 'replace').decode()
    print(text, file=stream, flush=True)


def print_start(urls: Sequence[str], backups: Path, simulated: bool, code: Optional[str] = None) -> None:
    """Prints the LENZ banner, the addresses of the page, its access code and what is worth knowing before opening it."""
    out = sys.stdout
    print_banner('Encoder web page' + (' (demo)' if simulated else ''), __version__)
    folder = str(backups).replace(str(Path.home()), '~', 1)
    rows: List[Tuple[str, str]] = [
        *((('' if i else 'Page'), _paint(url, _LINK, out)) for i, url in enumerate(urls)),
        *([('Code', _paint(code, TermColors.BOLD, out)), ('Network', 'open to other devices, not encrypted')] if code else []),
        ('FlashTool', 'simulated' if simulated else 'connects when the page opens'),
        ('Backups', 'temporary, deleted at the end' if simulated else folder),
        ('Stop', 'Ctrl+C'),
    ]
    for name, value in rows:
        _write(f'{_paint(name.ljust(11), TermColors.GRAY, out)}{value}', out)
    _write('', out)


def print_error(text: str) -> None:
    """Prints an error to stderr."""
    _write(_paint(text, TermColors.LightRed, sys.stderr), sys.stderr)


class _EventHandler(logging.Handler):
    """Prints records as 'time, mark, title: details'."""

    def emit(self, record: logging.LogRecord) -> None:
        try:
            out = sys.stdout
            mark, colour = _MARKS[min(logging.ERROR, max(logging.INFO, record.levelno // 10 * 10))]
            title, colon, details = record.getMessage().partition(': ')
            clock = _paint(time.strftime('%H:%M:%S', time.localtime(record.created)), TermColors.GRAY, out)
            title = _paint(title, TermColors.BOLD + (colour if record.levelno > logging.INFO else ''), out)
            _write(f'{clock}  {_paint(mark, colour, out)} {title}{colon}{details}', out)
        except Exception:
            self.handleError(record)


class EventLog(logging.Handler):
    """Keeps the newest records for the log on the page."""

    def __init__(self) -> None:
        super().__init__()
        self._events: Deque[Dict[str, str]] = collections.deque(maxlen=_MAX_EVENTS)

    def emit(self, record: logging.LogRecord) -> None:
        clock = time.strftime('%H:%M:%S', time.localtime(record.created))
        self._events.append({'time': clock, 'level': record.levelname, 'text': record.getMessage()})

    def newest(self) -> List[Dict[str, str]]:
        """Returns the records, the oldest first."""
        with self.lock:  # logging holds it during emit
            return list(self._events)


@contextlib.contextmanager
def events_in_terminal(*others: logging.Handler) -> Iterator[None]:
    """Shows the events of the web page, and only those, while the context is active. ``others`` get them too."""
    library = logging.getLogger('lenz_flashtool')
    webapp = logging.getLogger(__package__)
    # The FlashTool class logs its own errors. The page reports the same ones, so they would appear twice
    handlers = ((library, logging.NullHandler()), (webapp, _EventHandler()), *((webapp, other) for other in others))
    level = webapp.level
    webapp.setLevel(logging.INFO)
    for logger, handler in handlers:
        logger.addHandler(handler)
    try:
        yield
    finally:
        for logger, handler in handlers:
            logger.removeHandler(handler)
        webapp.setLevel(level)
