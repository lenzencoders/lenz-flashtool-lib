.. meta::
   :description: Update the firmware of a LENZ BiSS C encoder or of the FlashTool itself, with Python or from the command line.

Firmware update
===============

Update the encoder
------------------

Update the firmware of the encoder. You need two files from LENZ in the same folder: the HEX file and the nonce file that belongs to it.

.. code-block:: python

   import logging
   import lenz_flashtool as lenz

   lenz.init_logging('flashtool.log', logging.INFO, logging.DEBUG)
   with lenz.FlashTool(port_description_prefixes=('XR21V',)) as ft:
       lenz.biss_send_hex('SAB039_2_1_2_3.hex', pbar=True)

.. note::
      This is the function ``lenz.biss_send_hex()`` from ``lenz_flashtool.flashtool.operations``, not a method of the ``FlashTool`` class.

``biss_send_hex()`` does not tell you if the encoder runs the new firmware. This example reads the version
afterwards and compares it with the one in the file name:

.. code-block:: python

   import sys
   import lenz_flashtool as lenz

   FILE, VERSION = 'SAB039_2_1_2_3.hex', '2.1.2.3'

   with lenz.FlashTool(port_description_prefixes=('XR21V',)):
       lenz.biss_send_hex(FILE, pbar=True)   # closes the port at the end

   with lenz.FlashTool(port_description_prefixes=('XR21V',)) as ft:   # so connect again to check the result
       ft.encoder_power_cycle()
       version = '.'.join(str(b) for b in reversed(ft.biss_addr_read(lenz.BiSSBank.PROGVER_REG_INDEX, 4)))
       flags, _ = ft.biss_read_flags()

   if version != VERSION or 'FLAGS_STARTUP_ERROR' in flags:
       sys.exit(f'Update failed: the encoder reports {version}, flags {flags}')
   print('Updated to', version)

Using the CLI:

.. code-block:: bash

   lenz-flashtool-cli sendhexfile SAB039_2_1_2_3.hex y

Or use the :ref:`web page <web-page>`, which also checks the files and the result.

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
