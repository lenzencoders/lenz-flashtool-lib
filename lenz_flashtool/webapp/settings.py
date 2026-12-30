r'''
 _     _____ _   _ _____   _____ _   _  ____ ___  ____  _____ ____  ____
| |   | ____| \ | |__  /  | ____| \ | |/ ___/ _ \|  _ \| ____|  _ \/ ___|
| |   |  _| |  \| | / /   |  _| |  \| | |  | | | | | | |  _| | |_) \___ \
| |___| |___| |\  |/ /_   | |___| |\  | |__| |_| | |_| | |___|  _ < ___) |
|_____|_____|_| \_/____|  |_____|_| \_|\____\___/|____/|_____|_| \_|____/


Changes the settings that an encoder keeps in its flash memory: resolution, direction and zero position.

A backup is written before anything is changed. An encoder that is already unlocked starts again before a change, so that
nothing else that was left unsaved in it is saved too. A locked one has nothing unsaved. Every encoder starts again after
a change, so that it is locked. A change counts as done only if the encoder reads back right after that.

Author:
    LENZ ENCODERS, 2020-2026
'''
import time
from typing import Any, Callable, Optional

from ..biss.encoder_state import ENCODER_STATE_FIELDS, FlashLock, Flashing, SetupLock, Zeroing
from ..biss.registers import BiSSBank
from .client import EncoderClient, NoEncoderError, ReadError
from .decode import decode_fixed_registers, is_blank, knows_settings_layout

RESOLUTIONS = range(17, 25)  # bits
DIRECTIONS = ('CW', 'CCW')
OFFSETS = range(2 ** 24)  # steps of the zero offset in one turn
_RESOLUTION_BITS, _DIRECTION_BIT, _OFFSET_BITS = 0x0E000000, 0x01000000, 0x00FFFFFF
_FLASH_TIME = 0.3  # the power stays on at least this long after saveflash, whatever the encoder reports
_WAIT_TIME = 2.0
_POLL_TIME = 0.02


class OldFirmwareError(ReadError):
    """The settings of this encoder cannot be changed here."""


class OtherEncoderError(ReadError):
    """The connected encoder is not the one that the change was meant for."""


class NotSavedError(ReadError):
    """The encoder did not take or did not keep the change."""


def save_settings(client: EncoderClient, channel: int, serial: Optional[str], back_up: Callable[[], Any],
                  resolution: Optional[int] = None, direction: Optional[str] = None, offset: Optional[int] = None) -> None:
    """
    Saves settings in the encoder. What is None stays as it is.

    Args:
        client: The client, with the channel already selected.
        channel: The selected channel. Its encoder is switched off and on.
        serial: The serial number that the encoder must have.
        back_up: Writes a backup of the encoder. If it raises an error, the settings are not changed.
        resolution: 17 to 24 bits.
        direction: 'CW' or 'CCW', the direction in which the angle grows.
        offset: The zero offset in 1/2**24 of a turn. 0 is the original zero position.
    """
    if (resolution not in (None, *RESOLUTIONS) or direction not in (None, *DIRECTIONS)
            or offset is not None and offset not in OFFSETS):
        raise ValueError(f'Invalid settings: {resolution}, {direction}, {offset}')

    def change(config: int) -> int:
        new = config
        if resolution is not None:
            new = new & ~_RESOLUTION_BITS | resolution - RESOLUTIONS[0] << 25
        if direction is not None:
            new = new & ~_DIRECTION_BIT | DIRECTIONS.index(direction) << 24
        if offset is not None:
            new = new & ~_OFFSET_BITS | offset
        client.write_registers(BiSSBank.REV_RES_REG_INDEX, new.to_bytes(4, 'little'))
        if _wait_for(client, lambda registers: _config(registers) == new) is None:
            raise NotSavedError('The encoder did not take the new settings')
        return new
    _save(client, channel, serial, back_up, change)


