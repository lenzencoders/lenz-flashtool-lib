r'''
 _     _____ _   _ _____   _____ _   _  ____ ___  ____  _____ ____  ____
| |   | ____| \ | |__  /  | ____| \ | |/ ___/ _ \|  _ \| ____|  _ \/ ___|
| |   |  _| |  \| | / /   |  _| |  \| | |  | | | | | | |  _| | |_) \___ \
| |___| |___| |\  |/ /_   | |___| |\  | |__| |_| | |_| | |___|  _ < ___) |
|_____|_____|_| \_/____|  |_____|_| \_|\____\___/|____/|_____|_| \_|____/


Firmware update of the encoder.

It sends the same data in the same order and with the same delays as ``biss_send_hex``. Unlike that function it checks
the files before the encoder enters its bootloader, and a page counts as written only when the encoder says so.

Author:
    LENZ ENCODERS, 2020-2026
'''
import logging
import re
import time
from typing import Any, Callable, List, NamedTuple, Optional, Tuple

from ..biss.commands import BISS_COMMANDSTATE, ERROR_FLAGS
from ..biss.registers import BiSSBank
from ..flashtool.hex_utils import HexRecord
from .client import BANK_SIZE, EncoderClient, ReadError
from .settings import expect_encoder, wait_for

logger = logging.getLogger(__name__)

MAX_PAGES = 60
_BLOCKS = int(BiSSBank.BANKS_PER_PAGE)  # in one page of 2 KB. Each block goes to a bank of its own
_FIRST_BANK = int(BiSSBank.BISS_USERBANK_START)
_NONCE_SIZES = (4, 8, 12)
_ATTEMPTS = 3  # for each page
_WRITTEN = 2  # these are command states
_REFUSED = (3, 12)
_BUSY = (240, 255)
_START_FAULTS = (0, 2, 4)  # error flags: firmware CRC wrong, startup error, staying in the bootloader
_BOOTLOADER_TIME = 0.5  # these are the delays of biss_send_hex
_PAGE_SENT_TIME = 0.3
_PAGE_WRITE_TIME = 1.25
_RETRY_TIME = 0.2
_RUN_TIME = 0.4
_BUSY_TIME = 2.0  # if the encoder is still writing after that


class FirmwareFileError(ReadError):
    """The firmware files are damaged or not complete. Nothing was sent to the encoder."""


class FirmwareRefusedError(ReadError):
    """The encoder refused the first page, so its firmware is unchanged."""


class NotUpdatedError(ReadError):
    """The update began but did not end well. The encoder may have no working firmware."""


class _PageError(Exception):
    def __init__(self, text: str, is_refused: bool) -> None:
        super().__init__(text)
        self.is_refused = is_refused


class Page(NamedTuple):
    """2 KB of encrypted firmware, the page of the flash memory where it goes, and its CRC32 after decryption."""

    number: int
    crc: int
    blocks: List[bytes]


class Firmware(NamedTuple):
    """The content of a firmware file and its nonce file. ``version`` is None if the file name does not end with it."""

    name: str
    version: Optional[Tuple[int, ...]]
    nonce: bytes
    pages: List[Page]


class Progress(NamedTuple):
    """
    How far an update is. ``stage`` is one of these, in this order: saving, starting, then sending and writing for
    each page, restarting.
    """

    stage: str
    pages: int
    written: int = 0
    block: int = 0  # how many blocks of the present page are sent
    blocks: int = _BLOCKS
    attempt: int = 1
    attempts: int = _ATTEMPTS


