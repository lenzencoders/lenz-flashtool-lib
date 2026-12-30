r'''
 _     _____ _   _ _____   _____ _   _  ____ ___  ____  _____ ____  ____
| |   | ____| \ | |__  /  | ____| \ | |/ ___/ _ \|  _ \| ____|  _ \/ ___|
| |   |  _| |  \| | / /   |  _| |  \| | |  | | | | | | |  _| | |_) \___ \
| |___| |___| |\  |/ /_   | |___| |\  | |__| |_| | |_| | |___|  _ < ___) |
|_____|_____|_| \_/____|  |_____|_| \_|\____\___/|____/|_____|_| \_|____/


Firmware update of the encoder, and the start of its bootloader when the firmware does not run.

The update sends the same data in the same order and with the same delays as ``biss_send_hex``. Unlike that function it checks
the files before the encoder enters its bootloader, and a page counts as written only when the encoder says so.

Author:
    LENZ ENCODERS, 2020-2026
'''
import logging
import re
import time
from typing import Any, Callable, Dict, List, NamedTuple, Optional, Tuple

from ..biss.commands import BISS_COMMANDSTATE, ERROR_FLAGS
from ..biss.registers import BiSSBank
from ..flashtool.hex_utils import HexRecord
from .client import BANK_SIZE, EncoderClient, ReadError
from .decode import decode_fixed_registers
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
_STARTUP_ERROR = 2  # error flag: the bootloader has started too often, so it does not start the firmware any more
_POWER_CYCLES = 12  # it stays after more than 10 starts, and only firmware that works sets the counter back
_CYCLE_ROUNDS = 2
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


class NoBootloaderError(ReadError):
    """The encoder answers, but it did not stay in its bootloader."""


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
    command_state: Optional[Dict[str, Any]] = None  # as the encoder gave it last: code and name


class UpdateStatus:
    """What the page shows of an update: how far it is, and the steps until now. The steps stay until the next update."""

    def __init__(self) -> None:
        self.progress: Optional[Progress] = None
        self._steps: List[Dict[str, Any]] = []  # replaced and never changed, because the page reads it at any time

    def as_dict(self) -> Dict[str, Any]:
        """The fields of ``Progress``, or only ``stage`` = None if no update is running, and the ``steps``."""
        progress = self.progress
        return {**({'stage': None} if progress is None else progress._asdict()), 'steps': self._steps}

    def start(self) -> None:
        """Forgets the steps of the last update."""
        self._steps = []

    def add_step(self, text: str, is_bad: bool = False) -> None:
        """Adds a step that has just ended."""
        self._steps = [*self._steps, {'time': time.strftime('%H:%M:%S'), 'text': text, 'is_bad': is_bad}]

    def add_page(self, written: int) -> None:
        """Adds a written page. Pages without a fault between them share one step."""
        if self._steps and re.match(r'Pages? 1 .*written$', self._steps[-1]['text']):
            self._steps = self._steps[:-1]
        self.add_step('Page 1 written' if written == 1 else f'Pages 1 to {written} written')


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
                    back_up: Callable[[], Any], status: UpdateStatus) -> None:
    """
    Writes firmware to the encoder, restarts it and checks that the new firmware runs.

    The first page is written last. So the encoder starts the new firmware only if everything before it was written.
    After a failure it stays in its bootloader, and the update can be started again.

    Args:
        client: The client, with the channel already selected.
        channel: The selected channel. Its encoder is switched off and on at the end.
        serial: The serial number that the encoder must have.
        firmware: What to write.
        back_up: Writes a backup of the encoder. If it raises an error, nothing is changed. It is not called if the encoder
            is in its bootloader already, because its settings are empty there.
        status: Gets the progress at every stage and after every block, and the steps.

    Raises:
        FirmwareRefusedError: If the encoder does not accept this firmware. It keeps the old one.
        NotUpdatedError: If it is not certain that the encoder runs the new firmware.
    """
    pages = [*firmware.pages[1:], firmware.pages[0]]
    written = 0
    status.add_step(f'Files checked: {len(pages)} pages, {len(pages) * 2} KB')
    status.progress = progress = Progress('saving', len(pages))
    if decode_fixed_registers(expect_encoder(client, serial))['OutCfg']['value'] is None:
        status.add_step('Register values not saved: they are empty in the bootloader')
    else:
        back_up()
        status.add_step('Register values saved')
    status.progress = progress._replace(stage='starting')
    try:
        client.run_command('reboot2bl')
        time.sleep(_BOOTLOADER_TIME)
        progress = progress._replace(stage='sending', command_state=_command_state(_read_bootloader(client)))
        status.add_step('Bootloader started')
        client.write_registers(BiSSBank.BSEL_REG_INDEX, bytes([BiSSBank.BISS_BANK_SERV]))
        client.write_registers(BiSSBank.NONCE_REG_INDEX, _swap_words(firmware.nonce))
        for page in pages:
            progress = _write_page(client, page, progress._replace(written=written), status)
            written += 1
            status.add_page(written)
        status.progress = progress._replace(stage='restarting', written=written)
        client.run_command('run')
        time.sleep(_RUN_TIME)
    except _PageError as e:
        if e.is_refused and written == 0:
            raise FirmwareRefusedError(str(e)) from e
        raise NotUpdatedError(f'{e}. {written} of {len(pages)} pages are written') from e
    finally:
        client.restart_encoders(channel)
        status.add_step('Encoder restarted')
    try:
        registers = wait_for(client, lambda registers: not _find_fault(registers, firmware))
        if registers is None:
            raise NotUpdatedError(_find_fault(client.read_fixed_registers(), firmware) or 'The encoder started late')
    except NotUpdatedError:
        raise
    except ReadError as e:
        raise NotUpdatedError(f'The encoder cannot be read after the update: {e}') from e
    status.add_step(f'Version checked: {decode_fixed_registers(registers)["ProgramVer"]["value"]}')
    if not _sends_angle(client):  # no error: the FlashTool cannot read the angle in every mode
        status.add_step('No angle yet. The encoder may still be in its bootloader', is_bad=True)


