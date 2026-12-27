r"""
HIL launcher: generic virtual panel (TEST ONLY).

Builds a PanelNode from a YAML composition (button count, outputs,
junction rules, hardware register map) and serves it on a real CAN
channel. The ToolBox sees it like hardware: scan, Configure Node
(register read/write re-syncs the panel live), DM/remote-vars tabs.

Transport options mirror the other HIL launchers (DM/boot/remote-vars):
--interface/--channel/--bitrate pick the adapter, --node-id the
nickname, --store the JSON register file (per-panel configs survive
restarts; copy the file for a second panel variant).

Composition file (YAML):
    node: {nickname: 0x10, mdf_url: "vscp.local/mdf/touch_2btn.mdf"}
    hardware_map: touch_switch_2btn.TouchSwitch2BTNMap
    inputs: [{id: 0}, {id: 1}]
    outputs:
      - {id: 0, type: relay, zone: 1, subzone: 2, index: 0}
      - {id: 1, type: relay, zone: 1, subzone: 2, index: 1}
    junction: {max_rules: null, feedback_timeout_s: 1.0}
    gui: {width: 420, height: 520, resizable: false, scrollable: false, appearance: system}

CLI transport flags override the YAML node section (like the other
launchers): --node-id/--channel/--interface/--bitrate win when given.
--config selects the composition; --store the register file.
--no-gui runs headless (CI/system tests); with a display the panel
shows clickable buttons (press/release), LED/relay states, Day/Night
buttons, the LED palette legend and a simulated temperature entry
(Temp [°C/°F] + Set; follows the panel TEMP_UNIT bit). Firmware upload
from the ToolBox is handled by an attached BootloaderDevice (RAM flash,
2 KiB x 54 blocks) and signals activity on LED 1 (ACTION colour) like
the real panel's blEnableLamp -> LedManager::setAction(LED_1, ...).

Usage (run from the toolbox root):
    .venv\Scripts\python.exe hil/vpanel.py --config hil/panels/touch_2btn.yaml
    .venv\Scripts\python.exe hil/vpanel.py --config hil/panels/touch_2btn.yaml
        --channel PCAN_USBBUS2 --node-id 0x10 --store hil/panels/salon.json --no-gui

@file vpanel.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""

from __future__ import annotations

import argparse
import importlib
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import hil  # noqa: F401  (bootstrap)
from hil.virtual.deps import require as require_dep

require_dep("yaml", "can")
from hil.virtual.hardware_map import HardwareMap
from hil.products.touch_switch.hardware_map import TouchSwitch2BTNMap
from hil.virtual.junction import Junction, Rule
from hil.products.touch_switch.panel_leds import PanelLeds
from hil.virtual.node import VirtualNode
from hil.products.touch_switch.panel_node import PanelNode
from hil.virtual.relay import Relay
from hil.virtual.shutter import Shutter
from hil.virtual.dimmer import Dimmer
from hil.virtual.store import Store
from hil.virtual.touch_button import TouchButton
from hil.virtual.vbootloader import BootloaderDevice
from hil.profiles.touch_switch.schema import SCHEMA as PANEL_SCHEMA

import yaml

MDF_NAME = "touch_2btn.mdf"
DEFAULT_CONFIG = "hil/panels/touch_2btn.yaml"
DEFAULT_NODE_ID = 0x10
BITRATE = 100000

_OUTPUT_TYPES = {
    "relay": Relay,
    "shutter": Shutter,
    "dimmer": Dimmer,
}

_CONTROL_NAMES = {
    5: "TURNON", 6: "TURNOFF", 8: "STOP", 20: "DIM_LAMPS", 26: "SYNC",
    30: "TIMED_PULSE_ON", 31: "TIMED_PULSE_OFF",
    34: "SHUTTER_UP", 35: "SHUTTER_DOWN",
    38: "SHUTTER_MIDDLE", 39: "SHUTTER_PRESET",
}


def _parse_node_id(text: str) -> int:
    """
    Parse a node id in decimal or 0x-prefixed hex.

    Args:
        text: User input (e.g. "16" or "0x10").

    Returns:
        int: Nickname 1..254.

    Raises:
        argparse.ArgumentTypeError: When out of range or malformed.
    """
    try:
        value = int(text, 0)
    except (ValueError, TypeError):
        raise argparse.ArgumentTypeError(
            f"invalid node id {text!r} (use 1..254 or 0x01..0xFE)")
    if not 1 <= value <= 254:
        raise argparse.ArgumentTypeError(
            f"node id {value} out of range 1..254")
    return value


def _load_hardware_map(dotted: str) -> HardwareMap:
    """
    Imports a HardwareMap by dotted path (module.Class).

    Args:
        dotted: Dotted path (default: TouchSwitch2BTNMap).

    Returns:
        HardwareMap: Instantiated map.

    Raises:
        ValueError: On missing module/class or wrong base.
    """
    module_name, _, class_name = dotted.rpartition(".")
    if not module_name:
        builtin = {"TouchSwitch2BTNMap": TouchSwitch2BTNMap}
        if dotted in builtin:
            return builtin[dotted]()
        raise ValueError(f"HIL vpanel: unknown hardware map {dotted!r}")
    module = importlib.import_module(module_name)
    cls = getattr(module, class_name, None)
    if cls is None or not issubclass(cls, HardwareMap):
        raise ValueError(f"HIL vpanel: {dotted!r} is not a HardwareMap")
    return cls()


def _publish_mdf() -> Path:
    """Copies the HIL MDF into the ToolBox served mdf/ directory."""
    import shutil

    src = Path(__file__).resolve().parent / "mdf" / MDF_NAME
    dst = Path(__file__).resolve().parents[1] / "mdf" / MDF_NAME
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)
    return dst


def build_panel(spec: dict, interface: str, channel: str,
                bitrate: int, nickname: int, store_path: str,
                heartbeat_s: float) -> PanelNode:
    """
    Composes a PanelNode from a YAML spec dict.

    Node section gives defaults; explicit CLI args win (passed in).
    Buttons/outputs/junction come from the spec; outputs attach to the
    junction by (type, id); LEDs mirror relays by default.

    Args:
        spec: Parsed composition YAML.
        interface: python-can interface name.
        channel: Interface channel.
        bitrate: CAN bus bitrate in bit/s.
        nickname: VSCP nickname to claim.
        store_path: JSON register file.
        heartbeat_s: Heartbeat period (0 disables).

    Returns:
        PanelNode: Booted panel (bus started).
    """
    node_spec = spec.get("node", {})
    mdf_url = str(node_spec.get("mdf_url", f"vscp.local/mdf/{MDF_NAME}"))
    served = _publish_mdf()
    print(f"HIL 0x{nickname:02X}: MDF published to {served}")
    node = VirtualNode(interface=interface, channel=channel,
                       bitrate=bitrate, nickname=nickname,
                       mdf_url=mdf_url)
    node.set_type_names(_CONTROL_NAMES)
    store = Store(store_path, device=f"panel-0x{nickname:02X}",
                  schema=PANEL_SCHEMA)
    # The node and the panel must share one store: a register write over the
    # bus has to reach the same objects the twin reads (otherwise the file
    # changes but the panel keeps a stale in-memory copy).
    node._persistent = store  # pylint: disable=protected-access
    hardware_map = _load_hardware_map(
        str(spec.get("hardware_map", "TouchSwitch2BTNMap")))
    # Optional test wiring on top of the factory image (the MDF defaults):
    # registers: {button_pages: [...], values: {"page:addr": byte, ...}}.
    # Seeds only missing registers before the hardware map syncs, so OUT_MODE
    # and event blocks in the YAML drive the same rules as on hardware and
    # persisted ToolBox/GUI edits are never overwritten on restart.
    register_cfg = spec.get("registers") or {}
    pending_wiring: list[tuple[int, int, int]] = []
    for key, value in (register_cfg.get("values") or {}).items():
        page, addr = (int(part, 0) for part in str(key).split(":"))
        # Optional test wiring only seeds missing registers; persisted values
        # written via ToolBox/GUI always win over the composition YAML.
        if store.get((page, addr), None) is not None:
            continue
        byte = value if isinstance(value, int) else int(value, 0)
        if hasattr(store, "write_many"):
            pending_wiring.append((page, addr, byte))
        else:
            store.write(page, addr, byte)
    if pending_wiring:
        store.write_many(pending_wiring)
    buttons: dict[int, TouchButton] = {}
    for entry in spec.get("inputs", [{"id": 0}, {"id": 1}]):
        btn_id = int(entry.get("id", 0))
        timings = entry.get("timings", {})
        buttons[btn_id] = TouchButton(
            button_id=btn_id,
            debounce_ms=int(timings.get("debounce_ms", 50)),
            double_click_ms=int(timings.get("double_click_ms", 400)),
            long_click_ms=int(timings.get("long_click_ms", 800)),
            repeat_ms=int(timings.get("repeat_ms", 0)))
    junction_spec = spec.get("junction", {})
    junction = Junction(
        feedback_timeout_s=float(junction_spec.get("feedback_timeout_s",
                                                   1.0)),
        max_rules=junction_spec.get("max_rules", None))
    outputs: dict[str, dict[int, object]] = {}
    palette_events = getattr(hardware_map, "PALETTE_EVENTS", 7)
    leds = PanelLeds(groups=max(1, len(buttons)), events=palette_events)
    for entry in spec.get("outputs", []):
        out_id = int(entry.get("id", 0))
        kind = str(entry.get("type", "relay"))
        cls = _OUTPUT_TYPES.get(kind)
        if cls is None:
            raise ValueError(f"HIL vpanel: unknown output type {kind!r}")
        kwargs = {k: v for k, v in entry.items()
                  if k not in ("id", "type")}
        device = cls(**kwargs)
        outputs.setdefault(kind, {})[out_id] = device
        junction.attach(kind, out_id, device)
        node.add_device(device, channel=out_id)
    for btn_id in buttons:
        junction.attach("led", btn_id, leds)
    # Junction must see bus frames (INFORMATION feedback confirms the
    # LEDs): register it as a node device with no CONTROL dispatch.
    junction.handled_types = frozenset()
    node.add_device(junction, channel=0xFF)
    for entry in junction_spec.get("rules", []):
        junction.add_rule(Rule(
            source=int(entry.get("on", [0, "CLICK_SINGLE"])[0]),
            event=str(entry.get("on", [0, "CLICK_SINGLE"])[1]),
            target_kind=str(entry.get("do", ["relay", 0, "TOGGLE"])[0]),
            target_id=int(entry.get("do", ["relay", 0, "TOGGLE"])[1]),
            action=str(entry.get("do", ["relay", 0, "TOGGLE"])[2]),
            param=int(entry.get("param", 0)),
            feedback=int(entry.get("feedback", 0)),
            origin="composition"))
    bootloader = BootloaderDevice(
        block_size=getattr(hardware_map, "BOOTLOADER_BLOCK_SIZE", 2048),
        num_blocks=getattr(hardware_map, "BOOTLOADER_BLOCKS", 54),
        guid=list(node.guid))
    panel = PanelNode(node=node, store=store, hardware_map=hardware_map,
                      buttons=buttons, junction=junction, outputs=outputs,
                      leds=leds, bootloader=bootloader)
    panel.boot(announce=True, heartbeat_s=heartbeat_s)
    return panel


def main(argv: list[str] | None = None) -> int:
    """Parses args, builds the panel, runs GUI or headless loop.

    Args:
        argv: Command-line arguments (None = sys.argv[1:]).

    Returns:
        int: Process exit code.
    """
    parser = argparse.ArgumentParser(description="HIL generic virtual panel")
    parser.add_argument("--config", default=DEFAULT_CONFIG,
                        help="Panel composition YAML (default: %(default)s)")
    parser.add_argument("--node-id", type=_parse_node_id,
                        default=None,
                        help="VSCP nickname 1..254 (overrides YAML)")
    parser.add_argument("--channel", default=None,
                        help="python-can channel (overrides YAML)")
    parser.add_argument("--interface", default=None,
                        help="python-can interface: pcan, gs_usb, slcan, "
                             "socketcan, ... (overrides YAML)")
    parser.add_argument("--bitrate", type=int, default=None,
                        help="CAN bitrate (default: YAML or 100000)")
    parser.add_argument("--store", default=None,
                        help="JSON register file (default: from YAML)")
    parser.add_argument("--heartbeat", type=float, default=30.0,
                        help="NODE_HEARTBEAT period in seconds, 0 disables "
                             "(default: 30)")
    parser.add_argument("--no-gui", action="store_true",
                        help="Headless loop (CI/system tests)")
    args = parser.parse_args(argv)

    # Config/store resolve against the ToolBox root (parents[1] of this
    # file), not the CWD: `hil/vpanel.py` runs from anywhere, and both
    # venvs agree on one layout (hil/panels/... under the root).
    toolbox_root = Path(__file__).resolve().parents[1]
    config_path = Path(args.config)
    if not config_path.is_file():
        config_path = toolbox_root / args.config
    try:
        spec = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001 — bad file, exit 2
        print(f"HIL vpanel: cannot load {args.config}: {exc}")
        return 2
    node_spec = spec.get("node", {})
    nickname = args.node_id if args.node_id is not None \
        else _parse_node_id(str(node_spec.get("nickname", DEFAULT_NODE_ID)))
    channel = args.channel if args.channel is not None \
        else str(node_spec.get("channel", "PCAN_USBBUS2"))
    interface = args.interface if args.interface is not None \
        else str(node_spec.get("interface", "pcan"))
    bitrate = args.bitrate if args.bitrate is not None \
        else int(node_spec.get("bitrate", BITRATE))
    store_path = args.store if args.store is not None \
        else str(spec.get("store", f"hil/panels/panel-0x{nickname:02X}.json"))
    store_file = Path(store_path)
    if not store_file.is_absolute():
        store_file = toolbox_root / store_file
    store_path = str(store_file)

    try:
        panel = build_panel(spec, interface, channel, bitrate, nickname,
                            store_path, args.heartbeat)
    except ValueError as exc:
        print(f"HIL vpanel: {exc}")
        return 2
    except Exception as exc:  # noqa: BLE001 — no adapter, exit 2
        print(f"HIL 0x{nickname:02X}: cannot open "
              f"{interface}/{channel}: {exc}")
        return 2

    print(f"HIL 0x{nickname:02X}: virtual panel on {interface}/{channel} "
          f"{bitrate} bit/s, {len(panel.buttons)} buttons, "
          f"{sum(len(devs) for devs in panel.outputs.values())} outputs, "
          f"store {store_path}")
    print(f"HIL 0x{nickname:02X}: Ctrl+C to stop.")
    if args.no_gui:
        try:
            while True:
                panel.poll()
                panel.tick()
                time.sleep(0.01)
        except KeyboardInterrupt:
            pass
        finally:
            panel.stop()
        print(f"HIL 0x{nickname:02X}: stopped.")
        return 0

    try:
        from hil.products.touch_switch.panel_gui import PanelGui
    except ImportError as exc:
        print(f"HIL vpanel: GUI unavailable:\n{exc}")
        panel.stop()
        return 2
    gui = PanelGui(panel, gui_config=spec.get("gui"))
    gui.mainloop()
    panel.stop()
    print(f"HIL 0x{nickname:02X}: stopped.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
