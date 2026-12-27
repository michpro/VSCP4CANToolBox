"""
HIL virtual panel GUI — clickable buttons + live states (TEST ONLY).

CustomTkinter window: one button per TouchButton (press on mouse-down,
release on mouse-up — the same path automation scripts use), LED dots
mirroring the Junction confirmed state, relay states and a simulated
temperature entry (Temp [°C/°F] + Set) following the panel TEMP_UNIT bit
and feeding PanelNode.set_temperature() in physical Celsius.
The exact window size and resize/scroll behavior come from the YAML
`gui:` section. Falls back to headless (raises ImportError) without a
display or customtkinter — the launcher then suggests --no-gui.

Polling: buttons at ~100 Hz (firmware POLLING_RATE_MS=10ms), junction
tick + GUI refresh at ~10 Hz (dashboard rhythm).

@file panel_gui.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""

from __future__ import annotations

import math
import sys
import time

#: Event names in PanelLeds palette order (hardware_map.PALETTE_EVENTS).
_PALETTE_EVENT_LABELS = (
    "OFF", "ON / SINGLE", "DOUBLE", "TRIPLE", "LONG", "ERROR", "ACTION",
)

#: Display gamma for LED dots. Raw RGB at night brightness 10 is #00000A,
#: which looks black on the light GUI; gamma keeps the dim hue readable
#: without changing PanelLeds state or brightness semantics.
_LED_DISPLAY_GAMMA = 2.2

#: Default window options (YAML `gui:` overrides them).
DEFAULT_GUI_CONFIG = {
    "width": 420,
    "height": 520,
    "resizable": False,
    "scrollable": False,
    "appearance": "system",
}

#: Appearance modes accepted by customtkinter.set_appearance_mode().
_APPEARANCE_MODES = ("system", "light", "dark")


def resolve_gui_config(config: dict | None = None) -> dict:
    """
    Normalizes the YAML `gui:` window options with safe defaults.

    Args:
        config: Optional mapping with width, height, resizable, scrollable,
            appearance ("system", "light" or "dark").

    Returns:
        dict: Normalized window options.
    """
    options = dict(DEFAULT_GUI_CONFIG)
    if isinstance(config, dict):
        for key in ("width", "height"):
            if key in config:
                try:
                    value = int(config[key])
                except (TypeError, ValueError):
                    value = 0
                if 0 < value:
                    options[key] = value
        for key in ("resizable", "scrollable"):
            if key in config:
                options[key] = bool(config[key])
        if "appearance" in config:
            mode = str(config["appearance"]).strip().lower()
            if mode in _APPEARANCE_MODES:
                options["appearance"] = mode
    return options


def parse_temperature_value(text: str) -> float | None:
    """
    Parses the simulated temperature entry in the panel's active unit.

    Args:
        text: Entry text ("25", "25.5" or "25,5").

    Returns:
        float | None: Finite value, or None for invalid input.
    """
    try:
        value = float(str(text).strip().replace(",", "."))
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value):
        return None
    return value


def temperature_to_celsius(value: float, is_fahrenheit: bool) -> float:
    """
    Converts a value entered in the panel unit to physical Celsius.

    Args:
        value: Temperature in the panel's configured unit.
        is_fahrenheit: True when the panel TEMP_UNIT bit selects °F.

    Returns:
        float: Temperature in Celsius for PanelNode.set_temperature().
    """
    if is_fahrenheit:
        return (value - 32.0) * 5.0 / 9.0
    return value


def temperature_display(state: dict) -> tuple[float, str]:
    """
    Returns the simulated temperature in the panel's configured unit.

    Args:
        state: PanelTemperature.get_state() snapshot.

    Returns:
        tuple: (value, unit suffix) where unit is "°C" or "°F".
    """
    unit = "°F" if state.get("is_fahrenheit") else "°C"
    return int(state.get("formatted", 0)) / 10.0, unit


def led_display_color(red: int, green: int, blue: int) -> tuple[int, int, int]:
    """
    Converts raw LED RGB into a perceptually visible GUI color.

    Args:
        red: Raw red channel 0-255.
        green: Raw green channel 0-255.
        blue: Raw blue channel 0-255.

    Returns:
        tuple: Gamma-display RGB channels 0-255.
    """
    def _channel(value: int) -> int:
        clamped = max(0, min(255, int(value)))
        if 0 == clamped:
            return 0
        scaled = (clamped / 255.0) ** (1.0 / _LED_DISPLAY_GAMMA)
        return min(255, int(round(255.0 * scaled)))

    return _channel(red), _channel(green), _channel(blue)


class PanelGui:
    """
    Clickable view of a PanelNode (GUI if possible, else ImportError).

    Automation uses the same entry points as the mouse: panel.press()
    and panel.release() — manual and scripted tests are equivalent.
    """

    def __init__(self, panel, refresh_hz: float = 10.0,
                 gui_config: dict | None = None) -> None:
        """
        Builds the window (raises ImportError headless).

        Distinguishes missing-package (wrong venv) from missing-display
        (headless host): each raises ImportError with one fix command.

        Args:
            panel: Booted PanelNode.
            refresh_hz: GUI refresh rate.
            gui_config: Optional YAML `gui:` mapping (width, height,
                resizable, scrollable, appearance).

        Raises:
            ImportError: customtkinter cannot be imported here (message
                names the right interpreter / --no-gui), or no display
                is available (message suggests --no-gui).
        """
        from hil.virtual.gui_check import (display_missing_message,
                                            require_gui)

        try:
            require_gui()
            import customtkinter as ctk
        except ImportError:
            raise
        except Exception as exc:
            raise ImportError(display_missing_message(exc)) from exc
        self._ctk = ctk
        self.panel = panel
        self.refresh_ms = max(50, int(1000.0 / refresh_hz))
        options = resolve_gui_config(gui_config)
        try:
            # Appearance mode comes from YAML `gui.appearance`
            # (system/light/dark); system follows the OS theme by default.
            ctk.set_appearance_mode(options["appearance"])
            ctk.set_default_color_theme("blue")
            self.root = ctk.CTk()
            if options["scrollable"]:
                self.body = ctk.CTkScrollableFrame(self.root)
            else:
                # Fixed-size panel: no scrollbar, content must fit height.
                self.body = ctk.CTkFrame(self.root, fg_color="transparent")
            self.body.pack(fill="both", expand=True)
        except Exception as exc:
            raise ImportError(display_missing_message(exc)) from exc
        self.root.title(f"HIL panel 0x{panel.node.nickname:02X}")
        width = int(options["width"])
        height = int(options["height"])
        resizable = bool(options["resizable"])
        self.root.geometry(f"{width}x{height}")
        self.root.resizable(resizable, resizable)
        if not resizable:
            self.root.minsize(width, height)
            self.root.maxsize(width, height)
        self._btn_widgets: dict[int, object] = {}
        self._led_dots: dict[int, object] = {}
        self._relay_labels: dict[str, object] = {}
        row = 0
        # Mode flags the firmware keeps in RAM (day/night, standalone).
        self._mode_label = ctk.CTkLabel(self.body, text="mode: -", anchor="w")
        self._mode_label.grid(row=row, column=0, columnspan=2, padx=10,
                              pady=(8, 0), sticky="w")
        row += 1
        ctk.CTkLabel(self.body, text="Buttons (click & hold)",
                      font=ctk.CTkFont(weight="bold")).grid(
                          row=row, column=0, columnspan=2,
                          padx=10, pady=(10, 0), sticky="w")
        row += 1
        for btn_id in sorted(panel.buttons):
            btn = ctk.CTkButton(self.body, text=f"BTN {btn_id + 1}",
                                width=140, height=64)
            btn.grid(row=row, column=0, padx=10, pady=5)
            btn.bind("<ButtonPress-1>",
                     lambda _e, i=btn_id: panel.press(i))
            btn.bind("<ButtonRelease-1>",
                     lambda _e, i=btn_id: panel.release(i))
            self._btn_widgets[btn_id] = btn
            if not hasattr(self, "_btn_color"):
                self._btn_color = btn.cget("fg_color")
            dot = ctk.CTkLabel(self.body, text="●", font=ctk.CTkFont(size=52),
                               text_color="gray")
            dot.grid(row=row, column=1, padx=16)
            self._led_dots[btn_id] = dot
            row += 1
        ctk.CTkLabel(self.body, text="Outputs",
                      font=ctk.CTkFont(weight="bold")).grid(
                          row=row, column=0, columnspan=2,
                          padx=10, pady=(10, 0), sticky="w")
        row += 1
        for kind, devs in panel.outputs.items():
            for out_id, dev in sorted(devs.items()):
                lbl = ctk.CTkLabel(self.body, text=f"{kind} {out_id}: —",
                                   anchor="w")
                lbl.grid(row=row, column=0, columnspan=2,
                         padx=10, sticky="w")
                self._relay_labels[f"{kind}_{out_id}"] = lbl
                row += 1
        # Mode toggles: the same path as the bus reports (GOOD_MORNING /
        # GOOD_NIGHT) and the standalone cache refresh.
        mode_frame = ctk.CTkFrame(self.body, fg_color="transparent")
        mode_frame.grid(row=row, column=0, columnspan=2, padx=10, sticky="w")
        ctk.CTkButton(mode_frame, text="Day", width=60, height=24,
                      command=lambda: panel.handle_day_night(17)).pack(side="left", padx=2)
        ctk.CTkButton(mode_frame, text="Night", width=60, height=24,
                      command=lambda: panel.handle_day_night(21)).pack(side="left", padx=2)
        ctk.CTkButton(mode_frame, text="Refresh mode", width=100, height=24,
                      command=self._refresh_mode).pack(side="left", padx=2)
        row += 1
        # Simulated temperature: same PanelNode.set_temperature() contract as
        # automation scripts; the 1 Hz temperature task evaluates alarm/hysteresis.
        # The label/entry follow panel TEMP_UNIT (0 = °C, 1 = °F).
        temp_frame = ctk.CTkFrame(self.body, fg_color="transparent")
        temp_frame.grid(row=row, column=0, columnspan=2, padx=10,
                        pady=(6, 0), sticky="w")
        self._temp_caption = ctk.CTkLabel(temp_frame, text="Temp [°C]:")
        self._temp_caption.pack(side="left")
        self._temp_entry = ctk.CTkEntry(temp_frame, width=60)
        self._temp_entry.pack(side="left", padx=(4, 2))
        ctk.CTkButton(temp_frame, text="Set", width=44, height=24,
                      command=self._set_temperature).pack(side="left", padx=2)
        self._temp_label = ctk.CTkLabel(temp_frame, text="25.0 °C",
                                        font=ctk.CTkFont(size=11))
        self._temp_label.pack(side="left", padx=(6, 0))
        self._temp_entry.bind("<Return>",
                              lambda _event: self._set_temperature())
        self._temp_unit_fahrenheit: bool | None = None
        self._redraw_temperature()
        row += 1
        # Palette preview: labeled swatches showing the current LED event colors.
        self._palette_swatches: list[object] = []
        ctk.CTkLabel(self.body, text="LED event colors",
                      font=ctk.CTkFont(weight="bold")).grid(
                          row=row, column=0, columnspan=2,
                          padx=10, sticky="w")
        row += 1
        palette_frame = ctk.CTkFrame(self.body, fg_color="transparent")
        palette_frame.grid(row=row, column=0, columnspan=2, padx=10,
                            pady=(0, 10), sticky="w")
        for event, name in enumerate(_PALETTE_EVENT_LABELS):
            item = ctk.CTkFrame(palette_frame, fg_color="transparent")
            item.grid(row=event // 4, column=event % 4,
                      padx=(0, 12), pady=2, sticky="w")
            swatch = ctk.CTkLabel(item, text="  ", width=22, height=22,
                                  corner_radius=4, text_color="#000000")
            swatch.pack(side="left")
            ctk.CTkLabel(item, text=name,
                         font=ctk.CTkFont(size=10)).pack(side="left", padx=(4, 0))
            self._palette_swatches.append(swatch)
        self._last_poll = time.monotonic()
        self._schedule()

    def _refresh_mode(self) -> None:
        """Re-reads the day/night and standalone flags from the registers."""
        self.panel.refresh_standalone_mode()

    def _temperature_state(self) -> dict | None:
        """Returns the simulated temperature snapshot, or None if absent."""
        temperature = getattr(self.panel, "temperature", None)
        if temperature is None or not hasattr(temperature, "get_state"):
            return None
        return temperature.get_state()

    def _show_temperature_entry(self, value: float) -> None:
        """Writes one formatted value into the temperature entry."""
        self._temp_entry.delete(0, "end")
        self._temp_entry.insert(0, f"{value:.1f}")

    def _set_temperature(self) -> None:
        """Applies the temperature entry to the simulated panel sensor."""
        state = self._temperature_state()
        value = parse_temperature_value(self._temp_entry.get())
        if value is None:
            if state is not None:
                shown, _ = temperature_display(state)
                self._show_temperature_entry(shown)
            return
        is_fahrenheit = bool(state.get("is_fahrenheit", False)) \
            if state is not None else False
        self.panel.set_temperature(
            temperature_to_celsius(value, is_fahrenheit))
        self._redraw_temperature()
        updated = self._temperature_state()
        if updated is not None:
            shown, _ = temperature_display(updated)
            self._show_temperature_entry(shown)

    def _schedule(self) -> None:
        """Queues the next refresh tick."""
        self.root.after(self.refresh_ms, self._refresh)

    def _refresh(self) -> None:
        """Polls buttons, ticks logic, redraws states.

        Each redraw section is isolated: one failing widget (or a stale
        index) must not freeze the others (that left relay labels at '-'
        while the LEDs kept their old color).
        """
        try:
            self.panel.poll()
            self.panel.tick()
        except Exception as exc:  # noqa: BLE001 - bus must never be killed
            self._report_error("panel", exc)
        for section in (self._redraw_buttons, self._redraw_leds,
                        self._redraw_mode, self._redraw_temperature,
                        self._redraw_palette, self._redraw_outputs):
            try:
                section()
            except Exception as exc:  # noqa: BLE001 - keep the other sections
                self._report_error(section.__name__, exc)
        self._schedule()

    def _report_error(self, where: str, exc: BaseException) -> None:
        """Reports one error per distinct message (no flood at 10 Hz)."""
        text = f"{where}: {type(exc).__name__}: {exc}"
        if text != getattr(self, "_last_error", None):
            self._last_error = text
            print(f"refresh error {text}", file=sys.stderr)

    def _redraw_buttons(self) -> None:
        """Button highlight while pressed."""
        for btn_id, button in self.panel.buttons.items():
            state = button.get_state()
            widget = self._btn_widgets.get(btn_id)
            if widget is not None:
                # CTk rejects fg_color=None; the default color restores it.
                widget.configure(
                    fg_color="green" if state["pressed"] else self._btn_color)

    def _redraw_leds(self) -> None:
        """LED dot color from the current event (not the blink phase).

        Raw LED RGB is gamma-mapped for the light GUI only: the firmware
        brightness scaling (night brightness 10 -> #00000A) is exact in
        PanelLeds but would look black on screen.
        """
        leds = getattr(self.panel, "leds", None)
        waiting = self.panel.junction.get_state().get("waiting", [])
        for led_id, dot in self._led_dots.items():
            color = "#404040"
            if leds is not None and hasattr(leds, "render"):
                red, green, blue = leds.render(led_id)
                red, green, blue = led_display_color(red, green, blue)
                color = f"#{red:02X}{green:02X}{blue:02X}"
            elif led_id in waiting:
                color = "yellow"
            dot.configure(text_color=color)

    def _redraw_mode(self) -> None:
        """Day/night and standalone flags."""
        day_night = "night" if getattr(self.panel, "is_night", False) else "day"
        standalone = "standalone" if getattr(self.panel, "standalone", False) else "network"
        self._mode_label.configure(text=f"mode: {day_night}, {standalone}")

    def _redraw_temperature(self) -> None:
        """Shows the simulated temperature in the configured unit."""
        state = self._temperature_state()
        if state is None:
            self._temp_caption.configure(text="Temp:")
            self._temp_label.configure(text="n/a")
            return
        value, unit = temperature_display(state)
        fahrenheit = bool(state.get("is_fahrenheit", False))
        self._temp_caption.configure(text=f"Temp [{unit}]:")
        text = f"{value:.1f} {unit}"
        if state.get("alarm"):
            text += " ALARM"
        self._temp_label.configure(text=text)
        if fahrenheit != self._temp_unit_fahrenheit:
            self._temp_unit_fahrenheit = fahrenheit
            self._show_temperature_entry(value)

    def _redraw_palette(self) -> None:
        """Palette swatches from the LED colors."""
        leds = getattr(self.panel, "leds", None)
        if leds is None or not hasattr(leds, "get_state"):
            return
        palette = leds.get_state().get("colors", [])
        for event, swatch in enumerate(self._palette_swatches):
            if event < len(palette):
                swatch.configure(fg_color=palette[event])

    def _redraw_outputs(self) -> None:
        """Relay/dimmer/shutter one-line state."""
        for key, lbl in self._relay_labels.items():
            kind, _, out_id = key.partition("_")
            dev = self.panel.outputs.get(kind, {}).get(int(out_id))
            if dev is not None:
                lbl.configure(text=f"{kind} {out_id}: "
                                   f"{self._short(dev.get_state())}")

    @staticmethod
    def _short(state: dict) -> str:
        """
        One-line device summary for the outputs section.

        Args:
            state: get_state() snapshot.

        Returns:
            str: Short human-readable line.
        """
        if "closed" in state:
            return "CLOSED" if state["closed"] else "OPEN"
        if "level" in state:
            return f"{state['level']}%"
        if "position" in state:
            return f"{state['position']}%"
        return str(state)

    def mainloop(self) -> None:
        """Enters the GUI event loop (blocking).

        Ctrl+C in the terminal raises KeyboardInterrupt inside the Tk loop:
        it is swallowed here, the window is destroyed and the loop returns,
        so the caller stops the panel and exits with code 0 instead of a
        traceback.
        """
        try:
            self.root.mainloop()
        except KeyboardInterrupt:
            pass
        finally:
            try:
                self.root.destroy()
            except Exception:  # noqa: BLE001 — already destroyed
                pass
