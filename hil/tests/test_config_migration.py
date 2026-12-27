"""Config structure version migration at boot (ConfigManager mirror)."""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from hil.products.touch_switch.hardware_map import TouchSwitch2BTNMap  # noqa: E402
from hil.virtual.junction import Junction  # noqa: E402
from hil.virtual.node import VirtualNode  # noqa: E402
from hil.products.touch_switch.panel_leds import PanelLeds  # noqa: E402
from hil.products.touch_switch.panel_node import PanelNode  # noqa: E402
from hil.virtual.store import Store  # noqa: E402
from hil.virtual.touch_button import TouchButton  # noqa: E402


def _boot(tmp_path, prepare=None):
    """Boots a panel from a store optionally prepared before boot."""
    from hil.profiles.touch_switch import schema as RS
    store = Store(tmp_path / "panel.json", device="test", schema=RS.SCHEMA)
    if prepare is not None:
        prepare(store)
    channel = f"migrate-{abs(hash(str(tmp_path))) % 1000000}"
    node = VirtualNode(interface="virtual", channel=channel,
                       nickname=0x10, store=store)
    panel = PanelNode(node=node, store=store,
                      hardware_map=TouchSwitch2BTNMap(),
                      buttons={0: TouchButton(0), 1: TouchButton(1)},
                      junction=Junction(), outputs={},
                      leds=PanelLeds(groups=2))
    panel.boot(announce=False, heartbeat_s=0)
    return node, store, panel


def test_fresh_boot_stamps_current_config_version(tmp_path):
    """Fresh EEPROM (EMPTY) is adopted as v1 without EEPROM_FAULT."""
    node, store, panel = _boot(tmp_path)
    try:
        assert 1 == store.read(0, 0x05)
        assert 0 == panel.alarms.get_active() & \
            panel.alarms.EEPROM_FAULT
    finally:
        node.stop()


def test_empty_or_older_version_stamps_and_keeps_settings(tmp_path):
    """Pre-versioning/older store keeps user settings and gets stamped v1."""
    def pre_older(store):
        store.force(0, 0x05, 0)                # older than v1
        store.write(0, 0x00, 7)                # zone
        store.write(0, 0x12, 9)                # debounce
    node, store, panel = _boot(tmp_path, pre_older)
    try:
        assert 1 == store.read(0, 0x05)
        assert 7 == store.read(0, 0x00)
        assert 9 == store.read(0, 0x12)
        assert 0 == panel.alarms.get_active() & \
            panel.alarms.EEPROM_FAULT
    finally:
        node.stop()


def test_empty_cell_adopts_v1_and_keeps_settings(tmp_path):
    """Missing version cell (EMPTY=0xFF) keeps settings, stamps v1."""
    def pre_empty(store):
        store.force(0, 0x05, 0xFF)
        store.write(0, 0x00, 8)
    node, store, panel = _boot(tmp_path, pre_empty)
    try:
        assert 1 == store.read(0, 0x05)
        assert 8 == store.read(0, 0x00)
        assert 0 == panel.alarms.get_active() & \
            panel.alarms.EEPROM_FAULT
    finally:
        node.stop()


def test_newer_version_restores_factory_defaults_and_flags_eeprom(
        tmp_path):
    """Newer stored version (downgrade/clone) resets defaults + alarm."""
    defaults = TouchSwitch2BTNMap().defaults()

    def pre_newer(store):
        store.force(0, 0x05, 2)                # future version
        store.write(0, 0x00, 9)                # non-default zone
        store.write(0, 0x12, 9)                # non-default debounce
    node, store, panel = _boot(tmp_path, pre_newer)
    try:
        assert 1 == store.read(0, 0x05)
        assert defaults[(0, 0x00)] == store.read(0, 0x00)
        assert defaults[(0, 0x12)] == store.read(0, 0x12)
        assert panel.alarms.EEPROM_FAULT == \
            panel.alarms.get_active() & panel.alarms.EEPROM_FAULT
    finally:
        node.stop()
