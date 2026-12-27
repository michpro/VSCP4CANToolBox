"""
HIL Runner Tests.

Unit tests for hil.core.scenario without CAN hardware (fake node/session).
Covers pass/fail paths, write-then-read roundtrip, absent-frame wait,
unknown steps, and stop-on-first-failure.

@file test_scenario.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import hil  # noqa: F401  (bootstrap)
from hil.core.scenario import Scenario


class _FakeSession:
    """Minimal session stub: only probe is needed by the runner."""

    def probe(self, nickname):
        """
        Pretends only nickname 1 exists.

        Args:
            nickname (int): Nickname to probe.

        Returns:
            bool: True for nickname 1, False otherwise.
        """
        return nickname == 1


class _FakeNode:
    """Minimal node stub: in-memory registers, no bus."""

    def __init__(self):
        """Initializes the stub with FEEDBACK_TIMEOUT=100."""
        self._s = _FakeSession()
        self._regs = {"FEEDBACK_TIMEOUT": [100]}

    def read(self, name):
        """
        Reads a stub register.

        Args:
            name (str): Register name.

        Returns:
            list: Byte list (empty for unknown names).
        """
        return list(self._regs.get(name, []))

    def write(self, name, values):
        """
        Writes a stub register.

        Args:
            name (str): Register name.
            values (list): Byte values to store.

        Returns:
            bool: Always True (stub never fails).
        """
        self._regs[name] = list(values)
        return True

    def send_control(self, type_name, data, priority="Normal"):
        """
        Records a sent CONTROL event (no bus).

        Args:
            type_name (str): VSCP CONTROL type name.
            data (list): Raw payload bytes.
            priority (str): VSCP priority name.
        """
        self._last_sent = (type_name, data)

    def wait_for_information(self, type_name=None, timeout=5.0):
        """
        Pretends no INFORMATION frame ever arrives.

        Args:
            type_name (str | None): Ignored by the stub.
            timeout (float): Ignored by the stub.

        Returns:
            None: Always (timeout path).
        """
        return None


def test_register_eq_pass():
    """Matching register_eq step passes with the expected value."""
    sc = Scenario(_FakeNode())
    results = sc.run({"when": [],
                      "then": [{"register_eq": {"register": "FEEDBACK_TIMEOUT",
                                                "values": [100]}}]})
    assert 1 == len(results)
    assert results[0].ok, results[0].detail


def test_register_eq_fail():
    """Mismatched register_eq step fails with a diff detail."""
    sc = Scenario(_FakeNode())
    results = sc.run({"when": [],
                      "then": [{"register_eq": {"register": "FEEDBACK_TIMEOUT",
                                                "values": [200]}}]})
    assert 1 == len(results)
    assert not results[0].ok


def test_write_then_read():
    """Write step followed by register_eq passes (roundtrip)."""
    sc = Scenario(_FakeNode())
    results = sc.run({"when": [{"write": {"register": "FEEDBACK_TIMEOUT",
                                          "values": [200]}}],
                      "then": [{"register_eq": {"register": "FEEDBACK_TIMEOUT",
                                                "values": [200]}}]})
    assert 2 == len(results)
    assert all(r.ok for r in results), [r.as_dict() for r in results]


def test_wait_absent_pass():
    """Wait with absent: true passes when no frame arrives."""
    sc = Scenario(_FakeNode())
    results = sc.run({"when": [{"wait": {"type": "LEVEL_CHANGED",
                                         "timeout": 0.1, "absent": True}}]})
    assert 1 == len(results)
    assert results[0].ok, results[0].detail


def test_unknown_step_fails():
    """Unknown step kind fails with a descriptive detail."""
    sc = Scenario(_FakeNode())
    results = sc.run({"when": [{"bogus": {}}]})
    assert 1 == len(results)
    assert not results[0].ok


def test_stops_on_first_failure():
    """Runner stops after the first failed step (no continue flag)."""
    sc = Scenario(_FakeNode())
    results = sc.run({"when": [{"bogus": {}},
                               {"sleep": {"seconds": 0.01}}]})
    assert 1 == len(results)
