"""
HIL hardware map for the CAN Touch Switch 2BTN (TEST ONLY).

Product-specific register layout from src/common/system_registers.h,
built on top of the generic hil.virtual.hardware_map.HardwareMap base.

@file hardware_map.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""

from __future__ import annotations

from hil.virtual.hardware_map import HardwareMap


class TouchSwitch2BTNMap(HardwareMap):
    """
    CAN Touch Switch 2BTN register layout (src/common/system_registers.h).

    Page 0: globals (zone 0x00, subzone 0x01, timings 0x12-0x15,
    feedback timeout 0x16). Pages 1-2: per-button config (control byte
    0x00 with BTN_CTRL_BIT_* flags, mode 0x01, out mode 0x02, pulse
    0x03, eight 8-byte event blocks 0x05-0x44 with type/zone/subzone
    at offsets +0/+1/+2). Out modes: DETACHED/FOLLOW/TOGGLE/PULSE.

    Maps to generic blocks: TouchButton timings from page 0 (+ per
    button enable flags), Junction rules from out modes (TOGGLE/FOLLOW/
    PULSE -> relay rules, click -> LED rule), and TX rules from the event
    blocks (CONTROL telegrams; ON block = primary type, OFF block =
    toggle alternate, see the _tx_rules_from_event_blocks docstring).
    """

    PAGE_GLOBAL = 0
    ZONE = 0x00
    SUBZONE = 0x01
    DEBOUNCE = 0x12
    DOUBLE_CLICK = 0x13
    LONG_CLICK = 0x14
    LONG_CLICK_INT = 0x15
    FEEDBACK_TIMEOUT = 0x16

    BTN_CTRL = 0x00
    BTN_MODE = 0x01
    OUT_MODE = 0x02
    OUT_PULSE = 0x03

    GLOBAL_CONTROL = 0x02
    BIT_SYNC_ON_BOOT = 5
    BIT_LOG_DIMMING = 7

    #: Button interaction modes (page 1/2, BTN_MODE register).
    MODE_SMART_TOGGLE = 0x00
    MODE_ALWAYS_OFF = 0x01
    MODE_SHUTTER = 0x02

    #: Page 0 shutter configuration registers (system_registers.h 0x50-0x56).
    SHUTTER_DEAD_TIME = 0x50
    SHUTTER_COURSE_UP_MSB = 0x51
    SHUTTER_COURSE_UP_LSB = 0x52
    SHUTTER_COURSE_DOWN_MSB = 0x53
    SHUTTER_COURSE_DOWN_LSB = 0x54
    SHUTTER_PRESET_1 = 0x55
    SHUTTER_PRESET_2 = 0x56

    #: VSCP CONTROL types that switch a button into a local mode.
    ACTION_OPEN = 3
    ACTION_CLOSE = 4
    ACTION_STOP = 8
    ACTION_DIM_LAMPS = 20
    ACTION_SHUTTER_UP = 34
    ACTION_SHUTTER_DOWN = 35
    ACTION_SHUTTER_MIDDLE = 38
    ACTION_SHUTTER_PRESET = 39

    STRUCT_VERSION = 0x05
    STRUCT_VERSION_CURRENT = 1
    #: Bootloader flash geometry (firmware vscpCallbacks.h):
    #: MCU_FLASH_PAGE_SIZE 2048 x VSCP_BOOTLOADER_FLASH_STORAGE_MAX_BLOCKS 54.
    BOOTLOADER_BLOCK_SIZE = 2048
    BOOTLOADER_BLOCKS = 54
    HW_VARIANT = 0x09
    HW_VARIANT_2BTN = 1
    DAY_BRIGHTNESS = 0x10
    NIGHT_BRIGHTNESS = 0x11
    GLOBAL_DEFAULTS = {
        0x02: 0x37, 0x10: 255, 0x11: 64,
    }

    #: Button event blocks: gesture -> (OFF base, ON base), the order used by
    #: system_registers.h (BTN_EVT_*_OFF first, then *_ON; EVT_OFFSET_TYPE of
    #: the OFF block is TURN_OFF and of the ON block TURN_ON by firmware
    #: default). Old wiring compensated for this being read as (ON, OFF).
    EVT_BLOCKS = {
        "CLICK_SINGLE": (0x05, 0x0D),
        "CLICK_DOUBLE": (0x15, 0x1D),
        "CLICK_TRIPLE": (0x25, 0x2D),
        "CLICK_LONG": (0x35, 0x3D),
    }
    EVT_TYPE = 0
    EVT_ZONE = 1
    EVT_SUBZONE = 2
    EVT_IDX = 3
    EVT_ARG_MSB = 4
    EVT_ARG_LSB = 5
    EVT_DUAL = 6
    EVT_FEEDBACK = 7
    ACTION_NONE = 0

    BIT_ENABLE = 0
    BIT_LED_FEEDBACK = 1
    BIT_DBL_CLICK_EN = 2
    BIT_TPL_CLICK_EN = 3
    BIT_LNG_CLICK_EN = 4
    BIT_REPEAT_EN = 5

    OUT_DETACHED = 0
    OUT_FOLLOW = 1
    OUT_TOGGLE = 2
    OUT_PULSE = 3
    OUT_SHUTTER = 4

    #: LED palette base on page 0 (7 R/G/B triplets, stride 3).
    COLOR_BASE = 0x30
    COLOR_STRIDE = 3
    #: Event ids in palette order (panel LedManager::EventType_t).
    EVENT_OFF = 0
    EVENT_ON_SINGLE = 1
    EVENT_DOUBLE = 2
    EVENT_TRIPLE = 3
    EVENT_LONG = 4
    EVENT_ERROR = 5
    EVENT_ACTION = 6
    PALETTE_EVENTS = 7
    #: Palette register blocks in register order (OFF, ON, DOUBLE, TRIPLE,
    #: LONG, SYS_ACTION, CRIT_ERROR) vs LedManager EventType order where
    #: ERROR=5 and ACTION=6; firmware loadLedPalette maps ACTION<-block 5
    #: (SYS_ACTION) and ERROR<-block 6 (CRIT_ERROR).
    PALETTE_BLOCKS = (0, 1, 2, 3, 4, 6, 5)
    #: Firmware default colors (task_leds.cpp init, by EventType id).
    DEFAULT_COLORS = {
        0: (0x00, 0x00, 0xFF),
        1: (0x00, 0xFF, 0x00),
        2: (0xFF, 0x00, 0xFF),
        3: (0xFF, 0xFF, 0xFF),
        4: (0xFF, 0x00, 0x00),
        5: (0x64, 0x41, 0x17),
        6: (0xE0, 0xFF, 0x00),
    }

    def palette_defaults(self) -> dict[tuple[int, int], int]:
        """
        Default palette register image (firmware init colors).

        Returns:
            dict: (0, addr) -> byte for the 7 RGB triplets.
        """
        regs: dict[tuple[int, int], int] = {}
        for event in range(self.PALETTE_EVENTS):
            red, green, blue = self.DEFAULT_COLORS[event]
            block = self.PALETTE_BLOCKS[event]
            base = self.COLOR_BASE + block * self.COLOR_STRIDE
            regs[(self.PAGE_GLOBAL, base)] = red
            regs[(self.PAGE_GLOBAL, base + 1)] = green
            regs[(self.PAGE_GLOBAL, base + 2)] = blue
        return regs

    def palette_read(self, store, event: int) -> tuple[int, int, int]:
        """
        Reads one palette entry from the store.

        Args:
            store: Register store (get((page, addr), default)).
            event: Event id.

        Returns:
            tuple: (r, g, b) bytes.
        """
        block = self.PALETTE_BLOCKS[event] \
            if 0 <= event < len(self.PALETTE_BLOCKS) else event
        base = self.COLOR_BASE + block * self.COLOR_STRIDE
        default = self.DEFAULT_COLORS[event]
        return (store.get((self.PAGE_GLOBAL, base), default[0]),
                store.get((self.PAGE_GLOBAL, base + 1), default[1]),
                store.get((self.PAGE_GLOBAL, base + 2), default[2]))

    def palette_sync(self, panel: "PanelNode") -> None:  # noqa: F821
        """
        Loads palette colors + event modes into the panel LEDs.

        Modes mirror the firmware init: ON_SINGLE STEADY_ON, DOUBLE/
        TRIPLE/LONG PULSE 1000 ms (DEFAULT_PULSE_LONG_MS), OFF/ERROR
        STEADY_OFF, ACTION STEADY_ON; colors come from registers
        (toolbox-editable like hardware).

        Args:
            panel: Owning PanelNode (panel.leds must be PanelLeds).
        """
        leds = getattr(panel, "leds", None)
        if leds is None or not hasattr(leds, "set_color"):
            return
        events = len(getattr(leds, "colors", []))
        for event in range(min(events, self.PALETTE_EVENTS)):
            red, green, blue = self.palette_read(panel.store, event)
            leds.set_color(event, red, green, blue)
        pulse = [(self.EVENT_DOUBLE, 1.0), (self.EVENT_TRIPLE, 1.0),
                 (self.EVENT_LONG, 1.0)]
        for event, on_time in pulse:
            if event < events:
                leds.configure_event(event, "PULSE", on_time)
        for event in (self.EVENT_OFF, self.EVENT_ERROR):
            if event < events:
                leds.configure_event(event, "STEADY_OFF", 0.0)
        for event in (self.EVENT_ON_SINGLE, self.EVENT_ACTION):
            if event < events:
                leds.configure_event(event, "STEADY_ON", 0.0)

    def button_pages(self) -> list[int]:
        """Two keys: pages 1 and 2 (button id = page - 1)."""
        return [1, 2]

    def button_mode(self, store, page: int) -> int:
        """
        Reads the button interaction mode (BTN_REG_MODE, page 0x01).

        Args:
            store: Register store.
            page: Button config page.

        Returns:
            int: BtnMode value (0 smart toggle, 1 always off, 2 shutter).
        """
        return int(store.get((page, self.BTN_MODE), self.MODE_SMART_TOGGLE)
                   or 0)

    def _node_zone(self, store) -> int:
        """
        Node zone byte (page 0 ZONE register).

        Args:
            store: Register store.

        Returns:
            int: Zone value.
        """
        return int(store.get((self.PAGE_GLOBAL, self.ZONE), 0) or 0)

    def _node_subzone(self, store) -> int:
        """
        Node subzone byte (page 0 SUBZONE register).

        Args:
            store: Register store.

        Returns:
            int: Subzone value.
        """
        return int(store.get((self.PAGE_GLOBAL, self.SUBZONE), 0) or 0)

    def dimmer_config(self, store) -> dict | None:
        """
        Derives the panel dimmer mode configuration from the registers.

        Mirrors firmware reloadDimmerConfig: repeat cadence from
        LONG_CLICK_INT (0x15) or the 14 s sweep budget split by 20 steps,
        CIE 1931 curve from GLOBAL_CONTROL bit 7, saved brightness from
        the CLICK_OFF block IDX and sweep start from its ARG_LSB. A button
        is a dimmer key when its CLICK_ON block type is DIM_LAMPS.

        Args:
            store: Register store.

        Returns:
            dict | None: Dimmer config for PanelDimmer.
        """
        control = int(store.get((self.PAGE_GLOBAL, self.GLOBAL_CONTROL),
                                0) or 0)
        log_dimming = 0 != (control & (1 << self.BIT_LOG_DIMMING))
        long_click_ms = int(store.get((self.PAGE_GLOBAL, self.LONG_CLICK),
                                      30) or 0) * 100
        repeat_ms = int(store.get((self.PAGE_GLOBAL, self.LONG_CLICK_INT),
                                  0) or 0) * 10
        if 0 >= repeat_ms:
            if 14000 > long_click_ms:
                repeat_ms = (14000 - long_click_ms) // 20
            else:
                repeat_ms = 0
        active_timeout_ms = repeat_ms + 200
        buttons: dict[int, dict] = {}
        off_base, on_base = self.EVT_BLOCKS["CLICK_SINGLE"]
        for btn_id, page in enumerate(self.button_pages()):
            ctrl = int(store.get((page, self.BTN_CTRL), 0) or 0)
            if 0 == ctrl & (1 << self.BIT_ENABLE):
                continue
            on_type = int(store.get((page, on_base + self.EVT_TYPE), 0) or 0)
            if self.ACTION_DIM_LAMPS != on_type:
                continue
            saved = min(100, int(store.get((page, off_base + self.EVT_IDX),
                                           0) or 0))
            start = max(5, int(store.get((page,
                                          off_base + self.EVT_ARG_LSB),
                                        0) or 0))
            expected_fb = int(store.get((page,
                                         on_base + self.EVT_FEEDBACK),
                                        0) or 0)
            expects_feedback = 0 != (ctrl & (1 << self.BIT_LED_FEEDBACK)) \
                and 0 != expected_fb
            zone = int(store.get((page, on_base + self.EVT_ZONE),
                                 0xFF) or 0)
            subzone = int(store.get((page, on_base + self.EVT_SUBZONE),
                                    0xFF) or 0)
            mode = self.button_mode(store, page)
            idx_raw = int(store.get((page, on_base + self.EVT_IDX),
                                    0) or 0)
            buttons[btn_id] = {
                "dimmer": True,
                "page": page,
                "mode": mode,
                "enable_toggle": self.MODE_SMART_TOGGLE == mode,
                "eeprom_brightness": saved,
                "start_brightness": start,
                "expects_feedback": expects_feedback,
                "expected_fb": expected_fb,
                "expected_fb_off": int(store.get(
                    (page, off_base + self.EVT_FEEDBACK), 0) or 0),
                "idx": idx_raw,
                "idx_raw": idx_raw,
                "zone_raw": zone,
                "subzone_raw": subzone,
                "zone": zone,
                "subzone": subzone,
                "save_addr": off_base + self.EVT_IDX,
            }
        return {
            "log_dimming": log_dimming,
            "repeat_interval_s": repeat_ms / 1000.0,
            "active_timeout_s": active_timeout_ms / 1000.0,
            "buttons": buttons,
        }

    def shutter_config(self, store) -> dict:
        """
        Derives the panel shutter mode configuration from the registers.

        Mirrors firmware refreshShutterConfig/resolveShutterTarget: course
        times (0x51-0x54, DOWN 0 falls back to UP), dead time (0x50 x10ms),
        presets (0x55/0x56), per-button mode/out-mode and the CLICK_ON /
        DOUBLE_ON event-block actions.

        Args:
            store: Register store.

        Returns:
            dict: Shutter config for PanelShutter.
        """
        up_ms = ((int(store.get((self.PAGE_GLOBAL,
                                 self.SHUTTER_COURSE_UP_MSB), 0) or 0) << 8)
                 | int(store.get((self.PAGE_GLOBAL,
                                  self.SHUTTER_COURSE_UP_LSB), 0) or 0))
        down_ms = ((int(store.get((self.PAGE_GLOBAL,
                                   self.SHUTTER_COURSE_DOWN_MSB), 0) or 0) << 8)
                   | int(store.get((self.PAGE_GLOBAL,
                                    self.SHUTTER_COURSE_DOWN_LSB), 0) or 0))
        if 0 == down_ms:
            down_ms = up_ms
        dead_ms = int(store.get((self.PAGE_GLOBAL,
                                 self.SHUTTER_DEAD_TIME), 50) or 0) * 10
        presets = {
            1: min(100, int(store.get((self.PAGE_GLOBAL,
                                       self.SHUTTER_PRESET_1), 0) or 0)),
            2: min(100, int(store.get((self.PAGE_GLOBAL,
                                       self.SHUTTER_PRESET_2), 100) or 0)),
        }
        buttons: dict[int, dict] = {}
        for btn_id, page in enumerate(self.button_pages()):
            ctrl = int(store.get((page, self.BTN_CTRL), 0) or 0)
            enabled = 0 != (ctrl & (1 << self.BIT_ENABLE))
            shutter = enabled and \
                (self.MODE_SHUTTER == self.button_mode(store, page))
            actions: dict[str, dict] = {}
            for gesture in ("CLICK_SINGLE", "CLICK_DOUBLE"):
                _, on_base = self.EVT_BLOCKS[gesture]
                zone = int(store.get((page, on_base + self.EVT_ZONE),
                                     0xFF) or 0)
                subzone = int(store.get((page, on_base + self.EVT_SUBZONE),
                                        0xFF) or 0)
                actions[gesture] = {
                    "type": int(store.get((page, on_base + self.EVT_TYPE),
                                          0) or 0),
                    "idx": int(store.get((page, on_base + self.EVT_IDX),
                                         0) or 0),
                    "zone": zone,
                    "subzone": subzone,
                    "arg_msb": int(store.get((page,
                                              on_base + self.EVT_ARG_MSB),
                                             0) or 0),
                    "arg_lsb": int(store.get((page,
                                              on_base + self.EVT_ARG_LSB),
                                             0) or 0),
                }
            out_mode = int(store.get((page, self.OUT_MODE),
                                     self.OUT_TOGGLE) or 0)
            buttons[btn_id] = {
                "shutter": shutter,
                "mode_b": self.OUT_SHUTTER == out_mode,
                "page": page,
                "save_addr": self.SHUTTER_PRESET_1 if 0 == btn_id
                else self.SHUTTER_PRESET_2,
                "actions": actions,
                "stop_cfg": actions["CLICK_SINGLE"],
            }
        return {
            "course_up_ms": up_ms,
            "course_down_ms": down_ms,
            "dead_time_ms": dead_ms,
            "presets": presets,
            "buttons": buttons,
        }

    def temperature_config(self, store) -> dict:
        """
        Derives the panel temperature manager configuration from registers.

        Mirrors firmware loadTemperatureConfig: report interval 0x17
        (seconds, 0 = no cyclic report), signed alarm threshold 0x18/0x19
        (0x190 = 40.0 C at reset), hysteresis 0x1A, alarm enable 0x02
        bit 2, Fahrenheit 0x02 bit 3.

        Args:
            store: Register store.

        Returns:
            dict: Temperature config for PanelTemperature.
        """
        control = int(store.get((self.PAGE_GLOBAL, self.GLOBAL_CONTROL),
                                0) or 0)
        raw = ((int(store.get((self.PAGE_GLOBAL, 0x18), 0) or 0) & 0xFF)
               << 8) | (int(store.get((self.PAGE_GLOBAL, 0x19), 0) or 0)
                        & 0xFF)
        if 0x8000 & raw:
            raw -= 0x10000
        return {
            "zone": self._node_zone(store),
            "subzone": self._node_subzone(store),
            "report_interval": int(store.get((self.PAGE_GLOBAL, 0x17),
                                             0) or 0),
            "alarm_threshold": raw,
            "hysteresis": int(store.get((self.PAGE_GLOBAL, 0x1A), 0) or 0),
            "alarm_enabled": 0 != (control & (1 << 2)),
            "is_fahrenheit": 0 != (control & (1 << 3)),
        }

    def defaults(self) -> dict[tuple[int, int], int]:
        """
        Factory image: every register the MDF declares, at its MDF default.

        The MDF is the contract of the real panel (default, range, access),
        so the twin boots exactly like a factory device. Behaviour that is a
        test choice (relay TOGGLE on click, TX wiring) belongs in the panel
        YAML, not here. Registers the MDF does not declare stay unset.

        Hardware-dependent registers (HW variant, auto-detected on the real
        panel) are left to the twin instance.

        Returns:
            dict: (page, addr) -> byte.
        """
        from hil.profiles.touch_switch import schema as _schema

        regs: dict[tuple[int, int], int] = {
            key: spec.default for key, spec in _schema.SCHEMA.items()
        }
        # Hardware-dependent (PA3 auto-detect on the real panel): the
        # variant is a fact about this twin, not the MDF default.
        regs.pop((self.PAGE_GLOBAL, self.HW_VARIANT), None)
        return regs

    def _button_tx_defaults(self, page: int,
                            btn_id: int) -> dict[tuple[int, int], int]:
        """
        Default TX event blocks for one button (TOGGLE demo wiring).

        CLICK press block emits TURN_ON (5) on [idx, zone, sub];
        CLICK release block emits TURN_OFF (6); feedback expects
        INFORMATION ON (3). Other gestures ship disabled (type NONE)
        but present, so the toolbox shows the full map like hardware.
        Matches writeButtonPageDefaults (buttonNum = btn_id + 1).

        Args:
            page: Button config page.
            btn_id: Button index (frame idx byte).

        Returns:
            dict: (page, addr) -> byte for the 8 event blocks.
        """
        regs: dict[tuple[int, int], int] = {}
        blocks = {"CLICK_SINGLE": (6, 5, 0), "CLICK_DOUBLE": (0, 0, 0),
                  "CLICK_TRIPLE": (0, 0, 0), "CLICK_LONG": (0, 0, 0)}
        for gesture, (off_base, on_base) in self.EVT_BLOCKS.items():
            type_off, type_on, feedback = blocks.get(gesture, (0, 0, 0))
            regs[(page, on_base + self.EVT_TYPE)] = type_on
            regs[(page, on_base + self.EVT_ZONE)] = 0xFF
            regs[(page, on_base + self.EVT_SUBZONE)] = 0xFF
            regs[(page, on_base + self.EVT_IDX)] = btn_id + 1
            regs[(page, on_base + self.EVT_FEEDBACK)] = feedback
            regs[(page, off_base + self.EVT_TYPE)] = type_off
            regs[(page, off_base + self.EVT_ZONE)] = 0xFF
            regs[(page, off_base + self.EVT_SUBZONE)] = 0xFF
            regs[(page, off_base + self.EVT_IDX)] = btn_id + 1
            regs[(page, off_base + self.EVT_FEEDBACK)] = 0
        return regs

    def sync_to_devices(self, panel: "PanelNode") -> None:  # noqa: F821
        """Rebuilds timings, TX rules from event blocks, and palette.

        Args:
            panel: Owning PanelNode (store + blocks access).
        """
        from hil.virtual.junction import Rule

        store = panel.store
        if hasattr(store, "force"):
            store.force(self.PAGE_GLOBAL, self.HW_VARIANT,
                        self.HW_VARIANT_2BTN)
        elif isinstance(store, dict):
            store[(self.PAGE_GLOBAL, self.HW_VARIANT)] = self.HW_VARIANT_2BTN
        self.palette_sync(panel)
        timeout_raw = store.get((self.PAGE_GLOBAL, self.FEEDBACK_TIMEOUT),
                                100)
        panel.junction.feedback_timeout_s = timeout_raw * 0.01
        debounce = store.get((self.PAGE_GLOBAL, self.DEBOUNCE), 5) * 10
        # MDF/firmware double-click time is x10 ms (40 = 400 ms); x100
        # turned it into 4 s and chained normal clicks into DOUBLE/TRIPLE.
        double_gap = store.get((self.PAGE_GLOBAL, self.DOUBLE_CLICK),
                               40) * 10
        long_hold = store.get((self.PAGE_GLOBAL, self.LONG_CLICK),
                              8) * 100
        repeat = store.get((self.PAGE_GLOBAL, self.LONG_CLICK_INT),
                           0) * 10
        zone = store.get((self.PAGE_GLOBAL, self.ZONE), 0)
        subzone = store.get((self.PAGE_GLOBAL, self.SUBZONE), 0)
        panel.junction.zone = zone
        panel.junction.subzone = subzone
        panel.junction.clear(keep_composition=True)
        # Local mode state machines read the same registers (dimmer keys use
        # DIM_LAMPS event blocks; shutter keys use BTN_MODE == SHUTTER).
        if hasattr(panel, "dimmer"):
            panel.dimmer.configure(self.dimmer_config(store))
        if hasattr(panel, "shutter"):
            panel.shutter.configure(self.shutter_config(store))
        if hasattr(panel, "temperature"):
            panel.temperature.configure(self.temperature_config(store))
        for btn_id, page in enumerate(self.button_pages()):
            ctrl = store.get((page, self.BTN_CTRL), 0)
            enabled = bool(ctrl & (1 << self.BIT_ENABLE))
            button = panel.buttons.get(btn_id)
            if button is not None:
                button.debounce_ms = debounce
                button.double_click_ms = double_gap
                button.long_click_ms = long_hold
                button.repeat_ms = repeat
                button.double_click_en = \
                    bool(ctrl & (1 << self.BIT_DBL_CLICK_EN))
                button.triple_click_en = \
                    bool(ctrl & (1 << self.BIT_TPL_CLICK_EN))
                button.long_click_en = \
                    bool(ctrl & (1 << self.BIT_LNG_CLICK_EN))
                button.repeat_en = bool(ctrl & (1 << self.BIT_REPEAT_EN))
            if not enabled:
                continue
            shutter_on = self.MODE_SHUTTER == self.button_mode(store, page)
            off_base, on_base = self.EVT_BLOCKS["CLICK_SINGLE"]
            dimmer_on = self.ACTION_DIM_LAMPS == int(
                store.get((page, on_base + self.EVT_TYPE), 0) or 0)
            self._sync_relay_rules(panel, btn_id, page, store)
            gestures = ["CLICK_SINGLE"]
            if 0 != (ctrl & (1 << self.BIT_DBL_CLICK_EN)):
                gestures.append("CLICK_DOUBLE")
            if 0 != (ctrl & (1 << self.BIT_TPL_CLICK_EN)):
                gestures.append("CLICK_TRIPLE")
            if 0 != (ctrl & (1 << self.BIT_LNG_CLICK_EN)):
                gestures.append("CLICK_LONG")
            for gesture in gestures:
                # Shutter mode consumes every gesture in its own handler;
                # a dimmer key owns CLICK_SINGLE/CLICK_LONG (handleDimmerEvent)
                # while the remaining gestures still use TX blocks.
                if shutter_on:
                    continue
                if dimmer_on and gesture in ("CLICK_SINGLE", "CLICK_LONG"):
                    continue
                self._sync_tx_block(panel, btn_id, page, gesture,
                                    zone, subzone)
            btn_mode = self.button_mode(store, page)
            fb_on = int(store.get((page, on_base + self.EVT_FEEDBACK),
                                  0) or 0)
            panel.junction.add_rule(Rule(
                source=btn_id, event="CLICK_SINGLE", target_kind="led",
                target_id=btn_id,
                action="TOGGLE" if self.MODE_SMART_TOGGLE == btn_mode
                else "TURN_ON",
                param=self.EVENT_ON_SINGLE,
                # Feedback ONLY when the event block expects it (register
                # 0x19 = click ON block + EVT_OFFSET_FEEDBACK): the firmware
                # blinks until the network confirms, and that is what makes
                # the LED look "stuck" on the base color when there is no
                # feedback type.
                feedback=fb_on
                if bool(ctrl & (1 << self.BIT_LED_FEEDBACK)) else 0))
            # LED Visual Acks for gesture events (firmware addLedAck).
            acks = ((self.BIT_DBL_CLICK_EN, "CLICK_DOUBLE",
                     self.EVENT_DOUBLE),
                    (self.BIT_TPL_CLICK_EN, "CLICK_TRIPLE",
                     self.EVENT_TRIPLE),
                    (self.BIT_LNG_CLICK_EN, "CLICK_LONG", self.EVENT_LONG))
            for ctrl_bit, gesture, led_event in acks:
                if 0 == (ctrl & (1 << ctrl_bit)):
                    continue
                panel.junction.add_rule(Rule(
                    source=btn_id, event=gesture, target_kind="led",
                    target_id=btn_id, action="PULSE", param=led_event))

    def _sync_relay_rules(self, panel: "PanelNode", btn_id: int,
                          page: int, store) -> None:  # noqa: F821
        """
        Rebuilds local relay rules from OUT_MODE (hardware behavior).

        Args:
            panel: Owning PanelNode.
            btn_id: Button index.
            page: Button config page.
            store: Register store.
        """
        from hil.virtual.junction import Rule

        out_mode = store.get((page, self.OUT_MODE), self.OUT_TOGGLE)
        pulse_ms = store.get((page, self.OUT_PULSE), 10) * 100
        if self.OUT_TOGGLE == out_mode:
            panel.junction.add_rule(Rule(
                source=btn_id, event="CLICK_SINGLE", target_kind="relay",
                target_id=btn_id, action="TOGGLE"))
        elif self.OUT_PULSE == out_mode:
            panel.junction.add_rule(Rule(
                source=btn_id, event="CLICK_SINGLE", target_kind="relay",
                target_id=btn_id, action="PULSE", param=pulse_ms))
        elif self.OUT_FOLLOW == out_mode:
            panel.junction.add_rule(Rule(
                source=btn_id, event="PRESSED", target_kind="relay",
                target_id=btn_id, action="TURN_ON"))
            panel.junction.add_rule(Rule(
                source=btn_id, event="RELEASED", target_kind="relay",
                target_id=btn_id, action="TURN_OFF"))

    def _sync_tx_block(self, panel: "PanelNode", btn_id: int, page: int,
                       gesture: str, zone: int, subzone: int) -> None:
        """
        Builds one TX comm rule from a register event block pair.

        Firmware model (config_manager mapVscpEvent): ONE TxRule per
        gesture — ON block is the primary CONTROL type, OFF block is
        its toggle alternate (SMART_TOGGLE). The virtual rule carries
        both types; Junction alternates per click like the panel
        toggleState. A missing alternate type (NONE) is suppressed by
        Junction after the toggle rather than emitting a type-0 frame;
        an ON block of NONE creates no TX rule (dual info may still map).

        Args:
            panel: Owning PanelNode.
            btn_id: Button index.
            page: Button config page.
            gesture: Gesture name (keys into EVT_BLOCKS).
            zone: Node zone (kept for API compatibility; event blocks
                carry raw zone/subzone bytes, 0xFF wildcard).
            subzone: Node subzone (same raw semantics).
        """
        from hil.virtual.junction import Rule

        off_base, on_base = self.EVT_BLOCKS[gesture]
        store = panel.store
        get = lambda addr, default=0: store.get((page, addr), default)
        type_on = get(on_base + self.EVT_TYPE, self.ACTION_NONE)
        type_off = get(off_base + self.EVT_TYPE, self.ACTION_NONE)
        dual = get(on_base + self.EVT_DUAL, 0)
        if self.ACTION_NONE == type_on and self.ACTION_NONE == type_off \
                and 0 == dual:
            return
        if 0 != dual:
            self._sync_dual_info(panel, btn_id, page, gesture, on_base)
        if self.ACTION_NONE == type_on:
            return
        mode = self.button_mode(store, page)
        smart_toggle = self.MODE_SMART_TOGGLE == mode
        panel.junction.add_rule(Rule(
            source=btn_id, event=gesture, target_kind="comm",
            target_id=btn_id, action=str(type_on),
            param=(get(on_base + self.EVT_ZONE, 0xFF),
                   get(on_base + self.EVT_SUBZONE, 0xFF),
                   get(on_base + self.EVT_IDX, btn_id),
                   get(on_base + self.EVT_ARG_MSB, 0),
                   get(on_base + self.EVT_ARG_LSB, 0),
                   get(on_base + self.EVT_FEEDBACK, 0),
                   type_off,
                   get(off_base + self.EVT_ARG_MSB, 0),
                   get(off_base + self.EVT_ARG_LSB, 0)),
            enable_toggle=smart_toggle,
            sync_on_boot=smart_toggle,
            expected_fb_on=get(on_base + self.EVT_FEEDBACK, 0),
            expected_fb_off=get(off_base + self.EVT_FEEDBACK, 0)
            if smart_toggle else 0))

    def _sync_dual_info(self, panel: "PanelNode", btn_id: int, page: int,
                        gesture: str, on_base: int) -> None:  # noqa: F821
        """
        Builds the dual-emission INFORMATION rule for one gesture.

        Mirrors firmware mapVscpEvent dual branch:
        GENERIC_BUTTON (1) sends class 20 type 1 BUTTON with
        argMsb = (repeat << 3) | action; SPECIFIC_CLICK (2) sends
        SINGLE_CLICK (70), DOUBLE_CLICK (71), LONG_CLICK (69) and
        BUTTON (1, repeat 3) for a triple click. Zone/sub/idx come from
        the gesture ON block.

        Args:
            panel: Owning PanelNode.
            btn_id: Button index.
            page: Button config page.
            gesture: Gesture name.
            on_base: ON block base address of the gesture.
        """
        from hil.virtual.junction import Rule

        store = panel.store
        get = lambda addr, default=0: store.get((page, addr), default)
        dual = get(on_base + self.EVT_DUAL, 0)
        zone_raw = get(on_base + self.EVT_ZONE, 0xFF)
        sub_raw = get(on_base + self.EVT_SUBZONE, 0xFF)
        idx = get(on_base + self.EVT_IDX, btn_id)
        info_type = 0
        arg_msb = 0
        if 1 == dual:
            info_type = 1
            arg_msb = {"CLICK_SINGLE": (1 << 3) | 2,
                       "CLICK_DOUBLE": (2 << 3) | 2,
                       "CLICK_TRIPLE": (3 << 3) | 2,
                       "CLICK_LONG": 2}.get(gesture, 2)
        elif 2 == dual:
            mapping = {
                "CLICK_SINGLE": (70, 0),
                "CLICK_DOUBLE": (71, 0),
                "CLICK_TRIPLE": (1, (3 << 3) | 2),
                "CLICK_LONG": (69, 0),
            }
            info_type, arg_msb = mapping.get(gesture, (0, 0))
        if 0 == info_type:
            return
        panel.junction.add_rule(Rule(
            source=btn_id, event=gesture, target_kind="info",
            target_id=btn_id, action=str(info_type),
            param=(zone_raw, sub_raw, idx, arg_msb)))
