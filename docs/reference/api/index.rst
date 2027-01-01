.. meta::
   :description: Overview of the Python API of lenz-flashtool: FlashTool class, BiSS registers, signal processing, utilities and testing.

Python API
==========

Import the library with ``import lenz_flashtool as lenz``. Most programs need only the class ``FlashTool`` and a few functions.
The guides, for example :doc:`/guides/read_data`, show how to use them.

- :doc:`library`: everything that you can use directly as ``lenz.<name>``
- :doc:`flashtool`: :mod:`lenz_flashtool.flashtool`, the connection to the FlashTool, firmware updates and errors
- :doc:`biss`: :mod:`lenz_flashtool.biss`, registers, states and error flags of the encoder
- :doc:`encproc`: :mod:`lenz_flashtool.encproc`, signal processing for calibration and harmonic analysis
- :doc:`utils`: :mod:`lenz_flashtool.utils`, progress bar, colors and plots
- :doc:`testing`: :mod:`lenz_flashtool.testing`, a simulated FlashTool for tests without hardware
- :doc:`cli`: :mod:`lenz_flashtool.biss.cli`, the program behind ``lenz-flashtool-cli``
