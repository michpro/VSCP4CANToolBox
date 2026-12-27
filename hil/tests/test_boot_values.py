"""Stage 1 gate: a fresh panel boots with the declared register defaults.

The store is built from the hardware map defaults (factory image), so
every register the MDF declares must read exactly its declared default.
Hardware-dependent registers (HW variant, auto-detected on the real panel)
are excluded, and registers the twin does not model are not compared.
No user state file is involved: the runtime JSONs are per-user and ignored.
"""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from hil.profiles.touch_switch import registers as PR  # noqa: E402
from hil.profiles.touch_switch import schema as RS  # noqa: E402
from hil.products.touch_switch.hardware_map import TouchSwitch2BTNMap  # noqa: E402
from hil.virtual.store import Store  # noqa: E402

#: Registers whose value is a property of the hardware instance, not config.
HARDWARE_DEPENDENT = {(0, PR.REG['PAGE0_HW_VARIANT'])}

#: Firmware-stamped at boot (the store defaults cannot know it): the twin
#: writes STRUCT_VERSION_CURRENT like ConfigManager does.
STAMPED_AT_BOOT = {(0, PR.REG['PAGE0_CONFIG_STRUCT_VERSION'])}


def _fresh_store(tmp_path):
    """Store seeded with the hardware map defaults (factory image)."""
    store = Store(tmp_path / 'fresh.json', device='test', schema=RS.SCHEMA)
    for (page, addr), value in TouchSwitch2BTNMap().defaults().items():
        store.write(page, addr, value)
    return store


def test_fresh_panel_matches_the_mdf_defaults(tmp_path):
    """Every modelled register of a fresh panel equals its MDF default."""
    store = _fresh_store(tmp_path)
    modelled = set(TouchSwitch2BTNMap().defaults())
    mismatches = []
    for (page, addr), spec in RS.SCHEMA.items():
        if (page, addr) in HARDWARE_DEPENDENT or (page, addr) in STAMPED_AT_BOOT \
                or (page, addr) not in modelled:
            continue
        actual = store.read(page, addr)
        if actual != spec.default:
            mismatches.append((page, hex(addr), spec.name, actual, spec.default))
    assert not mismatches, (
        f'{len(mismatches)} registers differ from the MDF defaults: '
        f'{mismatches[:8]}')


def test_fresh_panel_accepts_legal_writes(tmp_path):
    """Values legal by the MDF contract are accepted by the store."""
    store = _fresh_store(tmp_path)
    assert store.write(0, PR.REG['PAGE0_DEBOUNCE_TIME'], 5)
    assert store.write(0, PR.REG['PAGE0_DOUBLE_CLICK_TIME'], 40)
    assert store.write(0, PR.REG['PAGE0_FEEDBACK_TIMEOUT'], 100)
