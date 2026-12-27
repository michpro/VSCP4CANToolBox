"""
HIL virtual dashboard — live device view (TEST ONLY).

CustomTkinter, visual language consistent with VSCP4CANToolBox
(dark theme, blue accents). Falls back to text mode without a display
or without customtkinter (headless CI): prints state lines.

Layout: one card per device (dimmer bar + edge label, shutter position
bar + presets), bottom frame log (last N bus events).

Usage:
    from hil.virtual.dashboard import Dashboard
    dash = Dashboard({"dimmer": dimmer, "shutter": shutter})
    dash.update()          # poll device states + redraw (call at ~10 Hz)
    dash.log("TX TURNON")  # bus event line
    dash.mainloop()        # blocking (GUI mode only)

@file dashboard.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""

from __future__ import annotations

import time


class Dashboard:
    """Live view of virtual devices. GUI if possible, text otherwise."""

    def __init__(self, devices: dict, log_lines: int = 8) -> None:
        """
        Initializes the dashboard (tries GUI, falls back to text).

        Args:
            devices: name -> device (Dimmer/Shutter with get_state()).
            log_lines: Kept log lines in text mode.
        """
        self.devices = devices
        self.log_lines = log_lines
        self._log: list[str] = []
        self._gui = None
        self._bars: dict = {}
        try:
            from hil.virtual.gui_check import require_gui

            require_gui()
            import customtkinter as ctk

            ctk.set_appearance_mode("dark")
            ctk.set_default_color_theme("blue")
            root = ctk.CTk()
            root.title("HIL virtual devices")
            root.geometry("420x340")
            row = 0
            for name in devices:
                lbl = ctk.CTkLabel(root, text=name,
                                   font=ctk.CTkFont(weight="bold"))
                lbl.grid(row=row, column=0, padx=10, pady=(10, 0),
                         sticky="w")
                row += 1
                bar = ctk.CTkProgressBar(root, width=380)
                bar.grid(row=row, column=0, padx=10, pady=5)
                bar.set(0.0)
                self._bars[name] = bar
                row += 1
                val = ctk.CTkLabel(root, text="—")
                val.grid(row=row, column=0, padx=10, pady=0, sticky="w")
                self._bars[name + ":txt"] = val
                row += 1
            self._gui = root
        except Exception:  # noqa: BLE001 — headless or no customtkinter
            self._gui = None

    def log(self, line: str) -> None:
        """
        Records a bus event line (shown in GUI log or printed).

        Args:
            line: Event description.
        """
        stamp = time.strftime("%H:%M:%S")
        entry = f"{stamp} {line}"
        self._log.append(entry)
        self._log = self._log[-self.log_lines:]
        if self._gui is None:
            print(entry, flush=True)

    def update(self) -> None:
        """Polls device states and redraws (call at ~10 Hz)."""
        for name, dev in self.devices.items():
            try:
                state = dev.get_state()
            except Exception:  # noqa: BLE001 — device must not break UI
                continue
            frac, text = self._render(name, state)
            if self._gui is not None:
                self._bars[name].set(frac)
                self._bars[name + ":txt"].configure(text=text)
            else:
                print(f"{name}: {text}", flush=True)
        if self._gui is not None:
            self._gui.update_idletasks()
            self._gui.update()

    @staticmethod
    def _render(name: str, state: dict) -> tuple[float, str]:
        """
        Converts a device state to (bar fraction, text line).

        Args:
            name: Device name (unused, for future per-type widgets).
            state: get_state() snapshot.

        Returns:
            tuple: (0-1 fraction, human-readable line).
        """
        if "level" in state:
            frac = state["level"] / 100.0
            text = (f"{state['level']}% -> {state['target']}% "
                    f"[{state['edge']}] {'ON' if state['on'] else 'OFF'}")
            return frac, text
        if "value" in state and "kind" in state:
            val = state["value"]
            frac = min(1.0, max(0.0, (val if val is not None else 0) / 100.0))
            text = (f"{val} (kind {state['kind']}) "
                    f"z{state['zone']}/{state['subzone']}")
            return frac, text
        if "sensors" in state:
            n = len(state["sensors"])
            conv = "CONVERTING" if state["converting"] else "IDLE"
            text = f"{n} sensors {conv} {state['sensors']}"
            return (1.0 if state["converting"] else 0.0), text
        if "leds" in state:
            lit = sum(1 for entry in state["leds"] if entry["on"])
            text = " ".join(
                f"[{i}:{'#' if e['on'] else '.'}{e['color'][0] if e['on'] else ''}]"
                for i, e in enumerate(state["leds"]))
            return lit / max(1, len(state["leds"])), text
        if "closed" in state:
            frac = 1.0 if state["closed"] else 0.0
            pulse = (f" pulse {state['pulse_s']:.1f}s"
                     if state["pulse_s"] is not None else "")
            text = f"{'CLOSED' if state['closed'] else 'OPEN'}{pulse}"
            return frac, text
        if "position" in state:
            pos = state["position"]
            frac = (pos / 100.0) if pos is not None else 0.0
            moving = "MOVING" if state["moving"] else "IDLE"
            text = (f"{pos}% {moving} presets={state['presets']}")
            return frac, text
        return 0.0, str(state)

    def mainloop(self) -> None:
        """Enters the GUI event loop (no-op in text mode)."""
        if self._gui is not None:
            self._gui.mainloop()
