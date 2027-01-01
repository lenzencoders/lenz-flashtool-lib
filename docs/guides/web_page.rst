.. meta::
   :description: The local web page of lenz-flashtool: live encoder angle, settings, backups and firmware updates in the browser, without writing code.

.. _web-page:

Web page
========

.. versionadded:: 0.3.0

The library has a local web page that shows the live angle and all parameters of the encoder. It also changes the resolution,
the direction and the zero position, saves backups and updates the encoder firmware:

.. code-block:: bash

   lenz-flashtool-cli server          # with a FlashTool on USB
   lenz-flashtool-cli server --demo   # with a simulated encoder, no hardware needed

The page opens in your browser and only this computer can open it. Stop it with Ctrl+C. While it runs, do not use the FlashTool
in another program. ``--port`` selects another web page port and ``--no-browser`` does not open the browser.

The terminal shows what happens: connection, encoder, changes, backups and problems. Set ``NO_COLOR=1`` to turn the colours off.

Read the encoder
----------------

- **Channel 1 / Channel 2** selects the encoder to read. Channel 1 works only in FlashTool mode SPI–SPI.
- **nE** (error) and **nW** (warning) are 1 when all is well and red when they are 0. Point at them to see what they mean.
- **Bank 0** at the bottom of the page is a list: select any bank from 0 to 36 to see its bytes. This only reads, and the encoder keeps
  the bank that was selected before. The names are those of the 2025 encoder firmware.
- **Read versions** shows the firmware and bootloader versions of the FlashTool. Those of the encoder are always shown, under Identity.
  The version of this library is beside them.
- **Export** saves the values, with bank 0, as a JSON file.

.. warning::
      **FlashTool mode**, **Read versions**, **Reset FlashTool** and **Reboot encoder** can interrupt the power of the encoders, so the page asks
      first. Do not use them while an encoder is in use or being calibrated.

Change the settings
-------------------

**Encoder settings** changes the resolution (17 to 24 bits), the direction (CW or CCW) and the zero position. The page asks first, writes to the
flash memory of the encoder, restarts it and checks the result. This needs encoder firmware 1.14 or newer.

- **Zero offset** can be typed as the raw number or in degrees, minutes and seconds; the other field follows while you type.
  In the angle field type only digits, the signs come by themselves. After degrees below 36, type a space first: ``12 30`` for 12° 30′.
- **Restore zero** removes the zero offset. The offset is shown under Output and signal, as an angle and as the raw number.

Back up and restore
-------------------

- **Back up now** saves the registers to a file in ``lenz-encoder-backups`` in your home folder. The page also does this before every change of
  the encoder settings. With ``--demo`` the backups are deleted when the server stops.
- **Restore a backup** brings back the resolution, direction and zero position of the same encoder, not its calibration.
- In its bootloader the encoder leaves its settings and calibration values empty (registers 0x4A to 0x5F and bank 0). The page then shows "–"
  for them and makes no backup.

Update the firmware
-------------------

**Firmware update** writes new firmware to the encoder. Choose the encrypted ``.hex`` file and its ``_nonce.bin`` file together. The page checks
that both files are complete, asks, saves the register values to a file, and checks the result.

- Two bars show the progress of the present page and of the whole update, which takes about 4 seconds for each page of 2 KB.
  A page that must be sent again is red.
- File names are not refused: the encoder itself refuses firmware that it cannot decrypt. If the name ends with the version, like
  ``HAB039R_3_1_0_6.hex``, the encoder must have this version afterwards.
- After a failed update, choose the files again and repeat it.
- The old firmware cannot be read out or backed up: to go back to it, you need its files.
- Closing the page does not stop an update. Files for real encoders do not work with ``--demo``.

Advanced functions
------------------

**Advanced** switches extra functions on and off, until the browser tab is closed. It shows live states (command state, error flags, whether new
angles arrive, and the last faults that the FlashTool noticed, which it keeps until it is reset), the steps of the last update with their times, and
the log that is also in the terminal. While it is on, **Reboot encoder** and **Reset FlashTool** do not ask first.

**Power cycle to BL** appears too. It is for an encoder that does not answer because its firmware does not run: it switches the power off and on
12 times, like ``FlashTool.enter_bl_biss_encoder()``, so that the encoder stays in its bootloader. Then choose the firmware files.

Open the web page from another device
-------------------------------------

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
- If the FlashTool cannot be opened on Linux, your user may not have access to serial ports. See step 2 of :doc:`/start/installation`.
- Backups are saved on the computer with the FlashTool, in ``lenz-encoder-backups`` in the home folder.
