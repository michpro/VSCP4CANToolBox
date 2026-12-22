"""Behavioural tests for phy.driver config paths (no CAN hardware).

Driver.__init__ imports vscp (GUI chain) and probes USB at module import,
so the module is exec-loaded with stubbed usb/can/serial/vscp packages.
Tests pin: configure() defaults + partial updates, find_interfaces()
branching (pcan present/absent, gs_usb found/missing, slcan VID match,
bluetooth skip), and channel-name normalization.

@file test_driver.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""
import importlib.util
import sys
import types
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / 'tests'))
sys.path.insert(0, str(REPO))


def _driver_mod(monkeypatch, usb_find=None, can_configs=None, comports=None,
                plat='Windows'):
    usb_stub = types.ModuleType('usb')
    usb_core = types.ModuleType('usb.core')

    class FakeDevice:
        def __init__(self, address=1, bus=1, product='Canable'):
            self.address = address
            self.bus = bus
            self.product = product

    usb_core.Device = FakeDevice

    def _default_find(*a, **k):
        if k.get('find_all'):
            return []
        return None

    usb_core.find = usb_find or _default_find
    usb_stub.core = usb_core
    usb_util = types.ModuleType('usb.util')
    usb_stub.util = usb_util
    usb_backend = types.ModuleType('usb.backend')
    usb_stub.backend = usb_backend
    libusb1 = types.ModuleType('usb.backend.libusb1')
    libusb1.get_backend = lambda *a, **k: None
    usb_backend.libusb1 = libusb1
    monkeypatch.setitem(sys.modules, 'usb', usb_stub)
    monkeypatch.setitem(sys.modules, 'usb.core', usb_core)
    monkeypatch.setitem(sys.modules, 'usb.util', usb_util)
    monkeypatch.setitem(sys.modules, 'usb.backend', usb_backend)
    monkeypatch.setitem(sys.modules, 'usb.backend.libusb1', libusb1)
    monkeypatch.setitem(sys.modules, 'libusb', types.ModuleType('libusb'))
    can_stub = types.ModuleType('can')

    class _BusState:
        pass

    can_stub.bus = types.SimpleNamespace(BusState=_BusState)
    can_stub.detect_available_configs = lambda interfaces=None: (can_configs or [])
    can_stub.interface = types.SimpleNamespace(Bus=object)
    monkeypatch.setitem(sys.modules, 'can', can_stub)
    monkeypatch.setitem(sys.modules, 'can.bus', can_stub.bus)
    serial_stub = types.ModuleType('serial')
    serial_tools = types.ModuleType('serial.tools')
    list_ports = types.ModuleType('serial.tools.list_ports')
    list_ports.comports = lambda: (comports or [])
    serial_tools.list_ports = list_ports
    serial_stub.tools = serial_tools
    monkeypatch.setitem(sys.modules, 'serial', serial_stub)
    monkeypatch.setitem(sys.modules, 'serial.tools', serial_tools)
    monkeypatch.setitem(sys.modules, 'serial.tools.list_ports', list_ports)
    vscp_stub = types.ModuleType('vscp')
    monkeypatch.setitem(sys.modules, 'vscp', vscp_stub)
    monkeypatch.setattr('platform.system', lambda: plat)
    src = (REPO / 'phy' / 'driver.py').read_text(encoding='utf-8')
    spec = importlib.util.spec_from_loader('phy_driver_standalone', loader=None)
    mod = importlib.util.module_from_spec(spec)
    exec(compile(src, str(REPO / 'phy' / 'driver.py'), 'exec'), mod.__dict__)
    return mod


# 'phy.driver' is exec-loaded fresh per call WITHOUT publishing to
# sys.modules (each test gets its own module object); the remaining stubs
# (usb/can/serial/vscp) are restored after each test: a leftover stub
# breaks suites importing the real packages later in the same pytest
# process (e.g. HIL bootloader importing phy.driver + can).
_SHADOWED = ('usb', 'usb.core', 'usb.util', 'usb.backend',
             'usb.backend.libusb1', 'libusb', 'can', 'can.bus', 'serial',
             'serial.tools', 'serial.tools.list_ports', 'vscp')


@pytest.fixture(autouse=True)
def _restore_modules():
    saved = {name: sys.modules.get(name) for name in _SHADOWED}
    yield
    for name, mod in saved.items():
        if mod is None:
            sys.modules.pop(name, None)
        else:
            sys.modules[name] = mod


def _bare_driver(mod):
    """Driver without __init__ scan (fast, no hardware probing)."""
    d = mod.Driver.__new__(mod.Driver)
    d.notifier = None
    d.is_phy_initialized = False
    d.bus = None
    d.bitrates = {'100 kbps': 100000}
    d.default_bitrate_key = '100 kbps'
    d.bitrate = 100000
    d.interfaces = {}
    d.interface = ''
    d.channels = {}
    d.channel = ''
    d.device_bus = None
    d.address = None
    d.SLCAN_VIDS = mod.Driver.SLCAN_VIDS
    return d


@pytest.fixture()
def drv(monkeypatch):
    return _driver_mod(monkeypatch).Driver()


def test_configure_defaults_kept(monkeypatch):
    mod = _driver_mod(monkeypatch)
    d = mod.Driver()
    bitrate, interface = d.bitrate, d.interface
    d.configure()
    assert (d.bitrate, d.interface) == (bitrate, interface)


def test_configure_partial_update(monkeypatch):
    mod = _driver_mod(monkeypatch)
    d = mod.Driver()
    d.configure(bitrate=125000, interface='pcan', channel='PCAN_USBBUS1')
    assert (d.bitrate, d.interface, d.channel) == (125000, 'pcan', 'PCAN_USBBUS1')


def test_find_interfaces_pcan_only(monkeypatch):
    mod = _driver_mod(monkeypatch,
                      can_configs=[{'channel': 'PCAN_USBBUS1'}], plat='Linux')
    d = mod.Driver()
    assert d.find_interfaces() is True
    assert 'PCAN' in d.interfaces or 'pcan' in d.interfaces


def test_find_interfaces_nothing_found(monkeypatch):
    mod = _driver_mod(monkeypatch, can_configs=[], comports=[], plat='Linux')
    d = mod.Driver()
    assert d.find_interfaces() is False
    assert d.interfaces == {}


def test_find_interfaces_gs_usb_found(monkeypatch):
    mod = _driver_mod(monkeypatch, plat='Windows')
    import usb.core as usb_core

    class _Dev(usb_core.Device):
        pass

    usb_core.find = lambda *a, **k: _Dev() if not k.get('find_all') else []
    d = _bare_driver(mod)
    assert d.find_interfaces() is True
    assert d.interfaces.get('canable') == 'gs_usb'


def test_find_interface_channels_gs_usb(monkeypatch):
    mod = _driver_mod(monkeypatch, plat='Windows')
    import usb.core as usb_core

    class _Dev(usb_core.Device):
        def __init__(self):
            super().__init__(address=3, bus=1, product='Canable')

    usb_core.find = lambda *a, **k: [_Dev()] if k.get('find_all') else _Dev()
    d = _bare_driver(mod)
    d.find_interface_channels('gs_usb')
    assert 'CHAN_3' in d.channels


def test_slcan_bluetooth_skipped(monkeypatch):
    slcan_bt = types.SimpleNamespace(description='Bluetooth link', device='COM7',
                                     hwid='USB VID:PID=0483:5740 bar')
    mod = _driver_mod(monkeypatch, can_configs=[], comports=[slcan_bt],
                      plat='Linux')
    d = _bare_driver(mod)
    d.find_interface_channels('slcan', fast_scan_only=True)
    assert d.channels == {}


def test_slcan_vid_match(monkeypatch):
    slcan_ok = types.SimpleNamespace(description='USB Serial', device='COM9',
                                     hwid='USB VID:PID=0483:5740 foo')
    mod = _driver_mod(monkeypatch, can_configs=[], comports=[slcan_ok],
                      plat='Linux')
    d = _bare_driver(mod)
    d.find_interface_channels('slcan', fast_scan_only=True)
    assert 'COM9' in d.channels
