.. meta::
   :description: BiSS commands of LENZ encoders, the error and warning bit, error flags and command states.

BiSS commands and flags
=======================

Commands
--------

Send a command to the encoder with its name:

.. code-block:: python

   ft.biss_write_command('reboot')

Settings
~~~~~~~~

To change a setting, send ``unlocksetup`` and ``unlockflash`` first, and ``saveflash`` at the end. See :doc:`/guides/settings`.

.. biss-commands:: unlocksetup unlockflash saveflash zeroing set_dir_cw set_dir_ccw setfastbiss setdefbiss

Calibration
~~~~~~~~~~~

.. warning::
      ``clearcalflash`` and ``cleardiflut`` delete calibration data. This cannot be undone. Do not use them without instructions from LENZ.

.. biss-commands:: ampcalibrate enarccal savediftable cleardiflut clearcalflash

Restart and bootloader
~~~~~~~~~~~~~~~~~~~~~~

``biss_send_hex()`` sends the commands that an update needs: see :doc:`/guides/firmware_update`.

.. biss-commands:: reboot reboot2bl run staybl load2k non

.. _error-and-warning-bit:

Error and warning bit
---------------------

The encoder sends these two bits with every angle. Both are 1 when all is well.

- **nE is 0:** Error, do not use the angle. The encoder has not found a reliable position.
- **nW is 0:** Warning. The position was not reliable at the start, or the gap between rotor and stator is too large. Check the alignment,
  then reboot the encoder.

Error flags
-----------

Read them with ``lenz-flashtool-cli flags`` or:

.. code-block:: python

   flags, command_state = ft.biss_read_flags()

.. biss-states:: ERROR_FLAGS Bit

Command state
-------------

What the encoder is doing, or the result of the last command:

.. biss-states:: BISS_COMMANDSTATE Value
