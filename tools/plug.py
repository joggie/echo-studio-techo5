#!/usr/bin/env python3
"""Hard power control for the Echo Studio via a TP-Link HS100 smart plug.

The Echo ("octave") is plugged into a Kasa/TP-Link HS100 smart plug whose IP
is supplied by the ECHO_PLUG_HOST environment variable. This module gives the
tethered-boot host loop a reliable
cold power-cycle without any manual gesture (Action button is taped down,
so every power-on re-enters BootROM / 0e8d:0003).

DESIGN NOTES for whoever wires this into octave_tethered_boot.py
----------------------------------------------------------------
* Dependency-free: uses only the stdlib. It shells out to the `kasa` binary
  (from python-kasa; set KASA_BIN to its path or put `kasa` on PATH), so the
  calling process does NOT need python-kasa in its Python environment.
* Always calls kasa with `--type plug` so it skips the ~10 s UDP discovery
  and talks straight to the device (~0.3 s per call). The HS100 speaks the
  legacy un-encrypted protocol on TCP 9999 -> no TP-Link cloud login needed.
* The plug must be reachable from the host over TCP 9999.

SLOW POWER-DOWN -- the important gotcha
---------------------------------------
Cutting mains does NOT drop the Echo off USB instantly. Internal capacitance
means it can take up to ~5 s before the device node actually disappears from
the notebook. If you flip off->on too fast you power it back up before it ever
truly went down, and the "cold" boot is a lie.

power_cycle() handles this two ways (prefer the USB-aware default):
  * default  : OFF, then POLL /sys/bus/usb until the Echo's node is gone
               (up to gone_timeout), brief settle, then ON. Robust regardless
               of how slow a given power-down is.
  * off_seconds=N : simple fixed drain (OFF, sleep N, ON). Use N~60 for an
               authoritative cold-drain validation boot.
If USB can't be confirmed gone, it falls back to a fixed `min_off` floor
(default 10 s) before powering back on.

USB IDs (same set octave_tethered_boot / usb_state_watch use)
-------------------------------------------------------------
  0e8d:0003  BootROM download mode   <-- the goal after each cold boot
  0e8d:2000  preloader META/TOOL listener
  0e8d:2008  Fire OS MTP (normal running)
  0bb4:0c01  locked fastboot
Any 0e8d/0bb4/1949/18d1 device present == "the Echo is powered".

CLI
---
  export ECHO_PLUG_HOST=192.0.2.10     # example placeholder address
  python3 plug.py state            # read on/off (safe)
  python3 plug.py on
  python3 plug.py off
  python3 plug.py cycle            # USB-aware smart cycle
  python3 plug.py cycle --cold     # 60 s cold-drain cycle
  python3 plug.py cycle --seconds 30
  python3 plug.py wait-gone        # block until Echo drops off USB
  python3 plug.py wait-brom        # block until 0e8d:0003 appears

Programmatic
------------
  import plug
  plug.off(); plug.on(); plug.is_on()
  plug.power_cycle()                      # USB-aware, for the safety net
  plug.power_cycle(off_seconds=60)        # cold-drain validation
  plug.wait_usb_gone(timeout=15)
  plug.wait_usb_present(("0e8d:0003",), timeout=30)
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

# --- configuration (override via environment if needed) ----------------------
PLUG_HOST = os.environ.get("ECHO_PLUG_HOST", "")
KASA_BIN = os.environ.get("KASA_BIN", "kasa")

# Echo-related USB vendor IDs; any device on one of these == Echo is powered.
ECHO_VIDS = {"0e8d", "0bb4", "1949", "18d1"}
SYS_USB = Path("/sys/bus/usb/devices")

BROM = "0e8d:0003"  # BootROM download mode -- what we want after a cold boot


# --- plug control (via the kasa binary, --type plug = no discovery) ----------
def _kasa(*args: str, timeout: float = 15.0) -> subprocess.CompletedProcess:
    if not PLUG_HOST:
        raise RuntimeError("set ECHO_PLUG_HOST to the smart plug's IP address")
    cmd = [KASA_BIN, "--host", PLUG_HOST, "--type", "plug", *args]
    return subprocess.run(cmd, check=True, capture_output=True, text=True,
                          timeout=timeout)


def on() -> None:
    """Power the plug ON."""
    _kasa("on")


def off() -> None:
    """Power the plug OFF."""
    _kasa("off")


def is_on() -> bool:
    """Return True if the plug relay is on. Raises on comms failure."""
    out = _kasa("state").stdout
    for line in out.splitlines():
        if "device state" in line.lower():
            return "true" in line.lower()
    # fallback: sysinfo relay_state
    out = _kasa("sysinfo").stdout.lower()
    if "'relay_state': 1" in out or '"relay_state": 1' in out:
        return True
    if "'relay_state': 0" in out or '"relay_state": 0' in out:
        return False
    raise RuntimeError(f"could not parse plug state from:\n{out}")


# --- USB observation (dependency-free, read-only, opens nothing) -------------
def _read(p: Path) -> str:
    try:
        return p.read_text().strip()
    except OSError:
        return ""


def echo_usb_ids() -> set[str]:
    """Set of 'vid:pid' for Echo-related USB devices currently enumerated."""
    found: set[str] = set()
    for dev in SYS_USB.glob("*"):
        vid = _read(dev / "idVendor").lower()
        if vid in ECHO_VIDS:
            pid = _read(dev / "idProduct").lower()
            found.add(f"{vid}:{pid}")
    return found


def wait_usb_gone(timeout: float = 15.0, poll: float = 0.05,
                  verbose: bool = True) -> bool:
    """Block until no Echo USB device is enumerated. True if gone, else False."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not echo_usb_ids():
            return True
        time.sleep(poll)
    if verbose:
        print(f"[plug] WARNING: Echo still on USB after {timeout:g}s "
              f"({sorted(echo_usb_ids())})", file=sys.stderr)
    return False


