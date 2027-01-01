.. meta::
   :description: First steps with the LENZ FlashTool: read a BiSS C encoder in the browser, in the terminal or with a short Python program.

Quick start
===========

To get started,

- connect LENZ FlashTool device and an encoder on channel 2 (see :ref:`connecting-an-encoder`),
- install the XR21V1410 USB-UART driver (Windows and macOS only, see :doc:`installation`),
- install the library
- and try a simple reading command, in one of three ways:

In the browser
--------------

Without writing code:

.. code-block:: bash

   lenz-flashtool-cli server

No hardware yet? ``lenz-flashtool-cli server --demo`` shows the same page with a simulated encoder. See :doc:`/guides/web_page`.

In the terminal
---------------

.. code-block:: bash

   lenz-flashtool-cli readserial

See :doc:`/reference/command_line` for the other commands.

In Python
---------

.. code-block:: python

   import logging
   import lenz_flashtool as lenz

   lenz.init_logging('flashtool.log', logging.INFO, logging.DEBUG)
   with lenz.FlashTool(port_description_prefixes=('XR21V',)) as ft:
       ft.biss_read_snum()

**Output**:

::

   BiSS received data:
   [  3   3  98  26  84  67  96  72   0   0   0   0  94   0  19  31   0   0
      0   0  14   0   0   0  12  37   6  26   0   0   0   0   0   0   0   0
      0   0   0   0  25   0   0   0   0   1   0   1   0   4   1   1 103 185
    165 192  83  73  66  48  56  48  75  66]
   ======= ENCODER DATA ========
   Bootloader:      00010001
   Serial No :      54436048
   Mfg. Date :      67B9A5C0
   Program   :      00040101
   Dev ID_H  :      53494230
   Dev ID_L  :      3830
   =============================
   DEVID: SIB080, Serial No: TC6048, Mfg date: 2025-02-22 10:24:00 (UTC)
   FlashTool: COM15 closed.

Next Steps
----------

- Explore the guides for detailed examples. Begin with :doc:`/guides/read_data`.
- Refer to the :doc:`/reference/api/index` for complete API documentation.
