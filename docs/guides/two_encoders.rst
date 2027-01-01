.. meta::
   :description: Use an encoder on channel 1 of the LENZ FlashTool, and read two BiSS C encoders at the same time with Python.

Two encoders
============

The FlashTool can read two encoders, for example a LENZ encoder on channel 2 and a reference encoder on channel 1.
See :doc:`/start/connecting` for the wiring.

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

Read both encoders
------------------

Communication on channel 1 is off by default. Turn it on to read both encoders at the same time, here for 2 seconds:

.. code-block:: python

   ft.select_flashtool_mode('spi_spi')
   ft.encoder_power_cycle()      # channel 2
   ft.encoder_ch1_power_cycle()  # channel 1
   reference, encoder = ft.read_data_enc1_enc2_SPI(read_time=2.0)

The same in the terminal, saved to a CSV file:

.. code-block:: bash

   lenz-flashtool-cli setmode spispi
   lenz-flashtool-cli read-dual-spi-spi 2.0 data.csv
