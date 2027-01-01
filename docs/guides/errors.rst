.. meta::
   :description: Handle errors in Python programs that use lenz-flashtool: port not found, port in use and no answer from the encoder.

Errors in your program
======================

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

See :doc:`/help/troubleshooting` for the causes, and :doc:`/reference/commands_and_flags` for the error flags of the encoder.
