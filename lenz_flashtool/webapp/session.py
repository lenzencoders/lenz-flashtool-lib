r'''
 _     _____ _   _ _____   _____ _   _  ____ ___  ____  _____ ____  ____
| |   | ____| \ | |__  /  | ____| \ | |/ ___/ _ \|  _ \| ____|  _ \/ ___|
| |   |  _| |  \| | / /   |  _| |  \| | |  | | | | | | |  _| | |_) \___ \
| |___| |___| |\  |/ /_   | |___| |\  | |__| |_| | |_| | |___|  _ < ___) |
|_____|_____|_| \_/____|  |_____|_| \_|\____\___/|____/|_____|_| \_|____/


Keeps one FlashTool connection for the web page.

Author:
    LENZ ENCODERS, 2020-2026
'''
import datetime
import logging
import threading
import time
from typing import Any, Callable, Dict, NamedTuple, Optional, TypeVar

import serial

from ..flashtool.core import FlashTool
from ..flashtool.errors import FlashToolError
from ..testing.simulated_port import SimulatedPort
from .client import EncoderClient, NoEncoderError, ReadError
from .decode import decode_calibration_bank, decode_fixed_registers, is_blank

logger = logging.getLogger(__name__)

CALIBRATION_BANK = 0
DEFAULT_CHANNEL = 2  # selected in the FlashTool after power-on, and what every other program expects
CURRENT_INTERVAL = 1.0  # seconds between two readings of the supply current
T = TypeVar('T')


class ConnectionFailedError(ReadError):
    """No FlashTool was found, its port is in use, or it was unplugged."""


class RestartNeededError(ReadError):
    """Channel 1 is still off, and turning it on restarts both encoders."""


class Connection(NamedTuple):
    """An open port, its name for the page, and how to close it."""

    port: Any
    name: str
    close: Callable[[], None]


def connect_flashtool() -> Connection:
    """Opens the FlashTool on USB."""
    try:
        ft = FlashTool()
    except (FlashToolError, serial.SerialException, OSError) as e:
        # FlashTool is a singleton: without this, the next FlashTool() returns the half-made object
        FlashTool().close()
        # The cause is the reason why a port could not be opened. The text of a FlashToolError is lost
        raise ConnectionFailedError(str(e.__cause__ or 'No LENZ FlashTool found on USB')) from e
    return Connection(ft._port, str(ft._port_name), ft.close)


def connect_simulator() -> Connection:
    """Opens the simulated FlashTool and encoder."""
    port = SimulatedPort()
    return Connection(port, 'Simulated encoder', port.close)


class EncoderSession:
    """
    Reads the encoder for the web server, whose requests arrive in several threads.

    The port is opened by the first read, and again after a connection error. A lock keeps requests on the
    serial line apart. Every connection starts on channel 2, and ``close`` goes back to it.

    Args:
        connect: Opens the port.
        simulated: True if the values do not come from a real encoder.
    """

    def __init__(self, connect: Callable[[], Connection], simulated: bool = False) -> None:
        self._connect = connect
        self._simulated = simulated
        self._lock = threading.Lock()
        self._connection: Optional[Connection] = None
        self._channel = DEFAULT_CHANNEL
        self._channel_1_is_on = False
        self._current_ma: Optional[float] = None
        self._current_read_at = 0.0

    @property
    def channel(self) -> int:
        """The selected channel, 1 or 2."""
        return self._channel

    def select_channel(self, channel: int, restart_encoders: bool = False) -> None:
        """
        Selects the channel to read.

        Args:
            channel: 1 or 2.
            restart_encoders: Allows switching the power of both encoders off and on. The first selection of
                channel 1 needs it.

        Raises:
            RestartNeededError: If the restart is needed and not allowed. Nothing has changed then.
        """
        if channel not in (1, 2):
            raise ValueError(f'Invalid channel: {channel}')
        self._run(lambda client: self._select_channel(client, channel, restart_encoders))

    def read_registers(self) -> Dict[str, Any]:
        """Reads and decodes the fixed registers and the calibration bank."""
        return self._run(self._read_registers)

    def read_live(self) -> Dict[str, Any]:
        """Reads the values that change all the time."""
        return self._run(self._read_live)

    def close(self) -> None:
        """Selects channel 2 again and closes the port. The next read opens it again."""
        with self._lock:
            if self._connection is not None and self._channel != DEFAULT_CHANNEL:
                try:
                    EncoderClient(self._connection.port).select_channel(DEFAULT_CHANNEL)
                except (serial.SerialException, OSError) as e:
                    logger.warning('Channel 2 could not be selected again: %s', e)
            self._close()

    def _run(self, action: Callable[[EncoderClient], T]) -> T:
        with self._lock:
            is_new = self._connection is None
            if self._connection is None:
                self._connection = self._connect()
            client = EncoderClient(self._connection.port)
            try:
                if is_new:  # another program may have left channel 1 selected
                    client.select_channel(self._channel)
                return action(client)
            except (serial.SerialException, OSError) as e:
                self._close()
                raise ConnectionFailedError(f'Connection lost: {e}') from e

    def _close(self) -> None:
        connection, self._connection = self._connection, None
        self._channel = DEFAULT_CHANNEL
        self._channel_1_is_on = False
        self._current_ma = None
        if connection is not None:
            connection.close()

    def _select_channel(self, client: EncoderClient, channel: int, restart_encoders: bool) -> None:
        if channel == 1 and not self._channel_1_is_on:
            if not restart_encoders:
                raise RestartNeededError('Turning on channel 1 restarts both encoders')
            client.turn_on_channel_1()
            self._channel_1_is_on = True
        client.select_channel(channel)
        self._channel = channel
        self._current_ma = None

    def _read_registers(self, client: EncoderClient) -> Dict[str, Any]:
        fixed = client.read_fixed_registers()
        if is_blank(fixed):
            raise NoEncoderError('All registers read as 00 or FF')
        fields = decode_fixed_registers(fixed)
        bank = client.read_bank(CALIBRATION_BANK, selected=fields['BankSelect']['value'])
        return {
            'port': self._connection.name if self._connection else None,
            'channel': self._channel,
            'simulated': self._simulated,
            'read_at': datetime.datetime.now().astimezone().isoformat(timespec='seconds'),
            'fixed': {'bytes': list(fixed), 'fields': fields},
            'calibration': {'bytes': list(bank), **decode_calibration_bank(bank, fields['DevID']['value'])},
        }

    def _read_live(self, client: EncoderClient) -> Dict[str, Any]:
        if self._channel == 1:
            angle = client.read_channel_1_angle()  # the FlashTool measures no current on this channel
        else:
            angle = client.read_angle()
            now = time.monotonic()
            if self._current_ma is None or now - self._current_read_at >= CURRENT_INTERVAL:
                self._current_ma = client.read_current_ma()
                self._current_read_at = now
        return {
            'channel': self._channel,
            'angle': {'degrees': angle.degrees, **angle._asdict()},
            'current_ma': self._current_ma,
        }
