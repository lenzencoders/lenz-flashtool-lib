.. meta::
   :description: Change the resolution, direction and zero position of a LENZ BiSS C encoder with Python, and check the result.

Encoder settings
================

Change the resolution, the direction and the zero position of an encoder. The settings are saved in the encoder and stay after a restart.

You need the FlashTool on USB with an encoder on channel 2 (:doc:`/start/connecting`).

The :ref:`web page <web-page>` does the same without code. It also makes a backup first and checks the result.

Set the encoder resolution
--------------------------

The following example sets the resolution to 24 bits. It accepts 17 to 24 bits.
It also sets the direction, so use ``direction='CCW'`` for an encoder that counts up counterclockwise. The zero position stays as it is.

.. code-block:: python

   import lenz_flashtool as lenz

   with lenz.FlashTool(port_description_prefixes=('XR21V',)) as ft:
       ft.encoder_power_cycle()
       ft.set_resolution_and_direction(bits=24, direction='CW')

Change the encoder direction sensing
------------------------------------

``set_resolution_and_direction()`` unlocks the encoder, writes the setting, saves it and restarts the encoder.
It also writes the resolution, which is 24 bits if you leave out ``bits``. This example keeps the present resolution:

.. code-block:: python

   import lenz_flashtool as lenz

   with lenz.FlashTool(port_description_prefixes=('XR21V',)) as ft:
       ft.encoder_power_cycle()
       settings = int.from_bytes(bytes(ft.biss_addr_read(lenz.BiSSBank.REV_RES_REG_INDEX, 4)), 'little')
       bits = 17 + (settings >> 25 & 7)
       ft.set_resolution_and_direction(bits=bits, direction='CCW')   # or 'CW'

**Older firmware:**

The commands ``set_dir_cw`` and ``set_dir_ccw`` change only the direction. You unlock, save and restart yourself:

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

Zeroing
-------

The following example sets the zero position of the encoder to its current mechanical position and saves it.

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

Check the result
----------------

Read the settings again in the terminal:

.. code-block:: bash

   lenz-flashtool-cli dump
