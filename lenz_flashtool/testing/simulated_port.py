r'''
 _     _____ _   _ _____   _____ _   _  ____ ___  ____  _____ ____  ____
| |   | ____| \ | |__  /  | ____| \ | |/ ___/ _ \|  _ \| ____|  _ \/ ___|
| |   |  _| |  \| | / /   |  _| |  \| | |  | | | | | | |  _| | |_) \___ \
| |___| |___| |\  |/ /_   | |___| |\  | |__| |_| | |_| | |___|  _ < ___) |
|_____|_____|_| \_/____|  |_____|_| \_|\____\___/|____/|_____|_| \_|____/


Simulated serial port with a FlashTool and two encoders behind it.

Unlike :class:`MockFlashTool`, which replaces the whole library class, this replaces only the serial port.
Code under test builds, sends and checks real frames.

Author:
    LENZ ENCODERS, 2020-2026
'''
import math
import struct
import time
from typing import Callable, Dict, Optional

from ..biss.crc import biss_crc6_calc
from ..biss.registers import FIXED_REGISTERS, BiSSBank
from ..flashtool.errors import BiSSFaultState
from ..flashtool.hex_utils import calculate_checksum, generate_byte_line
from ..flashtool.uart import UartCmd

_FIXED_START = int(BiSSBank.FIXED_ADDRESSES_START_INDEX)
_BANK_SIZE = int(BiSSBank.FIXED_BANK_SIZE)
_MODE_SPI_SPI = 0
_MODE_DEFAULT = 4
_FRAMES_PER_PACKET = 30
_BISS_FAULT_COMMAND = 0xDE


def _sample_fixed_registers() -> bytearray:
    values = {
        'EDSBankNum': b'\x05',
        'ProfileID': struct.pack('<H', 0x0024),
        'SerialNum': b'1F\x07\xA3',
        'EncoderState': struct.pack('<H', 0x04C0),  # amplitude calibration done, flashing done
        'EncoderTemp': bytes([38 + 64]),
        'Vcc': struct.pack('<H', 5021),
        'FirstHarm': struct.pack('<2H', 40001, 214),
        'OutCfg': struct.pack('<I', 0x0E000000),  # 24-bit, CW
        'SignalAmp': struct.pack('<H', 2874),
        'CalPhase': b'\x40',
        'ExcPhase': b'\x82',
        'CalParams': struct.pack('<I', 0x0003012A),
        'ErrorFlags': struct.pack('<H', 0x0200),  # key not programmed
        'BootloaderVer': bytes([4, 0, 1, 0]),
        'ProgramVer': bytes([0, 2, 14, 1]),
        'ProdDate': struct.pack('>I', 1794994860),  # 2026-11-18 09:41 UTC
        'DevID': b'SAB039',
        'MfrID': b'LZ',
    }
    registers = bytearray(_BANK_SIZE)
    for addr, size, name in FIXED_REGISTERS:
        if name in values:
            registers[addr - _FIXED_START:addr - _FIXED_START + size] = values[name]
    return registers


def _sample_calibration_bank() -> bytearray:
    amplitude = struct.pack('<8h', -1512, -1431, 1448, 1526, -1498, -1420, 1437, 1519)
    coarse = b''.join(struct.pack('<4b', -6 + i % 3, 7 - i % 2, 41 + i % 4, -39 - i % 5) for i in range(8))
    harmonics = struct.pack('<8h', -412, 186, 97, -264, -58, 31, 22, -17)
    return bytearray(amplitude + coarse + harmonics)


class SimulatedEncoder:
    """
    One encoder with its registers and a shaft that turns with the clock.

    Args:
        serial_number: The 4 bytes of the serial number.
        start: The angle at time zero, in degrees.

    Attributes:
        fixed: The registers 0x40-0x7F.
        banks: The registers 0x00-0x3F of each bank.
    """

    def __init__(self, serial_number: bytes = b'1F\x07\xA3', start: float = 214.6) -> None:
        self.fixed = _sample_fixed_registers()
        serial_at = BiSSBank.DEV_SN_REG_INDEX - _FIXED_START
        self.fixed[serial_at:serial_at + len(serial_number)] = serial_number
        self.banks: Dict[int, bytearray] = {0: _sample_calibration_bank()}
        self._start = start
        self._counter = 0

    def registers_at(self, address: int) -> bytearray:
        """Returns the 64 registers that hold an address: the fixed ones or those of the selected bank."""
        if address >= _FIXED_START:
            return self.fixed
        return self.banks.setdefault(self.fixed[BiSSBank.BSEL_REG_INDEX - _FIXED_START], bytearray(_BANK_SIZE))

    def next_angle(self, time_s: float) -> bytes:
        """Returns the next position frame: the angle and the frame counter."""
        self._counter = (self._counter + 1) % 256
        raw = int((self._start + 6 * time_s) / 360 * 2 ** 24) % 2 ** 24
        return raw.to_bytes(3, 'little') + bytes([self._counter])


