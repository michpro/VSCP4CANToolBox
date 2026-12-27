"""
HIL Scenario Runner Module.

Executes given/when/then scenarios from YAML files against a Node.
Stops on the first failed step unless `continue_on_failure: true`.

Scenario format:
    name: sanity ping
    given: []                        # preconditions (register_eq)
    when:
      - probe: {nickname: 1}         # ping a node
      - read: {register: FEEDBACK_TIMEOUT, expect: [100]}
      - write: {register: FEEDBACK_TIMEOUT, values: [200]}
      - send: {class: CLASS1.CONTROL, type: TURN_ON, data: [0, 0, 0]}
      - wait: {class: 20, type: LEVEL_CHANGED, timeout: 5.0, absent: false}
    then:
      - register_eq: {register: FEEDBACK_TIMEOUT, values: [200]}

@file scenario.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from hil.virtual.deps import require as require_dep

require_dep("yaml")

import yaml


class StepResult:
    """Outcome of a single scenario step."""

    def __init__(self, kind: str, ok: bool, detail: str = "",
                 elapsed: float = 0.0) -> None:
        """
        Initializes a step result.

        Args:
            kind: Step kind (e.g. 'read', 'write', 'wait').
            ok: True if the step passed, False otherwise.
            detail: Human-readable outcome description.
            elapsed: Step duration in seconds.
        """
        self.kind = kind
        self.ok = ok
        self.detail = detail
        self.elapsed = elapsed

    def as_dict(self) -> dict[str, Any]:
        """
        Returns a JSON/YAML-serializable form of the result.

        Returns:
            dict: Mapping with step, ok, detail, and elapsed_s keys.
        """
        return {"step": self.kind, "ok": self.ok, "detail": self.detail,
                "elapsed_s": round(self.elapsed, 3)}


class Scenario:
    """Runner bound to a Node. Stateless between runs except the node."""

    def __init__(self, node) -> None:
        """
        Initializes a runner for the given node.

        Args:
            node: A hil.core.node.Node instance to execute steps against.
        """
        self.node = node

    # ------------------------------------------------------------------
    # Loading
    # ------------------------------------------------------------------
    @staticmethod
    def load(path: str | Path) -> dict[str, Any]:
        """
        Reads a scenario file into a dict.

        Args:
            path: Path to the scenario YAML file.

        Returns:
            dict: Parsed scenario (name, given, when, then).

        Raises:
            ValueError: If the file does not contain a 'when' list.
        """
        with open(path, encoding="utf-8") as handle:
            data = yaml.safe_load(handle)
        if not isinstance(data, dict) or "when" not in data:
            raise ValueError(f"HIL: bad scenario {path}: need 'when' list")
        return data

    # ------------------------------------------------------------------
    # Running
    # ------------------------------------------------------------------
    def run(self, scenario: dict[str, Any]) -> list[StepResult]:
        """
        Executes given/when/then steps in order.

        Args:
            scenario: Parsed scenario (see Scenario.load).

        Returns:
            list: StepResult per executed step (stops on first failure
                unless the scenario sets continue_on_failure: true).
        """
        results: list[StepResult] = []
        cont = bool(scenario.get("continue_on_failure", False))
        for block in ("given", "when", "then"):
            for raw in scenario.get(block, []):
                result = self._step(raw)
                results.append(result)
                if not result.ok and not cont:
                    return results
        return results

    def _step(self, raw: dict[str, Any]) -> StepResult:
        """
        Executes a single raw step dict ({kind: args}).

        Args:
            raw: Single-key mapping of step kind to arguments.

        Returns:
            StepResult: Outcome of the step (exceptions become failures).
        """
        kind, arg = next(iter(raw.items()))
        started = time.monotonic()
        try:
            ok, detail = self._dispatch(kind, arg if isinstance(arg, dict) else {})
        except Exception as exc:  # noqa: BLE001 — step failure, not crash
            ok, detail = False, f"{type(exc).__name__}: {exc}"
        return StepResult(kind, ok, detail, time.monotonic() - started)

    # ------------------------------------------------------------------
    # Step implementations (generic VSCP Level I — no panel specifics)
    # ------------------------------------------------------------------
    def _dispatch(self, kind: str, arg: dict[str, Any]) -> tuple[bool, str]:
        """
        Executes one step by kind.

        Args:
            kind: Step kind (probe, read, write, send, wait,
                register_eq, sleep).
            arg: Step arguments (per kind, see module docstring).

        Returns:
            tuple: (ok, detail) pair describing the outcome.
        """
        if kind == "probe":
            found = self.node._s.probe(arg["nickname"])
            return found, f"nickname {arg['nickname']}: {'found' if found else 'absent'}"
        if kind == "read":
            values = self.node.read(arg["register"])
            if "expect" in arg:
                ok = values == list(arg["expect"])
                return ok, f"{arg['register']}={values} expect={arg['expect']}"
            return values is not None, f"{arg['register']}={values}"
        if kind == "write":
            ok = self.node.write(arg["register"], list(arg["values"]))
            return ok, f"{arg['register']}<-{arg['values']}"
        if kind == "send":
            self.node.send_control(arg["type"], list(arg.get("data", [])),
                                   arg.get("priority", "Normal"))
            return True, f"CONTROL {arg['type']} {arg.get('data', [])}"
        if kind == "wait":
            frame = self.node.wait_for_information(
                arg.get("type"), timeout=float(arg.get("timeout", 5.0)))
            if bool(arg.get("absent", False)):
                return frame is None, "absent as expected" if frame is None \
                    else f"unexpected frame {frame}"
            return frame is not None, f"got {frame}" if frame else "timeout"
        if kind == "register_eq":
            values = self.node.read(arg["register"])
            ok = values == list(arg["values"])
            return ok, f"{arg['register']}={values} expect={arg['values']}"
        if kind == "sleep":
            time.sleep(float(arg.get("seconds", 1.0)))
            return True, f"slept {arg.get('seconds', 1.0)}s"
        return False, f"unknown step {kind!r}"
