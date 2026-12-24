# en_guide

[Стр. 1]

Node Integration Guide

Chapter 1. Overview

The communication node exchanges data between measurement modules and the main controller.

Supply voltage is 5 V and the supply current does not exceed 120 mA.

[Стр. 2]

Chapter 2. Control registers

Register REG_0x1F selects the operating mode: value 0 is standby, value 1 is measurement.

Register REG_0x20 holds the protection threshold; the default value is 200.

Registers may be written only after the reset signal is released.

[Стр. 3]

Chapter 3. Troubleshooting

Error code E07 means the temperature sensor is not responding.

Error code E12 means the current threshold was exceeded; check the load and register REG_0x20.

[Стр. 4]

Chapter 4. Warranty

The warranty period is 24 months from the date of purchase.

The warranty does not cover housings with mechanical damage.