def parse_firmware(name: str, text: str, nonce: bytes) -> Firmware:
    """
    Checks a firmware file and its nonce file.

    Args:
        name: The name of the HEX file. If it ends like ``_1_2_7.hex``, this is the version that the encoder must have
            after the update. Any other name is accepted too.
        text: The content of the HEX file.
        nonce: The content of the file ``<name>_nonce.bin``.

    Raises:
        FirmwareFileError: If a file is damaged or not complete.
    """
    if len(nonce) not in _NONCE_SIZES:
        raise FirmwareFileError(f'The nonce file has {len(nonce)} bytes, expected 12')
    numbers, crcs, blocks = [], [], []
    for i, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        try:
            if not line.startswith(':'):
                raise ValueError('No colon')
            record = HexRecord.from_line(line)
        except (ValueError, IndexError) as e:
            raise FirmwareFileError(f'Line {i} of {name} is damaged') from e
        data = bytes(record.data)
        if record.record_type == 0x00:
            # The address tells into which bank the block goes
            if len(data) != BANK_SIZE or record.address % _BLOCKS != len(blocks) % _BLOCKS:
                raise FirmwareFileError(f'Line {i} of {name} is not the expected block of {BANK_SIZE} bytes')
            blocks.append(data)
        elif record.record_type == 0x03:
            crcs.append(int.from_bytes(data, 'big'))
        elif record.record_type == 0x04 and data:
            numbers.append(data[0])
    if not numbers:
        raise FirmwareFileError(f'{name} is not an encrypted LENZ firmware file: it has no pages')
    if len(crcs) != len(numbers) or len(blocks) != len(numbers) * _BLOCKS:
        raise FirmwareFileError(
            f'{name} is not complete: {len(numbers)} pages, {len(crcs)} checksums, {len(blocks)} blocks of {BANK_SIZE} bytes')
    if len(numbers) > MAX_PAGES or len(set(numbers)) != len(numbers):
        raise FirmwareFileError(f'{name} has too many pages, or the same page twice')
    version = re.search(r'_(\d+)_(\d+)_(\d+)\.hex$', name, re.IGNORECASE)
    pages = [Page(number, crc, blocks[i * _BLOCKS:(i + 1) * _BLOCKS]) for i, (number, crc) in enumerate(zip(numbers, crcs))]
    return Firmware(name, tuple(int(part) for part in version.groups()) if version else None, nonce, pages)


def update_firmware(client: EncoderClient, channel: int, serial: Optional[str], firmware: Firmware,
                    back_up: Callable[[], Any], report: Callable[[Progress], None]) -> None:
    """
    Writes firmware to the encoder, restarts it and checks that the new firmware runs.

    The first page is written last. So the encoder starts the new firmware only if everything before it was written.
    After a failure it stays in its bootloader, and the update can be started again.

    Args:
        client: The client, with the channel already selected.
        channel: The selected channel. Its encoder is switched off and on at the end.
        serial: The serial number that the encoder must have.
        firmware: What to write.
        back_up: Writes a backup of the encoder. If it raises an error, nothing is changed.
        report: Is called with the progress at every stage and after every block.

    Raises:
        FirmwareRefusedError: If the encoder does not accept this firmware. It keeps the old one.
        NotUpdatedError: If it is not certain that the encoder runs the new firmware.
    """
    pages = [*firmware.pages[1:], firmware.pages[0]]
    written = 0
    report(Progress('saving', len(pages)))
    expect_encoder(client, serial)
    back_up()
    report(Progress('starting', len(pages)))
    try:
        client.run_command('reboot2bl')
        time.sleep(_BOOTLOADER_TIME)
        client.write_registers(BiSSBank.BSEL_REG_INDEX, bytes([BiSSBank.BISS_BANK_SERV]))
        client.write_registers(BiSSBank.NONCE_REG_INDEX, _swap_words(firmware.nonce))
        for page in pages:
            _write_page(client, page, Progress('sending', len(pages), written), report)
            written += 1
        report(Progress('restarting', len(pages), written))
        client.run_command('run')
        time.sleep(_RUN_TIME)
    except _PageError as e:
        if e.is_refused and written == 0:
            raise FirmwareRefusedError(str(e)) from e
        raise NotUpdatedError(f'{e}. {written} of {len(pages)} pages are written') from e
    finally:
        client.restart_encoders(channel)
    try:
        if wait_for(client, lambda registers: not _find_fault(registers, firmware)) is None:
            raise NotUpdatedError(_find_fault(client.read_fixed_registers(), firmware) or 'The encoder started late')
    except NotUpdatedError:
        raise
    except ReadError as e:
        raise NotUpdatedError(f'The encoder cannot be read after the update: {e}') from e


