r'''
 _     _____ _   _ _____   _____ _   _  ____ ___  ____  _____ ____  ____
| |   | ____| \ | |__  /  | ____| \ | |/ ___/ _ \|  _ \| ____|  _ \/ ___|
| |   |  _| |  \| | / /   |  _| |  \| | |  | | | | | | |  _| | |_) \___ \
| |___| |___| |\  |/ /_   | |___| |\  | |__| |_| | |_| | |___|  _ < ___) |
|_____|_____|_| \_/____|  |_____|_| \_|\____\___/|____/|_____|_| \_|____/


Decodes encoder registers into plain values that can be sent as JSON. No I/O.

Author:
    LENZ ENCODERS, 2020-2026
'''
import datetime
import struct
from typing import Any, Callable, Dict, List, Optional

from ..biss.commands import BISS_COMMANDSTATE, ERROR_FLAGS, biss_commands
from ..biss.encoder_state import ENCODER_STATE_FIELDS
from ..biss.registers import FIXED_REGISTERS, BiSSBank
from ..flashtool.encoder_control import RESOLUTION_MAP

_FIRMWARE_REGISTERS = range(0x4A, 0x60)  # filled by the firmware, not by the bootloader
_COMMAND_NAMES = {opcode: name for name, (opcode, _) in biss_commands.items()}


def _uint(raw: bytes) -> int:
    return int.from_bytes(raw, 'little')


def is_blank(raw: bytes) -> bool:
    """All 00 or all FF: never programmed, or no encoder on the line."""
    return raw in (bytes(len(raw)), b'\xFF' * len(raw))


def _text(raw: bytes) -> Optional[str]:
    if is_blank(raw):
        return None
    return raw.decode('ascii') if all(0x20 <= b < 0x7F for b in raw) else raw.hex().upper()


def _serial_number(raw: bytes) -> Optional[str]:
    """Two ASCII characters, then two bytes shown as hex."""
    return None if is_blank(raw) else f'{_text(raw[:2]) or raw[:2].hex().upper()}{raw[2:].hex().upper()}'


def _version(raw: bytes) -> str:
    return '.'.join(str(b) for b in reversed(raw))


def _temperature(raw: bytes) -> Optional[int]:
    return raw[0] - 64 if raw[0] else None


def _production_date(raw: bytes) -> Optional[str]:
    """The one big-endian field: Unix time in UTC."""
    if is_blank(raw):
        return None
    seconds = int.from_bytes(raw, 'big')
    return (datetime.datetime(1970, 1, 1) + datetime.timedelta(seconds=seconds)).isoformat() + 'Z'


def knows_settings_layout(version: str) -> bool:
    """Returns False for encoder firmware before 1.14, which has the bytes of OutCfg in the opposite order."""
    return tuple(int(part) for part in version.split('.')[:2]) >= (1, 14)


def _output_config(raw: bytes) -> Dict[str, Any]:
    word = _uint(raw)
    return {
        'resolution': RESOLUTION_MAP[word >> 25 & 0x07],
        'direction': 'CCW' if word >> 24 & 1 else 'CW',
        'position_offset': word & 0xFFFFFF,
    }


def _encoder_state(raw: bytes) -> Dict[str, Any]:
    word = _uint(raw)
    return {
        'code': word,
        'states': [
            {'name': name, 'value': word >> bit & (1 << width) - 1, 'options': [option.name for option in options]}
            for name, (options, bit, width) in ENCODER_STATE_FIELDS.items()
        ],
    }


def _error_flags(raw: bytes) -> Dict[str, Any]:
    word = _uint(raw)
    return {
        'code': word,
        'flags': [{'bit': bit, 'name': name, 'set': bool(word >> bit & 1)} for bit, name in ERROR_FLAGS.items()],
    }


def _named_code(names: Dict[int, str]) -> Callable[[bytes], Dict[str, Any]]:
    return lambda raw: {'code': _uint(raw), 'name': names.get(_uint(raw))}


_DECODERS: Dict[str, Callable[[bytes], Any]] = {
    'SerialNum': _serial_number,
    'CMD': _named_code(_COMMAND_NAMES),
    'EncoderState': _encoder_state,
    'EncoderTemp': _temperature,
    'ExternalTemp': _temperature,
    # Two numbers without names: it is not confirmed which one is the angle and which the amplitude
    'FirstHarm': lambda raw: list(struct.unpack('<2H', raw)),
    'OutCfg': _output_config,
    'CommandState': _named_code(BISS_COMMANDSTATE),
    'ErrorFlags': _error_flags,
    'BootloaderVer': _version,
    'ProgramVer': _version,
    'ProdDate': _production_date,
    'DevID': _text,
    'MfrID': _text,
}


def decode_fixed_registers(data: bytes) -> Dict[str, Dict[str, Any]]:
    """
    Decodes registers 0x40-0x7F.

    Args:
        data: The 64 register bytes.

    Returns:
        A dictionary from register name to its ``address``, ``size`` and decoded ``value``.
        Fields without a special format are unsigned numbers. In its bootloader the encoder leaves the registers 0x4A-0x5F
        empty, with the settings and measured values. All of their values are None then.
    """
    if len(data) != BiSSBank.FIXED_BANK_SIZE:
        raise ValueError(f'Expected {int(BiSSBank.FIXED_BANK_SIZE)} bytes, got {len(data)}')
    start = BiSSBank.FIXED_ADDRESSES_START_INDEX
    is_empty = not any(data[a - start] for a in _FIRMWARE_REGISTERS)  # with firmware at least the supply voltage is there
    fields = {}
    for addr, size, name in FIXED_REGISTERS:
        if name == '(Reserved)':
            continue
        raw = data[addr - start:addr - start + size]
        value = None if is_empty and addr in _FIRMWARE_REGISTERS else _DECODERS.get(name, _uint)(raw)
        fields[name] = {'address': addr, 'size': size, 'value': value}
    return fields


def decode_calibration_bank(data: bytes, device_id: Optional[str]) -> Dict[str, Any]:
    """
    Decodes bank 0, the calibration page. Its layout depends on the encoder model.

    Args:
        data: The 64 register bytes.
        device_id: The device ID of the encoder, for example ``SAB039``.

    Returns:
        Amplitude limits as ``[min low, min high, max low, max high]``, coarse offsets per channel as
        ``[zero low, zero high, positive low, negative high]``, and harmonics as ``[real, imaginary]``.
        A part that the model does not have, or whose place is not known, is None.
    """
    def rows(layout: str, offset: int, width: int) -> List[List[int]]:
        values = struct.unpack_from(layout, data, offset)
        return [list(values[i:i + width]) for i in range(0, len(values), width)]

    model = (device_id or '')[:3]
    if model in ('SAB', 'HAB'):
        sin, cos = rows('<8h', 0x00, 4)
        return {
            'amplitude': {'sin': sin, 'cos': cos},
            'coarse_offsets': rows('<32b', 0x10, 4),
            'harmonics': rows('<8h', 0x30, 2),
        }
    return {
        'amplitude': None,
        'coarse_offsets': None,
        'harmonics': rows('<8h', 0x00, 2) if model == 'SIB' else None,
    }
