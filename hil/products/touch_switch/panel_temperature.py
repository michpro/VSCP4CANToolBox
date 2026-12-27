"""
HIL panel temperature manager (digital twin, register-driven, TEST ONLY).

Mirrors firmware task_temperature.cpp:
- periodic MEASUREZONE/TEMPERATURE (class 65, type 6) every SECONDS from
  PAGE0_TEMP_REPORT_INT (0x17, 0 = disabled) with the firmware 6-byte
  payload [0x01, zone, sub, 0x81, tempK_msb, tempK_lsb] (0.1 K base,
  offset 2731),
- threshold alarm from PAGE0_TEMP_ALARM_MSB/LSB (0x18/0x19) and hysteresis
  from 0x1A, interpreted in the configured unit (0x02 bit 3: 0 = Celsius,
  1 = Fahrenheit; Kelvin is only the internal base and VSCP payload unit),
  latch kept when TEMP_ALARM_EN (0x02 bit 2) is off,
- transition telegrams: class 1 type 2 (ALARM) / type 13 (RESET),
  priority 0, payload [active alarm mask, zone, subzone]; a measurement
  report follows each transition,
- CONTROL/24 MEASUREMENT_REQUEST latches a flag answered on the next
  1 Hz task loop with the same payload (requests coalesce),
- read-only registers 0x1E/0x1F updated with the formatted temperature.

The simulated sensor reading is set by PanelNode.set_temperature(celsius).

@file panel_temperature.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""

from __future__ import annotations

from hil.virtual.device import Device, Event

MEASUREZONE_CLASS = 65
TEMPERATURE_TYPE = 6
ALARM_CLASS = 1
ALARM_TYPE = 2
ALARM_RESET_TYPE = 13
ALARM_PRIORITY = 0
SENSOR_INDEX = 0x01
NORMALIZER_BYTE = 0x81

KELV_TO_CELS_OFFSET = 2731
FAHR_TO_KELV_OFFSET = 4597
KELV_TO_FAHR_OFFSET = 4597


def _trunc_div(value: int, divisor: int) -> int:
    """
    Integer division truncating toward zero (C++ signed division).

    Args:
        value: Dividend.
        divisor: Positive divisor.

    Returns:
        int: value / divisor truncated toward zero.
    """
    return int(value / divisor)


class PanelTemperature(Device):
    """
    Panel internal temperature sensor with reporting and alarm latch.

    Configured from the register store by the product HardwareMap; ticks
    via the node device pass. The simulated value is changed through
    set_temperature().
    """

    handled_types = frozenset()

    def __init__(self, panel) -> None:
        """
        Creates the sensor at a benign 25.0 C reading (not configured yet).

        Args:
            panel: Owning PanelNode (store, alarms).
        """
        super().__init__()
        self.panel = panel
        self._configured = False
        self._temp_k = 2981
        self.zone = 0
        self.subzone = 0
        self.report_interval_s = 0
        self.alarm_threshold = 0
        self.hysteresis = 0
        self.alarm_enabled = False
        self.is_fahrenheit = False
        self._alarm_active = False
        self._report_counter = 0
        self._second_accum = 0.0
        self._last_tick: float | None = None
        self._measurement_requested = False

    def configure(self, config: dict | None) -> None:
        """
        Applies register-derived settings (firmware TempConfig_t reload).

        Resets the local alarm latch and report counter like the firmware
        configuration queue handler.

        Args:
            config: Map from the HardwareMap temperature_config(), or None.
        """
        if config is None:
            self._configured = False
            return
        self.zone = int(config.get("zone", 0)) & 0xFF
        self.subzone = int(config.get("subzone", 0)) & 0xFF
        self.report_interval_s = int(config.get("report_interval", 0))
        self.alarm_threshold = int(config.get("alarm_threshold", 0))
        self.hysteresis = int(config.get("hysteresis", 0))
        self.alarm_enabled = bool(config.get("alarm_enabled", False))
        self.is_fahrenheit = bool(config.get("is_fahrenheit", False))
        self._alarm_active = False
        self._report_counter = 0
        self._second_accum = 0.0
        self._last_tick = None
        self._configured = True
        self._write_current_temp()

    def request_measurement(self) -> None:
        """Latches a measurement request (firmware measurementRequested)."""
        self._measurement_requested = True

    def has_valid_measurement(self) -> bool:
        """
        Whether a valid temperature sample exists (factory TEMP_TEST).

        Returns:
            bool: True when the sensor is configured (twin always has a
            simulated reading once configured by the map).
        """
        return self._configured

    def set_temperature(self, celsius: float) -> None:
        """
        Sets the simulated ambient temperature (hardware ADC reading).

        Args:
            celsius: Temperature in degrees Celsius (0.1 C resolution).
        """
        self._temp_k = int(round(celsius * 10.0)) + KELV_TO_CELS_OFFSET
        self._write_current_temp()

    def get_temperature(self) -> int:
        """
        Returns the internal temperature representation (0.1 K base).

        Returns:
            int: tempK value (formatted = tempK - 2731 in Celsius).
        """
        return self._temp_k

    def _formatted_temperature(self) -> int:
        """
        Converts the internal reading to the configured display unit.

        Returns:
            int: Signed 0.1 unit value (Celsius or Fahrenheit).
        """
        if self.is_fahrenheit:
            return _trunc_div(self._temp_k * 9, 5) - KELV_TO_FAHR_OFFSET
        return self._temp_k - KELV_TO_CELS_OFFSET

    def _write_current_temp(self) -> None:
        """Mirrors the formatted reading into read-only registers 0x1E/0x1F."""
        store = getattr(self.panel, "store", None)
        if store is None:
            return
        value = self._formatted_temperature() & 0xFFFF
        high = (value >> 8) & 0xFF
        low = value & 0xFF
        if hasattr(store, "force"):
            store.force(0, 0x1E, high)
            store.force(0, 0x1F, low)
        elif isinstance(store, dict):
            store[(0, 0x1E)] = high
            store[(0, 0x1F)] = low

    def _thresholds_k(self) -> tuple[int, int]:
        """
        Converts alarm threshold and hysteresis to the internal K scale.

        Returns:
            tuple: (threshold_k, hysteresis_k) in 0.1 K base units.
        """
        if self.is_fahrenheit:
            threshold_k = _trunc_div(
                (self.alarm_threshold + FAHR_TO_KELV_OFFSET) * 5, 9)
            hysteresis_k = _trunc_div(self.hysteresis * 5, 9)
        else:
            threshold_k = self.alarm_threshold + KELV_TO_CELS_OFFSET
            hysteresis_k = self.hysteresis
        return threshold_k, hysteresis_k

    def _measurement_event(self) -> Event:
        """
        Builds the firmware MEASUREZONE temperature frame (6 bytes).

        Returns:
            Event: Class 65, type 6, normal priority.
        """
        value = self._temp_k & 0xFFFF
        return Event(MEASUREZONE_CLASS, TEMPERATURE_TYPE,
                     [SENSOR_INDEX, self.zone, self.subzone,
                      NORMALIZER_BYTE,
                      (value >> 8) & 0xFF, value & 0xFF])

    def _alarm_event(self, type_id: int) -> Event:
        """
        Builds an alarm transition telegram with the system alarm mask.

        Args:
            type_id: ALARM_TYPE (2) or ALARM_RESET_TYPE (13).

        Returns:
            Event: Class 1, high-priority frame [mask, zone, subzone].
        """
        alarms = getattr(self.panel, "alarms", None)
        active = alarms.get_active() if alarms is not None else 0
        return Event(ALARM_CLASS, type_id,
                     [active & 0xFF, self.zone, self.subzone],
                     priority=ALARM_PRIORITY)

    def measurement_report(self, sensor: int, zone: int,
                            subzone: int) -> list[Event]:
        """
        Handles CONTROL/24 MEASUREMENT_REQUEST like handleMeasurementRequest.

        Only sensor index 0 (all) or 1 (temperature) and a matching zone /
        subzone (0xFF wildcard) latch a request; the 1 Hz task loop sends
        the report later (coalesced with other requests).

        Args:
            sensor: Requested sensor index.
            zone: Requested zone (0xFF = any).
            subzone: Requested subzone (0xFF = any).

        Returns:
            list: Always [] (report is emitted by the next tick loop).
        """
        if not self._configured:
            return []
        if sensor not in (0, SENSOR_INDEX):
            return []
        zone_ok = 0xFF == zone or zone == self.zone
        sub_ok = 0xFF == subzone or subzone == self.subzone
        if zone_ok and sub_ok:
            self.request_measurement()
        return []

    def _task_iteration(self, events: list[Event]) -> None:
        """
        Runs one 1 Hz task_temperature.cpp vTask loop body.

        Evaluates alarms, cyclic report and the latched on-demand request
        in firmware order.

        Args:
            events: Output list receiving due events.
        """
        temp_k = self._temp_k
        threshold_k, hysteresis_k = self._thresholds_k()
        if not self._alarm_active:
            if threshold_k <= temp_k:
                self._alarm_active = True
                self._apply_alarm(True)
                if self.alarm_enabled:
                    events.append(self._alarm_event(ALARM_TYPE))
                events.append(self._measurement_event())
        else:
            if (threshold_k - hysteresis_k) >= temp_k:
                self._alarm_active = False
                self._apply_alarm(False)
                if self.alarm_enabled:
                    events.append(self._alarm_event(ALARM_RESET_TYPE))
                events.append(self._measurement_event())
        if 0 < self.report_interval_s:
            self._report_counter += 1
            if self.report_interval_s <= self._report_counter:
                self._report_counter = 0
                events.append(self._measurement_event())
        if self._measurement_requested:
            self._measurement_requested = False
            events.append(self._measurement_event())

    def tick(self, now: float) -> list[Event]:
        """
        Advances the 1 Hz task loop (alarm/cyclic/on-demand) and UI regs.

        The first call performs the boot loop; subsequent iterations run
        every accumulated second (firmware vTaskDelayUntil 1000 ms).

        Args:
            now: Timestamp (call cadence ~10 ms; seconds accumulated by time).

        Returns:
            list: Alarm transition + measurement reports due at this tick.
        """
        events: list[Event] = []
        if not self._configured:
            return events
        if self._last_tick is None:
            self._last_tick = now
            self._second_accum = 1.0
        else:
            elapsed = max(0.0, now - self._last_tick)
            self._last_tick = now
            self._second_accum += elapsed
        while self._second_accum >= 1.0:
            self._second_accum -= 1.0
            self._task_iteration(events)
        self._write_current_temp()
        return events

    def _apply_alarm(self, active: bool) -> None:
        """
        Mirrors the TEMP_HIGH bit into the panel AlarmManager.

        Args:
            active: True to set, False to clear.
        """
        alarms = getattr(self.panel, "alarms", None)
        if alarms is None:
            return
        alarms.update(alarms.TEMP_HIGH, active)

    def get_state(self) -> dict:
        """
        Returns the renderable state snapshot (GUI + tests).

        Returns:
            dict: temperature, alarm latch and config fields.
        """
        return {
            "celsius": (self._temp_k - KELV_TO_CELS_OFFSET) / 10.0,
            "formatted": self._formatted_temperature(),
            "alarm": self._alarm_active,
            "alarm_enabled": self.alarm_enabled,
            "is_fahrenheit": self.is_fahrenheit,
            "report_interval_s": self.report_interval_s,
            "zone": self.zone,
            "subzone": self.subzone,
        }
