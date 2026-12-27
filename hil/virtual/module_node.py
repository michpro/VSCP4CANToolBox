"""
HIL generic module node composition (TEST ONLY).

Register-agnostic counterpart of product nodes such as PanelNode: wires
a VirtualNode with buttons, input controllers, an output bank/device and
an optional indicator component. Product twins add their own hardware
map / register profile and feedback adapter on top of this composition.

Example (8 inputs, mixed outputs, own LED component)::

    node = VirtualNode(interface="virtual", channel="module-test",
                       bitrate=100000, nickname=0x30)
    outputs = ActuatorBank(channels=[...])
    controllers = [ShutterController(store=store, feedback=my_led),
                   DimmerController(store=store, feedback=my_led)]
    module = ModuleNode(node, buttons=buttons, controllers=controllers,
                        outputs=outputs, indicator=my_led)
    module.boot(announce=False, heartbeat_s=0)

@file module_node.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterable

from hil.virtual.control_names import CONTROL_NAMES
from hil.virtual.device import Device, Event
from hil.virtual.dimmer import CONTROL_CLASS
from hil.virtual.node import VirtualNode
from hil.virtual.touch_button import TouchButton


class ModuleNode:
    """
    Generic multi-channel module twin (buttons + controllers + outputs).

    Input gestures are polled from TouchButton instances and dispatched
    to the first controller whose handles() accepts the input id. The
    controller's handle_button() events are sent on the node's bus.
    Controllers and output devices are attached to the VirtualNode so
    their subscriptions, ticks and bus reports work like any Device.
    """

    def __init__(
        self,
        node: VirtualNode,
        buttons: dict[int, TouchButton] | None = None,
        controllers: Iterable[Device] = (),
        outputs: Device | Iterable[Device] | None = None,
        indicator: object | None = None,
        on_gesture: Callable[[int, str, float], object] | None = None,
        local_outputs: Device | None = None,
    ) -> None:
        """
        Creates a generic module composition.

        Args:
            node: Transport node (not started yet).
            buttons: Input id -> TouchButton gesture source.
            controllers: Input controllers (e.g. DimmerController,
                ShutterController) with handles()/handle_button().
            outputs: Optional ActuatorBank or iterable of output Devices
                attached to the node.
            indicator: Optional local indicator/LED component; when it
                exposes tick(now) it is advanced by tick().
            on_gesture: Optional callback(button_id, gesture, now) for
                product-specific routing; returned event lists are sent
                after the controller events.
            local_outputs: Optional local output device/bank that also
                receives CONTROL events returned by controllers (local
                input-to-output wiring); bus transmission still happens.
        """
        self.node = node
        self.buttons: dict[int, TouchButton] = dict(buttons or {})
        self.controllers: list[Device] = []
        self._outputs: list[Device] = []
        self.indicator = indicator
        self.on_gesture = on_gesture
        self.local_outputs = local_outputs
        self._local_events: list[Event] = []
        self._last_now: float | None = None
        for controller in controllers:
            self.add_controller(controller)
        if outputs is not None:
            if isinstance(outputs, Device):
                self.attach_output(outputs)
            else:
                for device in outputs:
                    self.attach_output(device)

    def attach_device(self, device: Device, channel: int = 0xFF) -> "ModuleNode":
        """
        Attaches a Device to the underlying VirtualNode once.

        Args:
            device: Device to attach.
            channel: Channel binding passed to node.add_device().

        Returns:
            ModuleNode: Self, for chaining.
        """
        devices = getattr(self.node, "_devices", [])
        if device not in devices:
            self.node.add_device(device, channel=channel)
        return self

    def add_controller(self, controller: Device) -> "ModuleNode":
        """
        Registers and attaches one input controller.

        Args:
            controller: Input controller Device.

        Returns:
            ModuleNode: Self, for chaining.
        """
        if controller not in self.controllers:
            self.controllers.append(controller)
        return self.attach_device(controller, channel=0xFF)

    def attach_output(self, device: Device) -> "ModuleNode":
        """
        Registers and attaches one output device/bank.

        Args:
            device: Output Device or ActuatorBank.

        Returns:
            ModuleNode: Self, for chaining.
        """
        if device not in self._outputs:
            self._outputs.append(device)
        return self.attach_device(device, channel=0)

    def boot(self, announce: bool = True,
             heartbeat_s: float = 30.0) -> "ModuleNode":
        """
        Starts the underlying bus node.

        Args:
            announce: Emit NEW_NODE_ONLINE on start.
            heartbeat_s: Heartbeat period (0 disables).

        Returns:
            ModuleNode: Self, for chaining.
        """
        self.node.start(announce=announce, heartbeat_s=heartbeat_s)
        return self

    def stop(self) -> None:
        """Stops the underlying bus node (idempotent)."""
        self.node.stop()

    def press(self, button_id: int, now: float | None = None) -> None:
        """
        Presses one input button.

        Args:
            button_id: Input id.
            now: Timestamp (default: monotonic now).
        """
        button = self.buttons.get(button_id)
        if button is not None:
            button.press(now)

    def release(self, button_id: int, now: float | None = None) -> None:
        """
        Releases one input button.

        Args:
            button_id: Input id.
            now: Timestamp (default: monotonic now).
        """
        button = self.buttons.get(button_id)
        if button is not None:
            button.release(now)

    def poll(self, now: float | None = None) -> None:
        """
        Polls button gestures and feeds them to input controllers.

        Args:
            now: Timestamp (default: monotonic now).
        """
        at = time.monotonic() if now is None else now
        self._last_now = at
        for button_id, button in self.buttons.items():
            for _, gesture in button.poll(at):
                for controller in self.controllers:
                    handles = getattr(controller, "handles", None)
                    if not callable(handles) or not handles(button_id):
                        continue
                    handler = getattr(controller, "handle_button", None)
                    if callable(handler):
                        events = handler(button_id, gesture, at)
                        if events:
                            self._local_events.extend(events)
                    break
                if self.on_gesture is not None:
                    extra = self.on_gesture(button_id, gesture, at)
                    if extra:
                        self._local_events.extend(extra)

    def tick(self, now: float | None = None) -> None:
        """
        Sends controller events, ticks devices and advances the indicator.

        Args:
            now: Timestamp (default: monotonic now).
        """
        at = time.monotonic() if now is None else now
        self._last_now = at
        local, self._local_events = self._local_events, []
        for event in local:
            for mirrored in self._mirror_local(event):
                self.node._send(mirrored.vscp_class, mirrored.vscp_type,
                                mirrored.data,
                                prio=getattr(mirrored, "priority", 3))
            self.node._send(event.vscp_class, event.vscp_type, event.data,
                            prio=getattr(event, "priority", 3))
        self.node.tick_devices(at)
        tick = getattr(self.indicator, "tick", None)
        if callable(tick):
            tick(at)

    def _mirror_local(self, event: Event) -> list[Event]:
        """
        Mirrors one controller CONTROL event to the local output device.

        Args:
            event: Event returned by a controller.

        Returns:
            list: Immediate events returned by the local output device.
        """
        if self.local_outputs is None or CONTROL_CLASS != event.vscp_class:
            return []
        type_name = CONTROL_NAMES.get(event.vscp_type)
        if type_name is None:
            return []
        data = list(event.data)
        index = data[0] if data else 0
        return list(self.local_outputs.handle_control(type_name, index, data))

    def get_state(self) -> dict:
        """
        Returns the renderable module state snapshot.

        Returns:
            dict: {buttons, controllers, outputs, indicator}.
        """
        indicator_state = None
        get_state = getattr(self.indicator, "get_state", None)
        if callable(get_state):
            indicator_state = get_state()
        return {
            "buttons": {
                button_id: button.get_state()
                for button_id, button in self.buttons.items()
                if hasattr(button, "get_state")
            },
            "controllers": [
                controller.get_state() for controller in self.controllers
            ],
            "outputs": [output.get_state() for output in self._outputs],
            "indicator": indicator_state,
        }
