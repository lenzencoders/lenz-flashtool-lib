r'''
 _     _____ _   _ _____   _____ _   _  ____ ___  ____  _____ ____  ____
| |   | ____| \ | |__  /  | ____| \ | |/ ___/ _ \|  _ \| ____|  _ \/ ___|
| |   |  _| |  \| | / /   |  _| |  \| | |  | | | | | | |  _| | |_) \___ \
| |___| |___| |\  |/ /_   | |___| |\  | |__| |_| | |_| | |___|  _ < ___) |
|_____|_____|_| \_/____|  |_____|_| \_|\____\___/|____/|_____|_| \_|____/


Strict request/reply client for a FlashTool serial port.

Every reply is checked for length, header and checksum. A reply that fails a check raises an error
and is never returned as data.

Author:
    LENZ ENCODERS, 2020-2026
'''
import time
from typing import Any, List, NamedTuple, Optional, Tuple

from ..biss.commands import biss_commands
from ..biss.crc import biss_crc6_calc
from ..biss.registers import BiSSBank
from ..flashtool.errors import BiSSFaultState
from ..flashtool.hex_utils import calculate_checksum, generate_byte_line
from ..flashtool.uart import UartBootloaderCmd, UartCmd

BANK_SIZE = int(BiSSBank.FIXED_BANK_SIZE)
BANKS = range(BiSSBank.BISS_USERBANK_START + BiSSBank.BANKS_PER_PAGE)  # above them the encoder repeats old data
MODES = {'spi_spi': 0, 'ab_uart': 1, 'spi_uart_irs': 2, 'ab_spi': 3, 'default_spi': 4}  # channel 1, then channel 2
DEFAULT_MODE = 'default_spi'  # after power-on and after a reset. Channel 1 is off
_HEADER_SIZE = 4
_ANGLE_PACKET_SIZE = 6
_CURRENT_SIZE = int(UartCmd.RX_DATA_LENGTH_CURRENT)
_SMALLEST_REPLY_SIZE = 1 + int(UartCmd.PKG_INFO_LENGTH)
_STATUS_SIZE = 3
_ANGLE_ATTEMPTS = 4  # two frames have the same counter by chance once in 256 times
_BISS_FAULT_COMMAND = 0xDE  # older FlashTools send this when the encoder does not answer, newer ones send nothing
_VERSION_SIZE = 4
_SETTLE_TIME = 0.01  # the FlashTool ignores a channel selection while it is still writing a register
_WRITE_TIME = 0.05  # the encoder takes a new setting or command within a few milliseconds
_MODE_TIME = 0.05  # these two are the delays of the FlashTool class
_POWER_OFF_TIME = 0.1
_CYCLE_TIME = 0.01  # the delay of enter_bl_biss_encoder
_START_TIME = 0.3  # an SIB080 answers 0.04 s after power-on
_BOOTLOADER_TIME = 0.05  # the bootloader answers after 0.005 s
_POWER_OFF = {1: UartCmd.CMD_CH1_POWER_OFF, 2: UartCmd.CMD_POWER_OFF}  # for each channel
_POWER_ON = {1: UartCmd.CMD_CH1_POWER_ON, 2: UartCmd.CMD_POWER_ON}


class ReadError(Exception):
    """
    Base class for everything that can go wrong while reading or changing something for the page.

    It is not a ``FlashToolError``, because that class replaces most messages with "No UART errors".
    """


class NoReplyError(ReadError):
    """The FlashTool sent nothing back in time."""


class DamagedReplyError(ReadError):
    """A reply was cut off, or its header or checksum is wrong."""


class NoEncoderError(ReadError):
    """The FlashTool answers, but there is no encoder on the selected channel."""


class AngleReading(NamedTuple):
    """One position frame of the encoder. ``n_error`` and ``n_warning`` are active low: 1 is normal."""

    raw: int
    counter: int
    n_error: int
    n_warning: int
    crc: int
    crc_ok: bool

    @property
    def degrees(self) -> float:
        return self.raw * 360 / 2 ** 24


