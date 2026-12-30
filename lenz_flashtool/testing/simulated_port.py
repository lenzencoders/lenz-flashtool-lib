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
import zlib
from typing import Callable, Dict, Optional, Tuple

from ..biss.commands import biss_commands
from ..biss.crc import biss_crc6_calc
from ..biss.encoder_state import ENCODER_STATE_FIELDS, FlashLock, Flashing, SetupLock, Zeroing
from ..biss.registers import FIXED_REGISTERS, BiSSBank
from ..flashtool.hex_utils import calculate_checksum, generate_byte_line
from ..flashtool.uart import UartBootloaderCmd, UartCmd

_FIXED_START = int(BiSSBank.FIXED_ADDRESSES_START_INDEX)
_BANK_SIZE = int(BiSSBank.FIXED_BANK_SIZE)
_ANGLE_MASK = 2 ** 24 - 1
_COMMAND_NAMES = {opcode: name for name, (opcode, _) in biss_commands.items()}
_ALWAYS_WRITABLE = {0x40, 0x48, 0x49}  # bank selection and command
_SETTINGS = [*range(0x50, 0x58), *range(0x5C, 0x60)]  # writable after unlocksetup, kept by saveflash
_POWER_COMMANDS = {  # command: (channel, on)
    UartCmd.CMD_CH1_POWER_OFF: (1, False), UartCmd.CMD_CH1_POWER_ON: (1, True),
    UartCmd.CMD_POWER_OFF: (2, False), UartCmd.CMD_POWER_ON: (2, True),
}
_MODE_SPI_SPI = 0
_MODE_SPI_UART_IRS = 2
_MODE_DEFAULT = 4
_FIRST_PAGE = 5  # of the firmware in the flash memory
_FILLED = slice(0x4A - _FIXED_START, 0x60 - _FIXED_START)  # the registers that only the firmware fills
_MAX_STARTS = 10  # after more, the bootloader does not start the firmware
_PAGE_SIZE = _BANK_SIZE * BiSSBank.BANKS_PER_PAGE
_VERSIONS = bytes([0, 1, 0, 14, 0, 1, 0, 3])  # firmware 0.1.0.14, bootloader 0.1.0.3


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


def _sample_firmware_bank() -> bytearray:
    # CRC32 and date of the firmware, the same of the bootloader, then the length of the firmware
    return bytearray(struct.pack('<4IH', 0x7C41E09B, 0x20261102, 0x15D8A3F6, 0x20260304, 23040).ljust(_BANK_SIZE, b'\0'))


def sample_firmware(version: Tuple[int, int, int, int] = (0, 1, 15, 0), pages: int = 3) -> Tuple[str, bytes]:
    """
    Makes firmware that a ``SimulatedEncoder`` accepts. A real encoder refuses it, because it is not encrypted.

    Args:
        version: The type of the encoder and the three numbers of the version.
        pages: The number of pages of 2 KB, at most 31.

    Returns:
        The text of the HEX file and the content of the nonce file.
    """
    content = bytes(i * 7 % 251 for i in range(pages * _PAGE_SIZE - 16))
    checked = struct.pack('<H', 12 + len(content)) + bytes(version[::-1]) + bytes(2) + struct.pack('<I', 1794994860) + content
    image = struct.pack('<I', zlib.crc32(checked)) + checked
    lines = []

    def add(address: int, record_type: int, data: bytes) -> None:
        lines.append(':' + generate_byte_line(address, record_type, list(data)).hex().upper())
    for page in range(pages):
        data = image[page * _PAGE_SIZE:(page + 1) * _PAGE_SIZE]
        number = _FIRST_PAGE + page
        add(0, 0x04, bytes([number, BiSSBank.BANKS_PER_PAGE - 1]))
        for block in range(BiSSBank.BANKS_PER_PAGE):
            add(number * BiSSBank.BANKS_PER_PAGE + block, 0x00, data[block * _BANK_SIZE:(block + 1) * _BANK_SIZE])
        add(0, 0x03, zlib.crc32(data).to_bytes(4, 'big'))
    lines.append(':00000001FF')
    return '\n'.join(lines) + '\n', bytes(range(12))


