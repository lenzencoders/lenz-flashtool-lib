r'''
 _     _____ _   _ _____   _____ _   _  ____ ___  ____  _____ ____  ____
| |   | ____| \ | |__  /  | ____| \ | |/ ___/ _ \|  _ \| ____|  _ \/ ___|
| |   |  _| |  \| | / /   |  _| |  \| | |  | | | | | | |  _| | |_) \___ \
| |___| |___| |\  |/ /_   | |___| |\  | |__| |_| | |_| | |___|  _ < ___) |
|_____|_____|_| \_/____|  |_____|_| \_|\____\___/|____/|_____|_| \_|____/


Keeps backups of the encoder registers as JSON files, one per backup.

A backup is the same as an exported reading: the bytes of the fixed registers and of bank 0, with their decoded values.
Only the bytes are used when it is read again.

Author:
    LENZ ENCODERS, 2020-2026
'''
import datetime
import json
import logging
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from .client import ReadError
from .decode import decode_fixed_registers, knows_settings_layout

logger = logging.getLogger(__name__)

DEFAULT_FOLDER = Path.home() / 'lenz-encoder-backups'


class BackupError(ReadError):
    """A backup could not be written or read."""


class BackupFolder:
    """
    The backups in one folder. The folder is created by the first backup.

    Args:
        path: The folder.
    """

    def __init__(self, path: Path) -> None:
        self.path = path

    def save(self, reading: Dict[str, Any]) -> str:
        """
        Writes a reading of ``EncoderSession.read_registers`` to a new file and returns the name of the file.

        Raises:
            BackupError: If the encoder is in its bootloader, where its settings are empty, or the file cannot be written.
        """
        if reading['fixed']['fields']['OutCfg']['value'] is None:
            raise BackupError('The encoder is in its bootloader, where its settings are empty')
        serial = reading['fixed']['fields']['SerialNum']['value']
        name = f'{self._file_prefix(serial)}{datetime.datetime.now():%Y-%m-%d_%H-%M-%S}'
        text = json.dumps(reading, indent=2)
        try:
            self.path.mkdir(parents=True, exist_ok=True)
            for number in range(1, 100):
                file = self.path / f'{name}{f"_{number}" if number > 1 else ""}.json'
                try:
                    with file.open('x', encoding='utf-8') as f:  # never overwrites another backup
                        f.write(text)
                    logger.info('Backup written: %s', file.name)
                    return file.name
                except FileExistsError:
                    continue
        except OSError as e:
            raise BackupError(f'Cannot write to {self.path}: {e.strerror}') from e
        raise BackupError(f'Too many backups named {name}')

    def find(self, serial: Optional[str]) -> List[Dict[str, Any]]:
        """
        Lists the backups of one encoder, the latest first.

        An encoder without a serial number has none, because its backups could be those of another encoder.
        Files that are not a complete backup, were made in the bootloader, or are from firmware before 1.14, are left out.
        """
        if serial is None:
            return []
        backups = []
        for file in self.path.glob(f'{self._file_prefix(serial)}*.json'):
            backup = self._read(file)
            if backup is not None and backup.pop('serial') == serial:
                backups.append(backup)
        return sorted(backups, key=lambda backup: (backup['read_at'], backup['name']), reverse=True)

    def settings(self, name: str, serial: Optional[str]) -> Dict[str, Any]:
        """Returns the ``resolution`` in bits, ``direction`` and ``offset`` from a backup of this encoder."""
        for backup in self.find(serial):
            if backup['name'] == name:
                return {key: backup[key] for key in ('resolution', 'direction', 'offset')}
        raise BackupError(f'There is no backup {name} of encoder {serial}')

    @staticmethod
    def _file_prefix(serial: Optional[str]) -> str:
        return re.sub(r'[^A-Za-z0-9-]', '-', serial or 'no-serial') + '_'

    @staticmethod
    def _read(file: Path) -> Optional[Dict[str, Any]]:
        try:
            reading = json.loads(file.read_text(encoding='utf-8'))
            fields = decode_fixed_registers(bytes(reading['fixed']['bytes']))
            read_at = datetime.datetime.fromisoformat(reading['read_at']).isoformat()
        except (OSError, ValueError, KeyError, TypeError):
            return None
        config = fields['OutCfg']['value']
        if config is None or not knows_settings_layout(fields['ProgramVer']['value']):
            return None
        return {
            'name': file.name,
            'serial': fields['SerialNum']['value'],
            'read_at': read_at,
            'resolution': int(config['resolution'].split('-')[0]),
            'direction': config['direction'],
            'offset': config['position_offset'],
        }
