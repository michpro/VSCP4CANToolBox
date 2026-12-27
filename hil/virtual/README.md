# HIL virtual devices — dimmer, shutter, relay + dashboard

> TEST ONLY. Simulates the rest of the VSCP Level I bus with virtual
> devices on a real or virtual CAN channel.

## Why this exists

Virtual devices simulate the **rest of the bus** — actuators answering
panel commands. Without them you cannot test on a desk:

- feedback-type mismatch (panel sends ON, dimmer answers LEVEL_CHANGED),
- bus load (many nodes, INFORMATION storm),
- CI without hardware (virtual bus on the build server).

## Layer boundary

`hil/virtual` is product-agnostic: VSCP virtual node, device contracts,
generic devices (relay, dimmer, shutter, inputs, sensors, LED panel),
store, junction, alarm manager, bus-off monitor, hardware-map base and
generic dashboard/GUI helpers. It carries no CAN Touch Switch register
layout or panel behaviour. Product layers live in `hil/products/<product>/`
(e.g. `hil/products/touch_switch/`: `PanelNode`, `PanelLeds`, `PanelDimmer`,
`PanelShutter`, `PanelTemperature`, `PanelFactoryTest`, `TouchSwitch2BTNMap`,
`PanelGui`) and compose these generic blocks; product register/MDF
snapshots live in `hil/profiles/<product>/`.

`Dimmer` and `Shutter` are generic virtual **actuators** (VSCP endpoints)
and reusable bases for other actuator devices: instantiate them through
`builder.py`/`vactuator.py` or subclass them for a new actuator. Product
controllers such as `PanelDimmer`/`PanelShutter` are the **controller**
side of the bus (key gestures, feedback, local relays), so they share the
VSCP constants from `hil/virtual/dimmer.py`/`shutter.py` but do not
inherit the actuator `Device` classes.

Generic reusable building blocks for new twins:

- `hil/virtual/feedback.py` — semantic `FeedbackPort` (`confirm`,
  `activity`), `NullFeedback`, `CallbackFeedback`; no colors or palette.
- `hil/virtual/dimmer_controller.py` /
  `hil/virtual/shutter_controller.py` — generic button controllers
  (`DimmerController`, `ShutterController`) with injected store, feedback
  port and relay driver; products wrap them with their hardware map and
  LED adapter (e.g. thin `PanelDimmer`/`PanelShutter`).
- `hil/virtual/actuator_bank.py` — `ActuatorBank` composes mixed
  relay/dimmer/shutter channels on one node; `max_outputs` enforces the
  physical output budget (a shutter consumes 2 outputs); custom
  `selector` hook covers non-default CONTROL routing.
- `hil/virtual/module_node.py` — `ModuleNode` composes buttons + input
  controllers + an output bank/device + optional indicator and can mirror
  controller CONTROL events to local outputs.
- `hil/virtual/control_names.py` — shared CONTROL type id/name registry.

## Architecture

```
panel (hardware, USBBUS1) <--- CAN 100 kbit/s ---> vactuator (USBBUS2)
                                                        |
                              +-------------------------+-------------------------+
                              |                         |                         |
                           Dimmer                   Shutter                    Relay
                        (hil/virtual/dimmer.py) (hil/virtual/shutter.py)  (hil/virtual/relay.py)
```

- `hil/virtual/node.py` — VSCP slave (discovery, extended-page, CONTROL dispatch to devices by channel).
- `hil/virtual/device.py` — Device contract (handled_types, handle_control, tick, get_state, registers).
- `hil/virtual/dimmer.py` — generic virtual dimmer actuator: level 0-100, ramp, Leading/Trailing Edge; reusable base for dimmer actuators.
- `hil/virtual/shutter.py` — generic virtual shutter actuator: % position, course time, presets, STOP; reusable base for shutter actuators.
- `hil/virtual/relay.py` — ON/OFF/TIMED_PULSE with timer.
- `hil/virtual/digital_input.py` — binary sensor, edge ON/OFF events.
- `hil/virtual/analog_input.py` — measurement sensor, hysteresis + poll.
- `hil/virtual/onewire.py` — 1-Wire bus, DS18B20 convert + TEMPERATURE.
- `hil/virtual/led_panel.py` — display-only mirror of other devices.
- `hil/virtual/actuator_bank.py` — multi-channel output bank (mixed relay/dimmer/shutter).
- `hil/virtual/dimmer_controller.py` / `shutter_controller.py` — generic button input controllers (product-agnostic, semantic feedback).
- `hil/virtual/feedback.py` — semantic FeedbackPort (`confirm`/`activity`), no LED colors.
- `hil/virtual/module_node.py` — generic ModuleNode composition for new multi-channel twins.
- `hil/virtual/builder.py` — compose a node from YAML (including `type: actuator_bank` with `channels`). For a multi-channel module attach its outputs through `ActuatorBank`; directly attached single-channel devices keep one-device-per-type CONTROL dispatch.
- `hil/virtual/store.py` — JSON instead of EEPROM (load/save/snapshot/restore).
- `hil/virtual/registers.py` — 9-register map (page 0 global, page 1 live).
- `hil/virtual/dashboard.py` — CustomTkinter (like ToolBox) or text headless.
- `hil/vactuator.py` — ready actuator: dimmer + shutter + dashboard on USBBUS2.