class SimulatedEncoder:
    """
    One encoder with its registers and a shaft that turns with the clock.

    It obeys the commands ``unlocksetup``, ``unlockflash``, ``zeroing`` and ``saveflash``, and ignores the others.
    Settings can be written only when unlocked, and are lost in ``restart`` unless they were saved.
    After ``reboot2bl`` it is in its bootloader, sends no new angles, and takes firmware from ``sample_firmware``.

    Args:
        serial_number: The 4 bytes of the serial number.
        start: The angle at time zero, in degrees.

    Attributes:
        fixed: The registers 0x40-0x7F.
        banks: The registers 0x00-0x3F of each bank.
        status: The bits nE and nW. Both are active low, so 0b11 means no error and no warning.
        in_bootloader: True while the firmware does not run.
        hangs: True if the firmware starts but answers nothing. New firmware repairs this.
    """

    def __init__(self, serial_number: bytes = b'1F\x07\xA3', start: float = 214.6) -> None:
        self.fixed = _sample_fixed_registers()
        serial_at = BiSSBank.DEV_SN_REG_INDEX - _FIXED_START
        self.fixed[serial_at:serial_at + len(serial_number)] = serial_number
        self.banks: Dict[int, bytearray] = {0: _sample_calibration_bank(), 1: _sample_firmware_bank()}
        self._calibration = self.banks[0]  # what the firmware puts in bank 0
        self.status = 0b11
        self.in_bootloader = False
        self.hangs = False
        self._starts = 0  # of the bootloader, since the firmware worked
        self._pages: Dict[int, bytes] = {}  # new firmware. The one from the factory needs none
        self._start = start
        self._counter = 0
        self._flash = bytes(self.fixed)

    def registers_at(self, address: int) -> bytearray:
        """Returns the 64 registers that hold an address: the fixed ones or those of the selected bank."""
        if address >= _FIXED_START:
            return self.fixed
        return self.banks.setdefault(self.fixed[BiSSBank.BSEL_REG_INDEX - _FIXED_START], bytearray(_BANK_SIZE))

    def next_angle(self, time_s: float) -> bytes:
        """Returns the next position frame: the angle, the frame counter and the status bits. The bootloader sends angle 0."""
        self._counter = (self._counter + 1) % 256
        if self.in_bootloader:
            return bytes([0, 0, 0, self._counter, 0])
        return self._angle(time_s).to_bytes(3, 'little') + bytes([self._counter, self.status])

    def write(self, address: int, data: bytes, time_s: float) -> None:
        """Writes registers, except locked ones. Writing the second byte of a command runs it."""
        for a, value in enumerate(data, address):
            is_unlocked = a in _SETTINGS and self._state('SetupLock') == SetupLock.UNLOCKED
            if a < _FIXED_START or a in _ALWAYS_WRITABLE or is_unlocked:
                self.registers_at(a)[a % _BANK_SIZE] = value
            if a == BiSSBank.CMD_REG_INDEX + 1:
                self._run_command(time_s)

    def save(self) -> None:
        """Copies the settings to the flash memory."""
        self._flash = bytes(self.fixed)

    def restart(self) -> None:
        """Starts again with the settings from the flash memory, locked."""
        for a in _SETTINGS:
            self.fixed[a - _FIXED_START] = self._flash[a - _FIXED_START]
        for a in (BiSSBank.BSEL_REG_INDEX, BiSSBank.CMD_REG_INDEX, BiSSBank.CMD_REG_INDEX + 1):
            self.fixed[a - _FIXED_START] = 0
        self._set_number(BiSSBank.ENC_DATA_REG_INDEX, 2, 0)
        self._start_bootloader()
        if self._starts > _MAX_STARTS:
            self._set_flag(2, True)
        else:
            self._starts += 1
            self._start_firmware()

    def _start_bootloader(self) -> None:
        self.in_bootloader = True
        self.banks[0] = bytearray(_BANK_SIZE)
        self.fixed[_FILLED] = bytes(_FILLED.stop - _FILLED.start)
        self._set_number(BiSSBank.CMD_STATE_FLAG_REG_INDEX, 1, 0)
        for bit in (0, 1, 2):
            self._set_flag(bit, False)

    def _start_firmware(self) -> None:
        """Leaves the bootloader if the firmware is complete."""
        if self._pages:
            image = b''.join(self._pages.get(number, b'\xff' * _PAGE_SIZE) for number in range(_FIRST_PAGE, max(self._pages) + 1))
            crc, length = struct.unpack_from('<IH', image)
            if zlib.crc32(image[4:4 + length]) != crc:
                self._set_flag(0, True)
                self._set_number(BiSSBank.CMD_STATE_FLAG_REG_INDEX, 1, 4)
                return
            at = BiSSBank.PROGVER_REG_INDEX - _FIXED_START
            self.fixed[at:at + 4] = image[6:10]
            self.hangs = False
        self._set_number(BiSSBank.CMD_STATE_FLAG_REG_INDEX, 1, 0)
        self.in_bootloader = False
        self.banks[0] = self._calibration
        self.fixed[_FILLED] = self._flash[_FILLED]
        self._set_number(BiSSBank.ENC_DATA_REG_INDEX, 2, 0)
        if not self.hangs:
            self._starts = 0

    def _write_page(self) -> None:
        """Writes the user banks to the page and with the CRC from the service bank."""
        service = self.banks.get(int(BiSSBank.BISS_BANK_SERV), bytearray(_BANK_SIZE))
        number, crc = service[BiSSBank.PAGENUM_REG_INDEX], service[BiSSBank.CRC32_REG_INDEX:BiSSBank.CRC32_REG_INDEX + 4]
        first = int(BiSSBank.BISS_USERBANK_START)
        data = b''.join(self.banks.get(bank, bytes(_BANK_SIZE)) for bank in range(first, first + BiSSBank.BANKS_PER_PAGE))
        is_right = zlib.crc32(data) == int.from_bytes(crc, 'little')
        if is_right:
            self._pages[number] = data
        self._set_flag(1, not is_right)
        self._set_number(BiSSBank.CMD_STATE_FLAG_REG_INDEX, 1, 2 if is_right else 3)

    def _run_command(self, time_s: float) -> None:
        command = _COMMAND_NAMES.get(self._number(BiSSBank.CMD_REG_INDEX, 2))
        if command == 'reboot2bl':
            self._start_bootloader()
        elif self.in_bootloader:
            if command == 'load2k':
                self._write_page()
            elif command == 'run' and not self._number(BiSSBank.STATE_FLAG_REG_INDEX, 2) >> 2 & 1:
                self._start_firmware()
        elif command == 'unlocksetup':
            self._set_state('SetupLock', SetupLock.UNLOCKED)
        elif self._state('SetupLock') == SetupLock.LOCKED:
            return
        elif command == 'unlockflash':
            self._set_state('FlashLock', FlashLock.UNLOCKED)
        elif command == 'zeroing':
            config = self._number(BiSSBank.REV_RES_REG_INDEX, 4)
            angle = self._angle(time_s)
            offset = config + (-angle if config >> 24 & 1 else angle)
            self._set_number(BiSSBank.REV_RES_REG_INDEX, 4, config & ~_ANGLE_MASK | offset & _ANGLE_MASK)
            self._set_state('Zeroing', Zeroing.DONE)
        elif command == 'saveflash' and self._state('FlashLock') == FlashLock.UNLOCKED:
            self.save()
            self._set_state('Flashing', Flashing.DONE)

    def _angle(self, time_s: float) -> int:
        """The angle as the encoder sends it: always 24 bits, of which a lower resolution leaves the last ones 0."""
        config = self._number(BiSSBank.REV_RES_REG_INDEX, 4)
        angle = int((self._start + 6 * time_s) / 360 * 2 ** 24) - config & _ANGLE_MASK
        if config >> 24 & 1:  # CCW
            angle ^= _ANGLE_MASK
        unused_bits = 7 - (config >> 25 & 7)
        return angle >> unused_bits << unused_bits

    def _number(self, address: int, size: int) -> int:
        return int.from_bytes(self.fixed[address - _FIXED_START:address - _FIXED_START + size], 'little')

    def _set_number(self, address: int, size: int, value: int) -> None:
        self.fixed[address - _FIXED_START:address - _FIXED_START + size] = value.to_bytes(size, 'little')

    def _set_flag(self, bit: int, is_set: bool) -> None:
        others = self._number(BiSSBank.STATE_FLAG_REG_INDEX, 2) & ~(1 << bit)
        self._set_number(BiSSBank.STATE_FLAG_REG_INDEX, 2, others | is_set << bit)

    def _state(self, name: str) -> int:
        _, bit, width = ENCODER_STATE_FIELDS[name]
        return self._number(BiSSBank.ENC_DATA_REG_INDEX, 2) >> bit & (1 << width) - 1

    def _set_state(self, name: str, value: int) -> None:
        _, bit, width = ENCODER_STATE_FIELDS[name]
        others = self._number(BiSSBank.ENC_DATA_REG_INDEX, 2) & ~((1 << width) - 1 << bit)
        self._set_number(BiSSBank.ENC_DATA_REG_INDEX, 2, others | value << bit)


