r'''
 _     _____ _   _ _____   _____ _   _  ____ ___  ____  _____ ____  ____
| |   | ____| \ | |__  /  | ____| \ | |/ ___/ _ \|  _ \| ____|  _ \/ ___|
| |   |  _| |  \| | / /   |  _| |  \| | |  | | | | | | |  _| | |_) \___ \
| |___| |___| |\  |/ /_   | |___| |\  | |__| |_| | |_| | |___|  _ < ___) |
|_____|_____|_| \_/____|  |_____|_| \_|\____\___/|____/|_____|_| \_|____/


HTTP server behind ``lenz-flashtool-cli server``.

It serves one page, two JSON routes that read and one that selects the channel, to this computer only.

Author:
    LENZ ENCODERS, 2020-2026
'''
import argparse
import json
import logging
import os
import socketserver
import sys
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .client import DamagedReplyError, NoEncoderError, NoReplyError, ReadError
from .session import ConnectionFailedError, EncoderSession, RestartNeededError, connect_flashtool, connect_simulator

logger = logging.getLogger(__name__)

HOST = '127.0.0.1'
DEFAULT_PORT = 8420
_STATIC_DIR = Path(__file__).parent / 'static'
_STATIC_FILES = {
    '/': ('index.html', 'text/html; charset=utf-8'),
    '/app.js': ('app.js', 'text/javascript; charset=utf-8'),
    '/style.css': ('style.css', 'text/css; charset=utf-8'),
}
_ERROR_CODES = {
    ConnectionFailedError: 'connection',
    NoEncoderError: 'no_encoder',
    NoReplyError: 'no_reply',
    DamagedReplyError: 'damaged_reply',
    RestartNeededError: 'restart_needed',
}
_MAX_REQUEST_SIZE = 1000


class EncoderServer(ThreadingHTTPServer):
    """Serves the page for one encoder session."""

    # On Windows this option would let two servers share one port
    allow_reuse_address = os.name != 'nt'

    def __init__(self, session: EncoderSession, port: int = DEFAULT_PORT) -> None:
        self.session = session
        super().__init__((HOST, port), _Handler)

    def server_bind(self) -> None:
        # HTTPServer would look up this computer's network name, which can take seconds
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]

    @property
    def url(self) -> str:
        return f'http://localhost:{self.server_port}'


class _Handler(BaseHTTPRequestHandler):
    server: EncoderServer

    def do_GET(self) -> None:  # noqa: N802
        if not self._is_own_host():
            self.send_error(HTTPStatus.FORBIDDEN)
            return
        path = self.path.split('?')[0]
        if path in _STATIC_FILES:
            name, content_type = _STATIC_FILES[path]
            self._send(HTTPStatus.OK, (_STATIC_DIR / name).read_bytes(), content_type)
        elif path == '/api/registers':
            self._send_reading(self.server.session.read_registers)
        elif path == '/api/live':
            self._send_reading(self.server.session.read_live)
        else:
            self.send_error(HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:  # noqa: N802
        # Browsers name the sending page in Origin, so other websites cannot switch the channel
        if not self._is_own_host() or self.headers.get('Origin') != f'http://{self.headers["Host"]}':
            self.send_error(HTTPStatus.FORBIDDEN)
            return
        if self.path != '/api/channel':
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        try:
            size = int(self.headers.get('Content-Length', 0))
            request = json.loads(self.rfile.read(size)) if 0 < size <= _MAX_REQUEST_SIZE else None
            channel, restart = request['channel'], request.get('restart_encoders', False)
            if type(channel) is not int or channel not in (1, 2) or not isinstance(restart, bool):
                raise ValueError('Invalid channel request')
        except (ValueError, TypeError, KeyError, AttributeError):
            self.send_error(HTTPStatus.BAD_REQUEST)
            return

        def select() -> Dict[str, int]:
            self.server.session.select_channel(channel, restart)
            return {'channel': channel}
        self._send_reading(select)

    def _is_own_host(self) -> bool:
        # A foreign host name means that another website points its own domain at this server
        return self.headers.get('Host') in (f'{name}:{self.server.server_port}' for name in ('localhost', HOST))

    def _send_reading(self, read: Callable[[], Any]) -> None:
        try:
            status, content = HTTPStatus.OK, read()
        except ReadError as e:
            status = HTTPStatus.CONFLICT if isinstance(e, RestartNeededError) else HTTPStatus.SERVICE_UNAVAILABLE
            content = {'error': _ERROR_CODES[type(e)], 'detail': str(e), 'channel': self.server.session.channel}
        self._send(status, json.dumps(content).encode(), 'application/json')

    def _send(self, status: HTTPStatus, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Security-Policy', "default-src 'self'")
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: Any) -> None:
        logger.debug(format, *args)


def main(argv: Optional[List[str]] = None) -> int:
    """Runs the ``server`` command and returns its exit code."""
    parser = argparse.ArgumentParser(
        prog='lenz-flashtool-cli server',
        description='Show all parameters of the connected encoder in a web page on this computer.',
    )
    parser.add_argument('--demo', action='store_true', help='use a simulated encoder, no FlashTool needed')
    parser.add_argument('--port', type=int, default=DEFAULT_PORT, help='web page port (default: %(default)s)')
    parser.add_argument('--no-browser', action='store_true', help='do not open the browser')
    args = parser.parse_args(argv)

    session = EncoderSession(connect_simulator if args.demo else connect_flashtool, simulated=args.demo)
    try:
        server = EncoderServer(session, args.port)
    except (OSError, OverflowError) as e:
        print(f'Cannot use port {args.port}: {e}\nTry another one, for example --port {args.port + 1}', file=sys.stderr)
        return 1

    with server:
        print(f'Encoder page: {server.url}' + (' (simulated encoder)' if args.demo else ''))
        print('Press Ctrl+C to stop.', flush=True)
        if not args.no_browser:
            webbrowser.open(server.url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print()
        finally:
            session.close()
    return 0
