"""Register contract from the MDF (stage 1): defaults, ranges, access."""
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from hil.profiles.touch_switch import registers as PR  # noqa: E402
from hil.profiles.touch_switch import schema as RS  # noqa: E402


def test_schema_parsed_from_the_mdf():
    """The MDF yields a full register contract."""
    assert 200 < len(RS.SCHEMA), 'MDF parse looks incomplete'
    pages = {page for page, _ in RS.SCHEMA}
    assert {0, 1, 2} <= pages


def test_declared_defaults_and_ranges():
    """Defaults and min/max come from the MDF."""
    fb = RS.SCHEMA[(0, PR.REG['PAGE0_FEEDBACK_TIMEOUT'])]
    assert 100 == fb.default and 'rw' == fb.access
    deb = RS.SCHEMA[(0, PR.REG['PAGE0_DEBOUNCE_TIME'])]
    assert (5, 1, 255) == (deb.default, deb.min, deb.max)
    dead = RS.SCHEMA[(0, PR.REG['PAGE0_SHUTTER_DEAD_TIME'])]
    assert 0 < dead.min


def test_bit_definitions_come_through():
    # The snapshot keeps names/defaults/ranges; bit and valuelist detail
    # stays in the MDF (the source), see drift().
    """Names and defaults of bit registers are kept."""
    ctrl = RS.SCHEMA[(1, 0)]
    assert 'Btn 1: Control Flags' == ctrl.name
    assert 19 == ctrl.default


def test_in_range_and_out_of_range():
    """The declared default is inside min..max and the bounds reject outside values."""
    deb = RS.SCHEMA[(0, PR.REG['PAGE0_DEBOUNCE_TIME'])]
    assert deb.min <= 5 <= deb.max          # declared default is valid
    assert not (deb.min <= 0 <= deb.max)    # below min is rejected
    assert not (deb.min <= 256 <= deb.max)  # above max is rejected
