Installation
============

This guide explains how to install the **lenz-flashtool** library and its dependencies.

Prerequisites
-------------

- Python 3.10 or higher
- pip (Python package manager)
- XR21V1410 USB-UART driver for Windows and macOS (not required for Linux)
- LENZ FlashTool device
- A BiSS C compatible encoder device (e.g., LENZ Encoders)

Installation Steps
------------------

1. **Install lenz-flashtool**:

   It is strongly recommended to use a virtual environment when installing Python libraries 
   to avoid conflicts with other packages. The installation will remain isolated within the virtual environment.

   .. tab-set::

      .. tab-item:: Windows

         .. code-block:: bash

            # Create a virtual environment
            python -m venv myenv

            # Activate it (Windows)
            myenv\Scripts\activate

            # Install library
            pip install lenz-flashtool

      .. tab-item:: Linux/macOS

         .. code-block:: bash

            # Create a virtual environment
            python -m venv myenv

            # Activate it (Linux/Mac)
            source myenv/bin/activate

            # Install library
            pip install lenz-flashtool


   If you already have the library installed and want to update it to the latest version, use the following command:
 
   .. code-block:: bash

      pip install --upgrade lenz-flashtool

   To deactivate the virtual environment when done:
   
   .. code-block:: bash
      
      deactivate

   .. note::
      The package is installed as ``lenz-flashtool`` (with a hyphen), but imported in Python as ``lenz_flashtool`` (with an underscore) due to Python’s naming conventions.

2. **Prepare the USB connection**:

   .. tab-set::

      .. tab-item:: Windows

         Download and install the XR21V1410 driver from https://www.maxlinear.com/product/interface/uarts/usb-uarts/xr21v1410

      .. tab-item:: Linux

         No driver is needed, but your user must have access to serial ports. On Raspberry Pi OS, Debian and Ubuntu, this gives it:

         .. code-block:: bash

            sudo usermod -aG dialout $USER

         Then log out and in again. On other distributions the group can have another name.

      .. tab-item:: macOS

         Download and install the XR21V1410 driver from https://www.maxlinear.com/product/interface/uarts/usb-uarts/xr21v1410

         If macOS asks, allow the driver in System Settings.

3. **Verify the library installation**:

   Check that the library is installed:

   .. code-block:: python

      import lenz_flashtool
      print(lenz_flashtool.__version__)

   This should display the version, for example |release|.

4. **Try the command line (optional)**:

   Connect the FlashTool and an encoder (see :ref:`connecting-an-encoder`) and read the serial number of the encoder:
   

   .. code-block:: bash

      lenz-flashtool-cli readserial

   If your terminal does not find this command, use ``python -m lenz_flashtool.biss.cli readserial``.

.. _connecting-an-encoder:

Connecting an Encoder
---------------------

The 15-pin socket of the LENZ FlashTool carries two encoder channels:

- **Channel 2** is the default channel for connecting a LENZ encoder.
- **Channel 1** is for a reference encoder: a more accurate encoder that the LENZ encoder is compared with
  to build the compensation table (difftable) and calibrate the system.

The pins are numbered as shown below, looking into the socket:

.. figure:: images/flashtool_connector.png
   :alt: Front view of the FlashTool 15-pin socket. Top row, left to right: pins 5 to 1. Middle row: pins 10 to 6. Bottom row: pins 15 to 11.
   :width: 420px
   :align: center
   :figclass: lenz-figure

   FlashTool connector, front view

The same view with the signal on each pin:

.. raw:: html
   :file: images/flashtool_pinout.svg

Channel 2: LENZ encoder
~~~~~~~~~~~~~~~~~~~~~~~

**IRS/MRS series**, 6-pin connector:

.. raw:: html
   :file: images/channel2_irs_mrs.svg

**SAB series**, 8-pin connector. Encoder pins 3 (T+) and 4 (T-) are not connected to the FlashTool:

.. raw:: html
   :file: images/channel2_sab.svg

Channel 1: reference encoder
~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Connect the reference encoder by signal name. Its pin numbers depend on the model, so check its datasheet:

.. raw:: html
   :file: images/channel1_reference.svg

Communication on channel 1 is off by default. Turn it on to read both encoders at the same time:

.. code-block:: python

   ft.select_flashtool_mode('spi_spi')
   ft.encoder_power_cycle()      # channel 2
   ft.encoder_ch1_power_cycle()  # channel 1
   reference, encoder = ft.read_data_enc1_enc2_SPI(read_time=2.0)

Troubleshooting
---------------

- **Other ModuleNotFoundError**: Ensure pip installs to the correct Python environment. Use ``pip --version`` to check.
- **FlashToolError: LENZ FlashTool not found!**: Ensure your FlashTool device is connected and the driver is installed (on Windows and macOS).
- **Permission denied (Linux)**: Your user has no access to serial ports. See step 2.

See :doc:`getting_started` for an introduction or :doc:`usage` for usage examples.
