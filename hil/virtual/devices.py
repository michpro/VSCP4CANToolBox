"""
HIL virtual devices — facade re-exporting per-device modules (TEST ONLY).

New code: import from hil.virtual.dimmer / .shutter / .relay directly.
This module stays for backward compatibility (vdimmer, vactuator, tests).

@file devices.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""

from hil.virtual.actuator_bank import ActuatorBank
from hil.virtual.dimmer import Dimmer
from hil.virtual.shutter import Shutter
from hil.virtual.relay import Relay
from hil.virtual.digital_input import DigitalInput
from hil.virtual.analog_input import AnalogInput
from hil.virtual.onewire import OneWire
from hil.virtual.led_panel import LedPanel
from hil.virtual.device import Device, Event

__all__ = ["ActuatorBank", "Dimmer", "Shutter", "Relay", "DigitalInput", "AnalogInput",
           "OneWire", "LedPanel", "Device", "Event"]
