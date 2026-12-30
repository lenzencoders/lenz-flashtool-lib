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
from .backups import BackupError, BackupFolder
from .client import BANKS, DEFAULT_MODE, MODES, DamagedReplyError, EncoderClient, NoEncoderError, NoReplyError, ReadError
from .decode import decode_calibration_bank, decode_fixed_registers, is_blank
from .firmware import (FirmwareFileError, FirmwareRefusedError, NoBootloaderError, NotUpdatedError, UpdateStatus, parse_firmware,
                       start_bootloader, update_firmware)
from .settings import NotSavedError, OldFirmwareError, OtherEncoderError, expect_encoder, save_settings, save_zero

logger = logging.getLogger(__name__)

CALIBRATION_BANK = 0
READING_FORMAT = 1  # of an exported reading or a backup. Raise it if an old one would be read wrongly
DEFAULT_CHANNEL = 2  # selected in the FlashTool after power-on, and what every other program expects
CURRENT_INTERVAL = 1.0  # seconds between two readings of the supply current
LIVE_FAILURES_ALLOWED = 3  # one lost frame is not worth a line in the log. The page counts the same way
T = TypeVar('T')


class ConnectionFailedError(ReadError):
    """No FlashTool was found, its port is in use, or it was unplugged."""


_PROBLEMS = {
    ConnectionFailedError: 'No FlashTool',
    NoEncoderError: 'No encoder on channel {channel}',
    NoReplyError: 'The FlashTool does not answer',
    DamagedReplyError: 'Damaged reply',
    OtherEncoderError: 'Nothing changed, another encoder is connected',
    OldFirmwareError: 'Nothing changed, needs firmware 1.14 or newer',
    BackupError: 'Nothing changed, no backup',
    NotSavedError: 'Change not confirmed',
    FirmwareFileError: 'Nothing changed, firmware file not usable',
    FirmwareRefusedError: 'Firmware refused by the encoder',
    NotUpdatedError: 'Firmware update failed',
    NoBootloaderError: 'Bootloader not started',
}

