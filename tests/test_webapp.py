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
import json
import threading
import urllib.error
import urllib.request
from types import SimpleNamespace

import pytest
import serial

from lenz_flashtool.biss import FIXED_REGISTERS, BiSSBank, cli
from lenz_flashtool.flashtool import FlashTool
from lenz_flashtool.flashtool.hex_utils import generate_byte_line
from lenz_flashtool.testing import SimulatedEncoder, SimulatedPort
from lenz_flashtool.webapp import session as session_module
from lenz_flashtool.webapp.client import DamagedReplyError, EncoderClient, NoEncoderError, NoReplyError, ReadError
from lenz_flashtool.webapp.decode import decode_calibration_bank, decode_fixed_registers
from lenz_flashtool.webapp.server import EncoderServer
from lenz_flashtool.webapp.session import Connection, ConnectionFailedError, EncoderSession, RestartNeededError

BANK_SELECT = 0  # offset in SimulatedEncoder.fixed


def port_with(change):
    """A simulated port whose replies go through ``change``."""
    port = SimulatedPort()
    answer = port.answer

    def changed(frame):
        reply = answer(frame)
        return None if reply is None else change(reply)
    port.answer = changed
    return port


def session_with(port):
    return EncoderSession(lambda: Connection(port, 'TEST', port.close))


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
        assert commands == [0x0A, 0x82, 0x82]  # select channel 2, then two reads

    def test_angle(self):
        angle = EncoderClient(SimulatedPort(clock=lambda: 0)).read_angle()
        assert angle.degrees == pytest.approx(214.6, abs=1e-4)
        assert (angle.counter, angle.n_error, angle.n_warning, angle.crc_ok) == (1, 1, 1, True)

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

    def test_channel_1_angle_is_the_newest_frame(self):
        port = SimulatedPort(clock=lambda: 0)
        client = EncoderClient(port)
        client.turn_on_channel_1()
        client.select_channel(1)
        angle = client.read_channel_1_angle()
        assert angle.degrees == pytest.approx(31.2, abs=1e-4)
        assert angle.counter == 30
        assert angle.crc_ok is angle.n_error is None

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
        commands = commands_sent_to(port)
        for _ in range(20):  # 3 seconds
            assert session.read_live()['current_ma'] > 60
            now[0] += 0.15
        assert commands.count(0x13) == 20
        assert commands.count(0x12) == 3

    def test_reconnects_after_the_connection_is_lost(self):
        ports = []

        def connect():
            ports.append(SimulatedPort())
            return Connection(ports[-1], 'TEST', ports[-1].close)
        session = EncoderSession(connect)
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
        session.select_channel(1, restart_encoders=True)
        on_1, live_1 = session.read_registers(), session.read_live()
        assert (on_2['channel'], on_1['channel'], live_2['channel'], live_1['channel']) == (2, 1, 2, 1)
        assert serial_number(on_2) == '1F07A3'
        assert serial_number(on_1) == '1F025C'
        assert live_2['angle']['degrees'] == pytest.approx(214.6, abs=1e-4)
        assert live_1['angle']['degrees'] == pytest.approx(31.2, abs=1e-4)
        assert live_2['current_ma'] == 62.4 and live_1['current_ma'] is None

    def test_encoders_are_restarted_only_with_permission_and_only_once(self):
        port = SimulatedPort()
        session = session_with(port)
        commands = commands_sent_to(port)
        with pytest.raises(RestartNeededError):
            session.select_channel(1)
        assert commands == [0x0A] and session.channel == port.channel == 2
        session.select_channel(1, restart_encoders=True)
        session.select_channel(2)
        session.select_channel(1)
        assert commands.count(0x0B) == commands.count(0x08) == 1  # power off, channels 2 and 1
        assert session.channel == port.channel == 1

    def test_starts_on_channel_2_after_another_program_used_channel_1(self):
        port = SimulatedPort()
        port.channel = 1
        assert serial_number(session_with(port).read_registers()) == '1F07A3'

    def test_close_goes_back_to_channel_2(self):
        port = SimulatedPort()
        session = session_with(port)
        session.select_channel(1, restart_encoders=True)
        session.close()
        assert port.channel == 2 and not port.is_open

    def test_empty_channel_1(self):
        port = SimulatedPort()
        port.encoders[1] = None
        session = session_with(port)
        session.select_channel(1, restart_encoders=True)
        with pytest.raises(NoEncoderError):
            session.read_registers()
        session.select_channel(2)
        assert serial_number(session.read_registers()) == '1F07A3'

    def test_unplugging_channel_1_does_not_block_the_flashtool(self):
        port = SimulatedPort()
        session = session_with(port)
        session.select_channel(1, restart_encoders=True)
        session.read_live()
        port.encoders[1] = None
        with pytest.raises(NoEncoderError):
            session.read_live()
        session.select_channel(2)
        assert session.read_live()['channel'] == 2

    def test_channel_1_works_without_an_encoder_on_channel_2(self):
        port = SimulatedPort()
        port.encoders[2] = None
        session = session_with(port)
        session.select_channel(1, restart_encoders=True)
        assert serial_number(session.read_registers()) == '1F025C'
        assert session.read_live()['angle']['raw']


