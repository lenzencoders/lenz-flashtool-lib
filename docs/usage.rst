Usage
=====

This section provides examples of using **lenz-flashtool** for firmware updates, calibration and CLI operations.

Web page
--------

The library has a local web page that shows the live angle and all parameters of the encoder. It also changes the resolution,
the direction and the zero position, saves backups and updates the encoder firmware:

.. code-block:: bash

   lenz-flashtool-cli server          # with a FlashTool on USB
   lenz-flashtool-cli server --demo   # with a simulated encoder, no hardware needed

The page opens in your browser and only this computer can open it. Stop it with Ctrl+C. While it runs, do not use the FlashTool
in another program. ``--port`` selects another web page port and ``--no-browser`` does not open the browser.

Open the web page from another device
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

The FlashTool can be connected to a computer without a screen, for example a Raspberry Pi. There are two ways to open its page.

**SSH tunnel:** for one person. The connection is encrypted and nobody else in the network can open the page. Start the server on
the Raspberry Pi:

.. code-block:: bash

   lenz-flashtool-cli server --no-browser

Then connect from your own computer, with your user and host name and open ``http://localhost:8420`` there:

.. code-block:: bash

   ssh -L 8420:localhost:8420 pi@raspberrypi.local

The page works as long as this SSH connection is open. The port must be the same on both sides. For another one, use
``--port 8500`` and ``ssh -L 8500:localhost:8500``.

**Local network:** for several people, or for a phone or tablet. Start the server with ``--lan`` (useful on a Raspberry Pi without a screen):

.. code-block:: bash

   lenz-flashtool-cli server --lan

The terminal shows the addresses of the page and an access code. Open one of the addresses on the other device and type the code.
The browser remembers it until the server stops: the code is new at every start.

.. warning::
      Use ``--lan`` only in a network that you trust. The connection is not encrypted. Everyone with the code can change the settings of
      the encoder, update its firmware and switch its power off, also while somebody else uses the page.

Notes for both ways:

- The server stops when you log out of the Raspberry Pi. To keep it running, start it in ``tmux``.
- If the FlashTool cannot be opened on Linux, your user may not have access to serial ports. On Raspberry Pi OS and Debian,
  ``sudo usermod -aG dialout $USER`` gives it. Then log out and in again.
- Backups are saved on the computer with the FlashTool, in ``lenz-encoder-backups`` in the home folder.

Identify the encoder
--------------------

Read the device ID, the serial number and the firmware version of the encoder on channel 2:

.. code-block:: python

   import lenz_flashtool as lenz

   with lenz.FlashTool(port_description_prefixes=('XR21V',)) as ft:
       ft.select_spi_channel('channel2')

       device = bytes(ft.biss_addr_read(lenz.BiSSBank.DEV_ID_H_REG_INDEX, 6)).decode('ascii')
       _, serial, _, _ = ft.biss_read_snum()
       serial = bytes.fromhex(serial[:4]).decode('ascii', 'replace') + serial[4:]
       version = '.'.join(str(b) for b in reversed(ft.biss_addr_read(lenz.BiSSBank.PROGVER_REG_INDEX, 4)))
       print(f'{device}, serial {serial}, firmware {version}')

Read the angle
--------------

Read the angle of the encoder twice per second, with its error bit (nE), warning bit (nW) and CRC. Both bits are 1 when all
is well and 0 when there is an error or a warning. Stop it with Ctrl+C.

.. code-block:: python

   import time
   import lenz_flashtool as lenz

   with lenz.FlashTool(port_description_prefixes=('XR21V',)).enable_signal_handling() as ft:   # Ctrl+C closes the port
       while True:
           reading = ft.read_instant_angle_packet_enc_SPI()
           if reading:                                     # False if the reading failed
               _, (deg, minutes, seconds, n_error, n_warning, crc, status) = reading
               ok = n_error == 1 and n_warning == 1 and status == 'OK'   # nE and nW are 0 when active
               print(f'{deg:3}° {minutes:02}\' {seconds:05.2f}"', 'OK' if ok else 'check the encoder')
           time.sleep(0.5)

.. note::
      If the encoder is unplugged, the FlashTool can repeat its last angle.

Handle errors
-------------

Connect in one ``try`` block and talk to the encoder in another, so that your program can tell what failed:

.. code-block:: python

   import sys
   import lenz_flashtool as lenz

   try:
       ft = lenz.FlashTool(port_description_prefixes=('XR21V',))
   except lenz.FlashToolError as e:
       if e.__cause__:   # the port was found, but it cannot be opened
           sys.exit(f'Close the other program that uses the FlashTool: {e.__cause__}')
       sys.exit('FlashTool not found: check the USB cable')

   with ft:
       ft.select_spi_channel('channel2')
       try:
           registers = ft.biss_addr_read(lenz.BiSSBank.FIXED_ADDRESSES_START_INDEX, 64)
       except lenz.FlashToolError:
           sys.exit('The encoder does not answer: check its cable and the channel')
       print('Connected, the supply is', int.from_bytes(bytes(registers[0x0E:0x10]), 'little') / 1000, 'V')

.. note::
      - The text of a ``FlashToolError`` does not say what failed at present. It is often ``UART Error: No UART errors``.
      - Only Windows refuses a port that another program uses. On macOS and Linux both programs can open it and disturb each other.
      - After a failed connection start the program again. A second ``FlashTool()`` in the same program does not connect.
      - ``read_instant_angle_packet_enc_SPI()`` and ``read_enc2_current()`` return ``False`` instead of raising an error.

Log to a CSV file
-----------------

Write the angle, temperature, supply voltage, current and error flags of the encoder on channel 2 to a CSV file once per second.
Stop it with Ctrl+C.

.. code-block:: python

   import csv
   import time
   import lenz_flashtool as lenz
   from lenz_flashtool.biss import interpret_error_flags

   with open('encoder_log.csv', 'w', newline='') as file, \
           lenz.FlashTool(port_description_prefixes=('XR21V',)).enable_signal_handling() as ft:
       log = csv.writer(file)
       log.writerow(['time', 'angle, deg', 'temperature, C', 'supply, V', 'current, mA', 'flags'])
       ft.select_spi_channel('channel2')
       while True:
           now = time.strftime('%Y-%m-%d %H:%M:%S')
           try:
               registers = bytes(ft.biss_addr_read(0x40, 64))       # registers 0x40 to 0x7F
           except lenz.FlashToolError:
               log.writerow([now, '', '', '', '', 'no answer'])
           else:
               angle = ft.read_instant_angle_packet_enc_SPI()       # False if the reading failed
               current = ft.read_enc2_current()                     # also False then
               log.writerow([
                   now,
                   round(angle[0] * 360 / 2**24, 4) if angle else '',
                   registers[0x0C] - 64,                            # register 0x4C
                   int.from_bytes(registers[0x0E:0x10], 'little') / 1000,
                   current[1] if current else '',
                   ' '.join(interpret_error_flags(int.from_bytes(registers[0x22:0x24], 'little'))),
               ])
           file.flush()                                             # keeps the data if the program is killed
           time.sleep(1)

Use an encoder on channel 1
---------------------------

Channel 1 works only in the mode ``spi_spi`` and has its own power commands:

.. code-block:: python

   import lenz_flashtool as lenz

   with lenz.FlashTool(port_description_prefixes=('XR21V',)) as ft:
       ft.select_flashtool_mode('spi_spi')
       ft.encoder_ch1_power_cycle()             # encoder_power_cycle() is for channel 2 only
       ft.select_spi_channel('channel1')
       try:
           device = bytes(ft.biss_addr_read(lenz.BiSSBank.DEV_ID_H_REG_INDEX, 6)).decode('ascii')
           print('Channel 1:', device)
       finally:
           ft.select_spi_channel('channel2')    # the next program may expect channel 2

The FlashTool keeps the mode and the channel after the program ends. ``ft.flashtool_rst()`` sets both back to the default: channel 2,
with channel 1 off. ``set_resolution_and_direction()`` restarts only the encoder on channel 2, so call ``ft.encoder_ch1_power_cycle()``
after it if the encoder is on channel 1. ``read_enc2_current()`` always measures channel 2.

Save the registers to a file
----------------------------

Save the settings and calibration values of the encoder before you change them:

.. code-block:: python

   import json
   import sys
   import time
   import lenz_flashtool as lenz

   with lenz.FlashTool(port_description_prefixes=('XR21V',)) as ft:
       ft.select_spi_channel('channel2')
       fixed = bytes(ft.biss_addr_read(0x40, 64))       # registers 0x40 to 0x7F, the same in every bank
       if not any(fixed[0x0A:0x20]):
           sys.exit('Nothing saved: the encoder is in its bootloader, where these registers are empty')
       ft.biss_set_bank(0)
       try:
           bank0 = bytes(ft.biss_addr_read(0, 64))      # calibration values
       finally:
           ft.biss_set_bank(fixed[0])                   # the bank that was selected before

   name = time.strftime('registers_%Y-%m-%d_%H-%M-%S.json')
   with open(name, 'w') as file:
       json.dump({'bank 0': bank0.hex(' '), 'registers 0x40 to 0x7F': fixed.hex(' ')}, file, indent=2)
   print('Saved', name)