def save_zero(client: EncoderClient, channel: int, serial: Optional[str], back_up: Callable[[], Any]) -> None:
    """Makes the present position of the shaft the zero position and saves it. For the arguments see ``save_settings``."""
    def change(config: int) -> int:
        client.run_command('zeroing')
        registers = _wait_for(client, lambda registers: _state(registers, 'Zeroing') == Zeroing.DONE)
        if registers is None:
            raise NotSavedError('The encoder did not set the zero position')
        return _config(registers)
    _save(client, channel, serial, back_up, change)


def expect_encoder(client: EncoderClient, serial: Optional[str]) -> bytes:
    """Returns the fixed registers if the encoder has this serial number, and raises OtherEncoderError if not."""
    registers = _read(client)
    connected = decode_fixed_registers(registers)['SerialNum']['value']
    if connected != serial:
        raise OtherEncoderError(f'Connected: {connected}, expected: {serial}')
    return registers


def _save(client: EncoderClient, channel: int, serial: Optional[str], back_up: Callable[[], Any],
          change: Callable[[int], int]) -> None:
    """Unlocks the encoder, calls ``change`` with its settings, and saves the settings that this returns."""
    shown = expect_encoder(client, serial)
    fields = decode_fixed_registers(shown)
    version = fields['ProgramVer']['value']
    if not knows_settings_layout(version):
        raise OldFirmwareError(f'Encoder firmware {version}')
    back_up()
    try:
        if _state(shown, 'SetupLock') != SetupLock.LOCKED:  # only a restart locks it, so it can hold unsaved changes
            client.restart_encoders(channel)
        client.run_command('unlocksetup')
        client.run_command('unlockflash')
        registers = _wait_for(client, _is_unlocked)
        if registers is None:
            raise NotSavedError('The encoder did not unlock its settings')
        if _config(registers) != _config(shown):  # it was running with unsaved settings. Keep the saved ones too
            back_up()
        config = change(_config(registers))
        client.run_command('saveflash')
        time.sleep(_FLASH_TIME)
        _wait_for(client, lambda registers: _state(registers, 'Flashing') == Flashing.DONE)
    finally:
        client.restart_encoders(channel)
    registers = _wait_for(client, lambda registers: True)
    if registers is None or _state(registers, 'SetupLock') != SetupLock.LOCKED:
        raise NotSavedError('The encoder did not restart, so it is not known if the change is saved')
    if _config(registers) != config:
        raise NotSavedError(f'Settings after the restart: {_config(registers):08X}, expected: {config:08X}')


def _read(client: EncoderClient) -> bytes:
    registers = client.read_fixed_registers()
    if is_blank(registers):
        raise NoEncoderError('All registers read as 00 or FF')
    return registers


def _wait_for(client: EncoderClient, condition: Callable[[bytes], bool]) -> Optional[bytes]:
    """
    Reads the fixed registers until they meet the condition, and returns them, or None if they never do.

    Raises:
        ReadError: If the encoder cannot be read at the end of the time.
    """
    deadline = time.monotonic() + _WAIT_TIME
    while True:
        is_last = time.monotonic() >= deadline
        try:
            registers = _read(client)
            if condition(registers):
                return registers
        except ReadError:
            if is_last:
                raise
        if is_last:
            return None
        time.sleep(_POLL_TIME)


def _is_unlocked(registers: bytes) -> bool:
    return (_state(registers, 'SetupLock') == SetupLock.UNLOCKED
            and _state(registers, 'FlashLock') == FlashLock.UNLOCKED)


def _config(registers: bytes) -> int:
    return _number(registers, BiSSBank.REV_RES_REG_INDEX, 4)


def _state(registers: bytes, name: str) -> int:
    _, bit, width = ENCODER_STATE_FIELDS[name]
    return _number(registers, BiSSBank.ENC_DATA_REG_INDEX, 2) >> bit & (1 << width) - 1


def _number(registers: bytes, address: int, size: int) -> int:
    offset = address - BiSSBank.FIXED_ADDRESSES_START_INDEX
    return int.from_bytes(registers[offset:offset + size], 'little')
