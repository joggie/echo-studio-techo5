#!/usr/bin/env python3
"""Watch the USB bus for the Echo Studio's boot stages — dependency-free.

Polls /sys/bus/usb every ~20 ms and logs, with timestamps, when any of the
MediaTek/Amazon USB IDs appears or disappears. It writes NOTHING and opens no
device, so it needs no udev rule and no special group: plain enumeration only.

Use it to answer Gate 1 (is the kamakiri-capable BootROM reachable?) while you
try power-on button gestures:

  python3 tools/usb_state_watch.py --seconds 90

Then, for each attempt, power the Studio on while holding a gesture and watch
which ID shows up:

  0e8d:0003  BROM download mode   <-- THE GOAL (kamakiri-capable)
  0e8d:2000  preloader META/TOOL listener (every boot, ~2.5 s; beacons "READY")
  0e8d:2008  Fire OS MTP (normal running)
  0bb4:0c01  locked fastboot (BROM NOT reached this attempt)
  1949:xxxx  Amazon (fastboot/other)
"""

from __future__ import annotations

import argparse
import time
from pathlib import Path

LABELS = {
    "0e8d:0003": "BROM download mode  <<< THE GOAL (kamakiri-capable)",
    "0e8d:2000": "preloader META/TOOL listener (beacons 'READY')",
    "0e8d:2008": "Fire OS MTP (normal running)",
    "0e8d:2001": "preloader (alt)",
    "0bb4:0c01": "locked fastboot (BROM not reached)",
}
# VIDs always worth reporting even for unknown PIDs.
WATCH_VIDS = {"0e8d", "0bb4", "1949", "18d1"}

SYS = Path("/sys/bus/usb/devices")


def read(path: Path) -> str:
    try:
        return path.read_text().strip()
    except OSError:
        return ""


def snapshot() -> dict[str, str]:
    """Map 'vid:pid' -> a human description, for devices on WATCH_VIDS."""
    found: dict[str, str] = {}
    for dev in SYS.glob("*"):
        vid = read(dev / "idVendor")
        if not vid or vid.lower() not in WATCH_VIDS:
            continue
        pid = read(dev / "idProduct").lower()
        key = f"{vid.lower()}:{pid}"
        man = read(dev / "manufacturer")
        prod = read(dev / "product")
        bits = [b for b in (man, prod) if b]
        found[key] = " ".join(bits)
    return found


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seconds", type=float, default=90.0, help="how long to watch (default 90)")
    ap.add_argument("--poll", type=float, default=0.02, help="poll interval seconds (default 0.02)")
    args = ap.parse_args()

    start = time.monotonic()
    deadline = start + args.seconds

    def stamp() -> str:
        return f"[{time.monotonic() - start:7.3f}s]"

    print(f"{stamp()} watching /sys/bus/usb for {args.seconds:g}s "
          f"(VIDs {' '.join(sorted(WATCH_VIDS))}); power-cycle / try gestures now.", flush=True)

    prev = snapshot()
    for key, desc in sorted(prev.items()):
        label = LABELS.get(key, "")
        print(f"{stamp()} PRESENT {key} {label}  {desc}".rstrip(), flush=True)

    seen_goal = "0e8d:0003" in prev
    while time.monotonic() < deadline:
        now = snapshot()
        for key in sorted(now.keys() - prev.keys()):
            label = LABELS.get(key, "(unknown PID on a watched VID)")
            mark = "  *** BROM REACHED ***" if key == "0e8d:0003" else ""
            print(f"{stamp()} + APPEAR {key} {label}  {now[key]}{mark}".rstrip(), flush=True)
            if key == "0e8d:0003":
                seen_goal = True
        for key in sorted(prev.keys() - now.keys()):
            label = LABELS.get(key, "")
            print(f"{stamp()} - GONE   {key} {label}".rstrip(), flush=True)
        prev = now
        time.sleep(args.poll)

    print(f"{stamp()} done. BROM (0e8d:0003) seen this session: "
          f"{'YES' if seen_goal else 'no'}.", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