def wait_usb_present(ids=(BROM,), timeout: float = 30.0, poll: float = 0.05,
                     verbose: bool = True):
    """Block until any of `ids` (vid:pid) appears. Returns the id seen, or None.

    Pass ids=None to wait for *any* Echo device.
    """
    want = {i.lower() for i in ids} if ids else None
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        cur = echo_usb_ids()
        if want is None:
            if cur:
                return sorted(cur)[0]
        else:
            hit = cur & want
            if hit:
                return sorted(hit)[0]
        time.sleep(poll)
    if verbose:
        print(f"[plug] WARNING: {ids} not seen within {timeout:g}s "
              f"(present: {sorted(echo_usb_ids())})", file=sys.stderr)
    return None


# --- the one function the host loop calls ------------------------------------
def power_cycle(off_seconds: float | None = None, *, min_off: float = 10.0,
                settle: float = 2.0, gone_timeout: float = 15.0,
                verbose: bool = True) -> None:
    """Hard cold power-cycle the Echo.

    off_seconds is None (default): USB-aware cycle -- OFF, wait until the Echo
        drops off USB (up to gone_timeout), brief `settle`, ON. If USB can't be
        confirmed gone, guarantee at least `min_off` seconds off first.
    off_seconds set (e.g. 60): fixed cold drain -- OFF, sleep off_seconds, ON.
    """
    t0 = time.monotonic()
    if verbose:
        print("[plug] OFF", flush=True)
    off()

    if off_seconds is not None:
        if verbose:
            print(f"[plug] cold drain {off_seconds:g}s", flush=True)
        time.sleep(off_seconds)
    else:
        gone = wait_usb_gone(timeout=gone_timeout, verbose=verbose)
        if gone:
            if verbose:
                print(f"[plug] Echo off USB after "
                      f"{time.monotonic() - t0:.1f}s; settle {settle:g}s",
                      flush=True)
            time.sleep(settle)
        else:
            # couldn't confirm via USB -> enforce a fixed off-time floor
            elapsed = time.monotonic() - t0
            if elapsed < min_off:
                time.sleep(min_off - elapsed)

    if verbose:
        print("[plug] ON", flush=True)
    on()


# --- CLI ---------------------------------------------------------------------
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="Echo Studio power control via a Kasa/TP-Link HS100 smart plug.",
        formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("state", help="print plug on/off (safe)")
    sub.add_parser("on", help="power on")
    sub.add_parser("off", help="power off")
    c = sub.add_parser("cycle", help="cold power-cycle the Echo")
    c.add_argument("--cold", action="store_true",
                   help="fixed 60 s cold-drain cycle")
    c.add_argument("--seconds", type=float, default=None,
                   help="fixed off-time in seconds (overrides USB-aware mode)")
    c.add_argument("--min-off", type=float, default=10.0,
                   help="off-time floor when USB can't confirm (default 10)")
    g = sub.add_parser("wait-gone", help="block until Echo drops off USB")
    g.add_argument("--timeout", type=float, default=15.0)
    w = sub.add_parser("wait-brom", help="block until 0e8d:0003 appears")
    w.add_argument("--timeout", type=float, default=30.0)
    args = ap.parse_args(argv)

    if args.cmd == "state":
        print(f"{PLUG_HOST}  state={'ON' if is_on() else 'OFF'}")
    elif args.cmd == "on":
        on(); print("ON")
    elif args.cmd == "off":
        off(); print("OFF")
    elif args.cmd == "cycle":
        secs = 60.0 if args.cold else args.seconds
        power_cycle(off_seconds=secs, min_off=args.min_off)
        print("cycled")
    elif args.cmd == "wait-gone":
        ok = wait_usb_gone(timeout=args.timeout)
        print("gone" if ok else "STILL PRESENT")
        return 0 if ok else 1
    elif args.cmd == "wait-brom":
        seen = wait_usb_present((BROM,), timeout=args.timeout)
        print(seen or "NOT SEEN")
        return 0 if seen else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
