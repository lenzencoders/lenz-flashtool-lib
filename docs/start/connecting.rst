.. meta::
   :description: Pinout of the 15-pin LENZ FlashTool socket, and wiring of IRS/MRS and SAB series BiSS C encoders and a reference encoder.

.. _connecting-an-encoder:

Connecting an encoder
=====================

The 15-pin socket of the LENZ FlashTool carries two encoder channels:

- **Channel 2** is the default channel for connecting a LENZ encoder.
- **Channel 1** is for a reference encoder: a more accurate encoder that the LENZ encoder is compared with
  to build the compensation table (difftable) and calibrate the system.

The pins are numbered as shown below, looking into the socket:

.. figure:: /images/flashtool_connector.png
   :alt: Front view of the FlashTool 15-pin socket. Top row, left to right: pins 5 to 1. Middle row: pins 10 to 6. Bottom row: pins 15 to 11.
   :width: 420px
   :align: center
   :figclass: lenz-figure

   FlashTool connector, front view

The same view with the signal on each pin:

.. raw:: html
   :file: ../images/flashtool_pinout.svg

Channel 2: LENZ encoder
-----------------------

**IRS/MRS series**, 6-pin connector:

.. raw:: html
   :file: ../images/channel2_irs_mrs.svg

**SAB series**, 8-pin connector. Encoder pins 3 (T+) and 4 (T-) are not connected to the FlashTool:

.. raw:: html
   :file: ../images/channel2_sab.svg

Channel 1: reference encoder
----------------------------

Connect the reference encoder by signal name. Its pin numbers depend on the model, so check its datasheet:

.. raw:: html
   :file: ../images/channel1_reference.svg

Communication on channel 1 is off by default. See :doc:`/guides/two_encoders`.

Next: :doc:`quickstart`.
