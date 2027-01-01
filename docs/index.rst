.. meta::
   :description: Python library, command line and web page for LENZ BiSS C encoders: read the angle, change settings, calibrate and update the firmware with the LENZ FlashTool.

lenz-flashtool
==============

Read, set up, calibrate and update LENZ BiSS C encoders with the LENZ FlashTool: in the browser, in the terminal, or in your own Python program.

.. code-block:: bash

   pip install lenz-flashtool

New here? Follow the three pages under Start, in this order.

Start
-----

- :doc:`start/installation`: the library and the driver, for Windows, Linux and macOS
- :doc:`start/connecting`: pinout of the FlashTool and wiring of IRS/MRS and SAB encoders
- :doc:`start/quickstart`: read the serial number of an encoder

Guides
------

Each guide solves one task. The Python examples are complete programs: copy one, change the file names, and run it.

- :doc:`guides/web_page`: live angle, settings, backups and updates in the browser, without code
- :doc:`guides/read_data`: identify the encoder, read the angle, log to a CSV file
- :doc:`guides/settings`: resolution, direction and zero position
- :doc:`guides/firmware_update`: new firmware for the encoder or the FlashTool
- :doc:`guides/calibration`: amplitude calibration and accuracy check
- :doc:`guides/two_encoders`: use channel 1, and read both channels at the same time
- :doc:`guides/errors`: find out what failed

Reference
---------

- :doc:`reference/command_line`: commands and options of ``lenz-flashtool-cli``
- :doc:`reference/commands_and_flags`: what you can send to the encoder, and what it reports
- :doc:`reference/api/index`: ``FlashTool``, all functions, and the classes for registers, signal processing and testing

Help
----

- :doc:`help/troubleshooting`: problems with the installation, the connection and updates
- :doc:`help/contact`: support, bug reports and contributions

What is lenz-flashtool?
-----------------------

The LENZ FlashTool library provides a Python interface for interacting with LENZ BiSS encoders via a serial port FlashTool device. 
It supports operations such as reading encoder data, sending commands, managing device registers, and performing advanced 
signal processing for high-precision encoder systems. 
This documentation covers the installation, basic usage, and core functionality of the library.

The library is designed for developers and engineers working with LENZ BiSS encoders, offering both a programmatic API 
and a command-line interface (CLI) for direct device interaction. 
Key features include:

- Serial communication with LENZ BiSS encoders :mod:`lenz_flashtool.flashtool`
- Support for reading and writing BiSS registers :mod:`lenz_flashtool.biss`
- Predefined BiSS commands for common operations (e.g., reboot, calibration)
- Advanced signal processing for encoder data calibration and harmonic analysis :mod:`lenz_flashtool.encproc`
- CLI for quick device interaction and diagnostics :mod:`lenz_flashtool.biss.cli`
- Utilities for encoder processing and testing

About LENZ Encoders
-------------------

**LENZ Encoders** are non-contact, bearingless absolute angle encoders based on inductive 
position sensing through electromagnetic induction. They are designed for high-precision, 
robust applications, offering resolutions up to 24 bits and operating speeds 
up to 38,000 RPM (e.g., IRS-I34 model). Key characteristics include:

- **Ultra-lightweight and modular design**: Available in sizes from 34 mm to 150 mm (e.g., IRS-I34, IRS-I50, IRS-I150), consisting of two printed circuit boards for easy integration in space-constrained applications.
- **High accuracy and stability**: Provides precise position data, insensitive to electromagnetic fields, permanent magnets, and electrical noise.
- **Simple installation**: Bearingless and non-contact, making them ideal for harsh environments and high-speed operations.
- **BiSS® C interface**: Supports synchronous, bidirectional data transmission for reliable communication.
- **Cost-effective**: Modular solutions start at reasonable price for single units, with discounts for bulk orders.

These encoders are suitable for industrial automation, motion control, and OEM applications. 
For detailed specifications, datasheets, and sample code, visit the LENZ GitHub repository 
(https://github.com/lenzencoders/) or contact info@lenzencoders.com.

.. toctree::
   :hidden:
   :maxdepth: 2
   :caption: Start

   start/installation
   start/connecting
   start/quickstart

.. toctree::
   :hidden:
   :maxdepth: 2
   :caption: Guides

   guides/web_page
   guides/read_data
   guides/settings
   guides/firmware_update
   guides/calibration
   guides/two_encoders
   guides/errors

.. toctree::
   :hidden:
   :maxdepth: 2
   :caption: Reference

   reference/command_line
   reference/commands_and_flags

.. toctree::
   :hidden:
   :maxdepth: 2
   :caption: API Reference

   reference/api/index
   reference/api/library
   reference/api/flashtool
   reference/api/biss
   reference/api/encproc
   reference/api/utils
   reference/api/testing
   reference/api/cli

.. toctree::
   :hidden:
   :maxdepth: 2
   :caption: Help

   help/troubleshooting
   help/contact