def start_bootloader(client: EncoderClient, channel: int, status: UpdateStatus) -> None:
    """
    Makes the encoder stay in its bootloader, also if its firmware does not answer. After that it can be updated.

    The bootloader counts its starts, and working firmware sets the counter back. This switches the power off and on so
    quickly that the bootloader takes the firmware for broken, like ``FlashTool.enter_bl_biss_encoder``.

    Raises:
        NoBootloaderError: If the firmware of the encoder still runs.
        ReadError: If the encoder does not answer.
    """
    for i in range(_CYCLE_ROUNDS):
        client.cycle_power(channel, _POWER_CYCLES)
        status.add_step(f'Power switched off and on {_POWER_CYCLES} times')
        try:
            flags = _register(client.read_fixed_registers(), BiSSBank.STATE_FLAG_REG_INDEX, 2)
        except ReadError:
            if i == _CYCLE_ROUNDS - 1:
                raise
            continue
        if flags >> _STARTUP_ERROR & 1:
            status.add_step('Bootloader started')
            return
    raise NoBootloaderError('The encoder answers, but it did not stay in its bootloader')


def _read_bootloader(client: EncoderClient) -> bytes:
    try:
        return wait_for(client, lambda registers: True) or b''
    except ReadError as e:
        raise NotUpdatedError(f'The bootloader does not answer: {e}') from e


def _sends_angle(client: EncoderClient) -> bool:
    for _ in range(_ATTEMPTS):
        try:
            # The bootloader answers too, with angle 0. Only the firmware fills the settings
            if wait_for(client, lambda registers: decode_fixed_registers(registers)['OutCfg']['value'] is not None) is None:
                return False
            client.read_angle()
            return True
        except ReadError:
            time.sleep(_RETRY_TIME)
    return False


def _write_page(client: EncoderClient, page: Page, progress: Progress, status: UpdateStatus) -> Progress:
    """Sends a page until the encoder confirms it. Returns the progress with the command state after that."""
    is_refused = True
    for attempt in range(1, _ATTEMPTS + 1):
        try:
            registers = _send_page(client, page, progress._replace(attempt=attempt), status)
            progress = progress._replace(command_state=_command_state(registers))
            state = progress.command_state['code']
            if state == _WRITTEN:
                return progress
            problem = BISS_COMMANDSTATE.get(state, f'state {state}').replace('BISS_COMMANDSTATE_', '')
        except ReadError as e:
            state, problem = None, str(e)
        is_refused = is_refused and state in _REFUSED
        logger.warning('Flash page %d not written, attempt %d of %d: %s', page.number, attempt, _ATTEMPTS, problem)
        status.add_step(f'Page {progress.written + 1} not written, attempt {attempt} of {_ATTEMPTS}: {problem}', is_bad=True)
        time.sleep(_RETRY_TIME)
    raise _PageError(f'Flash page {page.number} was not confirmed: {problem}', is_refused)


def _send_page(client: EncoderClient, page: Page, progress: Progress, status: UpdateStatus) -> bytes:
    """Sends a page, lets the encoder write it to its flash memory, and returns the fixed registers after that."""
    status.progress = progress
    client.write_registers(BiSSBank.BSEL_REG_INDEX, bytes([BiSSBank.BISS_BANK_SERV]))
    client.write_registers(BiSSBank.CRC32_REG_INDEX, page.crc.to_bytes(4, 'little'))
    client.write_registers(BiSSBank.PAGENUM_REG_INDEX, bytes([page.number]))
    client.write_registers(BiSSBank.BSEL_REG_INDEX, bytes([_FIRST_BANK]))
    for i, block in enumerate(page.blocks):
        client.write_registers(0, block + bytes([_FIRST_BANK + i + 1]))  # the byte after a block selects the next bank
        status.progress = progress._replace(block=i + 1)
    status.progress = progress._replace(stage='writing', block=_BLOCKS)
    time.sleep(_PAGE_SENT_TIME)
    client.run_command('load2k')
    time.sleep(_PAGE_WRITE_TIME)
    # A lost command leaves the state of the page before. The CRC of the whole firmware, checked at the start, finds that
    deadline = time.monotonic() + _BUSY_TIME
    while True:
        registers = client.read_fixed_registers()
        if _command_state(registers)['code'] not in _BUSY or time.monotonic() >= deadline:
            return registers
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


def _command_state(registers: bytes) -> Dict[str, Any]:
    return decode_fixed_registers(registers)['CommandState']['value']


def _register(registers: bytes, address: int, size: int) -> int:
    offset = address - BiSSBank.FIXED_ADDRESSES_START_INDEX
    return int.from_bytes(registers[offset:offset + size], 'little')


def _swap_words(data: bytes) -> bytes:
    """Turns the bytes of every 32-bit word round."""
    return b''.join(data[i:i + 4][::-1] for i in range(0, len(data), 4))
