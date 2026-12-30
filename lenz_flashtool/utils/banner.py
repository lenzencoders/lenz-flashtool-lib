r'''
 _     _____ _   _ _____   _____ _   _  ____ ___  ____  _____ ____  ____
| |   | ____| \ | |__  /  | ____| \ | |/ ___/ _ \|  _ \| ____|  _ \/ ___|
| |   |  _| |  \| | / /   |  _| |  \| | |  | | | | | | |  _| | |_) \___ \
| |___| |___| |\  |/ /_   | |___| |\  | |__| |_| | |_| | |___|  _ < ___) |
|_____|_____|_| \_/____|  |_____|_| \_|\____\___/|____/|_____|_| \_|____/


Renders the LENZ wordmark for CLI entry points, with graceful degradation:

* full Unicode + 24-bit colour on a modern UTF-8 TTY
* Unicode, no colour when piped, under NO_COLOR, or on a dumb terminal
* pure ASCII when the stream encoding cannot represent block glyphs
  (legacy Windows consoles: cp1251, cp1252, ...)

    from lenz_flashtool import print_banner

    print_banner("Firmware Update & Calibration", "1.4.2")

Preview: python -m lenz_flashtool.utils.banner
'''

from __future__ import annotations
import datetime
import os
import sys

__all__ = ["banner", "print_banner"]

_COPYRIGHT = f"LENZ ENCODERS, 2020-{datetime.date.today().year}"
_TAGLINE = "I N D U C T I V E   E N C O D E R S"

# 9 rows, 43 columns.
_STAATLICHES = (
    " ███       ████████   ███   ███  █████████",
    " ███       ███▀▀▀▀▀   ███▄  ███  ▀▀▀▀▀▀███",
    " ███       ███        ████▄ ███       ███▀",
    " ███       ███▄▄▄▄▄   █████ ███      ███▀ ",
    " ███       ████████   █████████     ███▀  ",
    " ███       ███▀▀▀▀▀   ███▀█████    ███▀   ",
    " ███       ███        ███ ▀████   ███▀    ",
    " ███▄▄▄▄▄  ███▄▄▄▄▄   ███  ▀███  ████▄▄▄▄▄",
    " ████████  ████████   ███   ███  █████████",
)

_ASCII = (
    " _     _____ _   _ _____ ",
    "| |   | ____| \\ | |__  / ",
    "| |   |  _| |  \\| | / /  ",
    "| |___| |___| |\\  |/ /_  ",
    "|_____|_____|_| \\_/____| ",
)

# 24-bit gradient, dark -> light, one colour per wordmark row.
_RAMP = ((0, 78, 116), (0, 92, 133), (0, 106, 150), (0, 120, 167), (0, 134, 184),
         (10, 148, 200), (32, 162, 214), (58, 176, 227), (86, 190, 238))

_RESET = "\033[0m"
_DIM = "\033[2m"


def _rgb(c) -> str:
    return "\033[38;2;{};{};{}m".format(*c)


def _encodable(text: str, stream) -> bool:
    enc = getattr(stream, "encoding", None) or "ascii"
    try:
        text.encode(enc)
    except (UnicodeEncodeError, LookupError):
        return False
    return True


def use_colour(stream) -> bool:
    """Return True if *stream* is a terminal that shows colours and NO_COLOR is not set."""
    if os.environ.get("NO_COLOR"):  # empty means not set, see no-color.org
        return False
    if os.environ.get("TERM") == "dumb":
        return False
    return bool(getattr(stream, "isatty", lambda: False)())


def banner(subtitle: str = "", version: str = "", *, stream=None,
           colour: "bool | None" = None, unicode: "bool | None" = None) -> str:
    """Return the banner as a string. Capabilities are sniffed from *stream*."""
    stream = sys.stdout if stream is None else stream

    if unicode is None:
        unicode = _encodable("".join(_STAATLICHES) + _TAGLINE + "─·", stream)
    if colour is None:
        colour = use_colour(stream)

    art = _STAATLICHES if unicode else _ASCII
    tagline = _TAGLINE if unicode else "INDUCTIVE ENCODERS"
    width = max(max(len(k) for k in art), len(tagline))
    rule = ("─" if unicode else "-") * width
    sep = "  ·  " if unicode else "  |  "

    footer = subtitle
    if version:
        footer = "{}{}v{}".format(footer, sep if footer else "", version)

    if not colour:
        rows = list(art) + [tagline.center(width), rule]
        if footer:
            rows.append(footer)
        rows.append(_COPYRIGHT)
        return "\n".join(rows)

    out = [_rgb(_RAMP[min(i, len(_RAMP) - 1)]) + row + _RESET for i, row in enumerate(art)]
    out.append(_rgb(_RAMP[-1]) + tagline.center(width) + _RESET)
    out.append(_DIM + rule + _RESET)
    if footer:
        out.append(footer)
    out.append(_DIM + _COPYRIGHT + _RESET)
    return "\n".join(out)


def print_banner(subtitle: str = "", version: str = "", *, file=None) -> None:
    file = sys.stdout if file is None else file
    print('\n' + banner(subtitle, version, stream=file), file=file)
    print(file=file, flush=True)


if __name__ == "__main__":
    print_banner("Banner preview")
