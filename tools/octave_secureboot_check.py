#!/usr/bin/env python3
"""Read the Echo Studio BootROM's security state — the decisive bit for the port.

Opens 0e8d:0003, handshakes, reads the hardware code and the MediaTek
GET_TARGET_CONFIG (0xD8) word, and reports SBC / SLA / DAA:

  SBC (bit0) = Secure Boot Control  -> if SET, the preloader ENFORCES the
               RSA-2048 LK/TEE/ATF signature check it contains, so a
               kamakiri-written patched LK will NOT boot (the donut-style flash
               route is blocked). If CLEAR, verification is present-but-not-
               enforced and a patched LK could boot.
  SLA (bit1) = Serial Link Authentication
  DAA (bit2) = Download Agent Authentication (signed-DA requirement)

No exploit, no payload, read-only: just handshake + a few command bytes. Needs
the same libusb/udev access as the dumper (udev rule for 0e8d:0003). Run under
firebreak's venv, then do the Action-hold power-on gesture:

  cd "$FIREBREAK"
  uv run python "$REPO/tools/octave_secureboot_check.py"
"""

from __future__ import annotations

import contextlib
import struct
import sys
import time

from firebreak.mediatek.libusb import (
    NoAccessError,
    NoLibusbError,
    NoPyusbError,
    NotPermittedError,
    NotThereError,
    open_bootrom,
)
from firebreak.mediatek.usbdl import (
    PORT_POLL_INTERVAL,
    Bootrom,
    HandshakeTimeoutError,
    ProtocolMismatchError,
    UsbdlError,
)

GET_TARGET_CONFIG = 0xD8
GET_ME_ID = 0xE1
BROM_WAIT = 600
START = time.monotonic()


def log(msg: str) -> None:
    print(f"[{time.monotonic() - START:7.2f}s] {msg}", flush=True)


def simple_read(bootrom: Bootrom, command: int, length: int, label: str) -> bytes:
    """A GET-style command: echo the command byte, read `length`, read 2-byte status."""
    bootrom._echo(data=bytes([command]), label=label)  # noqa: SLF001 (one-off tool)
    value = bootrom.read_exactly(label=label, length=length)
    status = bootrom.read_exactly(label=f"{label} status", length=2)
    if status != b"\x00\x00":
        log(f"  warning: {label} returned status {status.hex()} (expected 0000)")
    return value


def main() -> int:
    log(f"waiting up to {BROM_WAIT}s for the BootROM (0e8d:0003). Repeat the gesture as")
    log("needed: unplug power, HOLD Action, replug WHILE HOLDING, keep holding ~10 s.")
    log("(The Studio stays dark; that's normal. The tool retries until the handshake lands.)")
    deadline = time.monotonic() + BROM_WAIT
    bootrom = None
    while bootrom is None:
        try:
            port = open_bootrom()
        except NotThereError:
            if time.monotonic() >= deadline:
                sys.exit("no BootROM appeared.")
            time.sleep(PORT_POLL_INTERVAL)
            continue
        except NoAccessError as error:
            sys.exit(f"libusb cannot open 0e8d:0003: {error}\n"
                     "Add the udev rule for 0e8d:0003 and `udevadm control --reload-rules`.")
        except (NoLibusbError, NoPyusbError, NotPermittedError) as error:
            sys.exit(f"cannot speak raw USB: {error}")
        # Caught a 0e8d:0003; try to handshake inside its window. If it already
        # closed (or we caught its tail), close and wait for the next gesture.
        candidate = Bootrom(port=port)
        try:
            candidate.handshake()
            code = candidate.hardware_code()
        except (HandshakeTimeoutError, ProtocolMismatchError, UsbdlError, OSError) as error:
            log(f"caught a closing BROM window ({type(error).__name__}); do the gesture again.")
            with contextlib.suppress(Exception):
                candidate.port.close()
            if time.monotonic() >= deadline:
                sys.exit("BROM kept closing before the handshake; try once more.")
            time.sleep(PORT_POLL_INTERVAL)
            continue
        bootrom = candidate

    try:
        log(f"hardware code = {code:#06x}")

        cfg = struct.unpack(">I", simple_read(bootrom, GET_TARGET_CONFIG, 4, "target_config"))[0]
        sbc, sla, daa = bool(cfg & 1), bool(cfg & 2), bool(cfg & 4)
        log(f"GET_TARGET_CONFIG = {cfg:#010x}")
        log(f"  SBC (secure boot) = {sbc}")
        log(f"  SLA               = {sla}")
        log(f"  DAA (signed DA)   = {daa}")

        with contextlib.suppress(Exception):
            me_id = simple_read(bootrom, GET_ME_ID, 16, "me_id")
            log(f"  ME_ID            = {me_id.hex()}")

        log("")
        if sbc:
            log("VERDICT: SBC is SET — secure boot is ENFORCED. The preloader will reject a")
            log("         patched/unsigned LK, so the donut-style 'flash a kaeru LK' route is")
            log("         blocked. A tethered BROM-chainload bootloader is the remaining path.")
        else:
            log("VERDICT: SBC is CLEAR — secure boot is NOT enforced. The preloader's RSA check")
            log("         is present but inert; a patched LK written over BROM should boot. The")
            log("         donut-style flash route is viable. (Confirm against seccfg lock state.)")
    finally:
        with contextlib.suppress(Exception):
            bootrom.port.close()
    log("power-cycle WITHOUT holding a button to return to Fire OS.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
