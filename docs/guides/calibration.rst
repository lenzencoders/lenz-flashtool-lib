.. meta::
   :description: Amplitude calibration of a LENZ encoder, and accuracy check against a reference encoder, with Python examples.

Calibration and accuracy
========================

Calibrate the signal amplitude of an encoder, and compare it with a more accurate one.

Amplitude calibration
---------------------

The following example performs amplitude calibration on a LENZ encoder. The encoder's rotor must complete one full turn during
the process. If the calibration does not finish in 30 seconds, ``wait_for_flag()`` raises a ``TimeoutError``.

.. code-block:: python

   import lenz_flashtool as lenz
   from lenz_flashtool import AmplitudeCalibration

   with lenz.FlashTool(port_description_prefixes=('XR21V',)).enable_signal_handling() as ft:
       ft.encoder_power_cycle()
       ft.biss_write_command('unlocksetup')
       ft.biss_write_command('unlockflash')
       ft.biss_write_command('ampcalibrate')
       print('Turn the shaft slowly...')
       ft.wait_for_flag('AmplitudeCalibration', AmplitudeCalibration.DONE, timeout=30)   # TimeoutError if it fails
       ft.encoder_power_cycle()

Accuracy check
--------------

Compare an encoder on channel 2 with a reference encoder on channel 1 while the shaft turns slowly, here for 65 seconds
at about 1 rpm. In this example both encoders must count up in the same direction. The result is in arcseconds and the plot is saved as an image.

.. code-block:: python

   import numpy as np
   import lenz_flashtool as lenz

   with lenz.FlashTool(port_description_prefixes=('XR21V',)).enable_signal_handling() as ft:
       ft.select_flashtool_mode('spi_spi')
       ft.select_spi_ch1_mode('lir_ssi')              # the reference encoder on channel 1
       reference, encoder = ft.read_data_enc1_enc2_SPI(65)

   error = np.array(encoder, dtype=np.int64) - np.array(reference, dtype=np.int64)
   error = (error - error[0] + 2**23) % 2**24 - 2**23   # no jump at 0°
   error = error * 360 * 3600 / 2**24                   # arcseconds
   print(f'Accuracy: ±{(error.max() - error.min()) / 2:.1f}"')
   lenz.plot(error - error.mean(), 'accuracy.png')

See :doc:`two_encoders` for the channels and :doc:`/start/connecting` for the wiring.
