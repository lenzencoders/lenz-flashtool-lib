.. meta::
   :description: Install lenz-flashtool with pip on Windows, Linux or macOS, and the XR21V1410 USB-UART driver for the LENZ FlashTool.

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

Next: :doc:`connecting`. If something does not work, see :doc:`/help/troubleshooting`.
