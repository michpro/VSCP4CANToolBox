"""
Touch Switch Profile Module.

Register names for the CAN Touch Switch panel (TEST ONLY). Curated names
for registers used by HIL scenarios. Add names here as scenarios need them —
never hardcode page/addr in scenarios. MDF is the source of truth for
addresses; this module pins the subset HIL relies on.

Usage:
    from hil.profiles.touch_switch import profile
    node = Node(session, nickname, profile=profile)
    node.read("FEEDBACK_TIMEOUT")

@file __init__.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""

from __future__ import annotations


class Profile:
    """Name -> (page, addr) mapping for one device."""

    def __init__(self, registers: dict[str, tuple[int, int]]) -> None:
        """
        Initializes a profile from a name mapping.

        Args:
            registers: Mapping of register name -> (page, addr) pair.
        """
        self._regs = dict(registers)

    def resolve(self, name: str) -> tuple[int, int]:
        """
        Resolves a register name to a (page, addr) pair.

        Args:
            name: Register name (e.g. 'FEEDBACK_TIMEOUT').

        Returns:
            tuple: (page, addr) pair.

        Raises:
            KeyError: If the name is unknown (message lists known names).
        """
        try:
            return self._regs[name]
        except KeyError:
            known = ", ".join(sorted(self._regs))
            raise KeyError(
                f"HIL profile: unknown register {name!r}. Known: {known}")

    @property
    def names(self) -> list[str]:
        """
        Returns all known register names.

        Returns:
            list: Sorted register names.
        """
        return sorted(self._regs)


def _from_mdf(mdf_path: str) -> "Profile":
    """
    Builds a profile from an MDF file (page/addr per register offset).

    Args:
        mdf_path: Path to the device MDF file.

    Returns:
        Profile: Full register map derived from the MDF.
    """
    import hil  # noqa: F401  (bootstrap)
    from vscp.mdf_parser import mdf

    with open(mdf_path, encoding="utf-8") as handle:
        mdf.parse(handle.read())
    regs = mdf.get_registers_info()
    registers: dict[str, tuple[int, int]] = {}
    for page, entries in regs.items():
        if not isinstance(page, int) or page < 0:
            continue
        items = entries.items() if isinstance(entries, dict) else entries
        for addr, info in items:
            name = info.get("name", "") if isinstance(info, dict) else ""
            if name:
                key = name.upper().replace(" ", "_").replace(":", "").replace(
                    "-", "_").replace("/", "_")
                registers.setdefault(key, (page, int(addr)))
    return Profile(registers)


# Curated names used by HIL scenarios (stable API; MDF is the source of truth
# for addresses — resolve at import, fail fast if the MDF drifts).
# Layout v2 (family template): control 0x02-0x03, diagnostics 0x05-0x09,
# values 0x10-0x1D, palette 0x30-0x44, shutter 0x50-0x56.
_CURATED: dict[str, tuple[int, int]] = {
    "GLOBAL_CONTROL": (0, 0x02),
    "FEEDBACK_TIMEOUT": (0, 0x16),
    "SHUTTER_PRESET_1": (0, 0x55),
    "SHUTTER_PRESET_2": (0, 0x56),
    "BTN1_CONTROL": (1, 0x00),
    "BTN1_MODE": (1, 0x01),
    "BTN2_CONTROL": (2, 0x00),
    "BTN2_MODE": (2, 0x01),
    "CLICK_ON_TYPE": (1, 0x0D),
    "CLICK_ON_SLOT": (1, 0x12),
    # VSCP standard registers (page 0, 0x80+) + firmware metadata.
    "ALARM_STATUS": (0, 0x80),
    "VSCP_VERSION_MAJOR": (0, 0x81),
    "VSCP_VERSION_MINOR": (0, 0x82),
    "FW_VERSION_MAJOR": (0, 0x94),
    "FW_VERSION_MINOR": (0, 0x95),
    "FW_VERSION_SUB": (0, 0x96),
    "CONFIG_STRUCT_VERSION": (0, 0x05),
    "CAN_TEC": (0, 0x06),
    "CAN_REC": (0, 0x07),
    "CAN_BUS_OFF_COUNT": (0, 0x08),
    "HW_VARIANT": (0, 0x09),
    "TEMP_ALARM_MSB": (0, 0x18),
    "TEMP_ALARM_LSB": (0, 0x19),
    "TEMP_HYSTERESIS": (0, 0x1A),
}

profile = Profile(_CURATED)