class SimulatedPort:
    """
    Stands in for ``serial.Serial``. It answers register, angle and current requests.

    Like the real device, it does not answer writes or requests with a wrong checksum, and it answers on
    channel 1 only after that channel is turned on (mode ``spi_spi``). ``read`` returns at once with what is
    available, instead of waiting for the timeout.

    Args:
        clock: Returns the time in seconds. The simulated shafts turn with it.

    Attributes:
        encoders: The encoder on each channel. Set one to None to disconnect it.
        channel: The selected channel.

    Example:
        >>> port = SimulatedPort()
        >>> port.write(bytes.fromhex('040044820001020330'))  # read 4 registers from 0x44
        9
        >>> port.read(9).hex()
        '04004492314607a305'
    """

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self.encoders: Dict[int, Optional[SimulatedEncoder]] = {
            1: SimulatedEncoder(b'1F\x02\x5C', start=31.2),
            2: SimulatedEncoder(),
        }
        self.channel = 2
        self.is_open = True
        self._mode = _MODE_DEFAULT
        self._waits_for_channel_1 = False
        self._clock = clock
        self._input = bytearray()

    def write(self, frame: bytes) -> int:
        """Receives one request frame and prepares its reply."""
        reply = self.answer(bytes(frame))
        if reply is not None:
            self._input += reply
        return len(frame)

    def read(self, size: int = 1) -> bytes:
        """Returns up to ``size`` bytes of the prepared replies."""
        data = bytes(self._input[:size])
        del self._input[:size]
        return data

    def reset_input_buffer(self) -> None:
        self._input.clear()

    def flush(self) -> None:
        """Does nothing: writes are complete when ``write`` returns."""

    def close(self) -> None:
        self.is_open = False

    def answer(self, frame: bytes) -> Optional[bytes]:
        """Returns the reply to a request frame, or None. Override it to simulate faults."""
        if len(frame) < UartCmd.PKG_INFO_LENGTH or calculate_checksum(frame[:-1].hex()) != frame[-1]:
            return None
        if self._waits_for_channel_1:
            return None
        address, command, payload = frame[1] << 8 | frame[2], frame[3], frame[4:-1]
        if command == UartCmd.CMD_SELECT_FLASHTOOL_MODE:
            self._mode = payload[0]
            return None
        if command == UartCmd.CMD_SELECT_SPI_CH:
            self.channel = payload[0] + 1
            return None
        if command in (UartCmd.HEX_WRITE_CMD, UartCmd.HEX_READ_CMD):
            return self._answer_register_request(address, command, payload)
        if command == UartCmd.HEX_READ_INSTANT_ANGLE_PACKET_ENC_SPI and self.channel == 2:
            data = self._angle_packet()
        elif command == UartCmd.HEX_READ_ANGLE_TWO_ENC_SPI and self._mode == _MODE_SPI_SPI:
            if self.encoders[1] is None:  # the FlashTool waits for this encoder and ignores everything else
                self._waits_for_channel_1 = True
                return None
            data = b''.join(self._frame(channel) for _ in range(_FRAMES_PER_PACKET) for channel in (1, 2))
        elif command == UartCmd.HEX_READ_ENC2_CURRENT:
            data = int(62400 + 300 * math.sin(self._clock())).to_bytes(4, 'little')
        else:
            return None
        return generate_byte_line(address, command + UartCmd.CMD_VAL_ADD, list(data))

    def _answer_register_request(self, address: int, command: int, payload: bytes) -> Optional[bytes]:
        if self.channel == 1 and self._mode != _MODE_SPI_SPI:
            return None
        encoder = self.encoders[self.channel]
        if encoder is None:
            return generate_byte_line(0, _BISS_FAULT_COMMAND + UartCmd.CMD_VAL_ADD, [int(BiSSFaultState.BISS_FAULT_IDL)])
        addresses = range(address, address + len(payload))
        if command == UartCmd.HEX_WRITE_CMD:
            for a, value in zip(addresses, payload):
                encoder.registers_at(a)[a % _BANK_SIZE] = value
            return None
        return generate_byte_line(address, command + UartCmd.CMD_VAL_ADD,
                                  [encoder.registers_at(a)[a % _BANK_SIZE] for a in addresses])

    def _frame(self, channel: int) -> bytes:
        encoder = self.encoders[channel]
        return bytes(4) if encoder is None else encoder.next_angle(self._clock())

    def _angle_packet(self) -> bytes:
        frame = self._frame(2)
        status = 0b11  # nE and nW are active low: no error, no warning
        crc = biss_crc6_calc(int.from_bytes(frame[:3], 'little') << 2 | status)
        return frame + bytes([status, crc])
