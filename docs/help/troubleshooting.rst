.. meta::
   :description: Solve problems with the LENZ FlashTool: installation, driver, connection, encoder and firmware update.

Troubleshooting
===============

Installation
------------

**ModuleNotFoundError**
   Ensure pip installs to the correct Python environment. Use ``pip --version`` to check.

Connection
----------

**FlashToolError: LENZ FlashTool not found!**
   Ensure your FlashTool device is connected and the driver is installed (on Windows and macOS). See :doc:`/start/installation`.

**Permission denied (Linux)**
   Your user has no access to serial ports. See step 2 of :doc:`/start/installation`.

**The port is in use**
   Close the other program that uses the FlashTool, also the :ref:`web page <web-page>`. Only Windows refuses a port that another program uses.
   On macOS and Linux both programs can open it and disturb each other.

**The second connection in the same program fails**
   After a failed connection start the program again. A second ``FlashTool()`` in the same program does not connect.

Encoder
-------

**The encoder does not answer**
   Check its cable and the channel: see :doc:`/start/connecting`. Channel 1 works only in the mode ``spi_spi``: see :doc:`/guides/two_encoders`.

**The angle does not change**
   If the encoder is unplugged, the FlashTool can repeat its last angle. Check the cable.

**nE or nW is 0**
   See :ref:`error-and-warning-bit`.

**FlashToolError: UART Error: No UART errors**
   The text does not say what failed at present. See :doc:`/guides/errors` to find out which step failed.

Firmware update
---------------

**The update of the encoder failed**
   Repeat it with the same two files. If the encoder does not answer any more, use **Advanced** and **Power cycle to BL** on the
   :ref:`web page <web-page>`, and then choose the files again.

**The update of the FlashTool stopped**
   Leave the FlashTool plugged in and run the update again: see :doc:`/guides/firmware_update`.

Still a problem? See :doc:`contact`.