class SimulatedPort:
    """
    Stands in for ``serial.Serial``. It answers register, angle and current requests.

    Like the real device, it does not answer writes or requests with a wrong checksum, and it reaches
    channel 1 only in mode ``spi_spi`` and channel 2 in all modes except ``spi_uart_irs``. Without an encoder it does not answer
    register requests, and repeats the last angle. In its bootloader it answers only the version request.
    ``read`` returns at once with what is available, instead of waiting for the timeout.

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
        self.is_open = True
        self._start_firmware()
        self._clock = clock
        self._input = bytearray()

    def _start_firmware(self) -> None:
        self.channel = 2
        self._in_bootloader = False
        self._is_on = {1: True, 2: True}
        self._mode = _MODE_DEFAULT
        self._last_frames = {1: bytes(5), 2: bytes(5)}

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
        address, command, payload = frame[1] << 8 | frame[2], frame[3], frame[4:-1]
        if self._in_bootloader:
            if command == UartBootloaderCmd.UART_COMMAND_RUN_PROGRAM:
                self._start_firmware()
            if command != UartBootloaderCmd.UART_COMMAND_READ_PROGRAM_BOOTLOADER_VER:
                return None
            return generate_byte_line(address, command + UartCmd.CMD_VAL_ADD, list(_VERSIONS))
        if command == UartCmd.CMD_REBOOT_TO_BL:
            self._in_bootloader = True
            return None
        if command == UartCmd.CMD_NVRST:
            self._start_firmware()
            return None
        if command == UartCmd.CMD_SELECT_FLASHTOOL_MODE:
            self._mode = payload[0]
            return None
        if command == UartCmd.CMD_SELECT_SPI_CH:
            self.channel = payload[0] + 1
            return None
        if command in _POWER_COMMANDS:
            self._switch_power(*_POWER_COMMANDS[command])
            return None
        if command in (UartCmd.HEX_WRITE_CMD, UartCmd.HEX_READ_CMD):
            return self._answer_register_request(address, command, payload)
        if command == UartCmd.HEX_READ_INSTANT_ANGLE_PACKET_ENC_SPI:
            data = self._angle_packet()
        elif command == UartCmd.UART_COMMAND_READ_DIAGNOSTIC_STATUS:
            data = bytes(3)
        elif command == UartCmd.HEX_READ_ENC2_CURRENT:
            data = int(62400 + 300 * math.sin(self._clock())).to_bytes(4, 'little')
        else:
            return None
        return generate_byte_line(address, (command + UartCmd.CMD_VAL_ADD) & 0xFF, list(data))

    def _answer_register_request(self, address: int, command: int, payload: bytes) -> Optional[bytes]:
        encoder = self._reachable_encoder()
        if encoder is None:
            return None
        if command == UartCmd.HEX_WRITE_CMD:
            encoder.write(address, payload, self._clock())
            return None
        addresses = range(address, address + len(payload))
        return generate_byte_line(address, command + UartCmd.CMD_VAL_ADD,
                                  [encoder.registers_at(a)[a % _BANK_SIZE] for a in addresses])

    def _reachable_encoder(self) -> Optional[SimulatedEncoder]:
        is_reachable = self._mode == _MODE_SPI_SPI if self.channel == 1 else self._mode != _MODE_SPI_UART_IRS
        encoder = self.encoders[self.channel] if is_reachable and self._is_on[self.channel] else None
        return None if encoder is not None and encoder.hangs and not encoder.in_bootloader else encoder

    def _switch_power(self, channel: int, on: bool) -> None:
        encoder = self.encoders[channel]
        if encoder is not None and on and not self._is_on[channel]:
            encoder.restart()
        self._is_on[channel] = on

    def _angle_packet(self) -> bytes:
        encoder = self._reachable_encoder()
        if encoder is not None:
            self._last_frames[self.channel] = encoder.next_angle(self._clock())
        frame = self._last_frames[self.channel]
        return frame + bytes([biss_crc6_calc(int.from_bytes(frame[:3], 'little') << 2 | frame[4])])
