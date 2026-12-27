"""HIL sniffer — passive listener for two-PCAN tests (TEST ONLY)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import time

import hil  # noqa: F401  (bootstrap)
from hil.core.session import open

channel = sys.argv[1] if len(sys.argv) > 1 else "PCAN_USBBUS2"
duration = float(sys.argv[2]) if len(sys.argv) > 2 else 15.0

s = open(interface="pcan", channel=channel, bitrate=100000)
time.sleep(duration)
frames = s.drain_rx()
print(f"SNIFFER {channel} rx: {len(frames)}")
for f in frames[:10]:
    print(" ", f.get("class"), f.get("type"), "nick:", f.get("nickName"),
          "data:", f.get("data"), "dir:", f.get("dir"))
s.close()