def _write_page(client: EncoderClient, page: Page, progress: Progress, report: Callable[[Progress], None]) -> None:
    """Sends a page until the encoder confirms it."""
    is_refused = True
    for attempt in range(1, _ATTEMPTS + 1):
        try:
            state = _send_page(client, page, progress._replace(attempt=attempt), report)
            if state == _WRITTEN:
                return
            problem = BISS_COMMANDSTATE.get(state, f'state {state}').replace('BISS_COMMANDSTATE_', '')
        except ReadError as e:
            state, problem = None, str(e)
        is_refused = is_refused and state in _REFUSED
        logger.warning('Page %d not written, attempt %d of %d: %s', page.number, attempt, _ATTEMPTS, problem)
        time.sleep(_RETRY_TIME)
    raise _PageError(f'Page {page.number} was not confirmed: {problem}', is_refused)


def _send_page(client: EncoderClient, page: Page, progress: Progress, report: Callable[[Progress], None]) -> int:
    """Sends a page, lets the encoder write it to its flash memory, and returns the command state after that."""
    report(progress)
    client.write_registers(BiSSBank.BSEL_REG_INDEX, bytes([BiSSBank.BISS_BANK_SERV]))
    client.write_registers(BiSSBank.CRC32_REG_INDEX, page.crc.to_bytes(4, 'little'))
    client.write_registers(BiSSBank.PAGENUM_REG_INDEX, bytes([page.number]))
    client.write_registers(BiSSBank.BSEL_REG_INDEX, bytes([_FIRST_BANK]))
    for i, block in enumerate(page.blocks):
        client.write_registers(0, block + bytes([_FIRST_BANK + i + 1]))  # the byte after a block selects the next bank
        report(progress._replace(block=i + 1))
    report(progress._replace(stage='writing', block=_BLOCKS))
    time.sleep(_PAGE_SENT_TIME)
    client.run_command('load2k')
    time.sleep(_PAGE_WRITE_TIME)
    # A lost command leaves the state of the page before. The CRC of the whole firmware, checked at the start, finds that
    deadline = time.monotonic() + _BUSY_TIME
    while True:
        state = _register(client.read_fixed_registers(), BiSSBank.CMD_STATE_FLAG_REG_INDEX, 1)
        if state not in _BUSY or time.monotonic() >= deadline:
            return state
        time.sleep(_RETRY_TIME)


def _find_fault(registers: bytes, firmware: Firmware) -> Optional[str]:
    """Returns why the encoder does not run this firmware, or None if it does."""
    flags = _register(registers, BiSSBank.STATE_FLAG_REG_INDEX, 2)
    faults = [ERROR_FLAGS[bit].replace('FLAGS_', '') for bit in _START_FAULTS if flags >> bit & 1]
    if faults:
        return f'The encoder did not start the firmware: {", ".join(faults)}'
    version = tuple(_register(registers, BiSSBank.PROGVER_REG_INDEX, 4).to_bytes(4, 'big')[1:])  # without the type
    if firmware.version not in (None, version):
        return f'Program version {".".join(map(str, version))}, expected {".".join(map(str, firmware.version or ()))}'
    return None


def _register(registers: bytes, address: int, size: int) -> int:
    offset = address - BiSSBank.FIXED_ADDRESSES_START_INDEX
    return int.from_bytes(registers[offset:offset + size], 'little')


def _swap_words(data: bytes) -> bytes:
    """Turns the bytes of every 32-bit word round."""
    return b''.join(data[i:i + 4][::-1] for i in range(0, len(data), 4))
