# HIL — headless VSCP driver (TEST ONLY, not for production)

Headless control of VSCP4CANToolBox: CAN session, VSCP Level I operations,
YAML scenario runner. The ToolBox side is documented in the main
[README](../README.md) (HIL section) and in
[ARCHITECTURE](../docs/ARCHITECTURE.md).

## Quick start (no hardware: runner tests only)

```bash
cd <toolbox-root>
.venv\Scripts\python.exe -m pytest hil/tests -q
```

## With hardware (panel + CAN adapter)

> Linux: `apt install libusb-1.0-0` (system backend for pyusb; the `libusb`
> PyPI package is Windows-only by marker). SocketCAN adapters work out of
> the box; gs_usb/CandleLight needs the `gs_usb` kernel module.

```bash
cd <toolbox-root>
.venv\Scripts\python.exe -c "
import hil
from hil.core.session import open
from hil.core.node import Node
from hil.core.scenario import Scenario
from hil.profiles.touch_switch import profile
s = open(interface='gs_usb', channel='...')
node = Node(s, nickname=1, profile=profile)
print(Scenario(node).run(Scenario.load('hil/scenarios/00-sanity.yaml')))
s.close()
"
```

## Setup

```bash
cd <toolbox-root>
.venv\Scripts\pip.exe install -r requirements.txt
.venv\Scripts\pip.exe install -r requirements-test.txt  # tests only
```

## Layout

- `hil/__init__.py` — bootstrap: libusb PATH + `gui.common` stub
- `hil/core/session.py` — CAN session, background asyncio, sync wrappers (A1)
- `hil/core/node.py` — VSCP Level I operations on one node (A2)
- `hil/core/scenario.py` — given/when/then runner from YAML (A3)
- `hil/virtual/` — product-agnostic VSCP simulation toolkit (VirtualNode, Device,
  Store, Junction, generic devices, HardwareMap base, FeedbackPort,
  DimmerController/ShutterController, ActuatorBank, ModuleNode)
- `hil/products/touch_switch/` — CAN Touch Switch product layer built on
  `hil/virtual/` (PanelNode, panel modes, hardware map, PanelGui)
- `hil/profiles/touch_switch/` — panel register map (A2)
- `hil/scenarios/` — YAML scenarios: `00-sanity.yaml` is the panel smoke gate,
  `vdimmer.yaml` and `vnode-demo.yaml` are minimal virtual-node examples
- `hil/panels/` — panel/node compositions (`touch_*.yaml`, `vremote_vars.yaml`); the
  `*.json` files next to them are runtime register state written by the launchers
  (ignored by git)
- `hil/mdf/` — MDF samples served by the launchers and used by the tests
- `hil/tests/` — runner tests without hardware (needs requirements-test.txt)

## Launchers

Each launcher has its own header with the full `Usage` and options; the
default software channel is `virtual`, `--channel` picks an adapter.

| Entry point | What it simulates / does |
|---|---|
| `hil/vpanel.py` | Virtual touch panel (buttons, relays, LEDs, simulated temperature, firmware-upload target); `--config hil/panels/touch_2btn.yaml`, optional Tk window |
| `hil/vdm.py` | Virtual node with a Decision Matrix (std/EXT/NG seed on 0xDE) |
| `hil/vactuator.py` | Virtual actuator: relay, dimmer, shutter (dashboard GUI) |
| `hil/vmeasurement.py` | Virtual measurement sensors (class 10 + class 65) |
| `hil/vbootloader.py` | Virtual VSCP bootloader slave (firmware upload target) |
| `hil/vremote_vars.py` | Virtual Remote Variables node |
| `hil/run.py` | Runs a YAML scenario against a node and prints PASS/FAIL (JUnit option) |
| `hil/sniff.py` | Passive listener: prints the frames seen on a channel |
| `hil/backup.py` / `hil/restore.py` | Read all registers into JSON / restore a backup on another panel |

Examples:

```bash
.venv\Scripts\python.exe hil/vpanel.py --config hil/panels/touch_2btn.yaml
.venv\Scripts\python.exe hil/run.py hil/scenarios/00-sanity.yaml --panel 1
```

`vpanel` is the worked example of a product twin; the main
[README](../README.md#example-can-touch-switch-virtual-panel-vpanel) walks
through its GUI, temperature simulation and firmware upload.

## Rules

- `hil/` imports `phy` and `vscp` like `gui/` does.
- Scenarios start with a register snapshot and end with restore.
- ±20% tolerance on time windows, 3× retry (the bus is not deterministic).
