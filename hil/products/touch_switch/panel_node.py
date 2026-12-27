"""
HIL generic panel node — composes blocks into one VSCP device (TEST ONLY).

PanelNode knows NOTHING about register layouts: button count, timings
and rules come from the HardwareMap + Store. The same class models a
1-key, 2-key or 4-key panel — the YAML decides. Transport (VirtualNode),
persistence (Store JSON) and logic (TouchButton + Junction + outputs)
are composed, not hardcoded.

@file panel_node.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""

from __future__ import annotations

from hil.virtual.device import Device
from hil.virtual.node import VirtualNode
from hil.virtual.touch_button import TouchButton
from hil.virtual.junction import Junction
from hil.products.touch_switch.panel_leds import PanelLeds
from hil.virtual.hardware_map import HardwareMap
from hil.virtual.alarm_manager import AlarmManager
from hil.products.touch_switch.panel_dimmer import PanelDimmer
from hil.products.touch_switch.panel_shutter import PanelShutter
from hil.products.touch_switch.panel_temperature import PanelTemperature
from hil.virtual.bus_off_monitor import BusOffMonitor
from hil.products.touch_switch.panel_factory import PanelFactoryTest


class _PanelDayNight(Device):
    """Routes INFORMATION GOOD_MORNING/GOOD_NIGHT into PanelNode."""

    def __init__(self, panel: "PanelNode") -> None:
        """Subscribes to the two global report types (any zone/sender).

        Args:
            panel: Owning PanelNode.
        """
        super().__init__()
        self.panel = panel
        self.follow(20, 17)
        self.follow(20, 21)

    def handle_event(self, vscp_class: int, vscp_type: int, oaddr: int,
                     data: list[int]) -> list:
        """Applies the mode change locally.

        Args:
            vscp_class: Frame class id.
            vscp_type: INFORMATION type id (17/21).
            oaddr: Sender nickname (unused).
            data: Payload bytes.

        Returns:
            list: Always [].
        """
        del vscp_class, oaddr, data
        self.panel.handle_day_night(vscp_type)
        return []


class PanelNode:
    """
    One virtual panel: N buttons + Junction + M outputs + LEDs.

    Buttons are TouchButtons (press/release from GUI or script);
    poll() advances gestures into the Junction; tick() executes rules.
    Register writes through the bus re-sync devices via the HardwareMap
    (edit the panel from the ToolBox like hardware).
    """

    def __init__(self, node: VirtualNode, store,
                 hardware_map: HardwareMap,
                 buttons: dict[int, TouchButton],
                 junction: Junction, outputs: dict[str, dict[int, object]],
                 leds: PanelLeds | None = None,
                 alarms: "AlarmManager | None" = None,
                 bootloader=None) -> None:
        """
        Initializes the composite (node already constructed, not started).

        Args:
            node: Transport (VirtualNode with channel/nickname).
            store: Register store (Store or dict-like).
            hardware_map: Product layout adapter.
            buttons: Button id -> TouchButton.
            junction: Rule router (outputs pre-attached).
            outputs: kind -> {id -> device}.
            leds: Optional LED mirror panel.
            alarms: Optional alarm state (boot alarm broadcast).
            bootloader: Optional BootloaderDevice attached to the node
                (firmware upload target); None when not configured.
        """
        self.node = node
        self.bootloader = bootloader
        if bootloader is not None:
            bootloader.attach(node)
        self.store = store
        self.hardware_map = hardware_map
        self.buttons = buttons
        self.junction = junction
        self.outputs = outputs
        self.leds = leds
        if bootloader is not None and leds is not None and \
                getattr(bootloader, "on_lamp", None) is None:
            # Firmware blEnableLamp -> LedManager::setAction(LED_1, active)
            # (LED group 0, ACTION colour, 200 ms post-error gap default).
            bootloader.on_lamp = lambda active: leds.set_action(
                0, active, 0.2)
        self.alarms = alarms if alarms is not None else AlarmManager()
        # Every register write (bus, GUI or ToolBox) re-derives the twin:
        # behaviour must come from registers, not from constants in code.
        self.node.on_register_change = self.on_register_change
        self.node.on_reload = self.reload_configuration
        self.node.on_factory_defaults = self.restore_factory_defaults
        #: Day/night flag (firmware isNightModeActive, set by GOOD_NIGHT).
        self.is_night: bool = False
        #: Standalone mode cache (firmware busOffStandalone, 0x02 bit 6).
        self.standalone: bool = False
        # Register-driven local mode state machines (stage 8): configured by
        # the product map through sync_to_devices; inert when not configured.
        self.dimmer = PanelDimmer(self)
        self.shutter = PanelShutter(self)
        self.temperature = PanelTemperature(self)
        self.bus_off = BusOffMonitor()
        self.factory = PanelFactoryTest(self)
        self._last_now: float | None = None
        #: Quiet time before an app-register write triggers a local config
        #: reload (firmware RELOAD_QUIET_MS = 2000 ms, coalesced). Test
        #: harnesses may set 0.0 to apply writes immediately.
        self.config_reload_quiet_s: float = 2.0
        self._config_reload_pending: bool = False
        self._config_write_at: float = 0.0
        self.node.on_rx = self.bus_off.notify_rx
        # Local mode gestures are handled after Junction rules execute in tick
        # (firmware task_junction processEvent runs relay/LED rules first, then
        # forwards the event to task_vscp processLocalEvent).
        self._local_gestures: list[tuple[str, int, str, float]] = []
        # Junction must see bus frames (INFORMATION feedback confirms LEDs
        # and syncs Smart-Toggle states). It is ticked explicitly by
        # PanelNode.tick (TX-drop hook), so mark it to skip node.tick_devices.
        devices = getattr(node, "_devices", None)
        if hasattr(node, "add_device") and \
                (devices is None or junction not in devices):
            node.add_device(junction, channel=0xFF)
        junction._owner_ticks_device = True
        # Local modes subscribe to bus frames (dimmer sync) and tick through
        # the node's device pass like any other virtual device.
        node.add_device(self.dimmer, channel=0xFF)
        node.add_device(self.shutter, channel=0xFF)
        node.add_device(self.temperature, channel=0xFF)
        node.add_device(_PanelDayNight(self), channel=0xFF)

    def boot(self, announce: bool = True,
             heartbeat_s: float = 30.0) -> "PanelNode":
        """
        Seeds defaults for missing registers, syncs, starts the bus.

        When SYNC_ON_BOOT is set (page 0 bit 5, firmware default ON),
        queues one CONTROL/SYNC per button triple after start — the
        actuator answers with its state, the feedback path confirms
        the LEDs (panel sendInitialSyncRequests pattern).

        Args:
            announce: Emit NEW_NODE_ONLINE on start.
            heartbeat_s: Heartbeat period (0 disables).

        Returns:
            PanelNode: Self, for chaining.
        """
        self.factory.reset()
        self._check_and_migrate_config_version()
        pending_defaults: list[tuple[int, int, int]] = []
        for (page, addr), value in self.hardware_map.defaults().items():
            key = (page, addr)
            current = self.store.get(key, None)
            if current is None:
                if hasattr(self.store, "write_many"):
                    pending_defaults.append((page, addr, value))
                elif hasattr(self.store, "write"):
                    self.store.write(page, addr, value)
                else:
                    self.store[key] = value
        if pending_defaults:
            self.store.write_many(pending_defaults)
        if hasattr(self.store, "save"):
            try:
                self.store.save()
            except Exception:  # noqa: BLE001 — boot must not fail on IO
                pass
        self.hardware_map.sync_to_devices(self)
        self.refresh_standalone_mode()
        # Firmware comment in vscpCallbacks promises brightness is applied
        # on GOOD_MORNING/NIGHT or device reset; the reset path was missing.
        self._apply_mode_brightness()
        self._sync_factory_regs()
        self.node.start(announce=announce, heartbeat_s=heartbeat_s)
        if self._sync_on_boot():
            self._send_boot_sync()
        self._send_pending_boot_alarms()
        return self

    def _force_reg(self, page: int, addr: int, value: int) -> None:
        """
        Writes a firmware-maintained register bypassing the contract.

        Args:
            page: Register page.
            addr: Register address.
            value: Byte value.
        """
        store = self.store
        byte = int(value) & 0xFF
        current = store.read(page, addr) if hasattr(store, "read") else (
            store.get((page, addr), 0x00)
            if isinstance(store, dict) else None)
        if current is not None and (int(current) & 0xFF) == byte:
            return
        if hasattr(store, "force"):
            store.force(page, addr, byte)
        elif isinstance(store, dict):
            store[(page, addr)] = byte

    def _check_and_migrate_config_version(self) -> bool:
        """
        Checks PAGE0_CONFIG_STRUCT_VERSION like ConfigManager at boot.

        EMPTY (missing / 0xFF) or older-than-current: stamp current (v1)
        and keep settings. Newer-than-current (downgrade/cloned chip):
        restore factory defaults, stamp current, latch EEPROM_FAULT and
        return False (boot still continues with defaults).

        Returns:
            bool: True when the stored config was usable, False after a
            forced factory reset.
        """
        store = self.store
        raw = store.get((0, 0x05), None) if hasattr(store, "get") else None
        stored = 0xFF if raw is None else int(raw) & 0xFF
        if 1 == stored:
            return True
        if 0xFF == stored or 1 > stored:
            self._force_reg(0, 0x05, 1)
            return True
        defaults = self.hardware_map.defaults() \
            if self.hardware_map is not None else {}
        for (page, addr), value in defaults.items():
            self._force_reg(page, addr, value)
        self._force_reg(0, 0x05, 1)
        if self.alarms is not None:
            self.alarms.update(self.alarms.EEPROM_FAULT, True)
        return False

    def _sync_factory_regs(self) -> None:
        """Mirrors factory gate/step state into read-only/live registers."""
        self._force_reg(0, PanelFactoryTest.FACTORY_ENTRY,
                        self.factory.entry_progress())
        self._force_reg(0, PanelFactoryTest.FACTORY_STEP,
                        self.factory.step_register_value())

    def _now_ms(self) -> int:
        """
        Current panel clock in milliseconds (last poll/tick timestamp).

        Returns:
            int: Milliseconds since the shared time origin.
        """
        import time

        at = self._last_now if self._last_now is not None \
            else time.monotonic()
        return int(round(at * 1000.0))

    def on_register_change(self, page: int, addr: int, value: int) -> None:
        """
        Re-derives behaviour after a register write.

        The real panel reloads its configuration on a write (debounced) and
        reads every setting from EEPROM at use time; the twin does the same
        by re-syncing its devices and caches from the store.

        Args:
            page: Written register page.
            addr: Written register address.
            value: Accepted byte value.
        """
        if 0 == page and PanelFactoryTest.FACTORY_ENTRY == addr:
            self.factory.handle_entry_write(value, self._now_ms())
            self._sync_factory_regs()
            return
        if 0 == page and addr in (0x10, 0x11):
            # Day/Night brightness writes are stored without a config
            # reload. Apply live when the written register belongs to the
            # current mode; the other register applies on its mode event.
            active = 0x11 if self.is_night else 0x10
            if addr == active:
                self._apply_mode_brightness()
            return
        if 0.0 >= self.config_reload_quiet_s:
            self._apply_local_config_reload()
            return
        import time

        self._config_write_at = self._last_now if self._last_now is not None \
            else time.monotonic()
        self._config_reload_pending = True

    def restore_factory_defaults(self) -> None:
        """Restores the app-register defaults (ConfigManager::restoreFactoryDefaults).

        Driven by the DROP_NICKNAME bit 6 (or a newer-version fail-safe) and
        followed by a configuration resync so devices return to defaults.
        """
        defaults = self.hardware_map.defaults() \
            if self.hardware_map is not None else {}
        for (page, addr), value in defaults.items():
            self._force_reg(page, addr, value)
        self._force_reg(0, 0x05, 1)
        if hasattr(self.store, "save"):
            try:
                self.store.save()
            except Exception:  # noqa: BLE001 — factory restore must still resync
                pass
        self.reload_configuration()

    def _apply_local_config_reload(self) -> None:
        """Applies a coalesced local register-write configuration reload."""
        try:
            if self.hardware_map is not None:
                self.hardware_map.sync_to_devices(self)
            self.refresh_standalone_mode()
        except Exception:  # noqa: BLE001 - a bad register must not stop the bus
            pass

    def reload_configuration(self) -> None:
        """Re-derives all twin state after a CONFIGURATION RELOAD frame.

        The firmware reloadConfiguration path reapplies buttons, junction,
        LEDs palette, temperature, dimmer and shutter settings from the
        persisted store; the twin mirrors that by re-running the map sync.
        """
        self._config_reload_pending = False
        self._apply_local_config_reload()

    def _maybe_apply_pending_reload(self, at: float) -> None:
        """
        Runs the debounced local config reload when quiet and not moving.

        Args:
            at: Current timestamp in seconds.
        """
        if not self._config_reload_pending:
            return
        if 0.0 >= self.config_reload_quiet_s:
            self.reload_configuration()
            return
        shutter = getattr(self, "shutter", None)
        if shutter is not None and hasattr(shutter, "is_moving") and \
                shutter.is_moving():
            return
        if (at - self._config_write_at) < self.config_reload_quiet_s - 1e-9:
            return
        self.reload_configuration()

    def _apply_mode_brightness(self) -> bool:
        """
        Applies Day/Night brightness for the current mode when auto is on.

        Returns:
            bool: True when the LED brightness was updated.
        """
        control = int(self.store.get((0, 0x02), 0) or 0)
        if 0 == control & (1 << 4):
            return False
        addr = 0x11 if self.is_night else 0x10
        default = 10 if 0x11 == addr else 64
        target = int(self.store.get((0, addr), default) or 0)
        if self.leds is None or not hasattr(self.leds, "set_brightness"):
            return False
        self.leds.set_brightness(target)
        return True

    def handle_day_night(self, vscp_type: int) -> None:
        """
        Handles INFORMATION GOOD_MORNING / GOOD_NIGHT (firmware handleDayNightMode).

        Sets the night flag; when AUTO_DAY_NIGHT (0x02 bit 4) is enabled the
        LED brightness follows the day/night brightness registers.

        Args:
            vscp_type: INFORMATION type id (17 morning, 21 night).
        """
        if vscp_type not in (17, 21):
            return
        self.is_night = 21 == vscp_type
        self._apply_mode_brightness()

    def refresh_standalone_mode(self) -> bool:
        """
        Refreshes the standalone cache from the control byte (0x02 bit 6).

        Returns:
            bool: True when standalone mode is enabled.
        """
        control = int(self.store.get((0, 0x02), 0) or 0)
        self.standalone = 0 != control & (1 << 6)
        return self.standalone

    def _send_pending_boot_alarms(self) -> None:
        """Broadcasts alarms latched before the network was ready.

        Mirrors firmware sendPendingBootAlarms: high priority CLASS1.ALARM
        with [active mask, zone, subzone], the WATCHDOG type when that bit
        is set. Nothing is sent when no alarm is active.
        """
        alarms = getattr(self, 'alarms', None)
        active = alarms.get_active() if alarms is not None else 0
        if 0 == active:
            return
        alarm_type = 12 if (active & alarms.WATCHDOG) else 2
        self.node._send(1, alarm_type,
                        [active & 0xFF, self.junction.zone & 0xFF,
                         self.junction.subzone & 0xFF], prio=0)

    def set_temperature(self, celsius: float) -> None:
        """
        Sets the simulated panel ambient temperature.

        Args:
            celsius: Temperature in degrees Celsius.
        """
        if hasattr(self, "temperature"):
            self.temperature.set_temperature(celsius)

    def _sync_on_boot(self) -> bool:
        """
        Whether boot-SYNC is enabled (page 0 GLOBAL_CONTROL bit 5).

        Returns:
            bool: True when the panel must query actuator states.
        """
        control = self.store.get((0, 0x02), 0x00)
        return bool(control & (1 << 5))

    def _send_boot_sync(self) -> None:
        """Sends one precise CONTROL/SYNC per unique actuator triple.

        Mirrors firmware sendInitialSyncRequests: only CONTROL rules that
        enable toggle (a Smart-Toggle target) and have no wildcard in
        idx/zone/subzone are queried, each triple once - a wildcard SYNC
        would trigger parallel answers from several nodes and corrupt the
        toggle state tracking.
        """
        triples = []
        for rule in self.junction.rules:
            if 'comm' != rule.target_kind:
                continue
            packed = rule.param if isinstance(rule.param, tuple) else ()
            if rule.sync_on_boot is None:
                # Legacy rules built without the explicit flag: the twin
                # equivalent of enableToggle was feedback or alternate type.
                if 6 > len(packed):
                    continue
                has_feedback = 0 != int(packed[5] or 0)
                has_alternate = 7 <= len(packed) and \
                    0 != int(packed[6] or 0)
                if not (has_feedback or has_alternate):
                    continue
            elif not rule.sync_on_boot:
                continue
            idx = packed[2] if 3 <= len(packed) else 0
            zone = packed[0] if 1 <= len(packed) else self.junction.zone
            subzone = packed[1] if 2 <= len(packed) else self.junction.subzone
            if 0xFF in (idx, zone, subzone):
                continue
            triple = (idx & 0xFF, zone & 0xFF, subzone & 0xFF)
            if triple not in triples:
                triples.append(triple)
        if hasattr(self, "dimmer"):
            for triple in self.dimmer.boot_sync_triples():
                if triple not in triples:
                    triples.append(triple)
        for idx, zone, subzone in triples:
            self.node._send(30, 26, [idx, zone, subzone])

    def press(self, button_id: int, now: float | None = None) -> None:
        """
        Presses a key (GUI mouse-down or automation script).

        Args:
            button_id: Button index.
            now: Timestamp (default: monotonic now).
        """
        button = self.buttons.get(button_id)
        if button is not None:
            button.press(now)

    def release(self, button_id: int, now: float | None = None) -> None:
        """
        Releases a key (GUI mouse-up or automation script).

        Args:
            button_id: Button index.
            now: Timestamp (default: monotonic now).
        """
        button = self.buttons.get(button_id)
        if button is not None:
            button.release(now)

    def poll(self, now: float | None = None) -> None:
        """
        Advances button gestures into the Junction (call at ~10 ms).

        Args:
            now: Timestamp (default: monotonic now).
        """
        import time

        at = time.monotonic() if now is None else now
        self._last_now = at
        for button_id, button in self.buttons.items():
            for _, gesture in button.poll(at):
                # Firmware processLocalEvent: factory self-test isolates
                # buttons from the normal TX/LED path; only CLICK_SINGLE
                # feeds the operator WAIT_BTN steps.
                if self.factory.active:
                    if "CLICK_SINGLE" == gesture:
                        self.factory.notify_button(
                            button_id, int(round(at * 1000.0)))
                        self._sync_factory_regs()
                    continue
                # Junction rules (relay/LED/comm) run for every gesture in
                # firmware processEvent; shutter/dimmer local handlers run
                # later in task_vscp processLocalEvent (tick applies that order).
                if self.shutter.handles(button_id):
                    self._local_gestures.append(
                        ("shutter", button_id, gesture, at))
                elif self.dimmer.handles(button_id):
                    self._local_gestures.append(
                        ("dimmer", button_id, gesture, at))
                self.junction.press(button_id, gesture)

    def tick(self, now: float | None = None) -> None:
        """
        Executes Junction rules + device time behavior, sends bus events.

        Args:
            now: Timestamp (default: monotonic now).
        """
        import time

        at = time.monotonic() if now is None else now
        self._last_now = at
        self._maybe_apply_pending_reload(at)
        junction_events = self.junction.tick(at)
        local_events = []
        for mode, button_id, gesture, when in self._local_gestures:
            if "shutter" == mode:
                local_events.extend(
                    self.shutter.handle_button(button_id, gesture, when))
            else:
                local_events.extend(
                    self.dimmer.handle_button(button_id, gesture, when))
        self._local_gestures = []
        for event in local_events:
            source = getattr(event, "source", None)
            gesture = getattr(event, "gesture", None)
            identifier = (source, gesture) if source is not None \
                and gesture is not None else None
            sent = self.node._send(event.vscp_class, event.vscp_type,
                                   event.data, on_dropped=identifier)
            if False is sent and identifier is not None:
                self.junction.handle_tx_dropped(identifier[0],
                                               identifier[1], at)
        for event in junction_events:
            source = getattr(event, "source", None)
            gesture = getattr(event, "gesture", None)
            identifier = (source, gesture) if source is not None \
                and gesture is not None else None
            sent = self.node._send(event.vscp_class, event.vscp_type,
                                   event.data, on_dropped=identifier)
            if False is sent and identifier is not None:
                # Backpressure: the frame never left, so the LED must not
                # latch - re-arm the feedback blink (firmware CMD_TX_DROPPED).
                self.junction.handle_tx_dropped(identifier[0],
                                               identifier[1], at)
        self.node.tick_devices(at)
        for event in self.factory.tick(int(round(at * 1000.0))):
            self.node._send(event.vscp_class, event.vscp_type, event.data,
                            prio=event.priority)
        self._sync_factory_regs()
        self._poll_bus_off(at)
        if self.leds is not None and hasattr(self.leds, "tick"):
            self.leds.tick(at)

    def _poll_bus_off(self, now: float) -> None:
        """
        Polls the simulated CAN controller diagnostics (firmware task loop).

        Mirrors the BusOffMonitor block in task_vscp.cpp: TEC/REC mirrored
        into read-only registers 0x06/0x07, count into 0x08; ENTER latches
        LED_1 ERR_4 and sends class 508 type 37 with the internal error
        code; RECOVER clears the LED and reports the count; standalone
        mode (0x02 bit 6) mutes and resets the monitor.

        Args:
            now: Timestamp for the LED error phase.
        """
        node = self.node
        tec = int(getattr(node, "can_tec", 0)) & 0xFF
        rec = int(getattr(node, "can_rec", 0)) & 0xFF
        control = int(self.store.get((0, 0x02), 0) or 0)
        vscp_error_enabled = 0 != (control & (1 << 0))
        led_error_enabled = 0 != (control & (1 << 1))
        if self.standalone:
            if self.bus_off.was_bus_off:
                self.bus_off.reset()
                self._set_error_led(False, now)
        else:
            verdict = self.bus_off.poll(
                bool(getattr(node, "can_bus_off", False)), tec)
            if BusOffMonitor.ENTER == verdict:
                if led_error_enabled:
                    self._set_error_led(True, now)
                if vscp_error_enabled:
                    node._send(508, 37,
                               [0x00, self.junction.zone & 0xFF,
                                self.junction.subzone & 0xFF,
                                0xBA, 0xD0, 0x00, 0x06], prio=0)
            elif BusOffMonitor.RECOVER == verdict:
                self._set_error_led(False, now)
                if vscp_error_enabled:
                    node._send(508, 37,
                               [self.bus_off.count & 0xFF, 0xFF, 0xFF,
                                0x00, 0x00, 0x00, 0x00], prio=0)
        self._write_diag(0x06, tec)
        self._write_diag(0x07, rec)
        self._write_diag(0x08, self.bus_off.count)

    def _set_error_led(self, active: bool, now: float) -> None:
        """
        Latches/clears LED_1 ERR_4 (firmware LedManager::setError).

        Args:
            active: True on bus-off entry, False on recovery/standalone.
            now: Timestamp for the error pulse phase.
        """
        leds = getattr(self, "leds", None)
        if leds is not None and hasattr(leds, "set_error"):
            leds.set_error(0, 3, active, now)

    def _write_diag(self, addr: int, value: int) -> None:
        """
        Mirrors a live diagnostic byte into the read-only register.

        Args:
            addr: Page 0 register address (0x06-0x09).
            value: Byte value.
        """
        self._force_reg(0, addr, value)

    def stop(self) -> None:
        """Stops the bus (idempotent)."""
        self.node.stop()
