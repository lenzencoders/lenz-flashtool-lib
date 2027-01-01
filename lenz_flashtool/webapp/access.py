r'''
 _     _____ _   _ _____   _____ _   _  ____ ___  ____  _____ ____  ____
| |   | ____| \ | |__  /  | ____| \ | |/ ___/ _ \|  _ \| ____|  _ \/ ___|
| |   |  _| |  \| | / /   |  _| |  \| | |  | | | | | | |  _| | |_) \___ \
| |___| |___| |\  |/ /_   | |___| |\  | |__| |_| | |_| | |___|  _ < ___) |
|_____|_____|_| \_/____|  |_____|_| \_|\____\___/|____/|_____|_| \_|____/


Access to the encoder web page from other devices, for ``lenz-flashtool-cli server --lan``.

Author:
    LENZ ENCODERS, 2020-2026
'''
import ipaddress
import re
import secrets
import socket
from http.cookies import CookieError, SimpleCookie
from typing import List, Optional

_LETTERS = '23456789abcdefghjkmnpqrstuvwxyz'  # without 0, 1, i, l and o, which look alike
_CODE_SIZE = 8


class AccessCode:
    """A code that is new at every start. A browser that knows it gets a cookie, which stands for the code from then on."""

    def __init__(self) -> None:
        letters = ''.join(secrets.choice(_LETTERS) for _ in range(_CODE_SIZE))
        self.code = f'{letters[:4]}-{letters[4:]}'
        self._token = secrets.token_urlsafe(32)

    def is_code(self, text: str) -> bool:
        """Compares without the dash, spaces and capitals, because people type it."""
        typed = re.sub(r'[\s-]', '', text).lower()
        return secrets.compare_digest(typed.encode(), self.code.replace('-', '').encode())

    def cookie(self, port: int) -> str:
        """The value of the ``Set-Cookie`` header."""
        return f'{self._cookie_name(port)}={self._token}; Path=/; HttpOnly; SameSite=Strict'

    def is_cookie(self, header: Optional[str], port: int) -> bool:
        """Checks the ``Cookie`` header of a request."""
        try:
            cookie = SimpleCookie(header or '').get(self._cookie_name(port))
        except CookieError:
            return False
        return cookie is not None and secrets.compare_digest(cookie.value.encode(), self._token.encode())

    @staticmethod
    def _cookie_name(port: int) -> str:
        return f'lenz_encoder_{port}'  # browsers send cookies to every port of a computer


def network_urls(port: int) -> List[str]:
    """The addresses of this computer's page in the local network: by number, then by name."""
    name = socket.gethostname()
    addresses = []
    try:
        addresses += socket.gethostbyname_ex(name)[2]  # on Raspberry Pi OS this is only 127.0.1.1
    except OSError:
        pass  # the name is not known in the network
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(('192.0.2.1', 9))  # sends nothing, but selects the address for the internet. A VPN can hide the real one
            addresses.append(probe.getsockname()[0])
        except OSError:
            pass  # no network yet
    hosts = [address for address in dict.fromkeys(addresses) if _is_reachable(ipaddress.ip_address(address))]
    short_name = name.split('.')[0]
    if short_name and short_name != 'localhost':
        hosts.append(f'{short_name}.local')
    return [f'http://{host}:{port}' for host in hosts]


def _is_reachable(address: ipaddress.IPv4Address) -> bool:
    return not (address.is_loopback or address.is_link_local or address.is_reserved or address.is_unspecified)