@pytest.fixture
def serve():
    servers = []

    def start(port):
        server = EncoderServer(session_with(port), port=0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        return f'http://127.0.0.1:{server.server_port}'
    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


def test_cli_starts_the_server_without_a_flashtool(monkeypatch, capsys):
    monkeypatch.setattr('sys.argv', ['lenz-flashtool-cli', 'server', '--help'])
    with pytest.raises(SystemExit) as stopped:
        cli.main()
    assert stopped.value.code == 0
    assert '--demo' in capsys.readouterr().out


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
        for path, text in (('/', b'<!DOCTYPE html>'), ('/app.js', b'/api/registers'), ('/style.css', b'aside')):
            status, body = self.get(url + path)
            assert status == 200 and text in body

    def test_readings(self, serve):
        url = serve(SimulatedPort())
        status, body = self.get(url + '/api/registers')
        assert status == 200
        assert json.loads(body)['fixed']['fields']['SerialNum'] == {'address': 0x44, 'size': 4, 'value': '1F07A3'}
        status, body = self.get(url + '/api/live')
        assert status == 200 and json.loads(body)['angle']['crc_ok']

    @pytest.mark.parametrize('change, code', [
        (lambda reply: b'', 'no_reply'),
        (lambda reply: reply[:-1] + bytes([reply[-1] ^ 1]), 'damaged_reply'),
        (lambda reply: generate_byte_line(0x40, 0x92, [0xFF] * 64), 'no_encoder'),
    ])
    def test_errors(self, serve, change, code):
        status, body = self.get(serve(port_with(change)) + '/api/registers')
        assert status == 503 and json.loads(body)['error'] == code

    def select(self, url, body, origin=None):
        request = urllib.request.Request(url + '/api/channel', data=body, headers={'Origin': origin or url})
        return self.get(request)

    def test_channel_can_be_selected(self, serve):
        url = serve(SimulatedPort())
        status, body = self.select(url, b'{"channel": 1}')
        assert status == 409 and json.loads(body)['error'] == 'restart_needed'
        assert self.select(url, b'{"channel": 1, "restart_encoders": true}') == (200, b'{"channel": 1}')
        assert json.loads(self.get(url + '/api/registers')[1])['channel'] == 1

    def test_errors_name_the_channel(self, serve):
        port = SimulatedPort()
        port.encoders[2] = None
        assert json.loads(self.get(serve(port) + '/api/registers')[1])['channel'] == 2

    def test_other_websites_cannot_select_a_channel(self, serve):
        port = SimulatedPort()
        url = serve(port)
        body = b'{"channel": 1, "restart_encoders": true}'
        assert self.select(url, body, origin='http://example.com')[0] == 403
        assert self.get(urllib.request.Request(url + '/api/channel', data=body))[0] == 403
        assert port.channel == 2

    @pytest.mark.parametrize('body', [
        b'', b'1', b'[]', b'{}', b'{"channel": 3}', b'{"channel": true}', b'{"channel": 1.0}', b'{"channel": "1"}',
        b'{"channel": 1, "restart_encoders": 1}', b'\xff', b'{' + b' ' * 2000 + b'}',
    ])
    def test_invalid_channel_requests(self, serve, body):
        assert self.select(serve(SimulatedPort()), body)[0] == 400

    def test_other_paths_are_not_served(self, serve):
        url = serve(SimulatedPort())
        for path in ('/../server.py', '/static/app.js', '/%2e%2e/server.py'):
            assert self.get(url + path)[0] == 404

    def test_foreign_host_name_is_refused(self, serve):
        assert self.get(serve(SimulatedPort()) + '/api/registers', Host='example.com')[0] == 403
