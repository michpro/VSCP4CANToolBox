r"""
HIL CLI runner — runs YAML scenarios against a VSCP node (TEST ONLY).

Usage:
    .venv\Scripts\python.exe hil/run.py hil/scenarios/00-sanity.yaml
        --panel 1 --interface pcan --channel PCAN_USBBUS1
    .venv\Scripts\python.exe hil/run.py hil/scenarios/00-sanity.yaml
        --panel 1 --junit /tmp/hil.xml

Exit code: 0 = all steps passed, 1 = any failure, 2 = harness error.
JUnit XML: <testsuite> with one <testcase> per step (for CI).

@file run.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""

import argparse
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import hil  # noqa: F401  (bootstrap)
from hil.core.session import open as open_session
from hil.core.node import Node
from hil.core.scenario import Scenario
from hil.profiles.touch_switch import profile as touch_switch_profile

PROFILES = {"touch_switch": touch_switch_profile}


def _junit(suite_name: str, results: list, elapsed: float) -> str:
    """
    Builds a JUnit XML report from step results.

    Args:
        suite_name: Scenario name for the testsuite.
        results: StepResult list from Scenario.run.
        elapsed: Total run time in seconds.

    Returns:
        str: JUnit XML string.
    """
    failures = sum(1 for r in results if not r.ok)
    suite = ET.Element("testsuite", name=suite_name,
                       tests=str(len(results)), failures=str(failures),
                       time=f"{elapsed:.3f}")
    for res in results:
        case = ET.SubElement(suite, "testcase", name=res.kind,
                             time=f"{res.elapsed:.3f}")
        if not res.ok:
            fail = ET.SubElement(case, "failure", message=res.detail)
            fail.text = res.detail
    ET.indent(suite)
    return ET.tostring(suite, encoding="unicode")


def main(argv: list[str] | None = None) -> int:
    """
    Parses args, runs the scenario, prints the report.

    Args:
        argv: Argument list (None = sys.argv).

    Returns:
        int: Exit code (0 = pass, 1 = fail, 2 = harness error).
    """
    parser = argparse.ArgumentParser(description="HIL scenario runner")
    parser.add_argument("scenario", help="Path to scenario YAML")
    parser.add_argument("--panel", type=int, default=1,
                        help="Target node nickname (default: 1)")
    parser.add_argument("--profile", default="touch_switch",
                        choices=list(PROFILES),
                        help="Register profile (default: touch_switch)")
    parser.add_argument("--interface", default="pcan",
                        help="CAN interface (default: pcan)")
    parser.add_argument("--channel", default="PCAN_USBBUS1",
                        help="CAN channel (default: PCAN_USBBUS1)")
    parser.add_argument("--bitrate", type=int, default=100000,
                        help="CAN bitrate (default: 100000)")
    parser.add_argument("--junit", default="",
                        help="Write JUnit XML report to path (optional)")
    args = parser.parse_args(argv)

    try:
        scenario = Scenario.load(args.scenario)
    except Exception as exc:  # noqa: BLE001 — bad file, exit 2
        print(f"HIL: cannot load scenario: {exc}")
        return 2

    name = scenario.get("name", Path(args.scenario).stem)
    print(f"HIL: scenario '{name}' panel=0x{args.panel:02X} "
          f"{args.interface}/{args.channel} {args.bitrate}")
    started = time.monotonic()
    try:
        session = open_session(interface=args.interface,
                               channel=args.channel, bitrate=args.bitrate)
        node = Node(session, nickname=args.panel,
                    profile=PROFILES[args.profile])
        runner = Scenario(node)
        results = runner.run(scenario)
    except Exception as exc:  # noqa: BLE001 — harness failure, exit 2
        print(f"HIL: harness error: {type(exc).__name__}: {exc}")
        return 2
    finally:
        try:
            session.close()
        except Exception:  # noqa: BLE001 — best effort
            pass
    elapsed = time.monotonic() - started

    failed = 0
    for res in results:
        mark = "PASS" if res.ok else "FAIL"
        print(f"  [{mark}] {res.kind}: {res.detail} ({res.elapsed:.2f}s)")
        if not res.ok:
            failed += 1
    print(f"HIL: {len(results) - failed}/{len(results)} passed "
          f"in {elapsed:.1f}s")

    if args.junit:
        Path(args.junit).write_text(
            _junit(name, results, elapsed), encoding="utf-8")
        print(f"HIL: JUnit written to {args.junit}")

    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
