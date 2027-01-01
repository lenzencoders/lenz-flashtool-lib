r'''
 _     _____ _   _ _____   _____ _   _  ____ ___  ____  _____ ____  ____
| |   | ____| \ | |__  /  | ____| \ | |/ ___/ _ \|  _ \| ____|  _ \/ ___|
| |   |  _| |  \| | / /   |  _| |  \| | |  | | | | | | |  _| | |_) \___ \
| |___| |___| |\  |/ /_   | |___| |\  | |__| |_| | |_| | |___|  _ < ___) |
|_____|_____|_| \_/____|  |_____|_| \_|\____\___/|____/|_____|_| \_|____/


Tests for the encoder web page: frames, decoding, session and HTTP server. No hardware needed.

Author:
    LENZ ENCODERS, 2020-2025
'''
import contextlib
import http.client
import io
import json
import logging
import re
import threading
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from types import SimpleNamespace

import pytest
import serial

from lenz_flashtool import __version__
from lenz_flashtool.biss import FIXED_REGISTERS, BiSSBank, cli
from lenz_flashtool.biss.commands import biss_commands
from lenz_flashtool.flashtool import FlashTool, operations
from lenz_flashtool.flashtool.hex_utils import generate_byte_line
from lenz_flashtool.flashtool.uart import UartCmd
from lenz_flashtool.testing import SimulatedEncoder, SimulatedPort, sample_firmware
from lenz_flashtool.webapp import client as client_module
from lenz_flashtool.webapp import firmware as firmware_module
from lenz_flashtool.webapp import server as server_module
from lenz_flashtool.webapp import session as session_module
from lenz_flashtool.webapp import settings as settings_module
from lenz_flashtool.webapp.access import AccessCode, network_urls
from lenz_flashtool.webapp.backups import BackupError, BackupFolder
from lenz_flashtool.webapp.client import DamagedReplyError, EncoderClient, NoEncoderError, NoReplyError, ReadError
from lenz_flashtool.webapp.console import EventLog, events_in_terminal, print_start
from lenz_flashtool.webapp.decode import decode_calibration_bank, decode_fixed_registers
from lenz_flashtool.webapp.firmware import (FirmwareFileError, FirmwareRefusedError, NoBootloaderError, NotUpdatedError,
                                            parse_firmware)
from lenz_flashtool.webapp.server import EncoderServer
from lenz_flashtool.webapp.session import Connection, ConnectionFailedError, EncoderSession
from lenz_flashtool.webapp.settings import NotSavedError, OldFirmwareError, OtherEncoderError

BANK_SELECT = 0  # offset in SimulatedEncoder.fixed


@pytest.fixture(autouse=True)
def no_delays(monkeypatch):
    """The simulated hardware needs no time to start."""
    monkeypatch.setattr(settings_module, '_FLASH_TIME', 0)
    monkeypatch.setattr(settings_module, '_WAIT_TIME', 0)
    for name in ('_SETTLE_TIME', '_WRITE_TIME', '_MODE_TIME', '_POWER_OFF_TIME', '_CYCLE_TIME', '_START_TIME',
                 '_BOOTLOADER_TIME'):
        monkeypatch.setattr(client_module, name, 0)
    for name in ('_BOOTLOADER_TIME', '_PAGE_SENT_TIME', '_PAGE_WRITE_TIME', '_RETRY_TIME', '_RUN_TIME', '_BUSY_TIME'):
        monkeypatch.setattr(firmware_module, name, 0)


def port_with(change):
    """A simulated port whose replies go through ``change``."""
    port = SimulatedPort()
    answer = port.answer

    def changed(frame):
        reply = answer(frame)
        return None if reply is None else change(reply)
    port.answer = changed
    return port


@pytest.fixture(autouse=True)
def backups(tmp_path):
    """The backup folder of every session in the test."""
    session_with.backups = BackupFolder(tmp_path / 'backups')
    return session_with.backups


def session_with(port):
    return EncoderSession(lambda: Connection(port, 'TEST', port.close), session_with.backups)


def commands_sent_to(port):
    """A list that grows with the command code of every request."""
    commands = []
    write = port.write
    port.write = lambda frame: (commands.append(frame[3]), write(frame))[1]
    return commands


def serial_number(reading):
    return reading['fixed']['fields']['SerialNum']['value']


class TestRegisterTable:
    def test_has_no_gaps(self):
        address = BiSSBank.FIXED_ADDRESSES_START_INDEX
        for register in FIXED_REGISTERS:
            assert register.addr == address
            address += register.size
        assert address == 0x80

    def test_agrees_with_the_cli(self):
        cli_map = [(0x40 + offset, size, name) for offset, size, name, _ in cli.BiSSCommandLine._FIXED_REG_MAP]
        assert [tuple(register) for register in FIXED_REGISTERS] == cli_map


class TestClient:
    def test_reads_fixed_registers(self):
        port = SimulatedPort()
        assert EncoderClient(port).read_fixed_registers() == bytes(port.encoders[2].fixed)

    def test_every_damaged_byte_is_rejected(self):
        for i in range(69):
            def damage(reply, i=i):
                return reply[:i] + bytes([reply[i] ^ 0x10]) + reply[i + 1:]
            with pytest.raises(DamagedReplyError):
                EncoderClient(port_with(damage)).read_fixed_registers()

    def test_short_reply_is_rejected(self):
        with pytest.raises(DamagedReplyError, match='40 of 69'):
            EncoderClient(port_with(lambda reply: reply[:40])).read_fixed_registers()

    def test_valid_reply_to_another_request_is_rejected(self):
        with pytest.raises(DamagedReplyError, match='starts with'):
            EncoderClient(port_with(lambda reply: generate_byte_line(0, 0x92, [0] * 64))).read_fixed_registers()

    def test_silence(self):
        with pytest.raises(NoReplyError):
            EncoderClient(port_with(lambda reply: b'')).read_fixed_registers()

    def test_bank_read_restores_the_selection(self):
        port = SimulatedPort()
        port.encoders[2].fixed[BANK_SELECT] = 7
        assert EncoderClient(port).read_bank(0, selected=7) == bytes(port.encoders[2].banks[0])
        assert port.encoders[2].fixed[BANK_SELECT] == 7

    def test_bank_read_restores_the_selection_after_an_error(self):
        port = port_with(lambda reply: b'')
        port.encoders[2].fixed[BANK_SELECT] = 7
        with pytest.raises(NoReplyError):
            EncoderClient(port).read_bank(0, selected=7)
        assert port.encoders[2].fixed[BANK_SELECT] == 7

    def test_nothing_is_written_when_the_bank_is_already_selected(self):
        port = SimulatedPort()
        commands = commands_sent_to(port)
        session_with(port).read_registers()
        assert 0x0D not in commands and commands.count(0x82) == 2

    def test_angle(self):
        angle = EncoderClient(SimulatedPort(clock=lambda: 0)).read_angle()
        assert angle.degrees == pytest.approx(214.6, abs=1e-4)
        assert (angle.counter, angle.n_error, angle.n_warning, angle.crc_ok) == (2, 1, 1, True)

    def test_error_and_warning_bits(self):
        port = SimulatedPort()
        for status, bits in ((0b00, (0, 0)), (0b01, (0, 1)), (0b10, (1, 0))):
            port.encoders[2].status = status
            angle = EncoderClient(port).read_angle()
            assert (angle.n_error, angle.n_warning, angle.crc_ok) == (*bits, True)

    def test_repeated_angle_of_an_unplugged_encoder_is_rejected(self):
        port = SimulatedPort()
        client = EncoderClient(port)
        client.read_angle()
        port.encoders[2] = None
        with pytest.raises(NoEncoderError, match='no new angle'):
            client.read_angle()

    def test_unplugged_encoder_and_silent_flashtool_are_different(self):
        port = SimulatedPort()
        port.encoders[2] = None
        with pytest.raises(NoEncoderError):
            EncoderClient(port).read_fixed_registers()
        with pytest.raises(NoReplyError):
            EncoderClient(port_with(lambda reply: b'')).read_fixed_registers()

    def test_wrong_angle_crc_is_reported(self):
        def change_angle(reply):
            data = bytearray(reply[4:-1])
            data[0] ^= 1
            return generate_byte_line(0, reply[3], list(data))
        assert not EncoderClient(port_with(change_angle)).read_angle().crc_ok

    def test_reported_faults(self):
        def fault(code):
            return port_with(lambda reply: generate_byte_line(0, 0xEE, [code]))
        with pytest.raises(NoEncoderError):
            EncoderClient(fault(1)).read_fixed_registers()
        with pytest.raises(DamagedReplyError, match='BiSS fault 3'):
            EncoderClient(fault(3)).read_fixed_registers()

    def test_current(self):
        assert EncoderClient(SimulatedPort(clock=lambda: 0)).read_current_ma() == 62.4


