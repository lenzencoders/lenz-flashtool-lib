r'''
 _     _____ _   _ _____   _____ _   _  ____ ___  ____  _____ ____  ____
| |   | ____| \ | |__  /  | ____| \ | |/ ___/ _ \|  _ \| ____|  _ \/ ___|
| |   |  _| |  \| | / /   |  _| |  \| | |  | | | | | | |  _| | |_) \___ \
| |___| |___| |\  |/ /_   | |___| |\  | |__| |_| | |_| | |___|  _ < ___) |
|_____|_____|_| \_/____|  |_____|_| \_|\____\___/|____/|_____|_| \_|____/


HTTP server behind ``lenz-flashtool-cli server``.

It serves one page, six JSON routes that read, and eleven that change something in the FlashTool, the encoder or the
backups. Only this computer can open it, unless ``--lan`` is given. Then other devices need an access code.

Author:
    LENZ ENCODERS, 2020-2026
'''
import argparse
import errno
import json
import logging
import os
import socket
import socketserver
import tempfile
import time
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple
from urllib.parse import parse_qs, urlsplit

from .. import __version__
from .access import AccessCode, network_urls
from .backups import DEFAULT_FOLDER, BackupError, BackupFolder
from .client import BANKS, MODES, DamagedReplyError, NoEncoderError, NoReplyError, ReadError
from .console import EventLog, events_in_terminal, print_error, print_start
from .firmware import FirmwareFileError, FirmwareRefusedError, NoBootloaderError, NotUpdatedError
from .session import ConnectionFailedError, EncoderSession, connect_flashtool, connect_simulator
from .settings import DIRECTIONS, OFFSETS, RESOLUTIONS, NotSavedError, OldFirmwareError, OtherEncoderError

logger = logging.getLogger(__name__)

HOST = '127.0.0.1'
_ALL_NETWORKS = '0.0.0.0'
DEFAULT_PORT = 8420
_STATIC_DIR = Path(__file__).parent / 'static'
_STATIC_FILES = {
    '/': ('index.html', 'text/html; charset=utf-8'),
    '/app.js': ('app.js', 'text/javascript; charset=utf-8'),
    '/style.css': ('style.css', 'text/css; charset=utf-8'),
    '/logo.svg': ('logo.svg', 'image/svg+xml'),
    '/icon.svg': ('icon.svg', 'image/svg+xml'),
}
_ERROR_CODES = {
    ConnectionFailedError: 'connection',
    NoEncoderError: 'no_encoder',
    NoReplyError: 'no_reply',
    DamagedReplyError: 'damaged_reply',
    OtherEncoderError: 'other_encoder',
    OldFirmwareError: 'old_firmware',
    NotSavedError: 'not_saved',
    BackupError: 'backup',
    FirmwareFileError: 'firmware_file',
    FirmwareRefusedError: 'firmware_refused',
    NotUpdatedError: 'not_updated',
    NoBootloaderError: 'no_bootloader',
}
_LOGIN_PAGE = _STATIC_DIR / 'login.html'
_LOGIN_FILES = ('/style.css', '/logo.svg', '/icon.svg')  # they are shown before the code is known
_WRONG_CODE_TIME = 1  # slows down guessing
_PORT_CHECK_TIME = 0.3
_MAX_REQUEST_SIZE = 1000
_MAX_FIRMWARE_SIZE = 1_000_000  # 60 pages are about 280 kB


class EncoderServer(ThreadingHTTPServer):
    """
    Serves the page for one encoder session.

    Args:
        session: The encoder session.
        port: The web page port, or 0 for any free one.
        access: If given, other devices in the network can open the page with this code.
    """

    # On Windows this option would let two servers share one port
    allow_reuse_address = os.name != 'nt'

    def __init__(self, session: EncoderSession, port: int = DEFAULT_PORT, access: Optional[AccessCode] = None) -> None:
        self.session = session
        self.access = access
        self.events = EventLog()
        super().__init__((_ALL_NETWORKS if access else HOST, port), _Handler)

    def server_bind(self) -> None:
        # macOS lets a local server and one for all networks share a port. Then localhost shows one of them only
        port = self.server_address[1]
        if port and self._is_used(port):
            raise OSError(errno.EADDRINUSE, os.strerror(errno.EADDRINUSE))
        # HTTPServer would look up this computer's network name, which can take seconds
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]

    @staticmethod
    def _is_used(port: int) -> bool:
        try:
            socket.create_connection((HOST, port), timeout=_PORT_CHECK_TIME).close()
        except OSError:
            return False
        return True

    @property
    def url(self) -> str:
        return f'http://localhost:{self.server_port}'