_SERIOUS = (ConnectionFailedError, NotSavedError, NotUpdatedError)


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
    serial line apart. A connection starts on channel 2, or on channel 1 if only that one is on and has an
    encoder. ``close`` goes back to channel 2.

    Args:
        connect: Opens the port.
        backups: Where the backups are kept. One is written before every change of the encoder settings.
        simulated: True if the values do not come from a real encoder.
    """

    def __init__(self, connect: Callable[[], Connection], backups: BackupFolder, simulated: bool = False) -> None:
        self._connect = connect
        self._backups = backups
        self._simulated = simulated
        self._lock = threading.Lock()
        self._connection: Optional[Connection] = None
        self._channel = DEFAULT_CHANNEL
        self._mode: Optional[str] = None
        self._versions: Optional[Dict[str, str]] = None
        self._current_ma: Optional[float] = None
        self._current_read_at = 0.0
        self._live_failures = 0
        self._update = UpdateStatus()
        self._logged_problem: Optional[str] = None
        self._logged_encoder: Optional[str] = None

    @property
    def flashtool(self) -> Dict[str, Any]:
        """
        What is known about the FlashTool: ``channel`` (1 or 2), ``mode`` and ``versions``.

        The FlashTool cannot report its mode. It is None until something here sets or proves it. The versions
        are None until ``read_versions``.
        """
        return {'channel': self._channel, 'mode': self._mode, 'versions': self._versions}

    @property
    def firmware_progress(self) -> Dict[str, Any]:
        """How far the firmware update is, and its steps. See ``firmware.UpdateStatus.as_dict``."""
        return self._update.as_dict()

    def select_channel(self, channel: int) -> None:
        """Selects the channel to read, 1 or 2. The mode stays as it is, also if channel 1 cannot be read in it."""
        if channel not in (1, 2):
            raise ValueError(f'Invalid channel: {channel}')
        self._run(lambda client: self._select_channel(client, channel))
        logger.info('Channel %d selected', channel)

    def select_mode(self, mode: str) -> None:
        """
        Selects a mode of the FlashTool. The channel stays as it is, also if it cannot be read in this mode.

        This switches the power of both encoders off and on.
        """
        if mode not in MODES:
            raise ValueError(f'Invalid mode: {mode}')
        self._run(lambda client: self._select_mode(client, mode))
        logger.info('FlashTool mode selected: %s', mode)

    def reset_flashtool(self) -> None:
        """Resets the FlashTool, which goes back to its default mode and channel 2."""
        self._run(self._reset_flashtool)
        logger.info('FlashTool reset: mode %s, channel %d', DEFAULT_MODE, DEFAULT_CHANNEL)

    def read_versions(self) -> None:
        """Reads the versions of the FlashTool. This restarts it; a known mode and the channel are set again."""
        self._run(self._read_versions)
        logger.info('FlashTool versions: firmware %(firmware)s, bootloader %(bootloader)s', self._versions)

    def restart_encoder(self) -> None:
        """Switches the power of the encoder on the selected channel off and on."""
        self._run(lambda client: client.restart_encoders(self._channel))
        logger.info('Encoder restarted')

    def save_output(self, channel: int, serial: Optional[str], resolution: int, direction: str,
                    offset: Optional[int] = None) -> None:
        """
        Saves the resolution (17 to 24 bits), the direction ('CW' or 'CCW') and the zero offset (in 1/2**24 of a turn,
        None keeps the present one) in the encoder and restarts it.

        Raises:
            OtherEncoderError: If the encoder with this serial number is not on this channel, or the channel is
                not selected. Nothing is changed then.
        """
        self._save_settings(channel, serial, lambda: {'resolution': resolution, 'direction': direction, 'offset': offset})

    def save_zero(self, channel: int, serial: Optional[str]) -> None:
        """Saves the present position as the zero position and restarts the encoder. Raises like ``save_output``."""
        self._run(lambda client: save_zero(client, self._expect_channel(channel), serial, lambda: self._back_up(client)))
        logger.info('Zero position set')

    def save_original_zero(self, channel: int, serial: Optional[str]) -> None:
        """Goes back to the zero position that the encoder has without an offset. Raises like ``save_output``."""
        self._save_settings(channel, serial, lambda: {'offset': 0})

    def back_up(self, channel: int, serial: Optional[str]) -> None:
        """Writes a backup of the encoder. Raises like ``save_output``."""
        def action(client: EncoderClient) -> None:
            self._expect_channel(channel)
            expect_encoder(client, serial)
            self._back_up(client)
        self._run(action)

    def restore(self, channel: int, serial: Optional[str], name: str) -> None:
        """Saves the resolution, direction and zero offset of a backup in the encoder. Raises like ``save_output``."""
        self._save_settings(channel, serial, lambda: self._backups.settings(name, serial))

    def update_firmware(self, channel: int, serial: Optional[str], name: str, text: str, nonce: bytes) -> None:
        """
        Updates the firmware of the encoder, which takes about 4 seconds for each page of 2 KB.

        Args:
            channel: The channel of the encoder.
            serial: The serial number that the encoder must have.
            name: The name of the encrypted HEX file.
            text: Its content.
            nonce: The content of its nonce file.

        Raises:
            FirmwareFileError: If a file is damaged. Nothing is changed then, and neither after an OtherEncoderError.
            FirmwareRefusedError: If the encoder does not accept this firmware.
            NotUpdatedError: If it is not certain that the encoder runs the new firmware.
        """
        def action(client: EncoderClient) -> None:
            firmware = parse_firmware(name, text, nonce)
            self._expect_channel(channel)
            logger.info('Firmware update started: %s, %d pages', name, len(firmware.pages))
            update_firmware(client, channel, serial, firmware, lambda: self._back_up(client), self._update)
        self._run_steps(action)
        logger.info('Firmware updated: %s', name)

    def start_bootloader(self) -> None:
        """
        Makes the encoder on the selected channel stay in its bootloader, for encoders whose firmware does not answer.

        Raises:
            NoBootloaderError: If the firmware of the encoder still runs.
        """
        self._run_steps(lambda client: start_bootloader(client, self._channel, self._update))
        logger.info('Bootloader started')

    def list_backups(self, serial: Optional[str]) -> Dict[str, Any]:
        """Returns the backups of an encoder, the latest first, and the folder. This does not use the FlashTool."""
        return {'folder': str(self._backups.path), 'backups': self._backups.find(serial)}

    def read_registers(self) -> Dict[str, Any]:
        """Reads and decodes the fixed registers and the calibration bank."""
        def action(client: EncoderClient) -> Dict[str, Any]:
            reading = self._read_registers(client)
            self._log_encoder(reading['fixed']['fields'])
            return reading
        return self._run(action)

    def read_bank(self, channel: int, serial: Optional[str], bank: int) -> Dict[str, Any]:
        """Reads the bytes of one bank, 0 to 36. Raises like ``save_output``."""
        if bank not in BANKS:
            raise ValueError(f'Invalid bank: {bank}')

        def action(client: EncoderClient) -> Dict[str, Any]:
            self._expect_channel(channel)
            fields = decode_fixed_registers(expect_encoder(client, serial))
            return {'bank': bank, 'bytes': list(client.read_bank(bank, selected=fields['BankSelect']['value']))}
        return self._run(action)

    def read_live(self) -> Dict[str, Any]:
        """Reads the values that change all the time."""
        return self._run(self._read_live, is_live=True)

    def read_states(self) -> Dict[str, Any]:
        """
        Reads the states that help to find faults. Each one is None if it cannot be read, which is not an error here.

        This does not open the port: without a connection everything is None.
        """
        def read(function: Callable[[], T]) -> Optional[T]:
            try:
                return function()
            except ReadError:
                return None

        def action(client: EncoderClient) -> Dict[str, Any]:
            fields = read(lambda: decode_fixed_registers(client.read_fixed_registers())) or {}
            is_running = bool(fields) and fields['OutCfg']['value'] is not None  # the bootloader answers with angle 0
            faults = read(client.read_faults)
            return {
                'command_state': fields['CommandState']['value'] if fields else None,
                'error_flags': fields['ErrorFlags']['value'] if fields else None,
                'sends_angle': is_running and read(client.read_angle) is not None if fields else None,
                'flashtool': None if faults is None else {'uart_error': faults[0], 'biss_fault': faults[1]},
            }
        with self._lock:
            if self._connection is None:
                return dict.fromkeys(('command_state', 'error_flags', 'sends_angle', 'flashtool'))
            try:
                return self._connect_and_run(action)  # not _run: this must not count as a reading that works
            except ReadError as e:
                self._log_problem(e, is_live=True)
                raise

    def close(self) -> None:
        """Selects channel 2 again and closes the port. The next read opens it again."""
        if self._update.progress is not None:
            logger.warning('Waiting until the firmware update has ended')
        with self._lock:
            if self._connection is not None and self._channel != DEFAULT_CHANNEL:
                try:
                    EncoderClient(self._connection.port).select_channel(DEFAULT_CHANNEL)
                except (serial.SerialException, OSError) as e:
                    logger.warning('Channel 2 could not be selected again: %s', e)
            self._close()

    def _run(self, action: Callable[[EncoderClient], T], is_live: bool = False) -> T:
        with self._lock:
            try:
                result = self._connect_and_run(action)
            except ReadError as e:
                self._log_problem(e, is_live)
                raise
            self._live_failures = 0
            self._logged_problem = None
            return result

    def _run_steps(self, action: Callable[[EncoderClient], None]) -> None:
        """Runs an action that adds its steps to ``self._update``, and adds the fault if it fails."""
        def with_steps(client: EncoderClient) -> None:
            self._update.start()
            try:
                action(client)
            except ReadError as e:
                self._update.add_step(f'Stopped: {e}', is_bad=True)
                raise
            except (serial.SerialException, OSError):
                self._update.add_step('Stopped: the connection to the FlashTool was lost', is_bad=True)
                raise
            finally:
                self._update.progress = None
        self._run(with_steps)

    def _connect_and_run(self, action: Callable[[EncoderClient], T]) -> T:
        is_new = self._connection is None
        if self._connection is None:
            self._connection = self._connect()
            logger.info('FlashTool connected: %s', self._connection.name)
        client = EncoderClient(self._connection.port)
        try:
            if is_new:
                self._find_channel(client)
            return action(client)
        except (serial.SerialException, OSError) as e:
            self._close()
            raise ConnectionFailedError(f'Connection lost: {e}') from e

    def _log_problem(self, error: ReadError, is_live: bool) -> None:
        """Logs a problem once, until something works again."""
        if is_live and not isinstance(error, ConnectionFailedError):
            self._live_failures += 1
            if self._live_failures < LIVE_FAILURES_ALLOWED:
                return
        title = _PROBLEMS[type(error)].format(channel=self._channel)
        if title != self._logged_problem:
            level = logging.ERROR if isinstance(error, _SERIOUS) else logging.WARNING
            logger.log(level, '%s: %s', title, error)
        self._logged_problem = title
        self._logged_encoder = None  # say so when it is back

    def _log_encoder(self, fields: Dict[str, Any]) -> None:
        """Logs which encoder is connected, and again when it or its settings change."""
        config = fields['OutCfg']['value']
        if config is None:
            settings = 'in the bootloader'
        else:
            offset = config['position_offset']
            zero = f'zero moved by {offset * 360 / 2 ** 24:.4f}°' if offset else 'original zero'
            settings = f"{config['resolution']} {config['direction']}, {zero}"
        text = (f"{fields['DevID']['value'] or 'no device ID'}, serial {fields['SerialNum']['value'] or 'not set'}, "
                f"firmware {fields['ProgramVer']['value']}, {settings}")
        text = f'Encoder on channel {self._channel}: {text}'
        if text != self._logged_encoder:
            logger.info('%s', text)
        self._logged_encoder = text

    def _close(self) -> None:
        connection, self._connection = self._connection, None
        self._channel = DEFAULT_CHANNEL
        self._mode = None
        self._versions = None
        self._current_ma = None
        if connection is not None:
            connection.close()

    def _save_settings(self, channel: int, serial: Optional[str], settings: Callable[[], Dict[str, Any]]) -> None:
        self._run(lambda client: save_settings(
            client, self._expect_channel(channel), serial, lambda: self._back_up(client), **settings()))
        logger.info('Settings saved')

    def _back_up(self, client: EncoderClient) -> None:
        self._backups.save(self._read_registers(client))

    def _expect_channel(self, channel: int) -> int:
        if channel != self._channel:
            raise OtherEncoderError(f'Selected channel: {self._channel}, expected: {channel}')
        return channel

    def _select_channel(self, client: EncoderClient, channel: int) -> None:
        client.select_channel(channel)
        self._channel = channel
        self._current_ma = None

    def _select_mode(self, client: EncoderClient, mode: str) -> None:
        client.select_mode(mode)
        self._mode = mode
        self._select_channel(client, self._channel)

    def _reset_flashtool(self, client: EncoderClient) -> None:
        client.reset_flashtool()
        self._mode = DEFAULT_MODE
        self._select_channel(client, DEFAULT_CHANNEL)

    def _read_versions(self, client: EncoderClient) -> None:
        mode = self._mode
        try:
            firmware, bootloader = client.read_versions()
            self._versions = {'firmware': firmware, 'bootloader': bootloader}
            self._mode = DEFAULT_MODE
        finally:
            if mode in (None, DEFAULT_MODE):
                self._select_channel(client, self._channel)
            else:
                self._select_mode(client, mode)

    def _find_channel(self, client: EncoderClient) -> None:
        if self._has_new_angles(client, 1):
            self._mode = 'spi_spi'
            if not self._has_new_angles(client, 2):
                self._channel = 1
        client.select_channel(self._channel)

    @staticmethod
    def _has_new_angles(client: EncoderClient, channel: int) -> bool:
        """Selects a channel and returns True if it is on and has an encoder."""
        client.select_channel(channel)
        try:
            client.read_angle()
        except ReadError:
            return False
        return True

    def _read_registers(self, client: EncoderClient) -> Dict[str, Any]:
        fixed = client.read_fixed_registers()
        if is_blank(fixed):
            raise NoEncoderError('All registers read as 00 or FF')
        if self._channel == 1:
            self._mode = 'spi_spi'  # the FlashTool reads channel 1 in no other mode
        fields = decode_fixed_registers(fixed)
        bank = client.read_bank(CALIBRATION_BANK, selected=fields['BankSelect']['value'])
        return {
            'format': READING_FORMAT,
            'port': self._connection.name if self._connection else None,
            **self.flashtool,
            'simulated': self._simulated,
            'read_at': datetime.datetime.now().astimezone().isoformat(timespec='seconds'),
            'fixed': {'bytes': list(fixed), 'fields': fields},
            'calibration': {'bytes': list(bank), **decode_calibration_bank(bank, fields['DevID']['value'])},
        }

    def _read_live(self, client: EncoderClient) -> Dict[str, Any]:
        angle = client.read_angle()
        if self._channel == 2:  # the FlashTool measures no current on channel 1
            now = time.monotonic()
            if self._current_ma is None or now - self._current_read_at >= CURRENT_INTERVAL:
                self._current_ma = client.read_current_ma()
                self._current_read_at = now
        return {
            'channel': self._channel,
            'mode': self._mode,
            'angle': {'degrees': angle.degrees, **angle._asdict()},
            'current_ma': self._current_ma,
        }
