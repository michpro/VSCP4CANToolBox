"""Launcher/composition tests for hil/vpanel.build_panel (no hardware)."""
from __future__ import annotations

import json
import sys
import uuid
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from hil import vpanel  # noqa: E402
from hil.profiles.touch_switch import schema as RS  # noqa: E402
from hil.virtual.store import Store  # noqa: E402


def _touch_2btn_spec() -> dict:
    return yaml.safe_load(
        (REPO / "hil" / "panels" / "touch_2btn.yaml").read_text(
            encoding="utf-8"))


def _build(tmp_path: Path, spec: dict):
    channel = f"vpanel-{uuid.uuid4().hex[:8]}"
    return vpanel.build_panel(
        spec, "virtual", channel, 100000, 0x10,
        str(tmp_path / "store.json"), 0.0)


def test_build_panel_preserves_persisted_registers(tmp_path):
    """YAML wiring seeds only missing registers; persisted values win."""
    store_path = tmp_path / "store.json"
    store = Store(store_path, device="test", schema=RS.SCHEMA)
    store.write(1, 0x00, 0x37)
    store.write(0, 0x15, 50)
    panel = _build(tmp_path, _touch_2btn_spec())
    try:
        assert 0x37 == panel.store.read(1, 0x00)
        assert 50 == panel.store.read(0, 0x15)
        assert False is panel._config_reload_pending
        persisted = json.loads(store_path.read_text(encoding="utf-8"))
        assert 0x37 == persisted["regs"]["1:0"]
        assert 50 == persisted["regs"]["0:21"]
    finally:
        panel.stop()


def test_touch_2btn_yaml_sets_fixed_gui_window():
    """Default composition pins exact panel window size without scrollbar."""
    spec = _touch_2btn_spec()
    assert {
        "width": 360, "height": 484,
        "resizable": False, "scrollable": False,
        "appearance": "system",
    } == spec["gui"]


def test_fresh_touch_2btn_yaml_wires_click_on_primary_and_feedback(tmp_path):
    """Demo wiring uses ON block primary action + its feedback, OFF alternate."""
    panel = _build(tmp_path, _touch_2btn_spec())
    try:
        assert 5 == panel.store.read(1, 0x0D)
        assert 6 == panel.store.read(1, 0x05)
        assert 3 == panel.store.read(1, 0x14)
        assert 0 == panel.store.read(1, 0x0C)
        comm = [r for r in panel.junction.rules
                if 0 == r.source and "comm" == r.target_kind][0]
        assert "5" == comm.action
        assert 6 == comm.param[6]
        assert 3 == comm.expected_fb_on
        led = [r for r in panel.junction.rules
               if 0 == r.source and "led" == r.target_kind
               and "CLICK_SINGLE" == r.event][0]
        assert 3 == led.feedback
        sent = []
        panel.node._send = lambda cls, typ, data, **kw: sent.append(
            (cls, typ, list(data))) or True
        panel.press(0, 100.0)
        panel.release(0, 100.05)
        panel.poll(100.1)
        panel.poll(100.6)
        panel.tick(100.6)
        assert (30, 5, [1, 255, 255]) in sent
        assert 0 in panel.junction.get_state()["waiting"]
    finally:
        panel.stop()


def test_vpanel_accepts_toolbox_firmware_upload(tmp_path):
    """vpanel boots with a virtual bootloader; ToolBox upload stores flash."""
    import vscp
    from hil.core.session import Session

    spec = _touch_2btn_spec()
    channel = f"vpanel-{uuid.uuid4().hex[:8]}"
    panel = vpanel.build_panel(spec, "virtual", channel, 100000, 0x10,
                               str(tmp_path / "store.json"), 0.0)
    session = Session().open(interface="virtual", channel=channel,
                             bitrate=100000)
    try:
        assert 2048 == panel.bootloader.block_size
        assert 54 == panel.bootloader.num_blocks
        lamp_actions: list[tuple[int, bool]] = []
        original_set_action = panel.leds.set_action

        def _record_action(group, active, gap_s=0.0):
            lamp_actions.append((group, bool(active)))
            return original_set_action(group, active, gap_s)

        panel.leds.set_action = _record_action
        image = [(i & 0xFF) for i in range(4096)]
        assert True is session._run(vscp.firmware_upload(0x10, image),
                                    timeout=120.0)
        assert bytes(image) == bytes(panel.bootloader.flash[:4096])
        assert True is panel.bootloader.activations[-1]
        # Bootloader activity lamp mirrors blEnableLamp -> LED_1 ACTION:
        # ON at ENTER, OFF at START_BLOCK, toggled per BLOCK_DATA chunk,
        # OFF at ACTIVATE/programming end.
        assert (0, True) == lamp_actions[0]
        assert (0, False) == lamp_actions[1]
        assert (0, True) == lamp_actions[2]
        assert (0, False) == lamp_actions[-1]
        assert False is panel.leds.get_state()["actions"][0]
    finally:
        session.close()
        panel.stop()


def test_build_panel_keeps_yaml_composition_rules_across_reload(tmp_path):
    """Composition junction rules survive boot sync and config reload."""
    spec = {
        "node": {},
        "hardware_map": "TouchSwitch2BTNMap",
        "inputs": [{"id": 0}],
        "outputs": [{"id": 0, "type": "relay", "zone": 1,
                     "subzone": 2, "index": 0}],
        "junction": {
            "feedback_timeout_s": 1.0,
            "max_rules": 40,
            "rules": [{"on": [0, "CLICK_SINGLE"],
                       "do": ["relay", 0, "TOGGLE"]}],
        },
    }
    panel = _build(tmp_path, spec)
    try:
        custom = [r for r in panel.junction.rules
                  if 0 == r.source and "relay" == r.target_kind]
        assert 1 == len(custom)
        custom[0].toggle_state = True
        panel.reload_configuration()
        custom = [r for r in panel.junction.rules
                  if 0 == r.source and "relay" == r.target_kind]
        assert 1 == len(custom)
        assert True is custom[0].toggle_state
        panel.press(0, 100.0)
        panel.release(0, 100.05)
        panel.poll(100.1)
        panel.poll(100.6)
        panel.tick(100.6)
        assert panel.outputs["relay"][0].closed
    finally:
        panel.stop()
