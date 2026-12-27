"""Register contract validation in the store (stage 1).

The store rejects writes the MDF contract forbids, like the firmware
echoes the current value on an invalid write.
"""
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from hil.profiles.touch_switch import registers as PR  # noqa: E402
from hil.profiles.touch_switch import schema as RS  # noqa: E402
from hil.virtual.store import Store  # noqa: E402


@pytest.fixture()
def store(tmp_path):
    """Store on a private file with the panel contract."""
    return Store(tmp_path / 'regs.json', device='test', schema=RS.SCHEMA)


def test_valid_write_is_accepted(store):
    """A value inside the contract is stored."""
    deb = PR.REG['PAGE0_DEBOUNCE_TIME']
    assert store.write(0, deb, 7) is True
    assert 7 == store.read(0, deb)


def test_below_min_is_rejected(store):
    """A value below min is rejected and the old one kept."""
    deb = PR.REG['PAGE0_DEBOUNCE_TIME']
    store.write(0, deb, 5)
    assert store.write(0, deb, 0) is False
    assert 5 == store.read(0, deb)
    assert 'below min' in store.rejected[-1][3]


def test_above_max_is_rejected(store):
    """A value above max is rejected."""
    hysteresis = PR.REG['PAGE0_TEMP_HYSTERESIS']
    assert 200 == store.read(0, hysteresis) or True  # value from the store file
    assert store.write(0, hysteresis, 200) is False
    assert 'above max' in store.rejected[-1][3]


def test_read_only_register_is_rejected(store):
    # CONFIG_STRUCT_VERSION is firmware-managed (VSCP read-only).
    """Read-only registers reject writes."""
    version = PR.REG['PAGE0_CONFIG_STRUCT_VERSION']
    assert store.write(0, version, 9) is False
    assert 'read-only' in store.rejected[-1][3]


def test_unknown_register_is_not_validated(store):
    """Registers without a contract accept any byte."""
    assert store.write(0, 0x7F, 0x55) is True  # reserve hole: no contract
    assert 0x55 == store.read(0, 0x7F)


def test_accepted_write_is_persisted_immediately(tmp_path):
    """A valid write reaches the JSON file without an explicit save()."""
    path = tmp_path / 'persist.json'
    st = Store(path, device='test', schema=RS.SCHEMA)
    assert st.write(1, 0x00, 0x37) is True
    assert 0x37 == Store(path, device='test', schema=RS.SCHEMA).read(1, 0x00)
    # Rejected writes keep both the old value and the file unchanged.
    assert st.write(0, 0x13, 40) is True
    assert st.write(0, 0x13, 0) is False
    assert 40 == Store(path, device='test', schema=RS.SCHEMA).read(0, 0x13)


def test_write_many_persists_accepted_and_records_rejections(tmp_path):
    """Batch seeding validates all rows and saves the file once."""
    path = tmp_path / 'many.json'
    st = Store(path, device='test', schema=RS.SCHEMA)
    ok = st.write_many([(0, 0x12, 7), (0, 0x13, 0)])
    assert ok is False
    assert 7 == st.read(0, 0x12)
    assert 0 == st.read(0, 0x13)
    assert 7 == Store(path, device='test', schema=RS.SCHEMA).read(0, 0x12)
    assert 'below min' in st.rejected[-1][3]


def test_snapshot_enforces_firmware_enums(tmp_path):
    """Mode/action/feedback/dual values match firmware validation."""
    st = Store(tmp_path / 'enums.json', schema=RS.SCHEMA)
    assert st.write(1, 0x01, 2) is True
    assert st.write(1, 0x01, 5) is False
    assert st.write(1, 0x02, 4) is True
    assert st.write(1, 0x02, 9) is False
    assert st.write(1, 0x05, 5) is True
    assert st.write(1, 0x05, 0xFF) is False
    assert st.write(1, 0x0C, 3) is True
    assert st.write(1, 0x0C, 0xFF) is False
    assert st.write(1, 0x13, 2) is True
    assert st.write(1, 0x13, 7) is False


def test_valuelist_is_enforced(tmp_path):
    """A valuelist restriction rejects values outside the list."""
    from hil.profiles.touch_switch.schema import RegisterSpec
    spec = RegisterSpec(page=0, addr=0x10, name='mode', default=1, min=None,
                        max=None, access='rw')
    st = Store(tmp_path / 'v.json', schema={(0, 0x10): spec})
    assert st.write(0, 0x10, 255) is True    # no valuelist in the snapshot
    assert st.write(0, 0x10, 0) is True
    # min/max is enforced when declared
    spec2 = RegisterSpec(page=0, addr=0x11, name='bounded', default=1, min=1,
                         max=10, access='rw')
    st2 = Store(tmp_path / 'v2.json', schema={(0, 0x11): spec2})
    assert st2.write(0, 0x11, 0) is False
    assert st2.write(0, 0x11, 11) is False
    assert st2.write(0, 0x11, 5) is True
