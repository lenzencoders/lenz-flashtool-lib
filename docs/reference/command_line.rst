.. meta::
   :description: All commands and options of lenz-flashtool-cli, the command line program for LENZ BiSS C encoders.

Command line
============

``lenz-flashtool-cli`` reads and controls the encoder from a terminal. Start it without a command, with the FlashTool connected, to see all
commands and short forms. If your terminal does not find it, use ``python -m lenz_flashtool.biss.cli``.

.. code-block:: bash

   # Read and explain registers 0x40 to 0x7F
   lenz-flashtool-cli dump

   # Read the angle once
   lenz-flashtool-cli angle

   # Firmware update with a progress bar
   lenz-flashtool-cli sendhexfile firmware.hex y

.. warning::
      Some commands cannot be undone and do not ask first. ``clearcalflash`` and ``cleardiflut`` delete calibration data. Do not use them
      without instructions from LENZ.

Read the encoder
----------------

.. list-table::
   :header-rows: 1
   :widths: 40 60

   * - Command
     - What it does
   * - ``dump [bank]``
     - Serial number, versions, settings, temperature and supply, with their meaning. With a bank also its calibration data
   * - ``readserial``
     - Serial number, manufacturing date, device ID and firmware version
   * - ``flags``
     - Error flags and command state: see :doc:`commands_and_flags`
   * - ``angle``, ``angleloop [seconds]``
     - Angle with nE, nW and CRC, once or until Ctrl+C
   * - ``reg <address> <length>``
     - Bytes of any register, for example ``reg 0x70 4``
   * - ``regb <bank> <address> <length>``
     - Bytes of a register in a bank, for example ``regb 1 0x10 4``
   * - ``registers [bank]``
     - All registers of a bank. Without a number, bank 2

Change the encoder
------------------

.. list-table::
   :header-rows: 1
   :widths: 40 60

   * - Command
     - What it does
   * - ``sendhexfile <file> [y]``
     - Firmware update of the encoder. The ``_nonce.bin`` file must be in the same folder. Check the version with ``dump`` afterwards
   * - ``reboot``
     - Restart the encoder
   * - ``server``
     - The :ref:`web page <web-page>`, from version 0.3.0

To change resolution, direction or zero position, use the :ref:`web page <web-page>`. It makes a backup and checks the result. The command
``zeroing`` alone changes nothing while the encoder is locked.

The encoder commands in :doc:`commands_and_flags` also work here, for example ``lenz-flashtool-cli reboot``.

FlashTool and channels
----------------------

.. list-table::
   :header-rows: 1
   :widths: 40 60

   * - Command
     - What it does
   * - ``setmode <mode>``
     - FlashTool mode: ``spispi``, ``abspi``, ``abuart``, ``spiuartirs`` or ``defaultspi``
   * - ``setspi ch1``, ``setspi ch2``
     - Channel to use. Channel 1 works only in mode ``spispi``
   * - ``setspich1mode <mode>``
     - Protocol of channel 1: ``lenzbiss``, ``lirssi`` or ``lirbiss21b``
   * - ``read-dual-spi-spi <seconds> [file.csv]``, ``read-dual-ab-spi <seconds> [file.csv]``
     - Record two encoders at the same time. Select the mode first
   * - ``readversions``
     - Firmware and bootloader versions of the FlashTool. This restarts it
   * - ``flashtool-rst``
     - Reset the FlashTool. It then uses its default mode and channel 2
   * - ``download_fw <file>``
     - Firmware update of the FlashTool itself. Read the warning in :doc:`/guides/firmware_update` first

Options
-------

- ``-i`` starts an interactive mode with Tab completion.
- ``-v`` shows more messages.
- ``--format json`` gives JSON for some commands, such as ``flags``.
- Each start writes a log to ``biss_cli.log`` in the current folder. Choose another file with ``--log-file``.
