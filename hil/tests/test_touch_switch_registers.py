"""Panel register symbols: self-contained snapshot + drift check (stage 1).

The twin must run without firmware files, so the values are embedded. The
firmware header stays authoritative; when a checkout is available the
drift test compares both.
"""
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from hil.profiles.touch_switch import registers as PR  # noqa: E402


def test_snapshot_has_all_symbols():
    """The snapshot carries the expected symbols."""
    assert 50 < len(PR.REG), 'snapshot looks empty'
    assert 0x00 == PR.REG['PAGE_GLOBAL']
    assert 0x01 == PR.REG['PAGE_BUTTON_1']
    assert 0x02 == PR.REG['PAGE_BUTTON_2']


def test_known_register_values():
    # Values quoted from system_registers.h; a change fails here.
    """Register values match system_registers.h."""
    assert 0x00 == PR.REG['PAGE0_ZONE']
    assert 0x01 == PR.REG['PAGE0_SUBZONE']
    assert 0x02 == PR.REG['PAGE0_GLOBAL_CONTROL']
    assert 0x12 == PR.REG['PAGE0_DEBOUNCE_TIME']
    assert 0x16 == PR.REG['PAGE0_FEEDBACK_TIMEOUT']
    assert 0x30 == PR.REG['PAGE0_COLOR_IDLE_OFF']
    assert 0x50 == PR.REG['PAGE0_SHUTTER_DEAD_TIME']
    assert 0x05 == PR.REG['BTN_EVT_CLICK_OFF']
    assert 0x0D == PR.REG['BTN_EVT_CLICK_ON']


def test_page_addr_helper():
    """page_addr returns (page, address) of a symbol."""
    assert (0x00, 0x16) == PR.page_addr('PAGE0_FEEDBACK_TIMEOUT')
    assert (0x01, 0x02) == (PR.REG['PAGE_BUTTON_1'], PR.REG['OUT_REG_MODE'])


def test_parse_header_reads_literals(tmp_path):
    """The header parser reads hex and decimal literals."""
    header = tmp_path / 'regs.h'
    header.write_text('constexpr uint8_t A {0x10};\nconstexpr uint16_t B {5};\n',
                      encoding='utf-8')
    assert {'A': 0x10, 'B': 5} == PR.parse_header(header)


def test_absent_checkout_reports_no_drift(tmp_path):
    """Without firmware files there is nothing to compare (no error)."""
    assert {"missing": [], "stale": [], "extra": []} == PR.drift(tmp_path)


@pytest.mark.parametrize('drift', [PR.drift()])
def test_snapshot_matches_the_firmware_header_when_present(drift):
    """No drift against the header (or none to compare)."""
    assert not drift['missing'], f'new header symbols: {drift["missing"]}'
    assert not drift['stale'], f'changed values: {drift["stale"]}'
    assert not drift['extra'], f'removed symbols: {drift["extra"]}'