This file is only for reading. To restore the resolution, direction and zero position later, make a backup on the web page instead.
The correction table of the calibration is not in these registers, so neither of them saves it.

Firmware Update
---------------

Update firmware on a BiSS C encoder device:

.. code-block:: python

   import logging
   import lenz_flashtool as lenz

   lenz.init_logging('flashtool.log', logging.INFO, logging.DEBUG)
   with lenz.FlashTool(port_description_prefixes=('XR21V',)) as ft:
      lenz.biss_send_hex("SAB039_1_1_4.hex", pbar=True)


.. note::
      The function ``lenz.biss_send_hex()`` from the ``lenz_flashtool.operations`` module is used here, not the ``FlashTool()`` class method.


``biss_send_hex()`` does not tell you if the encoder runs the new firmware. This example reads the version afterwards:

.. code-block:: python

   import sys
   import lenz_flashtool as lenz

   FILE, VERSION = 'SAB039_2_1_2_3.hex', '2.1.2.3'  # The version is the one in the file name. The nonce file belongs to the HEX file and must be in the same folder.

   with lenz.FlashTool(port_description_prefixes=('XR21V',)):
       lenz.biss_send_hex(FILE, pbar=True)   # closes the port at the end

   with lenz.FlashTool(port_description_prefixes=('XR21V',)) as ft:   # so connect again to check the result
       ft.encoder_power_cycle()
       version = '.'.join(str(b) for b in reversed(ft.biss_addr_read(lenz.BiSSBank.PROGVER_REG_INDEX, 4)))
       flags, _ = ft.biss_read_flags()

   if version != VERSION or 'FLAGS_STARTUP_ERROR' in flags:
       sys.exit(f'Update failed: the encoder reports {version}, flags {flags}')
   print('Updated to', version)

The version is the one in the file name. The nonce file belongs to the HEX file and must be in the same folder.

Using the CLI:

.. code-block:: bash

   python -m lenz_flashtool.biss.cli sendhexfile .\SAB039_2_1_2_3.hex y

Calibration
-----------

The following example performs amplitude calibration on a LENZ encoder. The encoder's rotor must complete one full turn during
the process. If the calibration does not finish in 30 seconds, ``wait_for_flag()`` raises a ``TimeoutError``.

.. code-block:: python

   import lenz_flashtool as lenz
   from lenz_flashtool import AmplitudeCalibration

   with lenz.FlashTool(port_description_prefixes=('XR21V',)).enable_signal_handling() as ft:
       ft.encoder_power_cycle()
       ft.biss_write_command('unlocksetup')
       ft.biss_write_command('unlockflash')
       ft.biss_write_command('ampcalibrate')
       print('Turn the shaft slowly...')
       ft.wait_for_flag('AmplitudeCalibration', AmplitudeCalibration.DONE, timeout=30)   # TimeoutError if it fails
       ft.encoder_power_cycle()

.. note::
      ``AmplitudeCalibration.DONE`` is for HAB039. The LENZ calibration scripts for SIB080 and SAB wait for state 2
      instead, ``AmplitudeCalibration.SECOND_TURN``.

Accuracy check
--------------

Compare an encoder on channel 2 with a reference encoder on channel 1 while the shaft turns slowly, here for 65 seconds
at about 1 rpm. In this example both encoders must count up in the same direction. The result is in arcseconds and the plot is saved as an image.

.. code-block:: python

   import numpy as np
   import lenz_flashtool as lenz

   with lenz.FlashTool(port_description_prefixes=('XR21V',)).enable_signal_handling() as ft:
       ft.select_flashtool_mode('spi_spi')
       ft.select_spi_ch1_mode('lir_ssi')              # the reference encoder on channel 1
       reference, encoder = ft.read_data_enc1_enc2_SPI(65)

   error = np.array(encoder, dtype=np.int64) - np.array(reference, dtype=np.int64)
   error = (error - error[0] + 2**23) % 2**24 - 2**23   # no jump at 0°
   error = error * 360 * 3600 / 2**24                   # arcseconds
   print(f'Accuracy: ±{(error.max() - error.min()) / 2:.1f}"')
   lenz.plot(error - error.mean(), 'accuracy.png')

Zeroing
-----------

The following example performs zeroing on a LENZ encoder. Resets position counter to zero at current mechanical position.

.. code-block:: python

   import logging
   import time
   import lenz_flashtool as lenz

   lenz.init_logging('flashtool.log', logging.INFO, logging.DEBUG)
   with lenz.FlashTool(port_description_prefixes=('XR21V',)) as ft:
       ft.encoder_power_cycle()
       ft.biss_write_command('unlocksetup')
       ft.biss_write_command('unlockflash')
       ft.biss_write_command('zeroing')
       ft.biss_write_command('saveflash')
       time.sleep(0.2)
       ft.encoder_power_cycle()