class EncoderClient:
    """
    Reads an encoder through an open FlashTool port.

    Args:
        port: A pyserial port with a read timeout, or any object with the same ``write``, ``flush``,
            ``read`` and ``reset_input_buffer`` methods.
    """

    def __init__(self, port: Any) -> None:
        self._port = port

    def read_fixed_registers(self) -> bytes:
        """Reads the 64 fixed-address registers (0x40-0x7F), which are visible in every bank."""
        return self._request(BiSSBank.FIXED_ADDRESSES_START_INDEX, UartCmd.HEX_READ_CMD, BANK_SIZE)

    def read_bank(self, bank: int, selected: int) -> bytes:
        """
        Reads the 64 registers of a bank and leaves the bank selection as it was.

        Args:
            bank: The bank to read.
            selected: The bank that is selected now, from the bank select register.
        """
        if bank == selected:
            return self._request(0, UartCmd.HEX_READ_CMD, BANK_SIZE)
        self._select_bank(bank)
        try:
            return self._request(0, UartCmd.HEX_READ_CMD, BANK_SIZE)
        finally:
            self._select_bank(selected)

    def write_registers(self, address: int, data: bytes) -> None:
        """Writes registers. There is no reply; the encoder ignores the write if they are locked."""
        self._send(address, UartCmd.HEX_WRITE_CMD, list(data))
        time.sleep(_WRITE_TIME)

    def run_command(self, name: str) -> None:
        """Sends one of ``biss_commands`` to the encoder. There is no reply."""
        opcode, _ = biss_commands[name]
        self.write_registers(BiSSBank.CMD_REG_INDEX, opcode.to_bytes(2, 'little'))

    def select_mode(self, mode: str) -> None:
        """Selects one of ``MODES``. This switches the power of both encoders off and on."""
        self._send(0, UartCmd.CMD_SELECT_FLASHTOOL_MODE, [MODES[mode]])
        time.sleep(_MODE_TIME)
        self.restart_encoders(1, 2)

    def reset_flashtool(self) -> None:
        """Resets the FlashTool. It starts in the default mode, with channel 2 selected."""
        self._send(0, UartCmd.CMD_NVRST, [0])
        time.sleep(_START_TIME)

    def read_versions(self) -> Tuple[str, str]:
        """
        Reads the firmware and bootloader versions of the FlashTool.

        Only the bootloader reports them, so this has the same effect as ``reset_flashtool``.
        """
        self._send(0, UartCmd.CMD_REBOOT_TO_BL, [0])
        time.sleep(_BOOTLOADER_TIME)
        try:
            data = self._request(0, UartBootloaderCmd.UART_COMMAND_READ_PROGRAM_BOOTLOADER_VER, 2 * _VERSION_SIZE)
        finally:
            self._send(0, UartBootloaderCmd.UART_COMMAND_RUN_PROGRAM, [0])
            time.sleep(_START_TIME)
        return self._version_text(data[:_VERSION_SIZE]), self._version_text(data[_VERSION_SIZE:])

    def restart_encoders(self, *channels: int) -> None:
        """Switches the power of the encoders on these channels off and on, and waits until they have started."""
        for commands, delay in ((_POWER_OFF, _POWER_OFF_TIME), (_POWER_ON, _START_TIME)):
            for channel in channels:
                self._send(0, commands[channel], [0])
            time.sleep(delay)

    def cycle_power(self, channel: int, times: int) -> None:
        """Switches the power of an encoder off and on many times, too quickly for its firmware to start fully."""
        for _ in range(times):
            for commands in (_POWER_OFF, _POWER_ON):
                self._send(0, commands[channel], [0])
                time.sleep(_CYCLE_TIME)
        time.sleep(_START_TIME)

    def select_channel(self, channel: int) -> None:
        """Selects the channel, 1 or 2, whose encoder the register and angle commands use."""
        time.sleep(_SETTLE_TIME)
        self._send(0, UartCmd.CMD_SELECT_SPI_CH, [channel - 1])

    def read_angle(self) -> AngleReading:
        """
        Reads the current position with its error bits and BiSS CRC.

        Without an encoder the FlashTool repeats the last frame it received, and its CRC is right. So this
        reads until the frame counter moves.

        Raises:
            NoEncoderError: If the counter stands still.
        """
        first = self._read_stored_angle()
        for _ in range(_ANGLE_ATTEMPTS):
            angle = self._read_stored_angle()
            if angle.counter != first.counter:
                return angle
        raise NoEncoderError('The encoder sends no new angle')

    def _read_stored_angle(self) -> AngleReading:
        data = self._request(0, UartCmd.HEX_READ_INSTANT_ANGLE_PACKET_ENC_SPI, _ANGLE_PACKET_SIZE)
        raw = int.from_bytes(data[:3], 'little')
        status = data[4] & 0x03
        return AngleReading(
            raw=raw,
            counter=data[3],
            n_error=status >> 1,
            n_warning=status & 1,
            crc=data[5],
            crc_ok=biss_crc6_calc(raw << 2 | status) == data[5],
        )

    def read_current_ma(self) -> float:
        """Reads the supply current of the encoder on channel 2, in milliamperes."""
        return int.from_bytes(self._request(0, UartCmd.HEX_READ_ENC2_CURRENT, _CURRENT_SIZE), 'little') / 1000

    def read_faults(self) -> Tuple[int, int]:
        """Reads the last faults that the FlashTool noticed: a ``UARTErrorCode`` and a ``BiSSFaultState``."""
        _, uart_error, biss_fault = self._request(0, UartCmd.UART_COMMAND_READ_DIAGNOSTIC_STATUS, _STATUS_SIZE)
        return uart_error, biss_fault

    def _select_bank(self, bank: int) -> None:
        self._send(BiSSBank.BSEL_REG_INDEX, UartCmd.HEX_WRITE_CMD, [bank])

    def _send(self, address: int, command: int, data: List[int]) -> None:
        self._port.reset_input_buffer()
        self._port.write(generate_byte_line(address, command, data))
        self._port.flush()

    def _request(self, address: int, command: int, size: int) -> bytes:
        # The data bytes of a request are ignored; their count sets the size of the reply
        self._send(address, command, list(range(size)))
        # A fault report is shorter than most replies. Looking for it first avoids waiting for the timeout
        reply = self._port.read(_SMALLEST_REPLY_SIZE)
        if len(reply) == _SMALLEST_REPLY_SIZE:
            self._raise_reported_fault(reply)
            reply += self._port.read(size + UartCmd.PKG_INFO_LENGTH - _SMALLEST_REPLY_SIZE)
        if not reply and command == UartCmd.HEX_READ_CMD and self._flashtool_answers():
            raise NoEncoderError('The encoder does not answer')
        problem = self._find_problem(reply, address, command, size)
        if problem:
            raise DamagedReplyError(problem) if reply else NoReplyError(problem)
        return bytes(reply[_HEADER_SIZE:-1])

    def _flashtool_answers(self) -> bool:
        try:
            self._request(0, UartCmd.UART_COMMAND_READ_DIAGNOSTIC_STATUS, _STATUS_SIZE)
        except ReadError:
            return False
        return True

    @staticmethod
    def _version_text(version: bytes) -> str:
        # Written like the CLI does: a build number of 0 is left out
        return '.'.join(str(part) for part in (version if version[-1] else version[:-1]))

    @staticmethod
    def _raise_reported_fault(reply: bytes) -> None:
        header = bytes([1, 0, 0, _BISS_FAULT_COMMAND + UartCmd.CMD_VAL_ADD])
        if reply[:_HEADER_SIZE] != header or calculate_checksum(reply[:-1].hex()) != reply[-1]:
            return
        fault = reply[_HEADER_SIZE]
        if fault == BiSSFaultState.BISS_FAULT_IDL:
            raise NoEncoderError('The encoder does not answer')
        raise DamagedReplyError(f'The FlashTool reports BiSS fault {fault}')

    @staticmethod
    def _find_problem(reply: bytes, address: int, command: int, size: int) -> Optional[str]:
        expected_size = size + UartCmd.PKG_INFO_LENGTH
        if not reply:
            return 'No reply'
        if len(reply) != expected_size:
            return f'Reply stopped after {len(reply)} of {expected_size} bytes'
        if calculate_checksum(reply[:-1].hex()) != reply[-1]:
            return 'Wrong checksum'
        header = bytes([size, address >> 8, address & 0xFF, (command + UartCmd.CMD_VAL_ADD) & 0xFF])
        if reply[:_HEADER_SIZE] != header:
            return f'Reply starts with {reply[:_HEADER_SIZE].hex(" ")}, expected {header.hex(" ")}'
        return None
