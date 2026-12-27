"""
Register configuration profile module.

Pure save/restore logic for device register configuration profiles. No GUI,
no transport: the Registers tab (`gui/tab_registers.py`) and tests consume
this module.

A profile is a versioned JSON document describing a sparse set of
application registers:

    {
      "format": "vscp-toolbox.register-config",
      "version": 1,
      "created": "2026-12-27T13:45:17Z",
      "tool": "0.96",
      "profile": "General panel",
      "device": {
        "name": "...", "model": "...", "manufacturer": "...",
        "mdf_version": "...", "register_map_sha256": "..."
      },
      "source": {"guid": "...", "nickname": 1, "mdf_url": "..."},
      "registers": [
        {"page": 0, "offset": "0x02", "value": "0x37", "name": "..."}
      ]
    }

Sparse semantics: a register present in `registers` is written; a register
absent from the file is left untouched on the device. Only application
registers declared in the target MDF as `std` with read-write access
(page >= 0, offset 0x00-0x7F) are eligible. Standard VSCP registers
(page -1 / offsets 0x80-0xFF) never belong to a profile.

Safety layers:
    L1 identity  name/model/manufacturer must match the target MDF
                 (hard block on mismatch).
    L2 map hash  register_map_sha256 mismatch is a warning, entries are
                 still validated.
    L3 entries   every entry must exist in the target MDF, be an eligible
                 std/rw register and have a value within width/min/max.
                 Invalid entries are flagged, never silently dropped.

@file reg_config.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable


FORMAT_NAME = 'vscp-toolbox.register-config'
FORMAT_VERSION = 1
MAX_USER_OFFSET = 0x7F
BYTE_MAX = 0xFF

_IDENTITY_FIELDS = ('name', 'model', 'manufacturer')
_HEADER_KEYS = ('format', 'version', 'created', 'tool', 'profile', 'device', 'source')


def _to_int(value: Any) -> int | None:
    """
    Converts an int or numeric string to int.

    Args:
        value: Int, hex string ('0x37'), decimal string ('55') or anything else.

    Returns:
        int | None: Parsed integer, or None when the value is not numeric.
    """
    result = None
    if isinstance(value, bool):
        pass
    elif isinstance(value, int):
        result = value
    elif isinstance(value, str):
        text = value.strip()
        if text:
            try:
                result = int(text, 0)
            except ValueError:
                try:
                    result = int(text, 10)
                except ValueError:
                    pass
    return result


def _canonical_scalar(value: Any) -> Any:
    """
    Normalizes an MDF hint (default/min/max) for the register map hash.

    Args:
        value: Raw MDF attribute value.

    Returns:
        Any: Int when numeric, string when not, None when absent.
    """
    result = None
    if value is not None:
        number = _to_int(value)
        result = number if number is not None else str(value)
    return result


def is_config_candidate(page: int, offset: int, reg_info: Any) -> bool:
    """
    Checks whether a register qualifies for a configuration profile.

    Only application registers on page >= 0, offset 0x00-0x7F, with MDF
    type 'std' and both read and write access are eligible.

    Args:
        page: Register page number (int).
        offset: Register offset within the page (int).
        reg_info: Register record from MdfParser.get_registers_info().

    Returns:
        bool: True when the register may be stored in a profile.
    """
    result = False
    if isinstance(reg_info, dict) and isinstance(page, int) and isinstance(offset, int):
        if 0 <= page and 0 <= offset <= MAX_USER_OFFSET:
            access = str(reg_info.get('access', '')).lower()
            reg_type = str(reg_info.get('type', 'std')).lower()
            if 'r' in access and 'w' in access and 'std' == reg_type:
                result = True
    return result


def config_candidates(registers_info: dict) -> list[tuple[int, int]]:
    """
    Lists all profile-eligible registers as sorted (page, offset) pairs.

    Args:
        registers_info: Register snapshot (page -> offset -> record).

    Returns:
        list[tuple[int, int]]: Sorted eligible (page, offset) pairs.
    """
    result = []
    if isinstance(registers_info, dict):
        pages = sorted(key for key in registers_info if isinstance(key, int) and 0 <= key)
        for page in pages:
            page_regs = registers_info.get(page, None)
            if isinstance(page_regs, dict):
                offsets = sorted(key for key in page_regs if isinstance(key, int))
                for offset in offsets:
                    if is_config_candidate(page, offset, page_regs[offset]):
                        result.append((page, offset))
    return result


def _target_register(registers_info: dict, page: Any, offset: Any) -> dict | None:
    """
    Returns the target register record for (page, offset), or None.

    Args:
        registers_info: Register snapshot (page -> offset -> record).
        page: Register page number.
        offset: Register offset within the page.

    Returns:
        dict | None: Register record or None when unavailable.
    """
    result = None
    if isinstance(registers_info, dict) and isinstance(page, int) and isinstance(offset, int):
        page_regs = registers_info.get(page, None)
        if isinstance(page_regs, dict):
            record = page_regs.get(offset, None)
            if isinstance(record, dict):
                result = record
    return result


def _hash_row(page: int, offset: int, reg_info: Any) -> list:
    """
    Builds the canonical hash row for one register.

    Names and descriptions are intentionally excluded so documentation-only
    MDF edits do not change the map fingerprint.

    Args:
        page: Register page number.
        offset: Register offset within the page.
        reg_info: Register record.

    Returns:
        list: Canonical hash row.
    """
    info = reg_info if isinstance(reg_info, dict) else {}
    width = _to_int(info.get('width'))
    span = _to_int(info.get('span'))
    result = [
        page,
        offset,
        str(info.get('access', '')).lower(),
        str(info.get('type', 'std')).lower(),
        8 if width is None else width,
        1 if span is None else span,
        _canonical_scalar(info.get('default')),
        _canonical_scalar(info.get('min')),
        _canonical_scalar(info.get('max')),
    ]
    return result


def register_map_sha256(registers_info: dict) -> str:
    """
    Computes a stable SHA-256 fingerprint of the target register map.

    Includes sorted rows (page, offset, access, type, width, span, default,
    min, max) for application registers (page >= 0, offset 0x00-0x7F).

    Args:
        registers_info: Register snapshot (page -> offset -> record).

    Returns:
        str: Lowercase hexadecimal SHA-256 digest.
    """
    rows = []
    if isinstance(registers_info, dict):
        pages = sorted(key for key in registers_info if isinstance(key, int) and 0 <= key)
        for page in pages:
            page_regs = registers_info.get(page, None)
            if isinstance(page_regs, dict):
                offsets = sorted(
                    key for key in page_regs
                    if isinstance(key, int) and 0 <= key <= MAX_USER_OFFSET)
                for offset in offsets:
                    rows.append(_hash_row(page, offset, page_regs[offset]))
    raw = json.dumps(rows, separators=(',', ':'), ensure_ascii=True).encode('utf-8')
    result = hashlib.sha256(raw).hexdigest()
    return result


def device_identity(module_info: dict, manufacturer: Any, registers_info: dict) -> dict:
    """
    Builds the device identity block stored in a profile.

    Args:
        module_info: Module info from MdfParser.get_module_info().
        manufacturer: Manufacturer info from MdfParser.get_module_manufacturer().
        registers_info: Register snapshot (page -> offset -> record).

    Returns:
        dict: name, model, manufacturer, mdf_version and register_map_sha256.
    """
    info = module_info if isinstance(module_info, dict) else {}
    maker = ''
    if isinstance(manufacturer, dict):
        maker = manufacturer.get('name', '')
    elif manufacturer is not None:
        maker = manufacturer
    result = {
        'name': str(info.get('name', '') or '').strip(),
        'model': str(info.get('model', '') or '').strip(),
        'manufacturer': str(maker or '').strip(),
        'mdf_version': str(info.get('version', '') or '').strip(),
        'register_map_sha256': register_map_sha256(registers_info),
    }
    return result


def compare_identity(file_device: dict, current_device: dict) -> tuple[bool, str]:
    """
    Compares the hard identity fields (name, model, manufacturer).

    Args:
        file_device: Device block from the profile file.
        current_device: Device identity computed from the target MDF.

    Returns:
        tuple[bool, str]: (True, '') when all hard identity fields match;
        otherwise (False, reason) describing the first mismatch.
    """
    ok = True
    reason = ''
    if not isinstance(file_device, dict):
        ok = False
        reason = 'missing device identity block'
    elif not isinstance(current_device, dict):
        ok = False
        reason = 'missing target device identity'
    else:
        for field in _IDENTITY_FIELDS:
            expected = str(file_device.get(field, '') or '').strip()
            actual = str(current_device.get(field, '') or '').strip()
            if not expected:
                ok = False
                reason = f'profile is missing device {field}'
                break
            if expected != actual:
                ok = False
                reason = f'device {field} mismatch: profile {expected!r}, target {actual!r}'
                break
    return ok, reason


def identity_warnings(file_device: dict, current_device: dict) -> list[str]:
    """
    Returns non-blocking identity warnings (MDF version, map fingerprint).

    Args:
        file_device: Device block from the profile file.
        current_device: Device identity computed from the target MDF.

    Returns:
        list[str]: Human-readable warnings; empty when identical.
    """
    result = []
    if isinstance(file_device, dict) and isinstance(current_device, dict):
        file_version = str(file_device.get('mdf_version', '') or '').strip()
        curr_version = str(current_device.get('mdf_version', '') or '').strip()
        if file_version != curr_version:
            result.append(
                f'MDF version differs: file {file_version or "(none)"} '
                f'vs target {curr_version or "(none)"}')
        file_hash = str(file_device.get('register_map_sha256', '') or '').strip().lower()
        curr_hash = str(current_device.get('register_map_sha256', '') or '').strip().lower()
        if file_hash != curr_hash:
            if not file_hash:
                result.append('profile has no register map fingerprint')
            else:
                result.append(
                    f'register map fingerprint differs '
                    f'(file {file_hash[:12]}... vs target {curr_hash[:12]}...)')
    return result


def _effective_limits(reg_info: dict) -> tuple[int, int]:
    """
    Returns effective (min, max) byte limits from MDF width/min/max hints.

    Args:
        reg_info: Target register record.

    Returns:
        tuple[int, int]: Inclusive lower and upper limits (0..255 by default).
    """
    low = 0
    high = BYTE_MAX
    width = _to_int(reg_info.get('width'))
    if width is not None and 0 <= width < 8:
        high = min(high, (1 << width) - 1)
    min_raw = _to_int(reg_info.get('min'))
    if min_raw is not None and 0 <= min_raw <= BYTE_MAX:
        low = max(low, min_raw)
    max_raw = _to_int(reg_info.get('max'))
    if max_raw is not None and 0 <= max_raw <= BYTE_MAX:
        high = min(high, max_raw)
    return low, high


def _target_problem(page: int, offset: int, value: int, target: dict) -> str:
    """
    Checks an entry value against its target MDF register record.

    Args:
        page: Register page number.
        offset: Register offset within the page.
        value: Parsed entry value (int).
        target: Target register record from the snapshot.

    Returns:
        str: Empty string when valid, otherwise the problem description.
    """
    result = ''
    access = str(target.get('access', '')).lower()
    reg_type = str(target.get('type', 'std')).lower()
    if 'std' != reg_type:
        result = f'register type {reg_type!r} is not supported'
    elif 'r' not in access or 'w' not in access:
        display = access or '--'
        if 'w' not in access:
            result = f'target register is read-only (access {display!r})'
        else:
            result = f'target register is write-only (access {display!r})'
    elif 0 > value or BYTE_MAX < value:
        result = f'value {value} is outside byte range 0x00..0xFF'
    else:
        low, high = _effective_limits(target)
        if value < low:
            result = f'value 0x{value:02X} is below minimum 0x{low:02X}'
        elif value > high:
            result = f'value 0x{value:02X} is above maximum 0x{high:02X}'
    return result


def _entry_problem(page: int | None, offset: int | None, value: int | None,
                   registers_info: dict) -> str:
    """
    Validates one parsed profile entry against the target register snapshot.

    Args:
        page: Parsed page number or None.
        offset: Parsed offset or None.
        value: Parsed value or None.
        registers_info: Target register snapshot.

    Returns:
        str: Empty string when valid, otherwise the problem description.
    """
    result = ''
    if page is None:
        result = 'missing or invalid page'
    elif offset is None:
        result = 'missing or invalid offset'
    elif value is None:
        result = 'missing or invalid value'
    elif 0 > page:
        result = f'register page {page} is outside application pages'
    elif 0 > offset or MAX_USER_OFFSET < offset:
        result = f'register offset {offset:#04x} is outside 0x00..0x7F'
    else:
        target = _target_register(registers_info, page, offset)
        if target is None:
            result = (f'register page {page} offset 0x{offset:02X} '
                      f'is not present in target MDF')
        else:
            result = _target_problem(page, offset, value, target)
    return result


def _entry_record(raw: Any, registers_info: dict) -> dict:
    """
    Builds one validation plan entry from a raw JSON register record.

    Args:
        raw: Raw item from the profile 'registers' list.
        registers_info: Target register snapshot.

    Returns:
        dict: Normalized entry with validity flag and problem description.
    """
    entry = {
        'page': None,
        'offset': None,
        'value': None,
        'name': '',
        'valid': False,
        'problem': '',
        'current_name': '',
        'current_value': None,
        'same': False,
    }
    if not isinstance(raw, dict):
        entry['problem'] = 'register entry is not an object'
    else:
        page = _to_int(raw.get('page'))
        offset = _to_int(raw.get('offset'))
        value = _to_int(raw.get('value'))
        name = raw.get('name', '')
        entry['page'] = page
        entry['offset'] = offset
        entry['value'] = value
        entry['name'] = str(name) if name is not None else ''
        problem = _entry_problem(page, offset, value, registers_info)
        entry['problem'] = problem
        entry['valid'] = '' == problem
        target = _target_register(registers_info, page, offset)
        if target is not None:
            entry['current_name'] = str(target.get('name', ''))
            entry['current_value'] = _to_int(target.get('value'))
        entry['same'] = bool(
            entry['valid'] and value is not None
            and entry['current_value'] == value)
    return entry


def _duplicate_keys(entries: list[dict]) -> list[str]:
    """
    Finds duplicate (page, offset) keys among parsed entries.

    Args:
        entries: Normalized entry records.

    Returns:
        list[str]: Formatted duplicate keys, in first-seen order.
    """
    seen = set()
    result = []
    for entry in entries:
        page = entry.get('page')
        offset = entry.get('offset')
        if page is None or offset is None:
            continue
        key = (page, offset)
        if key in seen:
            label = f'page {page} offset 0x{offset:02X}'
            if label not in result:
                result.append(label)
        else:
            seen.add(key)
    return result


def _skipped_entries(entries: list[dict], registers_info: dict) -> list[dict]:
    """
    Lists eligible target registers absent from the profile entries.

    Args:
        entries: Normalized entry records.
        registers_info: Target register snapshot.

    Returns:
        list[dict]: Skipped register records (page, offset, name, value).
    """
    present = set()
    for entry in entries:
        page = entry.get('page')
        offset = entry.get('offset')
        if page is not None and offset is not None:
            present.add((page, offset))
    result = []
    for page, offset in config_candidates(registers_info):
        if (page, offset) not in present:
            target = _target_register(registers_info, page, offset) or {}
            result.append({
                'page': page,
                'offset': offset,
                'name': str(target.get('name', '')),
                'value': _to_int(target.get('value')),
            })
    return result


def build_profile(module_info: dict, manufacturer: Any, registers_info: dict,
                  selected: Iterable[tuple[int, int]] | None = None,
                  profile: str = '', tool: str = '',
                  source: dict | None = None,
                  created: str | None = None) -> dict:
    """
    Builds a register configuration profile dictionary.

    Args:
        module_info: Module info from MdfParser.get_module_info().
        manufacturer: Manufacturer info from MdfParser.get_module_manufacturer().
        registers_info: Register snapshot (page -> offset -> record).
        selected: (page, offset) pairs to include; None selects all candidates.
        profile: Optional human-readable profile label.
        tool: ToolBox version written to the file.
        source: Optional informational source block (guid/nickname/mdf_url).
        created: Optional ISO timestamp; defaults to the current UTC time.

    Returns:
        dict: Profile document ready for dumps_profile()/save_file().

    Raises:
        ValueError: A selected candidate has no valid byte value in the snapshot.
    """
    if selected is None:
        pairs = config_candidates(registers_info)
    else:
        pairs = sorted({(int(page), int(offset)) for page, offset in selected})
    registers = []
    for page, offset in pairs:
        target = _target_register(registers_info, page, offset)
        if target is None or not is_config_candidate(page, offset, target):
            continue
        value = _to_int(target.get('value'))
        if value is None or 0 > value or BYTE_MAX < value:
            raise ValueError(
                f'register page {page} offset 0x{offset:02X} has no valid byte value')
        registers.append({
            'page': page,
            'offset': f'0x{offset:02X}',
            'value': f'0x{value:02X}',
            'name': str(target.get('name', '') or ''),
        })
    if created is None:
        stamp = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
        created_text = stamp.replace('+00:00', 'Z')
    else:
        created_text = str(created)
    src = source if isinstance(source, dict) else {}
    source_block = {
        'guid': str(src.get('guid', '') or ''),
        'nickname': src.get('nickname'),
        'mdf_url': str(src.get('mdf_url', '') or ''),
    }
    result = {
        'format': FORMAT_NAME,
        'version': FORMAT_VERSION,
        'created': created_text,
        'tool': str(tool or ''),
        'profile': str(profile or ''),
        'device': device_identity(module_info, manufacturer, registers_info),
        'source': source_block,
        'registers': registers,
    }
    return result


def dumps_profile(profile: dict) -> str:
    """
    Serializes a profile to canonical JSON with one register per line.

    Args:
        profile: Profile document (see build_profile).

    Returns:
        str: UTF-8 JSON text ending with a newline.
    """
    source = profile if isinstance(profile, dict) else {}
    header = {}
    for key in _HEADER_KEYS:
        if key in source:
            header[key] = source[key]
    for key, value in source.items():
        if 'registers' != key and key not in header:
            header[key] = value
    header_text = json.dumps(header, indent=2, ensure_ascii=False)
    if '{}' == header_text:
        body = ['{']
    else:
        body = header_text.splitlines()[:-1]
        body[-1] = body[-1] + ','
    registers = source.get('registers', [])
    if isinstance(registers, list) and registers:
        body.append('  "registers": [')
        entry_lines = []
        for entry in registers:
            entry_lines.append('    ' + json.dumps(entry, ensure_ascii=False,
                                                   separators=(', ', ': ')))
        body.append(',\n'.join(entry_lines))
        body.append('  ]')
    else:
        body.append('  "registers": []')
    body.append('}')
    result = '\n'.join(body) + '\n'
    return result


def save_file(path: str | Path, profile: dict) -> None:
    """
    Writes a profile to disk as canonical JSON.

    Args:
        path: Output file path.
        profile: Profile document (see build_profile).
    """
    Path(path).write_text(dumps_profile(profile), encoding='utf-8')


def load_file(path: str | Path) -> dict:
    """
    Reads a profile JSON file.

    Args:
        path: Input file path.

    Returns:
        dict: Parsed profile document.

    Raises:
        ValueError: File cannot be read, contains invalid JSON or is not a
            JSON object.
    """
    try:
        data = json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError) as exc:
        raise ValueError(f'cannot read register configuration file: {exc}') from exc
    if not isinstance(data, dict):
        raise ValueError('register configuration file must contain a JSON object')
    return data


def validate_profile(data: Any, registers_info: dict, module_info: dict,
                     manufacturer: Any = None) -> dict:
    """
    Validates a parsed profile against the target device MDF.

    Args:
        data: Parsed JSON document (see load_file).
        registers_info: Target register snapshot (page -> offset -> record).
        module_info: Target module info from MdfParser.get_module_info().
        manufacturer: Target manufacturer info from
            MdfParser.get_module_manufacturer().

    Returns:
        dict: Validation plan:
            blocked (bool): True when the whole file must not be applied
                (schema error, identity mismatch, duplicate entries).
            block_reason (str): Human-readable reason when blocked ('' if not).
            warnings (list[str]): Non-blocking identity/map warnings.
            profile (str): Profile label from the file.
            device (dict): Device block from the file.
            current_device (dict): Identity computed from the target MDF.
            source (dict): Informational source block from the file.
            entries (list[dict]): Every register entry with validity flags,
                target name/current value and a problem description.
            skipped (list[dict]): Eligible target registers absent from the
                file (left untouched; sparse semantics).
    """
    current_device = device_identity(module_info, manufacturer, registers_info)
    plan = {
        'blocked': False,
        'block_reason': '',
        'warnings': [],
        'profile': '',
        'device': {},
        'current_device': current_device,
        'source': {},
        'entries': [],
        'skipped': [],
    }
    if not isinstance(data, dict):
        plan['blocked'] = True
        plan['block_reason'] = 'profile is not a JSON object'
    else:
        plan['profile'] = str(data.get('profile', '') or '')
        file_device = data.get('device', None)
        plan['device'] = dict(file_device) if isinstance(file_device, dict) else {}
        file_source = data.get('source', None)
        plan['source'] = dict(file_source) if isinstance(file_source, dict) else {}
        fmt = data.get('format', None)
        version = _to_int(data.get('version', None))
        registers = data.get('registers', None)
        if FORMAT_NAME != fmt:
            plan['blocked'] = True
            plan['block_reason'] = f'unsupported profile format: {fmt!r}'
        elif FORMAT_VERSION != version:
            plan['blocked'] = True
            if version is None:
                plan['block_reason'] = 'missing or invalid profile version'
            else:
                plan['block_reason'] = f'unsupported profile version: {version}'
        elif not isinstance(registers, list):
            plan['blocked'] = True
            plan['block_reason'] = 'registers must be a list'
        elif not isinstance(file_device, dict):
            plan['blocked'] = True
            plan['block_reason'] = 'missing device identity block'
        else:
            plan['warnings'].extend(identity_warnings(file_device, current_device))
            identity_ok, identity_reason = compare_identity(file_device, current_device)
            entries = [_entry_record(raw, registers_info) for raw in registers]
            entries.sort(key=lambda item: (
                item['page'] is None, item['page'] if item['page'] is not None else 0,
                item['offset'] is None, item['offset'] if item['offset'] is not None else 0))
            plan['entries'] = entries
            plan['skipped'] = _skipped_entries(entries, registers_info)
            if not identity_ok:
                plan['blocked'] = True
                plan['block_reason'] = identity_reason
            else:
                duplicates = _duplicate_keys(entries)
                if duplicates:
                    plan['blocked'] = True
                    plan['block_reason'] = ('duplicate register entries: '
                                            + ', '.join(duplicates))
    return plan