Change the encoder direction sensing
------------------------------------

**Firmware 1.14 and newer:** ``set_resolution_and_direction()`` unlocks the encoder, writes the setting, saves it and restarts the encoder.
It also writes the resolution, which is 24 bits if you leave out ``bits``. This example keeps the present resolution:

.. code-block:: python

   import lenz_flashtool as lenz

   with lenz.FlashTool(port_description_prefixes=('XR21V',)) as ft:
       ft.encoder_power_cycle()
       settings = int.from_bytes(bytes(ft.biss_addr_read(lenz.BiSSBank.REV_RES_REG_INDEX, 4)), 'little')
       bits = 17 + (settings >> 25 & 7)
       ft.set_resolution_and_direction(bits=bits, direction='CCW')   # or 'CW'

**Firmware before 1.14:** the commands ``set_dir_cw`` and ``set_dir_ccw`` change only the direction. You unlock, save and restart yourself:

.. code-block:: python

   import logging
   import time
   import lenz_flashtool as lenz

   lenz.init_logging('flashtool.log', logging.INFO, logging.DEBUG)
   with lenz.FlashTool(port_description_prefixes=('XR21V',)) as ft:
       ft.encoder_power_cycle()
       ft.biss_write_command('unlocksetup')
       ft.biss_write_command('unlockflash')
       ft.biss_write_command('set_dir_cw')
       # ft.biss_write_command('set_dir_ccw')
       ft.biss_write_command('saveflash')
       time.sleep(0.2)
       ft.encoder_power_cycle()

.. warning::
      Do not use these two commands with firmware 1.14 or newer. The byte order of the setting changed in 1.14 and it is not confirmed
      that the commands follow it. If they do not, they move the zero position by one count and leave the direction as it is.

Set the encoder resolution
--------------------------

The following example sets the resolution to 24 bits. It accepts 17 to 24 bits and needs encoder firmware 1.14 or newer.
It also sets the direction, so use ``direction='CCW'`` for an encoder that counts up counterclockwise. The zero position stays as it is.

.. code-block:: python

   import lenz_flashtool as lenz

   with lenz.FlashTool(port_description_prefixes=('XR21V',)) as ft:
       ft.encoder_power_cycle()
       ft.set_resolution_and_direction(bits=24, direction='CW')

Update the FlashTool itself
---------------------------

This updates the firmware of the FlashTool, not of the encoder. It takes about 20 seconds.

.. warning::
      Use only a firmware file from LENZ that is made for the FlashTool, such as ``app_1.0.14.hex``. A wrong file or an interrupted update can leave
      the FlashTool unusable. Do not unplug it or stop the program during the update.

.. code-block:: python

   import logging
   import os
   import sys
   import lenz_flashtool as lenz

   FILE = 'app_1.0.14.hex'

   lenz.init_logging('flashtool.log', logging.INFO, logging.DEBUG)
   if not os.path.isfile(FILE):
       sys.exit(f'{FILE} not found')

   if not lenz.connect_and_stay_in_bl(timeout_s=5):       # True if the FlashTool is in its bootloader already
       with lenz.FlashTool(port_description_prefixes=('XR21V',)) as ft:
           ft.reboot_to_bl()
       if not lenz.connect_and_stay_in_bl(timeout_s=5):
           sys.exit('The FlashTool does not enter its bootloader')

   with lenz.FlashTool(port_description_prefixes=('XR21V',)) as ft:
       ft.download_fw_to_ft(FILE, pbar=True)              # RuntimeError if a page fails three times
       version, _ = ft.read_fw_bl_ver()                   # works only in the bootloader
       ft.reboot_to_fw()
   print('FlashTool firmware', '.'.join(str(b) for b in bytes.fromhex(version)))

The file ``app_1.0.14.hex`` gives the version ``0.1.0.14``. If the update stops with an error, or the log says
``Firmware CRC check failed!``, leave the FlashTool plugged in and run the program again.

.. Calibrate an encoder using :mod:`lenz_flashtool.encproc`:

.. .. code-block:: python

..    from lenz_flashtool.encproc import EncoderProcessor

..    # Initialize processor
..    processor = EncoderProcessor(device_id="ENC123")

..    # Perform calibration
..    processor.calibrate()

.. See :mod:`lenz_flashtool.encproc` for more details.

.. Testing
.. -------

.. Run tests with :mod:`lenz_flashtool.testing`:

.. .. code-block:: python

..    from lenz_flashtool.testing import run_tests

..    run_tests(device_id="ENC123")

For more examples, explore the :doc:`api` or refer to :doc:`getting_started`.