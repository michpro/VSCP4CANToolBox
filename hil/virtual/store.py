"""
HIL persistent store — JSON file instead of EEPROM (TEST ONLY).

Per-device register file: load on start, save on change (dirty flag)
or on demand. Snapshots for scenarios (save/restore around runs).

Format: {"page:addr": value, ...} with a header (device, saved_at).

@file store.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""

from __future__ import annotations

import json
import time
from pathlib import Path


class Store:
    """JSON-backed register store with dirty tracking."""

    def __init__(self, path: str | Path, device: str = "virtual",
                 schema: dict | None = None) -> None:
        """
        Initializes the store (loads if the file exists).

        Args:
            path: JSON file path.
            device: Device label stored in the header.
            schema: Optional register contract ((page, addr) -> spec with
                min/max/valuelist). Writes outside the contract are
                rejected, like the firmware rejects invalid values.
        """
        self.path = Path(path)
        self.device = device
        self.schema = schema or {}
        self._regs: dict[str, int] = {}
        self.rejected: list[tuple[int, int, int, str]] = []
        self.dirty = False
        self.load()

    @staticmethod
    def _key(page: int, addr: int) -> str:
        """
        Maps (page, addr) to a JSON key.

        Args:
            page: Register page.
            addr: Register address.

        Returns:
            str: "page:addr" key.
        """
        return f"{page}:{addr}"

    def load(self) -> None:
        """Reads the file if present; empty store otherwise."""
        if self.path.is_file():
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                self._regs = {k: int(v) & 0xFF
                              for k, v in data.get("regs", {}).items()}
            except Exception:  # noqa: BLE001 — corrupt file = blank store
                self._regs = {}
        self.dirty = False

    def save(self) -> None:
        """Writes the file (header + regs). Clears the dirty flag."""
        payload = {"device": self.device, "saved_at": time.time(),
                   "regs": self._regs}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(payload, indent=1), encoding="utf-8")
        self.dirty = False

    def read(self, page: int, addr: int) -> int:
        """
        Reads a byte (0x00 default for unset).

        Args:
            page: Register page.
            addr: Register address.

        Returns:
            int: Stored byte value.
        """
        return self._regs.get(self._key(page, addr), 0x00)

    def get(self, key: tuple[int, int], default: int | None = 0x00) -> int | None:
        """
        Reads a byte by (page, addr) tuple (dict-style access).

        Lets HardwareMap/PanelNode treat the store like a plain dict:
        store.get((page, addr), default). Missing keys return default
        (None distinguishes "unprogrammed" from 0x00).

        Args:
            key: (page, addr) pair.
            default: Value for missing keys.

        Returns:
            Stored byte or default.
        """
        return self._regs.get(self._key(key[0], key[1]), default)

    def write(self, page: int, addr: int, value: int) -> bool:
        """
        Writes a byte and persists the store immediately.

        Accepted writes are saved to the JSON file at once like an EEPROM
        ``nvWrite`` from the firmware (the store file is the twin's EEPROM).
        A store built with a schema rejects values the contract forbids
        (outside min/max or not in the valuelist); the rejection is
        recorded in `rejected` and the register keeps its old value,
        like the firmware echoing the current value on invalid writes.

        Args:
            page: Register page.
            addr: Register address.
            value: Byte value.

        Returns:
            bool: True when written, False when rejected by the schema.
        """
        byte = value & 0xFF
        reason = self.validate(page, addr, byte)
        if reason is not None:
            self.rejected.append((page, addr, byte, reason))
            return False
        self._regs[self._key(page, addr)] = byte
        self.dirty = True
        self.save()
        return True

    def write_many(self, items) -> bool:
        """
        Writes multiple registers, then persists the file once.

        Each row is validated like write(); rejected rows are recorded in
        `rejected` and keep their old value. Used to seed boot defaults
        without one disk write per register.

        Args:
            items: Iterable of (page, addr, value) tuples.

        Returns:
            bool: True when every write was accepted.
        """
        all_ok = True
        changed = False
        for page, addr, value in items:
            byte = value & 0xFF
            reason = self.validate(page, addr, byte)
            if reason is not None:
                self.rejected.append((page, addr, byte, reason))
                all_ok = False
                continue
            self._regs[self._key(page, addr)] = byte
            changed = True
        if changed:
            self.dirty = True
            self.save()
        return all_ok

    def force(self, page: int, addr: int, value: int) -> None:
        """
        Sets a register bypassing the contract.

        Used for firmware-maintained read-only values (hardware variant,
        diagnostics counters, live temperature readout 0x1E/0x1F) that the
        firmware updates internally while rejecting external writes.

        Args:
            page: Register page.
            addr: Register address.
            value: Byte value.
        """
        self._regs[self._key(page, addr)] = value & 0xFF
        self.dirty = True

    def validate(self, page: int, addr: int, value: int) -> str | None:
        """
        Checks a value against the register contract.

        Args:
            page: Register page.
            addr: Register address.
            value: Byte value.

        Returns:
            str | None: None when valid, else the rejection reason.
        """
        spec = self.schema.get((page, addr))
        if spec is None:
            return None
        if 'w' not in str(getattr(spec, 'access', 'rw')).lower():
            # 'r' / 'ro' / '--': the firmware rejects the write.
            return 'read-only register'
        low, high = getattr(spec, 'min', None), getattr(spec, 'max', None)
        if low is not None and value < low:
            return f'below min {low}'
        if high is not None and value > high:
            return f'above max {high}'
        choices = getattr(spec, 'valuelist', ()) or ()
        allowed = [v for v, _ in choices if v is not None]
        if allowed and value not in allowed:
            return f'not in valuelist {allowed}'
        return None

    def snapshot(self) -> dict[str, int]:
        """
        Returns a copy of all registers (for scenario save/restore).

        Returns:
            dict: Copy of the register map.
        """
        return dict(self._regs)

    def restore(self, snap: dict[str, int]) -> None:
        """
        Replaces all registers from a snapshot (marks dirty).

        Args:
            snap: Snapshot from snapshot().
        """
        self._regs = dict(snap)
        self.dirty = True
