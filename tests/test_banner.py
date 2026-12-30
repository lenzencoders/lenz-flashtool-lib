"""Tests for the LENZ banner."""
import io

import pytest

from lenz_flashtool import print_banner
from lenz_flashtool.utils.banner import banner


class Stream(io.TextIOWrapper):
    def __init__(self, encoding='utf-8', is_terminal=True):
        super().__init__(io.BytesIO(), encoding=encoding, newline='')
        self.is_terminal = is_terminal

    def isatty(self):
        return self.is_terminal

    def text(self):
        self.seek(0)
        return self.read()


@pytest.fixture(autouse=True)
def terminal(monkeypatch):
    monkeypatch.delenv('NO_COLOR', raising=False)
    monkeypatch.setenv('TERM', 'xterm-256color')


def test_terminal():
    stream = Stream()
    print_banner('Firmware update', '1.2.3', file=stream)
    text = stream.text()
    assert '\033[38;2;' in text and '█' in text and 'Firmware update  ·  v1.2.3' in text


@pytest.mark.parametrize('name, value, coloured', [
    ('NO_COLOR', '1', False), ('NO_COLOR', '', True), ('TERM', 'dumb', False), ('TERM', 'xterm', True)])
def test_environment(monkeypatch, name, value, coloured):
    monkeypatch.setenv(name, value)
    assert ('\033[' in banner(stream=Stream())) == coloured


def test_pipe_has_no_colours():
    assert '\033[' not in banner('x', '1', stream=Stream(is_terminal=False))


@pytest.mark.parametrize('encoding', ['ascii', 'cp1251', 'cp1252'])
def test_old_code_pages(encoding):
    stream = Stream(encoding)
    print_banner('Firmware update', '1.2.3', file=stream)
    text = stream.text()
    assert text.replace('\033', '').isascii() and 'INDUCTIVE ENCODERS' in text


@pytest.mark.parametrize('subtitle, version, footer', [('A', '1', 'A  ·  v1'), ('A', '', 'A'), ('', '1', 'v1')])
def test_footer(subtitle, version, footer):
    assert banner(subtitle, version, stream=Stream(is_terminal=False)).splitlines()[-2] == footer


def test_nothing_to_say():
    assert banner(stream=Stream(is_terminal=False)).splitlines()[-1].startswith('LENZ ENCODERS, 2020-')
