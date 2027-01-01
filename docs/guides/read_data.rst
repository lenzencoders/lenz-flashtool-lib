.. meta::
   :description: Python examples that read a LENZ BiSS C encoder: serial number, firmware version, angle, logging to a CSV file and registers.

Read data
=========

These examples only read. They do not change the encoder.

You need the FlashTool on USB with an encoder on channel 2 (:doc:`/start/connecting`).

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

This file is only for reading. To restore the resolution, direction and zero position later, make a backup on the :ref:`web page <web-page>` instead.
The correction table of the calibration is not in these registers, so neither of them saves it.