class TestDecoding:
    def values(self, **changes):
        data = SimulatedEncoder().fixed
        for name, raw in changes.items():
            register = next(r for r in FIXED_REGISTERS if r.name == name)
            data[register.addr - 0x40:register.addr - 0x40 + register.size] = raw
        return {name: field['value'] for name, field in decode_fixed_registers(bytes(data)).items()}

    def test_sample_encoder(self):
        values = self.values()
        assert values['SerialNum'] == '1F07A3'
        assert values['DevID'] == 'SAB039'
        assert values['MfrID'] == 'LZ'
        assert values['ProgramVer'] == '1.14.2.0'
        assert values['BootloaderVer'] == '0.1.0.4'
        assert values['ProdDate'] == '2026-11-18T09:41:00Z'
        assert values['OutCfg'] == {'resolution': '24-bit', 'direction': 'CW', 'position_offset': 0}
        assert values['Vcc'] == 5021
        assert values['EncoderTemp'] == 38
        assert values['ExternalTemp'] is None
        assert [flag['bit'] for flag in values['ErrorFlags']['flags'] if flag['set']] == [9]
        states = {state['name']: state['options'][state['value']] for state in values['EncoderState']['states']}
        assert states['AmplitudeCalibration'] == 'DONE'
        assert states['Zeroing'] == 'IDLE'

    def test_output_config(self):
        values = self.values(OutCfg=bytes([0x34, 0x12, 0x00, 0x0B]))
        assert values['OutCfg'] == {'resolution': '22-bit', 'direction': 'CCW', 'position_offset': 0x1234}

    def test_blank_identity(self):
        values = self.values(SerialNum=b'\xff' * 4, DevID=bytes(6), ProdDate=b'\xff' * 4)
        assert values['SerialNum'] is values['DevID'] is values['ProdDate'] is None

    def test_unprintable_text_is_shown_as_hex(self):
        values = self.values(SerialNum=b'\x01\x02\x03\x04', DevID=b'AB\x00\x00\x00\x00')
        assert values['SerialNum'] == '01020304'
        assert values['DevID'] == '414200000000'

    def test_any_bytes_can_be_decoded_and_sent(self):
        for value in range(256):
            json.dumps(decode_fixed_registers(bytes([value]) * 64))
            json.dumps(decode_calibration_bank(bytes([value]) * 64, 'SAB039'))

    def test_calibration_bank(self):
        calibration = decode_calibration_bank(bytes(SimulatedEncoder().banks[0]), 'SAB039')
        assert calibration['amplitude']['sin'] == [-1512, -1431, 1448, 1526]
        assert calibration['coarse_offsets'][0] == [-6, 7, 41, -39]
        assert calibration['harmonics'][1] == [97, -264]

    def test_calibration_bank_of_sib080(self):
        # Read from a real encoder
        bank = bytes.fromhex('e5fed1fda1ffdcff1900e4ff76fe740269caec3fb6c8b33d74080000').ljust(64, b'\xff')
        calibration = decode_calibration_bank(bank, 'SIB080')
        assert calibration['harmonics'] == [[-283, -559], [-95, -36], [25, -28], [-394, 628]]
        assert calibration['amplitude'] is calibration['coarse_offsets'] is None

    @pytest.mark.parametrize('device_id', [None, 'MRS060', 'ILS025'])
    def test_calibration_bank_of_other_models_is_not_guessed(self, device_id):
        assert set(decode_calibration_bank(bytes(64), device_id).values()) == {None}