class _Handler(BaseHTTPRequestHandler):
    server: EncoderServer

    def do_GET(self) -> None:  # noqa: N802
        if not self._is_own_host():
            self.send_error(HTTPStatus.FORBIDDEN)
            return
        path, query = urlsplit(self.path).path, parse_qs(urlsplit(self.path).query)
        if not self._has_access() and path not in _LOGIN_FILES:
            if path == '/':
                self._send(HTTPStatus.OK, _LOGIN_PAGE.read_bytes(), 'text/html; charset=utf-8')
            else:
                self.send_error(HTTPStatus.UNAUTHORIZED)
        elif path in _STATIC_FILES:
            name, content_type = _STATIC_FILES[path]
            self._send(HTTPStatus.OK, (_STATIC_DIR / name).read_bytes(), content_type)
        elif path == '/api/version':
            self._send(HTTPStatus.OK, json.dumps({'library': __version__}).encode(), 'application/json')
        elif path == '/api/registers':
            self._send_reading(self.server.session.read_registers)
        elif path == '/api/live':
            self._send_reading(self.server.session.read_live)
        elif path == '/api/bank':
            self._send_bank(query)
        elif path == '/api/firmware':
            self._send_reading(lambda: self.server.session.firmware_progress)
        elif path == '/api/states':
            self._send_reading(self.server.session.read_states)
        elif path == '/api/log':
            self._send_reading(lambda: {'events': self.server.events.newest()})
        elif path == '/api/backups':
            self._send_reading(lambda: self.server.session.list_backups(query.get('serial', [None])[0]))
        else:
            self.send_error(HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:  # noqa: N802
        # Browsers name the sending page in Origin, so other websites cannot do any of this
        if not self._is_own_host() or self.headers.get('Origin') != f'http://{self.headers["Host"]}':
            self.send_error(HTTPStatus.FORBIDDEN)
            return
        if self.server.access and self.path == '/login':
            self._log_in(self.server.access)
            return
        if not self._has_access():
            self.send_error(HTTPStatus.UNAUTHORIZED)
            return
        session = self.server.session
        actions: Dict[str, Callable[[], None]] = {
            '/api/restart': session.restart_encoder,
            '/api/reset': session.reset_flashtool,
            '/api/versions': session.read_versions,
            '/api/bootloader': session.start_bootloader,
        }
        actions_with_values: Dict[str, Callable[[Dict[str, Any]], Callable[[], None]]] = {
            '/api/channel': self._channel_selection,
            '/api/mode': self._mode_selection,
            '/api/output': self._output_change,
            '/api/zero': self._encoder_action(session.save_zero),
            '/api/original-zero': self._encoder_action(session.save_original_zero),
            '/api/backup': self._encoder_action(session.back_up),
            '/api/restore': self._restoring,
            '/api/firmware': self._firmware_update,
        }
        try:
            if self.path in actions_with_values:
                action = actions_with_values[self.path](self._read_json(
                    _MAX_FIRMWARE_SIZE if self.path == '/api/firmware' else _MAX_REQUEST_SIZE))
            else:
                action = actions[self.path]
        except KeyError:
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        except ValueError:
            self.send_error(HTTPStatus.BAD_REQUEST)
            return

        def act() -> Dict[str, Any]:
            action()
            return session.flashtool
        self._send_reading(act)

    def _has_access(self) -> bool:
        access = self.server.access
        return access is None or access.is_cookie(self.headers.get('Cookie'), self.server.server_port)

    def _log_in(self, access: AccessCode) -> None:
        try:
            size = int(self.headers.get('Content-Length', 0))
            if not 0 < size <= _MAX_REQUEST_SIZE:
                raise ValueError('Wrong size')
            code = parse_qs(self.rfile.read(size).decode()).get('code', [''])[0]
        except ValueError:
            self.send_error(HTTPStatus.BAD_REQUEST)
            return
        if access.is_code(code):
            logger.info('Access code accepted: %s', self.client_address[0])
            self.send_response(HTTPStatus.SEE_OTHER)
            self.send_header('Set-Cookie', access.cookie(self.server.server_port))
            self.send_header('Location', '/')
            self.send_header('Content-Length', '0')
            self.end_headers()
            return
        logger.warning('Wrong access code: %s', self.client_address[0])
        time.sleep(_WRONG_CODE_TIME)
        page = _LOGIN_PAGE.read_bytes().replace(b'role="alert" hidden', b'role="alert"')
        self._send(HTTPStatus.FORBIDDEN, page, 'text/html; charset=utf-8')

    def _send_bank(self, query: Dict[str, List[str]]) -> None:
        try:
            numbers = {name: int(query.get(name, [''])[0]) for name in ('channel', 'bank')}
            channel, bank = self._choice(numbers, 'channel', (1, 2)), self._choice(numbers, 'bank', BANKS)
        except ValueError:
            self.send_error(HTTPStatus.BAD_REQUEST)
            return
        serial = query.get('serial', [None])[0]
        self._send_reading(lambda: self.server.session.read_bank(channel, serial, bank))

    def _read_json(self, max_size: int) -> Dict[str, Any]:
        size = int(self.headers.get('Content-Length', 0))
        request = json.loads(self.rfile.read(size)) if 0 < size <= max_size else None
        if not isinstance(request, dict):
            raise ValueError('Expected a JSON object')
        return request

    def _channel_selection(self, request: Dict[str, Any]) -> Callable[[], None]:
        channel = self._choice(request, 'channel', (1, 2))
        return lambda: self.server.session.select_channel(channel)

    def _mode_selection(self, request: Dict[str, Any]) -> Callable[[], None]:
        mode = self._choice(request, 'mode', tuple(MODES))
        return lambda: self.server.session.select_mode(mode)

    def _output_change(self, request: Dict[str, Any]) -> Callable[[], None]:
        channel, serial = self._encoder(request)
        resolution = self._choice(request, 'resolution', RESOLUTIONS)
        direction = self._choice(request, 'direction', DIRECTIONS)
        offset = self._choice(request, 'offset', OFFSETS) if request.get('offset') is not None else None
        return lambda: self.server.session.save_output(channel, serial, resolution, direction, offset)

    def _restoring(self, request: Dict[str, Any]) -> Callable[[], None]:
        channel, serial = self._encoder(request)
        name = request.get('name')
        if not isinstance(name, str):
            raise ValueError('Invalid name')
        return lambda: self.server.session.restore(channel, serial, name)

    def _firmware_update(self, request: Dict[str, Any]) -> Callable[[], None]:
        channel, serial = self._encoder(request)
        name, text, nonce = (request.get(key) for key in ('name', 'text', 'nonce'))
        if not (isinstance(name, str) and isinstance(text, str) and isinstance(nonce, str)):
            raise ValueError('Invalid firmware')
        data = bytes.fromhex(nonce)
        return lambda: self.server.session.update_firmware(channel, serial, name, text, data)

    def _encoder_action(self, action: Callable[[int, Optional[str]], None]) -> Callable[[Dict[str, Any]], Callable[[], None]]:
        def with_encoder(request: Dict[str, Any]) -> Callable[[], None]:
            channel, serial = self._encoder(request)
            return lambda: action(channel, serial)
        return with_encoder

    def _encoder(self, request: Dict[str, Any]) -> Tuple[int, Optional[str]]:
        """The encoder that the page shows. An encoder without a serial number has None."""
        serial = request['serial'] if 'serial' in request else 0
        if serial is not None and not isinstance(serial, str):
            raise ValueError('Invalid serial number')
        return self._choice(request, 'channel', (1, 2)), serial

    @staticmethod
    def _choice(request: Dict[str, Any], name: str, choices: Sequence[Any]) -> Any:
        value = request.get(name)
        if type(value) is not type(choices[0]) or value not in choices:  # True and 1.0 are equal to 1
            raise ValueError(f'Invalid {name}')
        return value

    def _is_own_host(self) -> bool:
        # A foreign host name means that another website points its own domain at this server. With an access code
        # this does not help it, because browsers send the cookie only to the name under which the code was typed
        if self.server.access:
            return 'Host' in self.headers
        return self.headers.get('Host') in (f'{name}:{self.server.server_port}' for name in ('localhost', HOST))

    def _send_reading(self, read: Callable[[], Any]) -> None:
        try:
            status, content = HTTPStatus.OK, read()
        except ReadError as e:
            status = HTTPStatus.SERVICE_UNAVAILABLE
            content = {'error': _ERROR_CODES[type(e)], 'detail': str(e), **self.server.session.flashtool}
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
        description='Show all parameters of the connected encoder in a web page.',
    )
    parser.add_argument('--demo', action='store_true', help='use a simulated encoder, no FlashTool needed')
    parser.add_argument('--port', type=int, default=DEFAULT_PORT, help='web page port (default: %(default)s)')
    parser.add_argument('--no-browser', action='store_true', help='do not open the browser')
    parser.add_argument('--lan', action='store_true',
                        help='let other devices in the network open the page with an access code; does not open the browser')
    args = parser.parse_args(argv)

    if not args.demo:
        return _serve(EncoderSession(connect_flashtool, BackupFolder(DEFAULT_FOLDER)), DEFAULT_FOLDER, args)
    with tempfile.TemporaryDirectory(prefix='lenz-demo-backups-') as folder:
        return _serve(EncoderSession(connect_simulator, BackupFolder(Path(folder)), simulated=True), Path(folder), args)


def _serve(session: EncoderSession, backups: Path, args: argparse.Namespace) -> int:
    access = AccessCode() if args.lan else None
    try:
        server = EncoderServer(session, args.port, access)
    except (OSError, OverflowError) as e:
        print_error(f'Cannot use port {args.port}: {e}\nIs the page already running? If not, try --port {args.port + 1}')
        return 1

    with server, events_in_terminal(server.events):
        if access:
            print_start(network_urls(server.server_port) or [server.url], backups, args.demo, access.code)
        else:
            print_start([server.url], backups, args.demo)
        if not (args.no_browser or args.lan):
            webbrowser.open(server.url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print()
        finally:
            session.close()
            logger.info('Stopped')
    return 0
