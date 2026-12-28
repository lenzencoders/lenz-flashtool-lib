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
from typing import Any, List, NamedTuple, Optional

from ..biss.crc import biss_crc6_calc
from ..biss.registers import BiSSBank
from ..flashtool.errors import BiSSFaultState
from ..flashtool.hex_utils import calculate_checksum, generate_byte_line
from ..flashtool.uart import UartCmd

BANK_SIZE = int(BiSSBank.FIXED_BANK_SIZE)
_HEADER_SIZE = 4
_ANGLE_PACKET_SIZE = 6
_CURRENT_SIZE = int(UartCmd.RX_DATA_LENGTH_CURRENT)
_TWO_ENCODER_PACKET_SIZE = 240  # 30 frames of 4 bytes from channel 1 and 4 bytes from channel 2
_SMALLEST_REPLY_SIZE = 1 + int(UartCmd.PKG_INFO_LENGTH)
_BISS_FAULT_COMMAND = 0xDE  # sent by the FlashTool instead of the reply when the encoder does not answer
_MODE_SPI_SPI = 0
_SETTLE_TIME = 0.01  # the FlashTool ignores a channel selection while it is still writing a register
_MODE_TIME = 0.05  # these two are the delays of the FlashTool class
_POWER_TIME = 0.1


class ReadError(Exception):
    """
    Base class for everything that can go wrong while reading for the page.

    It is not a ``FlashToolError``, because that class replaces most messages with "No UART errors".
    """


class NoReplyError(ReadError):
    """The FlashTool sent nothing back in time."""


class DamagedReplyError(ReadError):
    """A reply was cut off, or its header or checksum is wrong."""


class NoEncoderError(ReadError):
    """The FlashTool answers, but there is no encoder on the selected channel."""


class AngleReading(NamedTuple):
    """One position frame of the encoder. On channel 1 the FlashTool passes on only the first two values."""

    raw: int
    counter: int
    n_error: Optional[int] = None
    n_warning: Optional[int] = None
    crc: Optional[int] = None
    crc_ok: Optional[bool] = None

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

    def turn_on_channel_1(self) -> None:
        """Turns on communication with channel 1. This switches the power of both encoders off and on."""
        self._send(0, UartCmd.CMD_SELECT_FLASHTOOL_MODE, [_MODE_SPI_SPI])
        time.sleep(_MODE_TIME)
        for commands in ((UartCmd.CMD_POWER_OFF, UartCmd.CMD_CH1_POWER_OFF),
                         (UartCmd.CMD_POWER_ON, UartCmd.CMD_CH1_POWER_ON)):
            for command in commands:
                self._send(0, command, [0])
            time.sleep(_POWER_TIME)

    def select_channel(self, channel: int) -> None:
        """Selects the channel, 1 or 2, whose encoder the register commands use."""
        time.sleep(_SETTLE_TIME)
        self._send(0, UartCmd.CMD_SELECT_SPI_CH, [channel - 1])

    def read_channel_1_angle(self) -> AngleReading:
        """
        Reads the current position of the encoder on channel 1, which must be the selected channel.

        The single angle command answers only for channel 2, so this takes the newest frame of one packet from
        both encoders. Without an encoder on channel 1 the FlashTool would wait for that packet and stop
        answering, so one register is read first to check that the encoder is there.
        """
        self._request(BiSSBank.BSEL_REG_INDEX, UartCmd.HEX_READ_CMD, 1)
        data = self._request(0, UartCmd.HEX_READ_ANGLE_TWO_ENC_SPI, _TWO_ENCODER_PACKET_SIZE, payload=[0])
        return AngleReading(raw=int.from_bytes(data[-8:-5], 'little'), counter=data[-5])

    def read_angle(self) -> AngleReading:
        """Reads the current position of the encoder on channel 2 with its error bits and BiSS CRC."""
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

    def _select_bank(self, bank: int) -> None:
        self._send(BiSSBank.BSEL_REG_INDEX, UartCmd.HEX_WRITE_CMD, [bank])

    def _send(self, address: int, command: int, data: List[int]) -> None:
        self._port.reset_input_buffer()
        self._port.write(generate_byte_line(address, command, data))
        self._port.flush()

    def _request(self, address: int, command: int, size: int, payload: Optional[List[int]] = None) -> bytes:
        # The data bytes of most requests are ignored; their count sets the size of the reply
        self._send(address, command, list(range(size)) if payload is None else payload)
        # A fault report is shorter than most replies. Looking for it first avoids waiting for the timeout
        reply = self._port.read(_SMALLEST_REPLY_SIZE)
        if len(reply) == _SMALLEST_REPLY_SIZE:
            self._raise_reported_fault(reply)
            reply += self._port.read(size + UartCmd.PKG_INFO_LENGTH - _SMALLEST_REPLY_SIZE)
        problem = self._find_problem(reply, address, command, size)
        if problem:
            raise DamagedReplyError(problem) if reply else NoReplyError(problem)
        return bytes(reply[_HEADER_SIZE:-1])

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
        header = bytes([size, address >> 8, address & 0xFF, command + UartCmd.CMD_VAL_ADD])
        if reply[:_HEADER_SIZE] != header:
            return f'Reply starts with {reply[:_HEADER_SIZE].hex(" ")}, expected {header.hex(" ")}'
        return None