## Quick start

```bash
# Terminal A (USBBUS2): virtual actuator
.venv\Scripts\python.exe hil/vactuator.py

# Terminal B (USBBUS1): drive from HIL CLI or VSCP Works
.venv\Scripts\python.exe hil/run.py hil/scenarios/00-sanity.yaml --panel 1
```

The virtual node claims 0x20 by default (`--node-id` or the YAML
`node.nickname` changes it). The dimmer answers LEVEL_CHANGED to
TURNON/TURNOFF/DIM_LAMPS; the shutter travels on SHUTTER_UP/DOWN/STOP/PRESET.

## Building a new digital twin (open architecture)

1. **Outputs** — use generic actuator channels (`Relay`, `Dimmer`,
   `Shutter` or a `Device` subclass). For a multi-output product compose
   them in `ActuatorBank(channels=[...], max_outputs=N)` or YAML:
   ```yaml
   devices:
     - type: actuator_bank
       channels:
         - {kind: dimmer, index: 0, zone: 1, subzone: 2}
         - {kind: shutter, index: 1, zone: 1, subzone: 2}
   ```
   Default routing matches `DIM_LAMPS` by zone/subzone and relay/shutter
   CONTROL by index + optional zone/subzone; override with `selector`.
2. **Inputs/controllers** — attach `TouchButton` inputs to generic
   `DimmerController`/`ShutterController`, configured with plain dicts
   from your product hardware map/profile. Inject `store`, semantic
   `FeedbackPort` (or `NullFeedback`) and `relay_driver` if needed.
   `ShutterController` supports a one-button gate sequence opt-in per
   button or at config root: `"sequence": "up-stop-down-stop"` (also
   `up_stop_down_stop` / `true`): idle `CLICK_SINGLE` alternates
   UP/DOWN, a click while moving stops (STOP) and does not flip the
   pending direction; `CLICK_DOUBLE` keeps its configured action.
   Default off preserves the panel firmware behavior (fixed per-button
   direction, click while moving stops).
3. **Feedback/LED** — implement `FeedbackPort` for your own LED component
   (`confirm(group, on)`, `activity(group, duration_s, kind, now)`) or use
   `CallbackFeedback`; colors/palettes stay in the product layer.
4. **Compose** — `ModuleNode(node, buttons=..., controllers=...,
   outputs=bank, indicator=own_led, local_outputs=bank)` wires polling,
   controller dispatch, bus transmission, local mirroring and indicator
   ticks. Product code owns register maps, persistence and feedback
   adapters; see `hil/products/touch_switch/` (thin panel wrappers) and
   `hil/tests/test_generic_controllers.py` (8-in/8-out examples). A complete
   worked twin is `hil/vpanel.py` + `hil/panels/touch_2btn.yaml`.
5. **New custom Device** — subclass `hil/virtual/device.py::Device` and
   implement `handled_types`, `handle_control(type_name, index, data)`,
   `tick(now)`, `get_state()` (and `follow()` subscriptions for bus events).
   Register it in a product or use `builder.py`.

## Virtual device registers (Map)

| Name | Page:Addr | Default | Meaning |
|---|---|---|---|
| DEVICE_TYPE | 0:0x00 | 0 | 1=dimmer, 2=shutter, 3=relay |
| EDGE_MODE | 0:0x01 | 1 | 0=leading (TRIAC), 1=trailing (MOSFET/LED) |
| RAMP_100MS | 0:0x02 | 15 | full 0-100 ramp in 100 ms units |
| COURSE_S | 0:0x03 | 20 | shutter full travel in seconds |
| PULSE_100MS | 0:0x04 | 10 | relay default pulse in 100 ms units |
| PRESET_1/2 | 0:0x05/0x06 | 0/100 | shutter presets (%) |
| CH_LEVEL | 1:0x00 | 0 | live: level / position / 0-1 |
| CH_TARGET | 1:0x01 | 0 | live: motion target |

Readable/writable from ToolBox (extended-page) like any VSCP device.
Store files: `hil/virtual/*.json` (git-ignored, see `hil/.gitignore`).

## Limitations (honest)

- Python timing (~50 ms tick) instead of real-time firmware scheduling. The
  target may run any RTOS or bare metal, so ramp and course times are
  approximate, not a timing reference.
- No motor/TRIAC physics — control logic only.
- One process = one node (driver singleton does not apply — node owns its bus).
- CustomTkinter dashboard needs a display; headless falls back to text mode.
