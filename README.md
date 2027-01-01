# lenz-flashtool
[![PyPI Version](https://img.shields.io/pypi/v/lenz-flashtool)](https://pypi.org/project/lenz-flashtool/)

FlashTool library for BiSS C Firmware Update and Calibration by LENZ Encoders.

This is the source repository for the `lenz-flashtool` Python package, designed to interface with LENZ BiSS C encoders for firmware updates, calibration, and data reading. It provides a `FlashTool` class and utility functions for working with encoder hardware, including hex file manipulation and color formatting utilities.

[**📚 Full Documentation: flashtool.lenzencoders.com**](https://flashtool.lenzencoders.com)

## Features

- Control LENZ BiSS C encoders via serial communication.
- Upload firmware and calibration data.
- Read encoder status, serial numbers, and error flags.
- Show all encoder parameters and the live angle in a local web page, and set resolution, direction and zero position there.
- Utilities for CRC calculation, hex data generation, and colored logging output.

## Installation

### From PyPI (Recommended)
```bash
pip install lenz-flashtool
```

### From local folder
```bash
pip install .
```

### From GitHub
```bash
pip install git+https://github.com/lenzencoders/lenz-flashtool-lib.git
```

## Requirements

- Python 3.8 or higher
- `pyserial>=3.5` (for serial communication)
- `numpy>=1.21.0` (for data handling)

## Usage

### Basic Example
```python
from lenz_flashtool import FlashTool, init_logging

# Set up logging
#
# Level	            Integer Value
# logging.CRITICAL  50
# logging.ERROR     40
# logging.WARNING   30
# logging.INFO      20
# logging.DEBUG     10
# logging.NOTSET    0
init_logging(logfilename="flashtool.log", stdout_level=20, file_level=10)

# Initialize FlashTool
with FlashTool(port_description_prefixes=('XR21V',)) as ft:
    # Power cycle the encoder
    ft.encoder_power_cycle()

    # Read serial number
    bootloader_ver, serial_num, mfg_date, program_ver = ft.biss_read_snum()
    print(f"Encoder Serial Number: {serial_num}")
# The connection is automatically closed when exiting the 'with' block
```

### Web page
```bash
lenz-flashtool-cli server          # with a FlashTool on USB
lenz-flashtool-cli server --demo   # with a simulated encoder, no hardware needed
lenz-flashtool-cli server --lan    # other devices in the network can open it with an access code
```
This opens a page in your browser with the live angle and all parameters of the connected encoder. Stop it with Ctrl+C.
Without `--lan` the page is not reachable from the network. While it runs, no other program can use the FlashTool.
The terminal shows what happens: connection, encoder, changes, backups and problems. Set `NO_COLOR=1` to turn the colours off.

- **Channel 1 / Channel 2** selects the encoder to read. Channel 1 works only in FlashTool mode SPI–SPI.
- **FlashTool mode**, **Read versions**, **Reset FlashTool** and **Reboot encoder** can interrupt the power of the encoders, so the page
  asks first. Do not use them while an encoder is in use or being calibrated.
- **Read versions** shows the firmware and bootloader versions of the FlashTool. Those of the encoder are always shown, under Identity. The version of this library is beside them.
- **Encoder settings** changes the resolution (17 to 24 bits), the direction (CW or CCW) and the zero position. The page asks first, writes
  to the flash memory of the encoder, restarts it and checks the result. This needs encoder firmware 1.14 or newer.
  **Zero offset** can be typed as the raw number or in degrees, minutes and seconds; the other field follows while you type.
  In the angle field type only digits, the signs come by themselves. After degrees below 36, type a space first: `12 30` for 12° 30′.
  **Restore zero** removes the zero offset. The offset is shown under Output and signal, as an angle and as the raw number.
- **nE** (error) and **nW** (warning) are 1 when all is well and red when they are 0. Point at them to see what they mean.
- **Bank 0** at the bottom of the page is a list: select any bank from 0 to 36 to see its bytes. This only reads, and
  the encoder keeps the bank that was selected before. The names are those of the 2025 encoder firmware. Backups and **Export** always contain bank 0.
- **Firmware update** writes new firmware to the encoder. Choose the encrypted `.hex` file and its `_nonce.bin` file together. The page checks
  that both files are complete, asks, saves the register values to a file, and checks the result.
  Two bars show the progress of the present page and of the whole update, which takes about 4 seconds for each page of 2 KB. A page that must be sent again is red.
  File names are not refused: the encoder itself refuses firmware that it cannot decrypt. If the name ends with the version, like
  `HAB039R_3_1_0_6.hex`, the encoder must have this version afterwards. After a failed update, choose the files again and repeat it.
  The old firmware cannot be read out or backed up: to go back to it, you need its files.
  Closing the page does not stop an update. Files for real encoders do not work with `--demo`.
- **Advanced** switches extra functions on and off, until the browser tab is closed. It shows live states (command state, error flags, whether new angles
  arrive, and the last faults that the FlashTool noticed, which it keeps until it is reset), the steps of the last update with their times, and the log that is also in the terminal.
  While it is on, **Reboot encoder** and **Reset FlashTool** do not ask first.
  **Power cycle to BL** appears too. It is for an encoder that does not answer because its firmware does not run: it switches the power off and on
  12 times, like `FlashTool.enter_bl_biss_encoder`, so that the encoder stays in its bootloader. Then choose the firmware files.
- **Back up now** saves the registers to a file in `lenz-encoder-backups` in your home folder. The page also does this before every change of
  the encoder settings. **Restore a backup** brings back the resolution, direction and zero position of the same encoder, not its calibration.
  With `--demo` the backups are deleted when the server stops.
  In its bootloader the encoder leaves its settings and calibration values empty (registers 0x4A to 0x5F and bank 0). The page then shows "–" for them and makes no backup.
- **Export** saves the values as a JSON file.

Use `--port` for another web page port and `--no-browser` to start without opening the browser.

**Headless computer, for example a Raspberry Pi:** start the server there with `--lan`. The terminal shows the addresses of the page and an
access code, which is new at every start. Type the code once in the browser of the other device. Use this only in a network that you trust:
the connection is not encrypted, and everyone with the code can change the encoder. For one person an SSH tunnel is safer: start the server with
`--no-browser`, run `ssh -L 8420:localhost:8420 pi@raspberrypi.local` on your own computer, and open `http://localhost:8420` there.

### Command line
`lenz-flashtool-cli` reads and controls the encoder from a terminal. Start it without a command, with the FlashTool connected, to see all
commands and short forms.

```bash
lenz-flashtool-cli dump                        # read and explain registers 0x40 to 0x7F
lenz-flashtool-cli angle                       # read the angle once
lenz-flashtool-cli sendhexfile firmware.hex y  # firmware update with a progress bar
```

| Command | What it does |
|---|---|
| `dump [bank]` | Serial number, versions, settings, temperature and supply, with their meaning. With a bank also its calibration data |
| `flags` | Error flags and command state |
| `angle`, `angleloop [seconds]` | Angle with nE, nW and CRC, once or until Ctrl+C |
| `reg <address> <length>`, `regb <bank> <address> <length>` | Bytes of any register, for example `reg 0x70 4` |
| `read-dual-spi-spi <seconds> [file.csv]`, `read-dual-ab-spi <seconds> [file.csv]` | Record two encoders at the same time. Select the mode first |
| `setmode <mode>` | FlashTool mode: `spispi`, `abspi`, `abuart`, `spiuartirs` or `defaultspi` |
| `setspi ch1`, `setspi ch2` | Channel to use. Channel 1 works only in mode `spispi` |
| `sendhexfile <file> [y]` | Firmware update of the encoder. The `_nonce.bin` file must be in the same folder. Check the version with `dump` afterwards |
| `readversions` | Firmware and bootloader versions of the FlashTool. This restarts it |
| `flashtool-rst` | Reset the FlashTool. It then uses its default mode and channel 2 |
| `reboot` | Restart the encoder |
| `server` | The web page described above |

`-i` starts an interactive mode with Tab completion, `-v` shows more messages, and `--format json` gives JSON for some commands, such as `flags`.
Each start writes a log to `biss_cli.log` in the current folder; choose another file with `--log-file`.
All commands and options: [Command line](https://flashtool.lenzencoders.com/reference/command_line.html).

- **To change resolution, direction or zero position, use the web page.** It makes a backup and checks the result. The CLI command `zeroing`
  alone changes nothing while the encoder is locked.
- **Some commands cannot be undone and do not ask first.** `clearcalflash` and `cleardiflut` delete calibration data. Do not use them without instructions from LENZ.

### Note on Naming
The package is installed as `lenz-flashtool` (with a hyphen), but imported in Python as `lenz_flashtool` (with an underscore) due to Python’s naming conventions.

### Shell completion (zsh)
A zsh completion for the `lenz-flashtool-cli` command ships in
[`completions/`](completions/). See [`completions/README.md`](completions/README.md)
for installation and the `zstyle` settings required to display argument hints.

## Documentation

For detailed API documentation, examples, and usage instructions, visit the [LENZ FlashTool Documentation](https://flashtool.lenzencoders.com).

## Development

### Install Locally
```bash
git clone https://github.com/lenzencoders/lenz-flashtool-lib.git
cd lenz-flashtool-lib
pip install .
```

### Run Tests
```bash
pip install pytest
pytest tests/
```

## Contributing

Contributions are welcome! Please:
1. Fork the repository.
2. Create a feature branch (`git checkout -b feature/my-feature`).
3. Commit your changes (`git commit -m "Add my feature"`).
4. Push to the branch (`git push origin feature/my-feature`).
5. Open a pull request.

Report issues at [github.com/lenzencoders/lenz-flashtool-lib/issues](https://github.com/lenzencoders/lenz-flashtool-lib/issues).

## License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.

## Contact

For support or inquiries, contact LENZ ENCODERS at [info@lenzencoders.com](mailto:devs@lenzencoders.com).