class TestSession:
    def test_absent_encoder(self):
        port = SimulatedPort()
        port.encoders[2].fixed[:] = b'\xff' * 64
        with pytest.raises(NoEncoderError):
            session_with(port).read_registers()
        assert port.encoders[2].fixed == b'\xff' * 64

    def test_unplugged_encoder(self):
        port = SimulatedPort()
        port.encoders[2] = None
        with pytest.raises(NoEncoderError):
            session_with(port).read_registers()

    def test_current_is_read_once_per_second(self, monkeypatch):
        now = [100.0]
        monkeypatch.setattr(session_module.time, 'monotonic', lambda: now[0])
        port = SimulatedPort()
        session = session_with(port)
        session.select_channel(2)  # connects
        commands = commands_sent_to(port)
        for _ in range(20):  # 3 seconds
            assert session.read_live()['current_ma'] > 60
            now[0] += 0.15
        assert commands.count(0x13) == 40  # two each, to see the frame counter move
        assert commands.count(0x12) == 3

    def test_reconnects_after_the_connection_is_lost(self):
        ports = []

        def connect():
            ports.append(SimulatedPort())
            return Connection(ports[-1], 'TEST', ports[-1].close)
        session = EncoderSession(connect, session_with.backups)
        session.read_live()

        def unplugged(frame):
            raise serial.SerialException('device disconnected')
        ports[0].write = unplugged
        with pytest.raises(ConnectionFailedError):
            session.read_live()
        assert not ports[0].is_open
        session.read_live()
        assert len(ports) == 2

    def test_missing_flashtool_can_be_connected_later(self, monkeypatch):
        monkeypatch.setattr('serial.tools.list_ports.comports', lambda include_links=False: [])
        for _ in range(2):
            with pytest.raises(ConnectionFailedError, match='No LENZ FlashTool found'):
                session_module.connect_flashtool()
            assert FlashTool._instance is None

    def test_port_in_use(self, monkeypatch):
        def refuse(*args, **kwargs):
            raise serial.SerialException('Access is denied')
        monkeypatch.setattr('serial.tools.list_ports.comports', lambda include_links=False: [
            SimpleNamespace(device='COM3', description='XR21V1410', hwid='USB VID:PID=04E2:1410', vid=0x04E2, pid=0x1410)])
        monkeypatch.setattr('serial.Serial', refuse)
        with pytest.raises(ConnectionFailedError, match='Access is denied'):
            session_module.connect_flashtool()

    def test_requests_do_not_overlap(self):
        port = SimulatedPort()
        session = session_with(port)
        errors = []

        def read():
            try:
                for _ in range(50):
                    session.read_registers()
                    session.read_live()
            except ReadError as e:
                errors.append(e)
        threads = [threading.Thread(target=read) for _ in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        assert not errors


class TestChannels:
    def test_each_channel_shows_its_own_encoder(self):
        session = session_with(SimulatedPort(clock=lambda: 0))
        on_2, live_2 = session.read_registers(), session.read_live()
        session.select_mode('spi_spi')
        session.select_channel(1)
        on_1, live_1 = session.read_registers(), session.read_live()
        assert (on_2['channel'], on_1['channel'], live_2['channel'], live_1['channel']) == (2, 1, 2, 1)
        assert serial_number(on_2) == '1F07A3'
        assert serial_number(on_1) == '1F025C'
        assert live_2['angle']['degrees'] == pytest.approx(214.6, abs=1e-4)
        assert live_1['angle']['degrees'] == pytest.approx(31.2, abs=1e-4)
        assert live_1['angle']['crc_ok'] and live_1['angle']['n_error'] == 1
        assert live_2['current_ma'] == 62.4 and live_1['current_ma'] is None

    def test_selecting_a_channel_changes_nothing_else(self):
        port = SimulatedPort()
        session = session_with(port)
        session.select_mode('default_spi')
        commands = commands_sent_to(port)
        for channel in (1, 2, 1):
            session.select_channel(channel)
            assert session.flashtool == {'channel': channel, 'mode': 'default_spi', 'versions': None}
            assert port.channel == channel
        assert set(commands) == {0x0A}

    @pytest.mark.parametrize('channel, off, on', [(1, 0x08, 0x09), (2, 0x0B, 0x0C)])
    def test_restart_affects_only_the_selected_encoder(self, channel, off, on):
        port = SimulatedPort()
        session = session_with(port)
        session.select_mode('spi_spi')
        session.select_channel(channel)
        commands = commands_sent_to(port)
        session.restart_encoder()
        assert commands == [off, on]

    def test_starts_on_channel_1_if_only_that_one_has_an_encoder(self):
        port = SimulatedPort()
        EncoderClient(port).select_mode('spi_spi')
        port.encoders[2] = None
        commands = commands_sent_to(port)
        reading = session_with(port).read_registers()
        assert (reading['channel'], reading['mode'], serial_number(reading)) == (1, 'spi_spi', '1F025C')
        assert not {0x01, 0x08, 0x0B} & set(commands)  # mode, power off

    def test_mode_is_shown_only_when_known(self):
        session = session_with(SimulatedPort())
        assert session.read_registers()['mode'] is None
        session.select_mode('spi_spi')
        session.select_channel(1)
        session.select_channel(2)
        assert session.read_registers()['mode'] == 'spi_spi'

    def test_reading_channel_1_proves_the_mode(self):
        port = SimulatedPort()
        EncoderClient(port).select_mode('spi_spi')
        encoder, port.encoders[1] = port.encoders[1], None
        session = session_with(port)
        session.select_channel(1)
        assert session.flashtool['mode'] is None
        port.encoders[1] = encoder
        assert session.read_registers()['mode'] == 'spi_spi'

    def test_starts_on_channel_2_after_another_program_used_channel_1(self):
        port = SimulatedPort()
        port.channel = 1
        assert serial_number(session_with(port).read_registers()) == '1F07A3'

    def test_close_goes_back_to_channel_2(self):
        port = SimulatedPort()
        session = session_with(port)
        session.select_mode('spi_spi')
        session.select_channel(1)
        session.close()
        assert port.channel == 2 and not port.is_open

    def test_empty_channel_1(self):
        port = SimulatedPort()
        port.encoders[1] = None
        session = session_with(port)
        session.select_mode('spi_spi')
        session.select_channel(1)
        with pytest.raises(NoEncoderError):
            session.read_registers()
        session.select_channel(2)
        assert serial_number(session.read_registers()) == '1F07A3'

    def test_unplugging_channel_1(self):
        port = SimulatedPort()
        session = session_with(port)
        session.select_mode('spi_spi')
        session.select_channel(1)
        session.read_live()
        port.encoders[1] = None
        with pytest.raises(NoEncoderError):
            session.read_live()
        session.select_channel(2)
        assert session.read_live()['channel'] == 2

    def test_no_restart_if_channel_1_is_already_on(self):
        port = SimulatedPort()
        EncoderClient(port).select_mode('spi_spi')
        session = session_with(port)
        commands = commands_sent_to(port)
        session.select_channel(1)
        assert session.flashtool['channel'] == port.channel == 1
        assert not {0x01, 0x08, 0x0B} & set(commands)  # mode, power off

    def test_channel_1_works_without_an_encoder_on_channel_2(self):
        port = SimulatedPort()
        port.encoders[2] = None
        session = session_with(port)
        session.select_mode('spi_spi')
        session.select_channel(1)
        assert serial_number(session.read_registers()) == '1F025C'
        assert session.read_live()['angle']['raw']


class TestFlashTool:
    VERSIONS = {'firmware': '0.1.0.14', 'bootloader': '0.1.0.3'}

    @pytest.mark.parametrize('channel', [1, 2])
    @pytest.mark.parametrize('mode, number', [
        ('spi_spi', 0), ('ab_uart', 1), ('spi_uart_irs', 2), ('ab_spi', 3), ('default_spi', 4),
    ])
    def test_selecting_a_mode_keeps_the_channel(self, mode, number, channel):
        port = SimulatedPort()
        session = session_with(port)
        session.select_channel(channel)
        frames = []
        write = port.write
        port.write = lambda frame: (frames.append(frame), write(frame))[1]
        session.select_mode(mode)
        assert (frames[0][3], frames[0][4]) == (0x01, number)
        assert {0x08, 0x09, 0x0B, 0x0C} <= {frame[3] for frame in frames}  # power of both encoders
        assert session.flashtool == {'channel': channel, 'mode': mode, 'versions': None}
        assert port.channel == channel

    def test_nothing_is_read_in_the_mode_for_irs_encoders(self):
        session = session_with(SimulatedPort())
        session.select_mode('spi_uart_irs')
        for read in (session.read_registers, session.read_live):
            with pytest.raises(NoEncoderError):
                read()

    def test_unknown_mode_is_refused(self):
        port = SimulatedPort()
        commands = commands_sent_to(port)
        with pytest.raises(ValueError):
            session_with(port).select_mode('spi')
        assert commands == []

    def test_channel_1_cannot_be_read_in_other_modes(self):
        session = session_with(SimulatedPort())
        session.select_channel(1)
        for read in (session.read_registers, session.read_live):
            with pytest.raises(NoEncoderError):
                read()
        session.select_mode('spi_spi')
        assert serial_number(session.read_registers()) == '1F025C'

    def test_reset_goes_back_to_the_default(self):
        port = SimulatedPort()
        session = session_with(port)
        session.select_mode('spi_spi')
        session.select_channel(1)
        commands = commands_sent_to(port)
        session.reset_flashtool()
        assert commands[0] == 0x83
        assert session.flashtool == {'channel': 2, 'mode': 'default_spi', 'versions': None}
        assert serial_number(session.read_registers()) == '1F07A3'

    def test_versions(self):
        port = SimulatedPort()
        session = session_with(port)
        assert session.read_registers()['versions'] is None
        commands = commands_sent_to(port)
        session.read_versions()
        assert commands[:3] == [0xFF, 0x07, 0x02]
        reading = session.read_registers()
        assert (reading['versions'], reading['mode'], reading['channel']) == (self.VERSIONS, 'default_spi', 2)

    def test_versions_leave_a_known_mode_and_channel(self):
        port = SimulatedPort()
        session = session_with(port)
        session.select_mode('spi_spi')
        session.select_channel(1)
        session.read_versions()
        assert session.flashtool == {'channel': 1, 'mode': 'spi_spi', 'versions': self.VERSIONS}
        assert port.channel == 1
        assert serial_number(session.read_registers()) == '1F025C'

    def test_versions_keep_the_channel_if_the_mode_is_not_known(self):
        port = SimulatedPort()
        session = session_with(port)
        session.select_channel(1)
        session.read_versions()
        assert session.flashtool == {'channel': 1, 'mode': 'default_spi', 'versions': self.VERSIONS}
        assert port.channel == 1

    def test_versions_without_an_encoder(self):
        port = SimulatedPort()
        port.encoders = {1: None, 2: None}
        session = session_with(port)
        session.read_versions()
        assert session.flashtool['versions'] == self.VERSIONS

    def test_failed_versions_do_not_leave_it_in_the_bootloader(self):
        port = port_with(lambda reply: b'' if reply[3] == 0x17 else reply)
        session = session_with(port)
        session.select_mode('spi_spi')
        session.select_channel(1)
        with pytest.raises(NoReplyError):
            session.read_versions()
        assert session.flashtool == {'channel': 1, 'mode': 'spi_spi', 'versions': None}
        assert serial_number(session.read_registers()) == '1F025C'

    def test_failed_versions_leave_an_unknown_mode_unknown(self):
        session = session_with(port_with(lambda reply: b'' if reply[3] == 0x17 else reply))
        with pytest.raises(NoReplyError):
            session.read_versions()
        assert session.flashtool == {'channel': 2, 'mode': None, 'versions': None}

    def test_a_build_number_of_zero_is_left_out(self):
        port = port_with(lambda reply: generate_byte_line(0, 0x17, [1, 2, 3, 0, 0, 1, 0, 10]) if reply[3] == 0x17 else reply)
        assert EncoderClient(port).read_versions() == ('1.2.3', '0.1.0.10')

    def test_a_new_connection_forgets_everything(self):
        session = session_with(SimulatedPort())
        session.select_mode('spi_spi')
        session.read_versions()
        session.close()
        assert session.flashtool == {'channel': 2, 'mode': None, 'versions': None}


@pytest.fixture
def serve():
    servers = []

    def start(port, access=None):
        server = EncoderServer(session_with(port), port=0, access=access)
        threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
        servers.append(server)
        return f'http://127.0.0.1:{server.server_port}'
    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


class TestAccessCode:
    """``server --lan``: other devices need the code from the terminal."""

    @pytest.fixture(autouse=True)
    def no_waiting(self, monkeypatch):
        monkeypatch.setattr(server_module, '_WRONG_CODE_TIME', 0)

    @staticmethod
    def request(url, method, path, body=None, **headers):
        """Unlike urllib, this does not follow redirects."""
        connection = http.client.HTTPConnection(url[len('http://'):], timeout=5)
        try:
            connection.request(method, path, body, headers)
            response = connection.getresponse()
            return response.status, response.headers, response.read()
        finally:
            connection.close()

    def log_in(self, url, code, **headers):
        return self.request(url, 'POST', '/login', urllib.parse.urlencode({'code': code}), **{'Origin': url, **headers})

    def test_nothing_is_served_without_the_code(self, serve):
        port = SimulatedPort()
        commands = commands_sent_to(port)
        url = serve(port, AccessCode())
        status, _, page = self.request(url, 'GET', '/')
        assert status == 200 and b'action="/login"' in page and b'app.js' not in page
        for path in ('/app.js', '/api/version', '/api/registers', '/api/live', '/api/log', '/api/backups', '/nothing'):
            assert self.request(url, 'GET', path)[0] == 401
        for path in ('/api/reset', '/api/zero', '/api/firmware', '/api/channel', '/nothing'):
            assert self.request(url, 'POST', path, b'{}', Origin=url)[0] == 401
        for path in ('/style.css', '/logo.svg', '/icon.svg'):
            assert self.request(url, 'GET', path)[0] == 200
        assert commands == []

    def test_code_opens_the_page(self, serve):
        access = AccessCode()
        url = serve(SimulatedPort(), access)
        status, headers, _ = self.log_in(url, f' {access.code.upper()} ')
        assert status == 303 and headers['Location'] == '/'
        assert 'HttpOnly' in headers['Set-Cookie'] and 'SameSite=Strict' in headers['Set-Cookie']
        assert access.code not in headers['Set-Cookie']
        cookie = 'other=1; ' + headers['Set-Cookie'].split(';')[0]
        assert b'app.js' in self.request(url, 'GET', '/', Cookie=cookie)[2]
        assert self.request(url, 'GET', '/api/registers', Cookie=cookie)[0] == 200
        assert self.request(url, 'POST', '/api/channel', b'{"channel": 1}', Cookie=cookie, Origin=url)[0] == 200

    def test_wrong_code(self, serve, caplog):
        url = serve(SimulatedPort(), AccessCode())
        for code in ('', 'aaaa-aaa1', 'é'):
            status, headers, page = self.log_in(url, code)
            assert status == 403 and 'Set-Cookie' not in headers and b'role="alert">' in page
        assert 'Wrong access code: 127.0.0.1' in caplog.text

    @pytest.mark.parametrize('body', [b'', b'code=' + b'a' * 2000, b'\xff'])
    def test_invalid_login(self, serve, body):
        url = serve(SimulatedPort(), AccessCode())
        assert self.request(url, 'POST', '/login', body, Origin=url)[0] == 400

    @pytest.mark.parametrize('value', ['', 'wrong', '"é"', 'é'])
    def test_wrong_cookie(self, value):
        access = AccessCode()
        assert not access.is_cookie(f'lenz_encoder_8420={value}', 8420)
        assert not access.is_cookie(AccessCode().cookie(8420).split(';')[0], 8420)
        assert not access.is_cookie(None, 8420)

    def test_other_websites_cannot_use_the_cookie(self, serve):
        access = AccessCode()
        port = SimulatedPort()
        url = serve(port, access)
        cookie = self.log_in(url, access.code)[1]['Set-Cookie'].split(';')[0]
        for origin in ({'Origin': 'http://example.com'}, {'Origin': 'null'}, {}):
            assert self.request(url, 'POST', '/api/channel', b'{"channel": 1}', Cookie=cookie, **origin)[0] == 403
        assert self.log_in(url, access.code, Origin='http://example.com')[0] == 403
        assert port.channel == 2

    def test_page_can_be_opened_by_name_and_address(self, serve):
        url = serve(SimulatedPort(), AccessCode())
        assert self.request(url, 'GET', '/', Host='raspberrypi.local:8420')[0] == 200

    def test_only_this_computer_without_lan(self):
        for access, address in ((None, '127.0.0.1'), (AccessCode(), '0.0.0.0')):
            with EncoderServer(session_with(SimulatedPort()), 0, access) as server:
                assert server.server_address[0] == address

    def test_login_exists_only_with_lan(self, serve):
        assert self.log_in(serve(SimulatedPort()), 'code')[0] == 404

    @pytest.mark.parametrize('first, second', [(None, AccessCode()), (AccessCode(), None), (None, None)])
    def test_two_servers_cannot_share_a_port(self, first, second):
        with EncoderServer(session_with(SimulatedPort()), 0, first) as server:
            with pytest.raises(OSError):
                EncoderServer(session_with(SimulatedPort()), server.server_port, second)

    def test_codes_are_new_and_easy_to_read(self):
        codes = {AccessCode().code for _ in range(100)}
        assert len(codes) == 100
        assert all(re.fullmatch('[2-9a-hjkmnp-z]{4}-[2-9a-hjkmnp-z]{4}', code) for code in codes)

    @pytest.mark.parametrize('by_name, by_route, shown', [
        (['127.0.1.1'], '192.168.1.50', ['192.168.1.50']),                # Raspberry Pi OS
        (['127.0.0.1', '10.0.90.200'], '240.0.0.2', ['10.0.90.200']),     # macOS with a VPN
        (['192.168.1.50'], '192.168.1.50', ['192.168.1.50']),
        (OSError(), OSError(), []),                                       # no network
    ])
    def test_addresses(self, monkeypatch, by_name, by_route, shown):
        def result(value):
            if isinstance(value, OSError):
                raise value
            return value

        class Probe:
            def connect(self, _):
                result(by_route)

            def getsockname(self):
                return by_route, 1
        monkeypatch.setattr('socket.gethostname', lambda: 'raspberrypi.fritz.box')
        monkeypatch.setattr('socket.gethostbyname_ex', lambda name: (name, [], result(by_name)))
        monkeypatch.setattr('socket.socket', lambda *_: contextlib.nullcontext(Probe()))
        assert network_urls(8420) == [f'http://{host}:8420' for host in [*shown, 'raspberrypi.local']]

    def test_terminal_shows_the_code(self, capsys):
        print_start(['http://192.168.1.50:8420', 'http://raspberrypi.local:8420'], Path('backups'), False, 'abcd-2345')
        output = capsys.readouterr().out
        assert 'http://192.168.1.50:8420' in output and 'http://raspberrypi.local:8420' in output and 'abcd-2345' in output

    @pytest.mark.parametrize('options, opened', [(['--lan'], []), ([], [True])])
    def test_command(self, monkeypatch, capsys, options, opened):
        calls = []
        monkeypatch.setattr('webbrowser.open', lambda url: calls.append(True))
        monkeypatch.setattr(EncoderServer, 'serve_forever', lambda self: None)
        assert server_module.main(['--demo', '--port', '0', *options]) == 0
        assert calls == opened
        assert ('Code' in capsys.readouterr().out) == bool(options)


def test_cli_starts_the_server_without_a_flashtool(monkeypatch, capsys):
    monkeypatch.setattr('sys.argv', ['lenz-flashtool-cli', 'server', '--help'])
    with pytest.raises(SystemExit) as stopped:
        cli.main()
    assert stopped.value.code == 0
    assert '--demo' in capsys.readouterr().out


class TestSettings:
    SERIAL = '1F07A3'

    @staticmethod
    def port():
        """A port whose encoder stands at 90 degrees and has an offset of 45 degrees."""
        port = SimulatedPort(clock=lambda: 0)
        port.encoders[2] = SimulatedEncoder(start=90)
        port.encoders[2].fixed[0x14:0x18] = (0x0E200000).to_bytes(4, 'little')
        port.encoders[2].save()
        return port

    @staticmethod
    def config(port):
        return int.from_bytes(port.encoders[2].fixed[0x14:0x18], 'little')

    @staticmethod
    def ignore_command(port, name):
        run = port.encoders[2]._run_command
        opcode = biss_commands[name][0].to_bytes(2, 'little')
        port.encoders[2]._run_command = lambda time_s: None if port.encoders[2].fixed[8:10] == opcode else run(time_s)

    @pytest.mark.parametrize('direction', ['CW', 'CCW'])
    @pytest.mark.parametrize('resolution', range(17, 25))
    def test_output_is_saved_and_keeps_the_offset(self, resolution, direction):
        port = self.port()
        session = session_with(port)
        session.save_output(2, self.SERIAL, resolution, direction)
        port.encoders[2].restart()
        config = session.read_registers()['fixed']['fields']['OutCfg']['value']
        assert config == {'resolution': f'{resolution}-bit', 'direction': direction, 'position_offset': 0x200000}
        degrees = session.read_live()['angle']['degrees']
        assert degrees == pytest.approx(45 if direction == 'CW' else 315, abs=360 / 2 ** resolution)

    @pytest.mark.parametrize('direction', ['CW', 'CCW'])
    def test_zero_is_saved_and_keeps_the_rest(self, direction):
        port = self.port()
        session = session_with(port)
        session.save_output(2, self.SERIAL, 20, direction)
        session.save_zero(2, self.SERIAL)
        port.encoders[2].restart()
        assert session.read_live()['angle']['degrees'] == pytest.approx(0, abs=360 / 2 ** 20)
        config = session.read_registers()['fixed']['fields']['OutCfg']['value']
        assert (config['resolution'], config['direction']) == ('20-bit', direction)

    @pytest.mark.parametrize('direction', ['CW', 'CCW'])
    def test_original_zero(self, direction, backups):
        port = self.port()
        session = session_with(port)
        session.save_output(2, self.SERIAL, 20, direction)
        session.save_original_zero(2, self.SERIAL)
        port.encoders[2].restart()
        assert self.config(port) == (0x06000000 if direction == 'CW' else 0x07000000)
        assert backups.find(self.SERIAL)[0]['offset'] == 0x200000

    @pytest.mark.parametrize('direction', ['CW', 'CCW'])
    @pytest.mark.parametrize('offset', [0, 1, 0x800000, 0xFFFFFF])
    def test_offset_is_saved_and_keeps_the_rest(self, offset, direction, backups):
        port = self.port()
        session = session_with(port)
        session.save_output(2, self.SERIAL, 20, direction, offset)
        port.encoders[2].restart()
        assert self.config(port) == (0x06000000 if direction == 'CW' else 0x07000000) + offset
        assert backups.find(self.SERIAL)[0]['offset'] == 0x200000

    @pytest.mark.parametrize('offset', [-1, 0x1000000])
    def test_invalid_offset(self, offset):
        port = self.port()
        with pytest.raises(ValueError):
            session_with(port).save_output(2, self.SERIAL, 20, 'CW', offset)
        assert self.config(port) == 0x0E200000

    def test_other_unsaved_changes_are_not_saved(self):
        port = self.port()
        client = EncoderClient(port)
        client.run_command('unlocksetup')
        client.write_registers(0x50, b'\x01\x02')
        assert port.encoders[2].fixed[0x10:0x12] == b'\x01\x02'
        session_with(port).save_output(2, self.SERIAL, 20, 'CW')
        assert port.encoders[2].fixed[0x10:0x12] == SimulatedEncoder().fixed[0x10:0x12]

    @pytest.mark.parametrize('is_unlocked, restarts', [(False, 1), (True, 2)])
    def test_only_an_unlocked_encoder_is_restarted_first(self, is_unlocked, restarts):
        port = self.port()
        if is_unlocked:
            EncoderClient(port).run_command('unlocksetup')
        count, restart = [], port.encoders[2].restart
        port.encoders[2].restart = lambda: (count.append(1), restart())
        session_with(port).save_output(2, self.SERIAL, 20, 'CW')
        assert len(count) == restarts
        assert self.config(port) == 0x06200000

    def test_encoder_is_locked_afterwards(self):
        port = self.port()
        session_with(port).save_zero(2, self.SERIAL)
        assert port.encoders[2].fixed[0x0A] & 0b11 == 0
        EncoderClient(port).write_registers(0x54, b'\0')
        assert self.config(port) == 0x0E400000

    @pytest.mark.parametrize('channel, serial', [(1, SERIAL), (2, '1F025C'), (2, None)])
    def test_another_encoder_is_not_touched(self, channel, serial):
        port = self.port()
        session = session_with(port)
        session.read_registers()
        commands = commands_sent_to(port)
        with pytest.raises(OtherEncoderError):
            session.save_output(channel, serial, 20, 'CW')
        with pytest.raises(OtherEncoderError):
            session.save_zero(channel, serial)
        assert set(commands) <= {0x82}

    @pytest.mark.parametrize('version, is_old', [((1, 13), True), ((0, 20), True), ((1, 14), False), ((2, 1), False)])
    def test_old_firmware_is_not_touched(self, version, is_old):
        port = self.port()
        port.encoders[2].fixed[0x32:0x34] = bytes(reversed(version))
        session = session_with(port)
        session.read_registers()
        commands = commands_sent_to(port)
        if is_old:
            with pytest.raises(OldFirmwareError):
                session.save_zero(2, self.SERIAL)
            assert commands == [0x82]
        else:
            session.save_zero(2, self.SERIAL)

    @pytest.mark.parametrize('command', ['unlocksetup', 'unlockflash', 'zeroing', 'saveflash'])
    def test_ignored_command(self, command):
        port = self.port()
        self.ignore_command(port, command)
        with pytest.raises(NotSavedError):
            session_with(port).save_zero(2, self.SERIAL)
        assert self.config(port) == 0x0E200000
        assert port.encoders[2].fixed[0x0A] & 0b11 == 0

    def test_ignored_write(self):
        port = self.port()
        write = port.encoders[2].write
        port.encoders[2].write = lambda address, *rest: None if address == 0x54 else write(address, *rest)
        commands = commands_sent_to(port)
        with pytest.raises(NotSavedError, match='did not take'):
            session_with(port).save_output(2, self.SERIAL, 20, 'CW')
        assert commands[-2:] == [0x0B, 0x0C]

    def test_encoder_that_does_not_restart(self):
        port = self.port()
        port._switch_power = lambda channel, on: None
        with pytest.raises(NotSavedError, match='did not restart'):
            session_with(port).save_output(2, self.SERIAL, 20, 'CW')

    def test_unplugged_while_saving(self):
        port = self.port()
        encoder = port.encoders[2]
        run = encoder._run_command

        def unplug(time_s):
            run(time_s)
            port.encoders[2] = None
        encoder._run_command = unplug
        with pytest.raises(NoEncoderError):
            session_with(port).save_zero(2, self.SERIAL)

    def test_lost_replies_are_read_again(self, monkeypatch):
        monkeypatch.setattr(settings_module, '_WAIT_TIME', 5)
        port = self.port()
        session = session_with(port)
        session.read_registers()
        answer, count, commands = port.answer, [0], commands_sent_to(port)

        def every_second(frame):
            reply = answer(frame)
            is_saving = port.encoders[2]._state('SetupLock') or 0x0B in commands  # unlocked, or already restarted
            if frame[3] != 0x82 or not is_saving:
                return reply
            count[0] += 1
            return reply if count[0] % 2 else reply[:20]
        port.answer = every_second
        session.save_output(2, self.SERIAL, 19, 'CCW')
        assert self.config(port) == 0x05200000
        assert count[0] > 4  # not only after the restart

    @pytest.mark.parametrize('resolution, direction', [(16, 'CW'), (25, 'CW'), (24, 'cw')])
    def test_invalid_settings(self, resolution, direction):
        port = self.port()
        with pytest.raises(ValueError):
            session_with(port).save_output(2, self.SERIAL, resolution, direction)
        assert self.config(port) == 0x0E200000


class TestBackups:
    SERIAL = TestSettings.SERIAL
    port = staticmethod(TestSettings.port)
    config = staticmethod(TestSettings.config)

    def test_a_backup_is_the_same_as_an_exported_reading(self, backups):
        session = session_with(self.port())
        session.back_up(2, self.SERIAL)
        [backup] = backups.find(self.SERIAL)
        saved = json.loads((backups.path / backup['name']).read_text())
        assert {**saved, 'read_at': None} == {**json.loads(json.dumps(session.read_registers())), 'read_at': None}
        assert saved['format'] == 1
        assert (backup['resolution'], backup['direction'], backup['offset']) == (24, 'CW', 0x200000)

    def test_backing_up_changes_nothing_in_the_encoder(self):
        port = self.port()
        before = bytes(port.encoders[2].fixed)
        commands = commands_sent_to(port)
        session_with(port).back_up(2, self.SERIAL)
        assert bytes(port.encoders[2].fixed) == before
        assert not {0x08, 0x09, 0x0B, 0x0C, 0x0D} & set(commands)

    @pytest.mark.parametrize('change', [
        lambda session, serial: session.save_output(2, serial, 18, 'CCW'),
        lambda session, serial: session.save_zero(2, serial),
        lambda session, serial: session.save_original_zero(2, serial),
        lambda session, serial: session.save_output(2, serial, 24, 'CW', 5),
    ])
    def test_every_change_can_be_undone(self, change, backups):
        port = self.port()
        session = session_with(port)
        change(session, self.SERIAL)
        assert self.config(port) != 0x0E200000
        [backup] = backups.find(self.SERIAL)
        session.restore(2, self.SERIAL, backup['name'])
        port.encoders[2].restart()
        assert self.config(port) == 0x0E200000
        assert len(backups.find(self.SERIAL)) == 2  # restoring is a change too

    def test_saved_settings_are_kept_too_if_others_were_in_use(self, backups):
        port = self.port()
        client = EncoderClient(port)
        client.run_command('unlocksetup')
        client.write_registers(0x54, (0x0E000005).to_bytes(4, 'little'))
        session_with(port).save_output(2, self.SERIAL, 20, 'CW')
        assert {backup['offset'] for backup in backups.find(self.SERIAL)} == {5, 0x200000}

    @pytest.mark.parametrize('change', ['save_zero', 'save_original_zero'])
    def test_nothing_is_changed_without_a_backup(self, change, backups):
        backups.path.write_text('a file, not a folder')
        port = self.port()
        commands = commands_sent_to(port)
        with pytest.raises(BackupError, match='Cannot write'):
            getattr(session_with(port), change)(2, self.SERIAL)
        assert self.config(port) == 0x0E200000
        assert not {0x0B, 0x0C, 0x0D} & set(commands)

    def test_nothing_is_changed_if_the_backup_cannot_be_read(self, backups):
        port = self.port()
        session = session_with(port)
        session.read_registers()
        answer, reads, commands = port.answer, [], commands_sent_to(port)

        def second_read_is_damaged(frame):
            reads.append(frame[3])
            return answer(frame)[:20] if len(reads) == 2 else answer(frame)
        port.answer = second_read_is_damaged
        with pytest.raises(DamagedReplyError):
            session.save_zero(2, self.SERIAL)
        assert set(commands) == {0x82} and backups.find(self.SERIAL) == []

    def test_backups_are_never_overwritten(self, backups):
        session = session_with(self.port())
        for _ in range(5):
            session.back_up(2, self.SERIAL)
        assert len({backup['name'] for backup in backups.find(self.SERIAL)}) == 5

    def test_only_backups_of_this_encoder_can_be_restored(self, backups):
        port = self.port()
        session = session_with(port)
        session.back_up(2, self.SERIAL)
        [backup] = backups.find(self.SERIAL)
        port.encoders[2] = SimulatedEncoder(b'1F\x02\x5C')
        for name in (backup['name'], '../' + backup['name'], '', 'other.json'):
            with pytest.raises(BackupError):
                session.restore(2, '1F025C', name)
        with pytest.raises(OtherEncoderError):
            session.restore(2, self.SERIAL, backup['name'])
        assert self.config(port) == 0x0E000000

    def test_renamed_backup_of_another_encoder_is_not_listed(self, backups):
        session_with(self.port()).back_up(2, self.SERIAL)
        [file] = backups.path.iterdir()
        file.rename(backups.path / '1F025C_x.json')
        assert backups.find('1F025C') == []

    def test_damaged_and_old_files_are_not_listed(self, backups):
        session_with(self.port()).back_up(2, self.SERIAL)
        [file] = backups.path.iterdir()
        reading = json.loads(file.read_text())
        old = json.loads(file.read_text())
        old['fixed']['bytes'][0x32] = 13
        texts = ['', '[]', '{}', file.read_text()[:500], json.dumps(old), json.dumps({**reading, 'read_at': 5}),
                 json.dumps({**reading, 'fixed': {'bytes': [0] * 63}}), json.dumps({**reading, 'fixed': {'bytes': [256] * 64}})]
        for i, text in enumerate(texts):
            (backups.path / f'{self.SERIAL}_{i}.json').write_text(text)
        assert [backup['name'] for backup in backups.find(self.SERIAL)] == [file.name]

    def test_encoder_without_a_serial_number(self, backups):
        port = self.port()
        port.encoders[2].fixed[4:8] = bytes(4)
        session = session_with(port)
        session.back_up(2, None)
        [file] = backups.path.iterdir()
        assert file.name.startswith('no-serial_')
        with pytest.raises(BackupError):
            session.restore(2, None, file.name)

    def test_unusual_serial_number_stays_in_the_folder(self, backups):
        port = self.port()
        port.encoders[2].fixed[4:8] = b'/.\x01\x02'
        session_with(port).back_up(2, '/.0102')
        [backup] = backups.find('/.0102')
        assert (backups.path / backup['name']).parent == backups.path and backup['name'].startswith('--0102_')

    def test_no_folder_yet(self, backups):
        assert backups.find(self.SERIAL) == [] and not backups.path.exists()


class TestFirmware:
    NAME = 'SAB039_0_1_15_0.hex'
    SERIAL = '1F07A3'

    def update(self, port, name=NAME, files=None):
        text, nonce = files or sample_firmware()
        session = session_with(port)
        session.update_firmware(2, self.SERIAL, name, text, nonce)
        return session

    @staticmethod
    def writes(port):
        """A list that grows with the address and data of every register write."""
        writes = []
        write = port.write

        def record(frame):
            if frame[3] == UartCmd.HEX_WRITE_CMD:
                writes.append(bytes(frame[1:-1]))
            return write(frame)
        port.write = record
        return writes

    @staticmethod
    def damage_blocks(port, is_damaged):
        """Changes a byte of the blocks for which ``is_damaged(number of the block since the start)`` is true."""
        encoder, blocks = port.encoders[2], []
        write = encoder.write

        def changed(address, data, time_s):
            if len(data) == 65:
                blocks.append(data)
                if is_damaged(len(blocks) - 1):
                    data = bytes([data[0] ^ 1]) + data[1:]
            write(address, data, time_s)
        encoder.write = changed
        return blocks

    @staticmethod
    def steps(session):
        """The texts of the steps, those of faults with a "!"."""
        steps = session.firmware_progress['steps']
        assert all(re.fullmatch(r'\d\d:\d\d:\d\d', step['time']) for step in steps)
        return ['!' * step['is_bad'] + step['text'] for step in steps]

    @staticmethod
    def hanging_port():
        port = SimulatedPort()
        port.encoders[2].hangs = True
        return port

    def version(self, session):
        return session.read_registers()['fixed']['fields']['ProgramVer']['value']

    def test_update(self, backups):
        port = SimulatedPort()
        session = self.update(port)
        assert self.version(session) == '0.1.15.0'
        assert not port.encoders[2].in_bootloader
        assert session.read_live()['angle']['crc_ok']
        assert session.firmware_progress['stage'] is None
        assert self.steps(session) == [
            'Files checked: 3 pages, 6 KB', 'Register values saved', 'Bootloader started', 'Pages 1 to 3 written',
            'Encoder restarted', 'Version checked: 0.1.15.0']
        assert len(backups.find(self.SERIAL)) == 1

    def test_only_the_selected_encoder_is_updated(self):
        port = SimulatedPort()
        session = session_with(port)
        session.select_mode('spi_spi')
        session.select_channel(1)
        session.update_firmware(1, '1F025C', self.NAME, *sample_firmware())
        assert self.version(session) == '0.1.15.0'
        session.select_channel(2)
        assert self.version(session) == '1.14.2.0'

    def test_sends_the_same_as_the_library(self, monkeypatch, tmp_path):
        class LibraryPort(SimulatedPort):
            in_waiting = property(lambda self: len(self._input))
            reset_output_buffer = reset_input_buffer = SimulatedPort.flush

            def write(self, frame):
                self._input.clear()  # the library clears the input after a request, when this port has answered already
                return super().write(frame)

        text, nonce = sample_firmware(pages=4)
        (tmp_path / self.NAME).write_text(text)
        (tmp_path / self.NAME.replace('.hex', '_nonce.bin')).write_bytes(nonce)
        ports = [LibraryPort(), SimulatedPort()]
        expected, sent = [self.writes(port) for port in ports]
        with monkeypatch.context() as patch:
            tool = object.__new__(FlashTool)
            tool._port = ports[0]
            patch.setattr(operations, 'FlashTool', lambda: tool)
            patch.setattr(operations, 'sleep', lambda seconds: None)
            patch.setattr('time.sleep', lambda seconds: None)
            patch.setattr(FlashTool, 'close', lambda self: None)
            operations.biss_send_hex(str(tmp_path / self.NAME))
        self.update(ports[1], files=(text, nonce))

        assert len(expected) > 4 * 32
        first = next(i for i, frame in enumerate(sent) if frame == expected[0])  # after the backup
        assert sent[first:] == expected
        assert not ports[0].encoders[2].in_bootloader

    def progress(self, port):
        """Updates the firmware and returns the different steps that the page can see meanwhile, without the block numbers."""
        session = session_with(port)
        seen = []
        write = port.write

        def record(frame):
            progress = session.firmware_progress
            if progress['stage']:
                assert (progress['pages'], progress['blocks'], progress['attempts']) == (3, 32, 3)
                seen.append(tuple(progress[name] for name in ('stage', 'written', 'attempt', 'block')))
            return write(frame)
        port.write = record
        session.update_firmware(2, self.SERIAL, self.NAME, *sample_firmware())
        blocks = [block for stage, written, _, block in seen if (stage, written) == ('sending', 0)]
        assert blocks == sorted(blocks) and set(blocks) == set(range(32))
        assert {block for stage, _, _, block in seen if stage == 'writing'} == {32}
        return list(dict.fromkeys(step[:3] for step in seen))

    def test_progress(self):
        pages = [(stage, written, 1) for written in range(3) for stage in ('sending', 'writing')]
        assert self.progress(SimulatedPort()) == [('saving', 0, 1), ('starting', 0, 1), *pages, ('restarting', 3, 1)]

    def test_progress_of_a_repeated_page(self):
        port = SimulatedPort()
        self.damage_blocks(port, lambda i: i == 40)
        assert self.progress(port)[4:9] == [
            ('sending', 1, 1), ('writing', 1, 1), ('sending', 1, 2), ('writing', 1, 2), ('sending', 2, 1)]

    @pytest.mark.parametrize('name', ['anything.hex', 'HAB039R_3_1_15_0.hex', 'SAB039_1_15_0.hex'])
    def test_names_are_not_refused(self, name):
        assert self.version(self.update(SimulatedPort(), name)) == '0.1.15.0'

    def test_damaged_page_is_sent_again(self):
        port = SimulatedPort()
        blocks = self.damage_blocks(port, lambda i: i == 40)
        assert self.version(self.update(port)) == '0.1.15.0'
        assert len(blocks) == 4 * 32

    def test_refused_firmware_changes_nothing(self):
        port = SimulatedPort()
        blocks = self.damage_blocks(port, lambda i: True)
        session = session_with(port)
        with pytest.raises(FirmwareRefusedError, match='FLASH_FW_CRC_FAULT'):
            session.update_firmware(2, self.SERIAL, self.NAME, *sample_firmware())
        assert len(blocks) == 3 * 32
        assert self.version(session) == '1.14.2.0'
        assert session.read_live()['angle']['crc_ok']

    def test_failed_update_can_be_repeated(self):
        port = SimulatedPort()
        session = session_with(port)
        damaged = [True]
        self.damage_blocks(port, lambda i: damaged[0] and i >= 32)
        with pytest.raises(NotUpdatedError, match='1 of 3 pages'):
            session.update_firmware(2, self.SERIAL, self.NAME, *sample_firmware())
        assert port.encoders[2].in_bootloader
        flags = session.read_registers()['fixed']['fields']['ErrorFlags']['value']['flags']
        assert flags[0] == {'bit': 0, 'name': 'FLAGS_FW_CRC32_CHECK_FAIL', 'set': True}
        assert session.read_states()['sends_angle'] is False

        damaged[0] = False
        session.update_firmware(2, self.SERIAL, self.NAME, *sample_firmware())
        assert self.version(session) == '0.1.15.0' and not port.encoders[2].in_bootloader

    def test_steps_of_a_repeated_page(self):
        port = SimulatedPort()
        self.damage_blocks(port, lambda i: i == 40)
        assert self.steps(self.update(port))[3:6] == [
            'Page 1 written', '!Page 2 not written, attempt 1 of 3: FLASH_FW_CRC_FAULT', 'Pages 1 to 3 written']

    def test_steps_of_a_failed_update(self):
        port = SimulatedPort()
        self.damage_blocks(port, lambda i: i >= 32)
        session = session_with(port)
        with pytest.raises(NotUpdatedError):
            session.update_firmware(2, self.SERIAL, self.NAME, *sample_firmware())
        assert self.steps(session)[-2:] == [
            'Encoder restarted', '!Stopped: Flash page 7 was not confirmed: FLASH_FW_CRC_FAULT. 1 of 3 pages are written']
        with pytest.raises(FirmwareFileError):
            session.update_firmware(2, self.SERIAL, self.NAME, '', bytes(12))
        assert len(self.steps(session)) == 1 and session.firmware_progress['stage'] is None

    def test_missing_angle_after_the_update_is_a_step(self):
        port = SimulatedPort()
        port._angle_packet = lambda: bytes(6)
        session = self.update(port)
        assert self.steps(session)[-1].startswith('!No angle yet')

    def test_angle_0_of_the_bootloader_is_no_angle(self, monkeypatch):
        monkeypatch.setattr(settings_module, '_WAIT_TIME', 0)
        port = self.hanging_port()
        session = session_with(port)
        client = EncoderClient(port)
        session.start_bootloader()
        assert client.read_angle().raw == 0 and not firmware_module._sends_angle(client)
        session.restart_encoder()
        session.update_firmware(2, self.SERIAL, self.NAME, *sample_firmware())
        assert firmware_module._sends_angle(client)

    def test_encoder_with_hanging_firmware_can_be_repaired(self):
        port = self.hanging_port()
        session = session_with(port)
        with pytest.raises(NoEncoderError):
            session.read_registers()
        session.start_bootloader()
        assert self.steps(session) == ['Power switched off and on 12 times', 'Bootloader started']
        flags = session.read_registers()['fixed']['fields']['ErrorFlags']['value']['flags']
        assert [flag['name'] for flag in flags if flag['set'] and flag['bit'] < 9] == ['FLAGS_STARTUP_ERROR']
        session.update_firmware(2, self.SERIAL, self.NAME, *sample_firmware())
        assert self.version(session) == '0.1.15.0'
        assert session.read_live()['angle']['crc_ok']

    def test_bootloader_starts_only_on_the_selected_channel(self):
        port = SimulatedPort()
        port.encoders[1].hangs = True
        session = session_with(port)
        session.select_mode('spi_spi')
        session.select_channel(1)
        session.start_bootloader()
        assert port.encoders[1].in_bootloader and not port.encoders[2].in_bootloader

    def test_working_firmware_keeps_running(self):
        session = session_with(SimulatedPort())
        with pytest.raises(NoBootloaderError):
            session.start_bootloader()
        assert self.steps(session)[-1].startswith('!Stopped: The encoder answers')
        assert self.version(session) == '1.14.2.0'

    def test_nothing_is_saved_in_the_bootloader(self, backups):
        port = self.hanging_port()
        session = session_with(port)
        session.start_bootloader()
        reading = session.read_registers()
        empty = {name for name, field in reading['fixed']['fields'].items() if field['value'] is None}
        assert empty == {'EncoderState', 'EncoderTemp', 'ExternalTemp', 'Vcc', 'FirstHarm', 'OutCfg', 'SignalAmp',
                         'CalPhase', 'ExcPhase', 'CalParams'}
        assert not any(reading['calibration']['bytes'])
        writes = self.writes(port)
        for change in (lambda: session.back_up(2, self.SERIAL), lambda: session.save_original_zero(2, self.SERIAL),
                       lambda: session.save_zero(2, self.SERIAL), lambda: session.save_output(2, self.SERIAL, 20, 'CW')):
            with pytest.raises(BackupError, match='bootloader'):
                change()
        assert not [write for write in writes if write[1] != BiSSBank.BSEL_REG_INDEX]
        session.update_firmware(2, self.SERIAL, self.NAME, *sample_firmware())
        assert self.steps(session)[1] == 'Register values not saved: they are empty in the bootloader'
        assert not backups.path.exists()

        backups.path.mkdir()
        (backups.path / f'{self.SERIAL}_2026-12-31_01-19-48.json').write_text(json.dumps(reading))  # from an older version
        assert backups.find(self.SERIAL) == []
        with pytest.raises(BackupError):
            session.restore(2, self.SERIAL, f'{self.SERIAL}_2026-12-31_01-19-48.json')

    def test_states(self):
        port = self.hanging_port()
        session = session_with(port)
        nothing = {'command_state': None, 'error_flags': None, 'sends_angle': None, 'flashtool': None}
        assert session.read_states() == nothing  # no connection yet
        with pytest.raises(NoEncoderError):
            session.read_registers()
        assert session.read_states() == {**nothing, 'flashtool': {'uart_error': 0, 'biss_fault': 0}}
        session.start_bootloader()
        states = session.read_states()
        assert states['error_flags']['flags'][2]['set'] and states['command_state']['code'] == 0
        assert session.read_live()['angle']['raw'] == 0  # it answers, but this is not an angle
        assert states['sends_angle'] is False
        session.update_firmware(2, self.SERIAL, self.NAME, *sample_firmware())
        assert session.read_states()['sends_angle'] is True

    def test_no_bootloader_without_an_encoder(self):
        port = SimulatedPort()
        port.encoders[2] = None
        with pytest.raises(NoEncoderError):
            session_with(port).start_bootloader()

    def test_lost_write_command_is_found_at_the_end(self):
        port = SimulatedPort()
        encoder = port.encoders[2]
        write_page, calls = encoder._write_page, []
        encoder._write_page = lambda: calls.append(1) if len(calls) == 1 else (calls.append(1), write_page())
        with pytest.raises(NotUpdatedError, match='FW_CRC32_CHECK_FAIL'):
            self.update(port)

    def test_encoder_that_ignores_the_bootloader_command(self):
        port = SimulatedPort()
        port.encoders[2]._start_bootloader = lambda: None
        with pytest.raises(NotUpdatedError, match='IDLE. 0 of 3'):
            self.update(port)

    def test_other_version_than_in_the_name(self):
        with pytest.raises(NotUpdatedError, match='1.15.0, expected 1.15.1'):
            self.update(SimulatedPort(), 'SAB039_0_1_15_1.hex')

    def test_unplugged_during_the_update(self):
        port = SimulatedPort()

        def unplug(i):
            if i == 40:
                port.encoders[2] = None
            return False
        self.damage_blocks(port, unplug)
        with pytest.raises(NotUpdatedError):
            self.update(port)

    @pytest.mark.parametrize('damage', [
        lambda lines: [],
        lambda lines: ['text'],
        lambda lines: lines[:1] + [lines[1][:20] + ('0' if lines[1][20] != '0' else '1') + lines[1][21:]] + lines[2:],
        lambda lines: lines[:5] + lines[6:],
        lambda lines: lines[:50],
        lambda lines: lines[:33] + lines[34:],
        lambda lines: lines[:3] + [lines[4], lines[3]] + lines[5:],
        lambda lines: lines[:-1] + lines[:34],
        lambda lines: [line[1:] for line in lines],
        lambda lines: [':10000000214601360121470136007EFE09D2190150'],
    ])
    def test_damaged_file_is_not_sent(self, damage, backups):
        text, nonce = sample_firmware()
        port = SimulatedPort()
        writes = self.writes(port)
        with pytest.raises(FirmwareFileError):
            self.update(port, files=('\n'.join(damage(text.splitlines())), nonce))
        assert writes == [] and backups.find(self.SERIAL) == []

    @pytest.mark.parametrize('nonce', [b'', bytes(3), bytes(16)])
    def test_damaged_nonce_is_not_sent(self, nonce):
        with pytest.raises(FirmwareFileError, match='nonce'):
            parse_firmware(self.NAME, sample_firmware()[0], nonce)

    def test_nothing_is_changed_without_a_backup(self, backups):
        backups.path.write_text('a file where the folder should be')
        port = SimulatedPort()
        with pytest.raises(BackupError):
            self.update(port)
        assert not port.encoders[2].in_bootloader

    @pytest.mark.parametrize('channel, serial', [(1, '1F07A3'), (2, '1F025C'), (2, None)])
    def test_another_encoder_is_not_touched(self, channel, serial):
        port = SimulatedPort()
        with pytest.raises(OtherEncoderError):
            session_with(port).update_firmware(channel, serial, self.NAME, *sample_firmware())
        assert not port.encoders[2].in_bootloader


class TestTerminal:
    SERIAL = TestSettings.SERIAL

    @pytest.fixture(autouse=True)
    def show(self):
        with events_in_terminal():
            yield

    @staticmethod
    def events(capsys):
        """The printed lines without the time."""
        return [line.split(maxsplit=1)[1] for line in capsys.readouterr().out.splitlines()]

    def test_log_for_the_page(self, capsys):
        log = EventLog()
        with events_in_terminal(log):
            logging.getLogger('lenz_flashtool.webapp.session').warning('No encoder: %s', 'cable')
            for i in range(200):
                logging.getLogger('lenz_flashtool.webapp').info('Event %d', i)
            events = log.newest()
        assert len(events) == 200 and events[-1]['text'] == 'Event 199' and events[0]['level'] == 'INFO'
        logging.getLogger('lenz_flashtool.webapp').error('Later')
        assert log.newest() == events

    def test_states_do_not_hide_a_lost_encoder(self, capsys):
        port = SimulatedPort()
        session = session_with(port)
        session.read_registers()
        port.encoders[2] = None
        for _ in range(3):
            with pytest.raises(NoEncoderError):
                session.read_live()
            session.read_states()
        assert any('No encoder on channel 2' in event for event in self.events(capsys))

    def test_connection_and_encoder_are_shown_once(self, capsys):
        session = session_with(SimulatedPort())
        for _ in range(3):
            session.read_registers()
            session.read_live()
        assert self.events(capsys) == [
            '● FlashTool connected: TEST',
            '● Encoder on channel 2: SAB039, serial 1F07A3, firmware 1.14.2.0, 24-bit CW, original zero',
        ]

    def test_changes(self, capsys, backups):
        session = session_with(TestSettings.port())
        session.read_registers()
        session.save_output(2, self.SERIAL, 20, 'CCW')
        session.read_registers()
        [backup] = backups.find(self.SERIAL)
        assert self.events(capsys)[1:] == [
            '● Encoder on channel 2: SAB039, serial 1F07A3, firmware 1.14.2.0, 24-bit CW, zero moved by 45.0000°',
            f"● Backup written: {backup['name']}",
            '● Settings saved',
            '● Encoder on channel 2: SAB039, serial 1F07A3, firmware 1.14.2.0, 20-bit CCW, zero moved by 45.0000°',
        ]

    def test_a_problem_is_shown_once_and_its_end_too(self, capsys):
        port = SimulatedPort()
        session = session_with(port)
        session.read_registers()
        encoder, port.encoders[2] = port.encoders[2], None
        self.events(capsys)
        for _ in range(2):
            with pytest.raises(NoEncoderError):
                session.read_live()
        assert self.events(capsys) == []  # a lost frame or two
        for read in (session.read_live, session.read_live, session.read_registers):
            with pytest.raises(NoEncoderError):
                read()
        assert self.events(capsys) == ['▲ No encoder on channel 2: The encoder sends no new angle']
        port.encoders[2] = encoder
        session.read_registers()
        assert [event[:24] for event in self.events(capsys)] == ['● Encoder on channel 2: ']

    def test_missing_backup(self, capsys):
        with pytest.raises(BackupError):
            session_with(SimulatedPort()).restore(2, self.SERIAL, 'x.json')
        assert self.events(capsys)[-1].startswith('▲ Nothing changed, no backup: ')

    def test_messages_of_the_flashtool_class_are_not_repeated(self, capsys, monkeypatch):
        monkeypatch.setattr('serial.tools.list_ports.comports', lambda **_: [])
        with pytest.raises(ConnectionFailedError):
            EncoderSession(session_module.connect_flashtool, session_with.backups).read_registers()
        output = capsys.readouterr()
        assert output.err == '' and output.out.count('\n') == 1 and '✕ No FlashTool: ' in output.out

    @pytest.mark.parametrize('is_terminal, no_color, coloured', [(True, '', True), (True, '1', False), (False, '', False)])
    def test_colours(self, capsys, monkeypatch, is_terminal, no_color, coloured):
        monkeypatch.setenv('NO_COLOR', no_color)
        monkeypatch.setenv('TERM', 'xterm-256color')
        monkeypatch.setattr('sys.stdout.isatty', lambda: is_terminal, raising=False)
        print_start(['http://localhost:8420'], Path.home() / 'lenz-encoder-backups', simulated=False)
        output = capsys.readouterr().out
        assert ('\033[' in output) == coloured
        assert 'http://localhost:8420' in output and '~' in output

    def test_terminal_with_an_old_code_page(self, monkeypatch):
        out = io.TextIOWrapper(io.BytesIO(), encoding='cp1252')
        monkeypatch.setattr('sys.stdout', out)
        print_start(['http://localhost:8420'], Path('backups'), simulated=True)
        session_with(TestSettings.port()).read_registers()
        out.seek(0)
        text = out.read()
        assert '|_____|' in text and '* FlashTool connected: TEST' in text and '?' not in text


class TestServer:
    def get(self, url, **headers):
        try:
            request = url if isinstance(url, urllib.request.Request) else urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(request, timeout=5) as response:
                return response.status, response.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def test_page_and_its_files(self, serve):
        url = serve(SimulatedPort())
        for path, text in (('/', b'<!DOCTYPE html>'), ('/app.js', b'/api/registers'), ('/style.css', b'aside'),
                           ('/logo.svg', b'<svg'), ('/icon.svg', b'<svg')):
            status, body = self.get(url + path)
            assert status == 200 and text in body

    def test_library_version_needs_no_flashtool(self, serve):
        port = SimulatedPort()
        commands = commands_sent_to(port)
        status, body = self.get(serve(port) + '/api/version')
        assert status == 200 and json.loads(body) == {'library': __version__}
        assert commands == []

    def test_readings(self, serve):
        url = serve(SimulatedPort())
        status, body = self.get(url + '/api/registers')
        assert status == 200
        assert json.loads(body)['fixed']['fields']['SerialNum'] == {'address': 0x44, 'size': 4, 'value': '1F07A3'}
        status, body = self.get(url + '/api/live')
        assert status == 200 and json.loads(body)['angle']['crc_ok']

    def test_every_bank_can_be_read(self, serve):
        port = SimulatedPort()
        encoder = port.encoders[2]
        encoder.fixed[BANK_SELECT] = 3
        encoder.banks.update({bank: bytearray([bank] * 64) for bank in range(1, 37)})
        url = serve(port)
        for bank in range(37):
            status, body = self.get(f'{url}/api/bank?channel=2&serial=1F07A3&bank={bank}')
            assert status == 200 and json.loads(body) == {'bank': bank, 'bytes': list(encoder.banks[bank])}
            assert encoder.fixed[BANK_SELECT] == 3

    @pytest.mark.parametrize('query', ['channel=1&serial=1F07A3', 'channel=2&serial=1F025C', 'channel=2'])
    def test_bank_of_another_encoder_is_not_shown(self, serve, query):
        status, body = self.get(serve(SimulatedPort()) + f'/api/bank?bank=5&{query}')
        assert status == 503 and json.loads(body)['error'] == 'other_encoder'

    @pytest.mark.parametrize('query', ['', 'channel=2', 'bank=5', 'channel=2&bank=37', 'channel=2&bank=-1',
                                       'channel=2&bank=x', 'channel=3&bank=5'])
    def test_invalid_bank_requests(self, serve, query):
        port = SimulatedPort()
        commands = commands_sent_to(port)
        assert self.get(serve(port) + f'/api/bank?{query}')[0] == 400
        assert commands == []

    @pytest.mark.parametrize('change, code', [
        (lambda reply: b'', 'no_reply'),
        (lambda reply: reply[:-1] + bytes([reply[-1] ^ 1]), 'damaged_reply'),
        (lambda reply: generate_byte_line(0x40, 0x92, [0xFF] * 64), 'no_encoder'),
    ])
    def test_errors(self, serve, change, code):
        status, body = self.get(serve(port_with(change)) + '/api/registers')
        assert status == 503 and json.loads(body)['error'] == code

    def post(self, url, path, body=b'', origin=None):
        return self.get(urllib.request.Request(url + path, data=body, headers={'Origin': origin or url}))

    def select(self, url, body, origin=None):
        return self.post(url, '/api/channel', body, origin)

    def test_channel_can_be_selected(self, serve):
        url = serve(SimulatedPort())
        status, body = self.select(url, b'{"channel": 1}')
        assert status == 200 and json.loads(body) == {'channel': 1, 'mode': None, 'versions': None}
        assert json.loads(self.get(url + '/api/registers')[1])['channel'] == 1

    def test_encoder_can_be_restarted(self, serve):
        port = SimulatedPort()
        commands = commands_sent_to(port)
        url = serve(port)
        assert self.get(urllib.request.Request(url + '/api/restart', data=b''))[0] == 403
        assert commands == []
        assert self.post(url, '/api/restart')[0] == 200
        assert commands[-2:] == [0x0B, 0x0C]

    def test_flashtool_can_be_changed(self, serve):
        url = serve(SimulatedPort())
        status, body = self.post(url, '/api/mode', b'{"mode": "ab_spi"}')
        assert status == 200 and json.loads(body)['mode'] == 'ab_spi'
        status, body = self.post(url, '/api/versions')
        assert status == 200 and json.loads(body)['versions'] == TestFlashTool.VERSIONS
        status, body = self.post(url, '/api/reset')
        assert status == 200 and json.loads(body)['mode'] == 'default_spi'
        assert json.loads(self.get(url + '/api/live')[1])['mode'] == 'default_spi'

    @pytest.mark.parametrize('path', ['/api/mode', '/api/versions', '/api/reset'])
    def test_other_websites_cannot_change_the_flashtool(self, serve, path):
        port = SimulatedPort()
        commands = commands_sent_to(port)
        url = serve(port)
        body = b'{"mode": "ab_spi"}'
        assert self.post(url, path, body, origin='http://example.com')[0] == 403
        assert self.get(urllib.request.Request(url + path, data=body))[0] == 403
        assert self.get(url + path)[0] == 404  # a link cannot do it either
        assert commands == []

    @pytest.mark.parametrize('body', [b'', b'[]', b'{}', b'{"mode": 0}', b'{"mode": "spi"}', b'{"mode": ["spi_spi"]}'])
    def test_invalid_mode_requests(self, serve, body):
        assert self.post(serve(SimulatedPort()), '/api/mode', body)[0] == 400

    def test_encoder_settings_can_be_changed(self, serve):
        url = serve(SimulatedPort())
        body = b'{"channel": 2, "serial": "1F07A3", "resolution": 18, "direction": "CCW"}'
        assert self.post(url, '/api/output', body)[0] == 200
        assert self.post(url, '/api/zero', b'{"channel": 2, "serial": "1F07A3"}')[0] == 200
        config = json.loads(self.get(url + '/api/registers')[1])['fixed']['fields']['OutCfg']['value']
        assert (config['resolution'], config['direction']) == ('18-bit', 'CCW') and config['position_offset']

    def test_backups_and_zero(self, serve, backups):
        url = serve(SimulatedPort())
        encoder = {'channel': 2, 'serial': '1F07A3'}
        assert json.loads(self.get(url + '/api/backups?serial=1F07A3')[1]) == {'folder': str(backups.path), 'backups': []}
        assert self.post(url, '/api/backup', json.dumps(encoder).encode())[0] == 200
        [backup] = json.loads(self.get(url + '/api/backups?serial=1F07A3')[1])['backups']
        assert self.post(url, '/api/zero', json.dumps(encoder).encode())[0] == 200
        assert self.post(url, '/api/original-zero', json.dumps(encoder).encode())[0] == 200
        assert self.post(url, '/api/restore', json.dumps({**encoder, 'name': backup['name']}).encode())[0] == 200
        assert len(json.loads(self.get(url + '/api/backups?serial=1F07A3')[1])['backups']) == 4
        assert json.loads(self.get(url + '/api/backups')[1])['backups'] == []
        assert self.post(url, '/api/restore', json.dumps(encoder).encode())[0] == 400
        status, body = self.post(url, '/api/restore', json.dumps({**encoder, 'name': '../x.json'}).encode())
        assert status == 503 and json.loads(body)['error'] == 'backup'

    @pytest.mark.parametrize('version, serial, code', [(14, 'other', 'other_encoder'), (13, '1F07A3', 'old_firmware')])
    def test_refused_changes(self, serve, version, serial, code):
        port = SimulatedPort()
        port.encoders[2].fixed[0x32] = version
        status, body = self.post(serve(port), '/api/zero', json.dumps({'channel': 2, 'serial': serial}).encode())
        assert status == 503 and json.loads(body)['error'] == code

    def test_other_websites_cannot_change_the_encoder(self, serve):
        port = SimulatedPort()
        commands = commands_sent_to(port)
        url = serve(port)
        body = b'{"channel": 2, "serial": "1F07A3", "resolution": 18, "direction": "CCW"}'
        for path in ('/api/output', '/api/zero', '/api/original-zero', '/api/backup', '/api/restore'):
            assert self.post(url, path, body, origin='http://example.com')[0] == 403
            assert self.get(urllib.request.Request(url + path, data=body))[0] == 403
            assert self.get(url + path)[0] == 404
        assert commands == []

    @pytest.mark.parametrize('change', [
        {'channel': 3}, {'channel': True}, {'serial': 5}, {'resolution': 16}, {'resolution': 25}, {'resolution': 20.0},
        {'resolution': '20'}, {'resolution': None}, {'direction': 'cw'}, {'direction': None}, {'direction': ['CW']},
    ])
    def test_invalid_settings_requests(self, serve, change):
        port = SimulatedPort()
        commands = commands_sent_to(port)
        request = {'channel': 2, 'serial': '1F07A3', 'resolution': 20, 'direction': 'CW', **change}
        url = serve(port)
        assert self.post(url, '/api/output', json.dumps(request).encode())[0] == 400
        assert self.post(url, '/api/zero', b'{"channel": 2}')[0] == 400  # no serial number
        assert commands == []

    def test_offset_can_be_set(self, serve):
        url = serve(SimulatedPort())
        body = b'{"channel": 2, "serial": "1F07A3", "resolution": 20, "direction": "CW", "offset": 5873760}'
        assert self.post(url, '/api/output', body)[0] == 200
        config = json.loads(self.get(url + '/api/registers')[1])['fixed']['fields']['OutCfg']['value']
        assert config['position_offset'] == 5873760

    @pytest.mark.parametrize('offset', [-1, 0x1000000, 5.0, '5', True])
    def test_invalid_offset_requests(self, serve, offset):
        port = SimulatedPort()
        commands = commands_sent_to(port)
        request = {'channel': 2, 'serial': '1F07A3', 'resolution': 20, 'direction': 'CW', 'offset': offset}
        assert self.post(serve(port), '/api/output', json.dumps(request).encode())[0] == 400
        assert commands == []

    def test_bootloader_can_be_started(self, serve):
        port = TestFirmware.hanging_port()
        url = serve(port)
        assert self.get(url + '/api/registers')[0] == 503
        assert self.post(url, '/api/bootloader')[0] == 200
        assert self.get(url + '/api/registers')[0] == 200
        assert json.loads(self.get(url + '/api/firmware')[1])['steps'][-1]['text'] == 'Bootloader started'

    def test_states_and_log(self, serve):
        url = serve(SimulatedPort())
        assert json.loads(self.get(url + '/api/states')[1])['flashtool'] is None
        assert self.get(url + '/api/registers')[0] == 200
        assert json.loads(self.get(url + '/api/states')[1])['sends_angle'] is True
        assert json.loads(self.get(url + '/api/log')[1]) == {'events': []}

    def test_working_firmware_is_reported(self, serve):
        status, body = self.post(serve(SimulatedPort()), '/api/bootloader')
        assert status == 503 and json.loads(body)['error'] == 'no_bootloader'

    def test_firmware_can_be_updated(self, serve):
        url = serve(SimulatedPort())
        text, nonce = sample_firmware(pages=31)
        request = {'channel': 2, 'serial': '1F07A3', 'name': TestFirmware.NAME, 'text': text, 'nonce': nonce.hex()}
        assert self.post(url, '/api/firmware', json.dumps(request).encode())[0] == 200
        status = json.loads(self.get(url + '/api/firmware')[1])
        assert status['stage'] is None and status['steps'][-1]['text'] == 'Version checked: 0.1.15.0'
        fields = json.loads(self.get(url + '/api/registers')[1])['fixed']['fields']
        assert fields['ProgramVer']['value'] == '0.1.15.0'
        status, body = self.post(url, '/api/firmware', json.dumps({**request, 'text': 'text'}).encode())
        assert status == 503 and json.loads(body)['error'] == 'firmware_file'

    @pytest.mark.parametrize('change', [{'name': None}, {'text': 1}, {'nonce': 'xy'}, {'nonce': None}, {'channel': 3}])
    def test_invalid_firmware_requests(self, serve, change):
        request = {'channel': 2, 'serial': '1F07A3', 'name': 'a.hex', 'text': '', 'nonce': '', **change}
        assert self.post(serve(SimulatedPort()), '/api/firmware', json.dumps(request).encode())[0] == 400

    def test_other_websites_cannot_update_the_firmware(self, serve):
        port = SimulatedPort()
        commands = commands_sent_to(port)
        assert self.post(serve(port), '/api/firmware', b'{}', origin='http://example.com')[0] == 403
        assert commands == []

    def test_unknown_post_path(self, serve):
        assert self.post(serve(SimulatedPort()), '/api/other')[0] == 404

    def test_errors_name_the_channel(self, serve):
        port = SimulatedPort()
        port.encoders[2] = None
        assert json.loads(self.get(serve(port) + '/api/registers')[1])['channel'] == 2

    def test_other_websites_cannot_select_a_channel(self, serve):
        port = SimulatedPort()
        url = serve(port)
        body = b'{"channel": 1}'
        assert self.select(url, body, origin='http://example.com')[0] == 403
        assert self.get(urllib.request.Request(url + '/api/channel', data=body))[0] == 403
        assert port.channel == 2

    @pytest.mark.parametrize('body', [
        b'', b'1', b'[]', b'{}', b'{"channel": 3}', b'{"channel": true}', b'{"channel": 1.0}', b'{"channel": "1"}',
        b'\xff', b'{' + b' ' * 2000 + b'}',
    ])
    def test_invalid_channel_requests(self, serve, body):
        assert self.select(serve(SimulatedPort()), body)[0] == 400

    def test_other_paths_are_not_served(self, serve):
        url = serve(SimulatedPort())
        for path in ('/../server.py', '/static/app.js', '/%2e%2e/server.py'):
            assert self.get(url + path)[0] == 404

    def test_foreign_host_name_is_refused(self, serve):
        assert self.get(serve(SimulatedPort()) + '/api/registers', Host='example.com')[0] == 403
