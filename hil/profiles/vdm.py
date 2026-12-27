"""
HIL seed data for Decision Matrix testing (node 0xDE, no HW).

Models a standard DM (2 rows on page 1, offset 0) + one NG rule at the
MDF-declared <dm-ng> page (NG_LOC -- must match hil/mdf/vdm.mdf):
- Row 0: enabled, class 20 (INFORMATION) any type, match zone,
  action TURN_ON (0x05) par 0x01. Plain row (no EXT).
- Row 1: enabled, class 30 (CONTROL) type 5 (TURNON), check oaddr,
  action 0xFF (EXTENSION) with extFlags MATCH_PAR_0|MATCH_PAR_3.
  EXT row 1: zone 1, sub-zone 2, par0 0x01, par3 0x05,
  action 0x06 par 0x02.
- NG (NG_LOC page): count 1, rule [WHEN CLASS EQUAL 20 -> action 0x05 par 0x01].

Register map (big-endian / MSB first):
    Page  Offset  Content
    ----  ------  -----------------------------------------------
    1     0x00    row 0 std (8 B)
    1     0x08    row 1 std (8 B, action 0xFF)
    1     0x10    row 1 EXT (8 B, exposed after the std block)
    NG    0x00    NG rule count (1)
    NG    0x01    NG rule [WHEN CLASS EQUAL 20 -> 0x05/0x01]

@file vdm_vars.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""

from __future__ import annotations

#: NG rule-set location. MUST match <dm-ng page size/> in hil/mdf/vdm.mdf:
#: the MDF is the single source of truth, this mirror exists only so the
#: launcher can seed the virtual registers on the same page the MDF declares.
NG_LOC = {'page': 2, 'size': 80}

# NG (page NG_LOC['page'] — MUST match <dm-ng page size/> in hil/mdf/vdm.mdf,
# which is the single source of truth): count 1 + rule [size=7][action=0x05]
# [par=0x01] [op=LAST|EQUAL=0x01][parId=CLASS=0x01][valueHi=0x00][valueLo=0x14=20]
NG_SEED: dict[tuple[int, int], int] = {
    (NG_LOC['page'], 0x00): 0x01, (NG_LOC['page'], 0x01): 0x07,
    (NG_LOC['page'], 0x02): 0x05, (NG_LOC['page'], 0x03): 0x01,
    (NG_LOC['page'], 0x04): 0x01, (NG_LOC['page'], 0x05): 0x01,
    (NG_LOC['page'], 0x06): 0x00, (NG_LOC['page'], 0x07): 0x14,
}

# (page, addr) -> byte. Written into the virtual store by the launcher.
SEED: dict[tuple[int, int], int] = {
    # Row 0 std: [oaddr=0x00][flags=ENABLE|MATCH_ZONE|CLASS_MASK_BIT8=0x92]
    # [classMask=0xFF][classFilter=0x14=20][typeMask=0x00][typeFilter=0x00]
    # [action=0x05][actionPar=0x01]. Full 9-bit mask (0x1FF) catches ONLY
    # class 20 (spec: "set all mask bits to one"); without the bit-8 flag
    # the row would also catch class 276 (0x114).
    (1, 0x00): 0x00, (1, 0x01): 0x92, (1, 0x02): 0xFF, (1, 0x03): 0x14,
    (1, 0x04): 0x00, (1, 0x05): 0x00, (1, 0x06): 0x05, (1, 0x07): 0x01,
    # Row 1 std: [oaddr=0x0A][flags=ENABLE|CHECK_OADDR|CLASS_MASK_BIT8=0xC2]
    # [classMask=0xFF][classFilter=0x1E=30][typeMask=0xFF][typeFilter=0x05]
    # [action=0xFF EXT][actionPar=extFlags 0x03 = MATCH_PAR_0|MATCH_PAR_3]
    # Full 9-bit mask catches ONLY class 30 (not 286).
    (1, 0x08): 0x0A, (1, 0x09): 0xC2, (1, 0x0A): 0xFF, (1, 0x0B): 0x1E,
    (1, 0x0C): 0xFF, (1, 0x0D): 0x05, (1, 0x0E): 0xFF, (1, 0x0F): 0x03,
    # Row 1 EXT (after the 2-row std block, same index): [zone=1][subZone=2]
    # [par0=0x01][par3=0x05][par4=0x00][par5=0x00][action=0x06][par=0x02]
    (1, 0x18): 0x01, (1, 0x19): 0x02, (1, 0x1A): 0x01, (1, 0x1B): 0x05,
    (1, 0x1C): 0x00, (1, 0x1D): 0x00, (1, 0x1E): 0x06, (1, 0x1F): 0x02,
    **NG_SEED,
}

MATRIX_INFO = {'rows': 2, 'offset': 0, 'page': 1}

#: Paged DM layout (vscp_dm.c paged feature): GET_MATRIX_INFO reports
#: page 0 / offset 0x7E (the 0x7E index + 0x7F value window). The window
#: exposes one flat byte stream: row 0 (8 B), row 1 (8 B) — the same
#: image as the plain page-1 seed, in row order (NOT sorted). EXT rows
#: are deliberately excluded: the paged read/write path never touches
#: the DM-extension PS area, so indices past rows*8 read back 0 on real
#: firmware (vscp_dm.c: outside DM range -> 0, out-of-range write -> NOP).
PAGED_MATRIX_INFO = {'rows': 2, 'offset': 0x7E, 'page': 0}

PAGED_FLAT = [int(SEED[(1, addr)]) for addr in range(0x00, 0x10)]

#: Seed subsets per --variant (keys into SEED by page).
VARIANT_PAGES = {
    'std': (1,),
    'ext': (1,),
    'ng': (NG_LOC['page'],),
    'all': (1, NG_LOC['page']),
}


def seed_for(variant: str) -> dict[tuple[int, int], int]:
    """
    Filters SEED to the pages of a launcher variant.

    Args:
        variant: One of 'std', 'ext', 'ng', 'all'.

    Returns:
        dict: (page, addr) -> byte subset (full SEED for unknown names).
    """
    pages = VARIANT_PAGES.get(variant, (1, NG_LOC['page']))
    return {key: value for key, value in SEED.items() if key[0] in pages}


def matrix_info_for(variant: str) -> dict:
    """
    GET_MATRIX_INFO answer for a launcher variant.

    Only 'std'/'ext'/'all' advertise standard rows; 'ng'-only answers
    rows == 0 (NG is discovered via the MDF section, not Type 34).

    Args:
        variant: One of 'std', 'ext', 'ng', 'all'.

    Returns:
        dict: {'rows', 'offset', 'page'} for GET_MATRIX_INFO.
    """
    if 'ng' == variant:
        return {'rows': 0, 'offset': 0, 'page': 1}
    return dict(MATRIX_INFO)

EXPECTED_STD = [
    {'oaddr': 0x00, 'flags': 0x92, 'class_mask': 0xFF, 'class_filter': 0x14,
     'type_mask': 0x00, 'type_filter': 0x00, 'action': 0x05, 'action_par': 0x01},
    {'oaddr': 0x0A, 'flags': 0xC2, 'class_mask': 0xFF, 'class_filter': 0x1E,
     'type_mask': 0xFF, 'type_filter': 0x05, 'action': 0xFF, 'action_par': 0x03},
]

EXPECTED_EXT = {'zone': 0x01, 'sub_zone': 0x02, 'par0': 0x01, 'par3': 0x05,
                'par4': 0x00, 'par5': 0x00, 'action': 0x06, 'action_par': 0x02}
