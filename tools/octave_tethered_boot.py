#!/usr/bin/env python3
"""Tethered boot of the Echo Studio (octave): kamakiri BootROM -> custom stage3
-> stock preloader in SRAM with only the production-key check bypassed ->
normal LK/TEE load.

What it does (each power-on, with the host attached):

  1. waits for a fresh BootROM (0e8d:0003): power-cycle with the Action button
     held (or via a smart plug while the Action button is taped down).
  2. runs kamakiri stage1 (from the user's own kamakiri-donut checkout/build),
     then uploads stage3.bin to 0x00100000.
  3. stage3.bin (see ../stage3/):
       - the stub copies the payload to 0x00100000 and enters it;
       - the payload sends marker 0x7EAD0001; the host answers by uploading
         the stock preloader slice boot0[0x800:0x800+0x23c3c] to 0x00200d00;
       - the payload checks the GFH magic, patches only the Thumb call at
         0x00201e6e (the preloader's production-key RSA check call) to a small
         stub that returns r0=0 / r1=1 and stores r1 at [sp,#0x14], sends
         marker 0x7EAD0002, then jumps to preloader entry 0x00201000 with
         r4 = 0x00102180;
       - everything else in verify_lk runs unchanged, including reading the
         LK anti-rollback version trailer and writing it to 0x102180. Do not
         patch 0x00201db0 to return early: that skips the version write and
         breaks the later anti-rollback check.
  4. The genuine preloader initialises DRAM/EMI/storage, accepts the LK from
     the active slot (lk_a or lk_b), loads the genuine TEE/ATF and starts LK.
     Flash is not modified by this chain.

This is a TETHERED mechanism: every power-on needs the Action-hold gesture and
the host running this script (or a dongle that does the same).

Prerequisites: see ../README.md and docs/troubleshooting.md (firebreak + its
venv, libusb/udev access to 0e8d:0003, own kamakiri checkout and boot0 backup).
Run from the firebreak checkout so firebreak and its dependencies import:

  cd "$FIREBREAK"
  uv run python "$REPO/tools/octave_tethered_boot.py" --kit "$KIT" \
      --stage3 "$BUILD/stage3.bin" --seconds 150

Reliable techo5 start (dongle-equivalent retry loop; masks the intermittent
early-boot reset seen on the stock kernel):

  cd "$FIREBREAK"
  uv run python "$REPO/tools/octave_tethered_boot.py" \
      --kit "$KIT" \
      --stage3 "$BUILD/stage3.bin" \
      --boot0 "$BACKUP/boot0.bin" \
      --boot-techo5 --attempts 8 --techo5-timeout 15
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import os
import pathlib
import shutil
import subprocess
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import octave_brom_dump as dump  # noqa: E402  (same directory)
import plug  # noqa: E402  (same directory; HS100 power control)

from firebreak.kamakiri.donut_v1_0_0 import (  # noqa: E402
    ACKNOWLEDGEMENT,
    STAGE1_SHA256,
    DonutCommand,
    check_stage,
    framed,
)
from firebreak.mediatek import kamakiri  # noqa: E402
from firebreak.mediatek.libusb import (  # noqa: E402
    NoAccessError,
    NoLibusbError,
    NoPyusbError,
    NotPermittedError,
    NotThereError,
    open_bootrom,
)
from firebreak.mediatek.usbdl import (  # noqa: E402
    Bootrom,
    HandshakeTimeoutError,
    ProtocolMismatchError,
    UsbdlError,
)

LOAD_ADDR = 0x201000  # where kamakiri stage1 loads its second stage
STAGE1 = "brom-payload/stage1/stage1.bin"
# "plan B": the payload can ask the host to upload the stock preloader image
# (boot0 bytes 0x800..0x800+0x23c3c, GFH load address 0x00200d00) instead of
# reading it from eMMC itself.
PRELOADER_OFFSET = 0x800
PRELOADER_LEN = 0x23C3C
RECV_READY_MARKER = 0x7EAD0001
WATCHED_VIDS = {"0e8d", "1949", "18d1", "0bb4"}
SOUND_READY = "/usr/share/sounds/freedesktop/stereo/complete.oga"
SOUND_BELL = "/usr/share/sounds/freedesktop/stereo/bell.oga"
NOTIFY_ENABLED = True


def notify(title: str, body: str = "", *, sound: str | None = SOUND_BELL,
           urgent: bool = False) -> None:
    """Desktop popup (KDE notify-send) + sound + terminal bell. Best effort."""
    if not NOTIFY_ENABLED:
        print(f">>> {title} {body} <<<", flush=True)
        return
    print(f"\a>>> {title} {body} <<<", flush=True)
    if shutil.which("notify-send"):
        with contextlib.suppress(Exception):
            # NB: KDE keeps "critical" notifications until clicked; use normal
            # urgency with a timeout so popups fade by themselves.
            subprocess.run(
                ["notify-send", "-a", "Echo tethered", "-u", "normal",
                 "-t", "5000", title, body],
                check=False, timeout=5, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if sound and shutil.which("paplay"):
        with contextlib.suppress(Exception):
            subprocess.Popen(["paplay", sound], stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
LABELS = {
    ("0e8d", "0003"): "BootROM (0e8d:0003)",
    ("0e8d", "2000"): "preloader (0e8d:2000)",
    ("0e8d", "2008"): "Fire OS MTP (0e8d:2008)",
    ("0bb4", "0c01"): "fastboot (0bb4:0c01)",
    ("18d1", "d001"): "TWRP (18d1:d001)",
    ("18d1", "4ee2"): "adb/MTP (18d1:4ee2)",
}


def usb_states() -> dict[str, str]:
    found: dict[str, str] = {}
    root = pathlib.Path("/sys/bus/usb/devices")
    for vendor_file in root.glob("*/idVendor"):
        try:
            vid = vendor_file.read_text().strip().lower()
            if vid not in WATCHED_VIDS:
                continue
            pid = (vendor_file.parent / "idProduct").read_text().strip().lower()
            prod_file = vendor_file.parent / "product"
            product = prod_file.read_text().strip() if prod_file.exists() else ""
            found[f"{vid}:{pid}"] = product
        except OSError:
            pass
    return found


def bootrom_token() -> tuple[str, ...]:
    """Identify the current 0e8d:0003 USB device(s) by sysfs path + devnum.

    A WDT/reset re-enumeration gets a new devnum (and often a new path), so
    this distinguishes a fresh BootROM from a stale hung one even though the
    VID:PID is identical.
    """
    found: list[str] = []
    root = pathlib.Path("/sys/bus/usb/devices")
    for vendor_file in root.glob("*/idVendor"):
        try:
            if vendor_file.read_text().strip().lower() != "0e8d":
                continue
            if (vendor_file.parent / "idProduct").read_text().strip().lower() != "0003":
                continue
            devnum_file = vendor_file.parent / "devnum"
            devnum = devnum_file.read_text().strip() if devnum_file.exists() else "?"
            found.append(f"{vendor_file.parent.name}:{devnum}")
        except OSError:
            pass
    return tuple(sorted(found))


def label(key: str, product: str) -> str:
    vid, pid = key.split(":")
    return LABELS.get((vid, pid), f"{key} {product}".strip())


def upload_preloader(port, image: bytes, start: float) -> bool:
    was = port.timeout
    port.timeout = 2.0
    try:
        t0 = time.monotonic()
        print(f"[{time.monotonic() - start:8.2f}s] uploading preloader image "
              f"({len(image)} B) to 0x200d00...", flush=True)
        port.write(data=image)
        print(f"[{time.monotonic() - start:8.2f}s] preloader upload sent in "
              f"{time.monotonic() - t0:.2f}s", flush=True)
        return True
    except Exception as error:  # noqa: BLE001
        print(f"[{time.monotonic() - start:8.2f}s] preloader upload FAILED: "
              f"{type(error).__name__}: {error}", flush=True)
        return False
    finally:
        port.timeout = was


def watch(seconds: float, start: float, port=None, preloader: bytes | None = None,
          stop_on_reset: bool = False) -> str:
    """Watch markers/USB for up to `seconds`.

    With stop_on_reset, return "reset" as soon as 0e8d:0003 disappears and then
    reappears (a fresh BootROM after a WDT/reset), otherwise return "timeout".
    """
    prev: dict[str, str] = {}
    deadline = time.monotonic() + seconds
    left_bootrom = False
    prev_bootrom_token = bootrom_token()
    result = "timeout"
    if port is not None:
        port.timeout = 0.05
    while time.monotonic() < deadline:
        if port is not None:
            try:
                data = port.read(size=4)
            except Exception:
                data = b""
            if len(data) == 4:
                value = int.from_bytes(data, "big")
                print(f"[{time.monotonic() - start:8.2f}s] MARK {data.hex()} "
                      f"= 0x{value:08x}", flush=True)
                if value == RECV_READY_MARKER and preloader is not None:
                    upload_preloader(port, preloader, start)
        cur = usb_states()
        for key in sorted(set(cur) - set(prev)):
            what = label(key, cur[key])
            print(f"[{time.monotonic() - start:8.2f}s] + {what}", flush=True)
            notify(f"Echo: {what}", f"appeared at {time.monotonic() - start:.1f}s")
        for key in sorted(set(prev) - set(cur)):
            print(f"[{time.monotonic() - start:8.2f}s] - {label(key, prev[key])}", flush=True)
        if stop_on_reset:
            tok = bootrom_token()
            if prev_bootrom_token and not tok:
                left_bootrom = True
            if tok and (left_bootrom or (prev_bootrom_token and tok != prev_bootrom_token)):
                print(f"[{time.monotonic() - start:8.2f}s] fresh BootROM after reset; "
                      "ending cycle", flush=True)
                result = "reset"
                prev = cur
                break
            prev_bootrom_token = tok
        prev = cur
        time.sleep(0.02)
    return result


def power_cycle(cmd: str | None, start: float, *, cold: bool = False,
                cold_seconds: float = 60.0) -> bool:
    """Cycle Echo power. --power-cycle-cmd overrides; otherwise use tools/plug.py."""
    if cmd:
        print(f"[{time.monotonic() - start:8.2f}s] power-cycle fallback: {cmd}", flush=True)
        try:
            subprocess.run(cmd, shell=True, check=False, timeout=15)
        except Exception as error:  # noqa: BLE001
            print(f"[{time.monotonic() - start:8.2f}s] power-cycle command failed: "
                  f"{type(error).__name__}: {error}", flush=True)
            return False
        return True
    try:
        if cold:
            print(f"[{time.monotonic() - start:8.2f}s] plug cold power-cycle "
                  f"(off {cold_seconds:g}s)...", flush=True)
            plug.power_cycle(off_seconds=cold_seconds)
        else:
            print(f"[{time.monotonic() - start:8.2f}s] plug power-cycle (USB-aware)...", flush=True)
            plug.power_cycle(settle=5.0)
        return True
    except Exception as error:  # noqa: BLE001
        print(f"[{time.monotonic() - start:8.2f}s] plug power-cycle failed: "
              f"{type(error).__name__}: {error}", flush=True)
        return False

def wait_for_bootrom(seconds: float, start: float, power_cycle_cmd: str | None = None,
                     allow_existing: bool = False, cold: bool = False,
                     cold_seconds: float = 60.0):
    """Wait for a fresh 0e8d:0003 appearance, then handshake; retry closing windows.

    If a 0e8d:0003 device is already present at entry and allow_existing is
    False, require a USB re-enumeration (token change) before handshaking;
    this avoids spending seconds on a stale hung BootROM session.
    """
    deadline = time.monotonic() + seconds
    notify("Waiting for Echo BootROM (0e8d:0003)",
           "unplug power, HOLD Action, replug while holding — release when you get the ready popup",
           urgent=False)
    initial_token = bootrom_token()
    need_fresh = bool(initial_token) and not allow_existing
    if initial_token and allow_existing:
        print(f"[{time.monotonic() - start:8.2f}s] fresh 0e8d:0003 token {initial_token}; "
              "trying handshake.", flush=True)
    elif initial_token:
        print(f"[{time.monotonic() - start:8.2f}s] a 0e8d:0003 port is already present "
              f"({initial_token}); waiting for fresh re-enumeration.", flush=True)
    else:
        print(f"[{time.monotonic() - start:8.2f}s] waiting up to {seconds:g}s for the BootROM (0e8d:0003) — "
              "unplug power, HOLD Action, replug while holding, keep holding ~10 s.", flush=True)
    while True:
        if time.monotonic() >= deadline:
            if power_cycle(power_cycle_cmd, start, cold=cold, cold_seconds=cold_seconds):
                deadline = time.monotonic() + seconds
                need_fresh = True
                initial_token = bootrom_token()
                time.sleep(0.3)
                continue
            sys.exit("no BootROM appeared.")
        tok = bootrom_token()
        if need_fresh:
            if not tok or tok == initial_token:
                time.sleep(0.02)
                continue
            need_fresh = False
            print(f"[{time.monotonic() - start:8.2f}s] fresh 0e8d:0003 token {tok}", flush=True)
        if not tok:
            time.sleep(0.02)
            continue
        try:
            port = open_bootrom()
        except NotThereError:
            time.sleep(0.02)
            continue
        except NoAccessError as error:
            sys.exit(f"libusb cannot open 0e8d:0003: {error}\n"
                     "Add the udev rule for 0e8d:0003 (see docs/troubleshooting.md).")
        except (NoLibusbError, NoPyusbError, NotPermittedError) as error:
            sys.exit(f"cannot speak raw USB: {error}")
        client = Bootrom(port=port)
        try:
            client.handshake()
            code = client.hardware_code()
        except (HandshakeTimeoutError, ProtocolMismatchError, UsbdlError, OSError) as error:
            print(f"[{time.monotonic() - start:8.2f}s] caught a closing/stale BROM window "
                  f"({type(error).__name__}); waiting for re-enumeration.", flush=True)
            with contextlib.suppress(Exception):
                client.port.close()
            # require a new USB token before retrying; a stale handle can linger
            need_fresh = True
            initial_token = bootrom_token()
            time.sleep(0.05)
            continue
        print(f"[{time.monotonic() - start:8.2f}s] hardware code = {code:#06x} "
              f"({'MT8516/MT8167 as expected' if code == 0x8167 else 'UNEXPECTED'})", flush=True)
        if code == 0x8167:
            notify("Echo is in BootROM — RELEASE ACTION now",
                   "handshake OK (0e8d:0003); the tool is running kamakiri stage1",
                   sound=SOUND_READY, urgent=True)
        if code != 0x8167:
            with contextlib.suppress(Exception):
                client.port.close()
            sys.exit("refusing: not an MT8516 BootROM.")
        return client

# --- reliable techo5 boot loop -------------------------------------------------
# The Echo Studio's early boot is intermittently flaky (the kernel occasionally
# resets ~9 s after `fastboot continue`, even with a minimal initramfs, before
# the techo5 USB console enumerates).  A host-side dongle start script can mask
# that by retrying the full tethered boot chain; this is the loop the dongle runs.

TECHO5_PRODUCT = "Echo Studio Linux"
FASTBOOT_ID = "0bb4:0c01"
BOOTROM_ID = "0e8d:0003"
PRELOADER_ID = "0e8d:2000"
PATCHED_MARKER = 0x7EAD0002


def wait_bootrom_bounded(seconds: float, start: float, old_token: tuple[str, ...]):
    """Wait (bounded) for a fresh BootROM after a power cycle and handshake it."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        tok = bootrom_token()
        if not tok or (old_token and tok == old_token):
            time.sleep(0.05)
            continue
        try:
            port = open_bootrom()
        except NotThereError:
            time.sleep(0.05)
            continue
        except NoAccessError as error:
            raise RuntimeError(f"libusb cannot open 0e8d:0003: {error}") from error
        except (NoLibusbError, NoPyusbError, NotPermittedError) as error:
            raise RuntimeError(f"cannot speak raw USB: {error}") from error
        client = Bootrom(port=port)
        try:
            client.handshake()
            code = client.hardware_code()
        except (HandshakeTimeoutError, ProtocolMismatchError, UsbdlError, OSError) as error:
            print(f"[{time.monotonic() - start:8.2f}s] stale BootROM handshake "
                  f"({type(error).__name__}); waiting for the next window", flush=True)
            with contextlib.suppress(Exception):
                client.port.close()
            time.sleep(0.05)
            continue
        if code != 0x8167:
            with contextlib.suppress(Exception):
                client.port.close()
            raise RuntimeError(f"refusing: unexpected MTK hardware code {code:#06x}")
        print(f"[{time.monotonic() - start:8.2f}s] BootROM ready, hardware code {code:#06x}", flush=True)
        return client
    return None


def watch_to_fastboot(seconds: float, start: float, port, preloader: bytes | None):
    """Answer the stage3 preloader request and watch until fastboot appears.

    Returns (result, flags) where result is "fastboot", "bootrom_reset" or
    "timeout".  flags records whether the preloader image was uploaded and the
    patched-preloader marker 0x7ead0002 was seen, so an attempt can be retried
    before wasting a `fastboot continue`.
    """
    flags = {"preloader_sent": False, "patched": False, "markers": []}
    deadline = time.monotonic() + seconds
    left_bootrom = False
    port.timeout = 0.05
    while time.monotonic() < deadline:
        try:
            data = port.read(size=4)
        except Exception:
            data = b""
        if len(data) == 4:
            value = int.from_bytes(data, "big")
            flags["markers"].append(value)
            print(f"[{time.monotonic() - start:8.2f}s] MARK {data.hex()} = 0x{value:08x}", flush=True)
            if value == RECV_READY_MARKER and preloader is not None:
                flags["preloader_sent"] = upload_preloader(port, preloader, start)
            if value == PATCHED_MARKER:
                flags["patched"] = True
        cur = usb_states()
        if BOOTROM_ID not in cur:
            left_bootrom = True
        if FASTBOOT_ID in cur:
            return "fastboot", flags
        if BOOTROM_ID in cur and left_bootrom:
            return "bootrom_reset", flags
        time.sleep(0.02)
    return "timeout", flags


def fastboot_continue(start: float, fastboot_cmd: str, timeout: float = 8.0) -> None:
    """Run fastboot continue; a timeout is not fatal: the device may have rebooted
    before acknowledging, and the following USB watch decides success/failure."""
    print(f"[{time.monotonic() - start:8.2f}s] running: {fastboot_cmd} continue", flush=True)
    try:
        result = subprocess.run(
            [fastboot_cmd, "continue"], capture_output=True, text=True, timeout=timeout
        )
        out = (result.stdout + result.stderr).strip().replace("\n", " | ")
        print(f"[{time.monotonic() - start:8.2f}s] fastboot continue rc={result.returncode}: {out}", flush=True)
    except subprocess.TimeoutExpired:
        print(f"[{time.monotonic() - start:8.2f}s] fastboot continue timed out after "
              f"{timeout:g}s (device may already be rebooting); watching USB anyway", flush=True)
    except FileNotFoundError as error:
        print(f"[{time.monotonic() - start:8.2f}s] fastboot command not found: {error}", flush=True)


def watch_for_techo5(seconds: float, start: float):
    """Watch USB for the techo5 console after fastboot continue.

    Returns (result, detail) with result "ok", "reset", "rescue" or "timeout".
    """
    deadline = time.monotonic() + seconds
    last = None
    while time.monotonic() < deadline:
        cur = usb_states()
        state = (tuple(sorted(cur.items())),)
        if state != last:
            print(f"[{time.monotonic() - start:8.2f}s] USB: "
                  f"{source_usb_summary(cur)}", flush=True)
            last = state
        if BOOTROM_ID in cur:
            return "reset", "USB dropped back to BootROM 0e8d:0003"
        if PRELOADER_ID in cur:
            product = cur[PRELOADER_ID]
            if product == TECHO5_PRODUCT:
                return "ok", f"USB console {PRELOADER_ID} product={product!r}"
            if "rescue" in product:
                return "rescue", f"rescue console enumerated product={product!r}"
        time.sleep(0.03)
    return "timeout", f"no {TECHO5_PRODUCT!r} USB console within {seconds:g}s"


def source_usb_summary(cur: dict[str, str]) -> str:
    if not cur:
        return "(none)"
    return ", ".join(f"{k} product={v!r}" if v else k for k, v in sorted(cur.items()))


def run_boot_techo5(args, stage1: bytes, stage3: bytes, preloader: bytes | None) -> int:
    start = time.monotonic()
    attempts = args.attempts
    print(f"TECHO5_BOOT_START attempts={attempts} console_timeout={args.techo5_timeout:g}s "
          f"fastboot_timeout={args.fastboot_timeout:g}s", flush=True)
    for attempt in range(1, attempts + 1):
        print(f"\n=== techo5 boot attempt {attempt}/{attempts} "
              f"(t={time.monotonic() - start:.2f}s) ===", flush=True)
        old_token = bootrom_token()
        if getattr(args, "manual_power_cycle", False):
            print(f"[{time.monotonic() - start:8.2f}s] MANUAL POWER CYCLE: remove power, "
                  "hold Action (or keep it taped), restore power, then press Enter...",
                  flush=True)
            try:
                input()
            except EOFError:
                pass
        elif not power_cycle(args.power_cycle_cmd, start, cold=args.cold,
                             cold_seconds=args.cold_seconds):
            print(f"TECHO5_BOOT_RETRY attempt={attempt} reason=power-cycle-failed", flush=True)
            continue
        bootrom = None
        try:
            bootrom = wait_bootrom_bounded(args.bootrom_timeout, start, old_token)
            if bootrom is None:
                print(f"TECHO5_BOOT_RETRY attempt={attempt} reason=no-bootrom", flush=True)
                continue
            print(f"[{time.monotonic() - start:8.2f}s] attempt {attempt}: disabling watchdog, "
                  f"running kamakiri stage1...", flush=True)
            bootrom.disable_watchdog()
            kamakiri.start_stage1(bootrom=bootrom, stage1=stage1)
            print(f"[{time.monotonic() - start:8.2f}s] attempt {attempt}: uploading stage3 to "
                  f"{LOAD_ADDR:#x}...", flush=True)
            bootrom.port.write(
                data=framed(arguments=(LOAD_ADDR, len(stage3)), command=DonutCommand.LOAD_STAGE2)
            )
            bootrom.port.write(data=stage3)
            ack = bootrom.read_exactly(label="stage3 load ack", length=len(ACKNOWLEDGEMENT))
            if ack != ACKNOWLEDGEMENT:
                raise UsbdlError(f"stage3 load ack mismatch: {ack.hex()}")
            print(f"[{time.monotonic() - start:8.2f}s] attempt {attempt}: stage3 accepted; "
                  f"starting patched preloader", flush=True)
            bootrom.port.write(data=framed(arguments=(LOAD_ADDR,), command=DonutCommand.START_STAGE2))
            result, flags = watch_to_fastboot(args.fastboot_timeout, start,
                                              bootrom.port, preloader)
            print(f"[{time.monotonic() - start:8.2f}s] attempt {attempt}: fastboot stage result="
                  f"{result} preloader_sent={flags['preloader_sent']} patched_marker={flags['patched']}",
                  flush=True)
            if result != "fastboot":
                print(f"TECHO5_BOOT_RETRY attempt={attempt} reason={result}", flush=True)
                continue
            if preloader is not None and not flags["preloader_sent"]:
                print(f"TECHO5_BOOT_RETRY attempt={attempt} reason=preloader-not-sent", flush=True)
                continue
            if not flags["patched"]:
                print(f"TECHO5_BOOT_RETRY attempt={attempt} reason=preloader-patch-marker-missing",
                      flush=True)
                continue
            # Let LK fastboot settle briefly, then resume boot.
            time.sleep(args.fastboot_settle)
            fastboot_continue(start, args.fastboot_cmd, timeout=args.fastboot_continue_timeout)
            outcome, detail = watch_for_techo5(args.techo5_timeout, start)
            if outcome == "ok":
                elapsed = time.monotonic() - start
                print(f"[{elapsed:8.2f}s] attempt {attempt}: SUCCESS {detail}", flush=True)
                print(f"TECHO5_BOOT_OK attempt={attempt}/{attempts} elapsed={elapsed:.2f}s", flush=True)
                sys.stdout.flush()
                return 0
            if outcome == "rescue" and args.accept_rescue:
                elapsed = time.monotonic() - start
                print(f"[{elapsed:8.2f}s] attempt {attempt}: RESCUE {detail}", flush=True)
                print(f"TECHO5_RESCUE_OK attempt={attempt}/{attempts} elapsed={elapsed:.2f}s", flush=True)
                sys.stdout.flush()
                return 0
            print(f"[{time.monotonic() - start:8.2f}s] attempt {attempt}: failed: {detail}", flush=True)
            print(f"TECHO5_BOOT_RETRY attempt={attempt} reason={outcome} detail={detail!r}",
                  flush=True)
        except (UsbdlError, OSError) as error:
            print(f"[{time.monotonic() - start:8.2f}s] attempt {attempt}: tethered error: "
                  f"{type(error).__name__}: {error}", flush=True)
            print(f"TECHO5_BOOT_RETRY attempt={attempt} reason={type(error).__name__}",
                  flush=True)
        except RuntimeError as error:
            print(f"[{time.monotonic() - start:8.2f}s] attempt {attempt}: {error}", flush=True)
            print(f"TECHO5_BOOT_RETRY attempt={attempt} reason=tethered-setup-error", flush=True)
        finally:
            if bootrom is not None:
                with contextlib.suppress(Exception):
                    bootrom.port.close()
    print(f"TECHO5_BOOT_FAILED attempts={attempts} elapsed={time.monotonic() - start:.2f}s", flush=True)
    return 1


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--kit", required=True, type=pathlib.Path,
                    help="kamakiri-donut checkout/build root (dir holding brom-payload/)")
    ap.add_argument("--stage3", required=True, type=pathlib.Path,
                    help="stage3.bin built by stage3/build.sh")
    ap.add_argument("--seconds", type=float, default=120.0,
                    help="seconds to watch USB after starting stage3 (default 120)")
    ap.add_argument("--boot0", type=pathlib.Path, default=None,
                    help="boot0.bin from your own backup; when given, answer the "
                         "payload's 0x7EAD0001 marker by uploading its preloader "
                         "slice (offset 0x800, length 0x23c3c) to 0x200d00")
    ap.add_argument("--loop", action="store_true",
                    help="run repeatedly; each cycle ends when a fresh 0e8d:0003 "
                         "appears after reset (Arm Action must be held)")
    ap.add_argument("--runs", type=int, default=0,
                    help="with --loop, stop after this many cycles (0 = unlimited)")
    ap.add_argument("--bootrom-timeout", type=float, default=30.0,
                    help="with --loop, seconds to wait for 0e8d:0003 after a cycle "
                         "before invoking --power-cycle-cmd (default 30)")
    ap.add_argument("--power-cycle-cmd", default=None,
                    help="shell command to force a cold power cycle instead of "
                         "using tools/plug.py (legacy override)")
    ap.add_argument("--cold", action="store_true",
                    help="use authoritative 60 s cold-drain plug power cycles "
                         "(default is USB-aware ~2 s plug cycle for loop/safety net)")
    ap.add_argument("--cold-seconds", type=float, default=60.0,
                    help="with --cold, seconds to keep mains off (default 60)")
    ap.add_argument("--no-initial-cycle", action="store_true",
                    help="do not power-cycle the plug before the first cycle")
    ap.add_argument("--boot-techo5", action="store_true",
                    help="reliable techo5 start loop: each attempt power-cycles, runs the "
                         "tethered chain, fastboot continue, and watches for the Echo Studio Linux "
                         "console; retries on early-boot reset/timeout until success (up to --attempts)")
    ap.add_argument("--attempts", type=int, default=8,
                    help="with --boot-techo5, maximum power-cycle attempts (default 8)")
    ap.add_argument("--techo5-timeout", type=float, default=15.0,
                    help="with --boot-techo5, seconds after fastboot continue to wait for the "
                         "Echo Studio Linux USB console (default 15)")
    ap.add_argument("--fastboot-timeout", type=float, default=30.0,
                    help="with --boot-techo5, seconds to wait for fastboot after stage3 (default 30)")
    ap.add_argument("--fastboot-settle", type=float, default=0.5,
                    help="with --boot-techo5, seconds to let LK fastboot settle before continue (default 0.5)")
    ap.add_argument("--fastboot-cmd", default="fastboot",
                    help="fastboot executable for --boot-techo5 (default: fastboot)")
    ap.add_argument("--fastboot-continue-timeout", type=float, default=8.0,
                    help="with --boot-techo5, timeout for the fastboot continue command (default 8)")
    ap.add_argument("--manual-power-cycle", action="store_true",
                    help="with --boot-techo5, prompt for a manual power-cycle (Action "
                         "held) instead of using plug.py/--power-cycle-cmd")
    ap.add_argument("--accept-rescue", action="store_true",
                    help="with --boot-techo5, treat the rescue console product "
                         "('Echo Studio Linux rescue') as success; use only for the "
                         "first boot when no rootfs store exists yet")
    ap.add_argument("--no-notify", action="store_true",
                    help="suppress desktop notifications/sounds (terminal messages remain)")
    args = ap.parse_args()
    global NOTIFY_ENABLED
    NOTIFY_ENABLED = not args.no_notify
    if args.boot_techo5 and args.attempts < 1:
        sys.exit("--attempts must be at least 1")

    stage1_path = args.kit / STAGE1
    if not stage1_path.is_file():
        sys.exit(f"missing {stage1_path}")
    stage1 = stage1_path.read_bytes()
    check_stage(data=stage1, label="stage1.bin", wanted=STAGE1_SHA256)
    stage3 = args.stage3.read_bytes()
    print(f"stage3: {args.stage3} ({len(stage3)} B), sha256 {hashlib.sha256(stage3).hexdigest()}", flush=True)
    print(f"stage1: verified, sha256 {STAGE1_SHA256}", flush=True)

    preloader = None
    if args.boot0 is not None:
        boot0 = args.boot0.read_bytes()
        if len(boot0) < PRELOADER_OFFSET + PRELOADER_LEN:
            sys.exit(f"{args.boot0} is too small to hold the preloader slice")
        preloader = boot0[PRELOADER_OFFSET:PRELOADER_OFFSET + PRELOADER_LEN]
        print(f"preloader slice: {len(preloader)} B from {args.boot0} @0x{PRELOADER_OFFSET:x}, "
              f"first word {int.from_bytes(preloader[:4], 'little'):#010x}", flush=True)

    if args.boot_techo5:
        if args.loop:
            sys.exit("--boot-techo5 and --loop are separate modes; use one or the other")
        return run_boot_techo5(args, stage1, stage3, preloader)

    start = time.monotonic()
    if not args.no_initial_cycle:
        power_cycle(args.power_cycle_cmd, start, cold=args.cold,
                    cold_seconds=args.cold_seconds)
    bootrom = wait_for_bootrom(args.bootrom_timeout, start, args.power_cycle_cmd,
                               allow_existing=False, cold=args.cold,
                               cold_seconds=args.cold_seconds)
    cycle = 0
    while True:
        cycle += 1
        if args.loop:
            print(f"\n=== cycle {cycle} ===", flush=True)
        try:
            if cycle > 1:
                time.sleep(0.8)
            print(f"[{time.monotonic() - start:8.2f}s] disabling watchdog, running kamakiri stage1...", flush=True)
            bootrom.disable_watchdog()
            kamakiri.start_stage1(bootrom=bootrom, stage1=stage1)
            print(f"[{time.monotonic() - start:8.2f}s] uploading stage3 to {LOAD_ADDR:#x}...", flush=True)
            bootrom.port.write(
                data=framed(arguments=(LOAD_ADDR, len(stage3)), command=DonutCommand.LOAD_STAGE2)
            )
            bootrom.port.write(data=stage3)
            ack = bootrom.read_exactly(label="stage3 load ack", length=len(ACKNOWLEDGEMENT))
            if ack != ACKNOWLEDGEMENT:
                print(f"stage3 load ack mismatch: {ack.hex()}", flush=True)
                if not args.loop:
                    return 2
                raise UsbdlError("stage3 load ack mismatch")
            print(f"[{time.monotonic() - start:8.2f}s] stage3 accepted; starting it -> patched preloader", flush=True)
            bootrom.port.write(data=framed(arguments=(LOAD_ADDR,), command=DonutCommand.START_STAGE2))
        except (UsbdlError, OSError) as error:
            print(f"failed before stage3 started: {error}", flush=True)
            if not args.loop:
                return 3
            result = "error"
        else:
            print(f"[{time.monotonic() - start:8.2f}s] watching USB for {args.seconds:g}s "
                  "(expect BootROM gone -> 0e8d:2000 preloader -> ... -> 0e8d:2008 Fire OS, "
                  "or fastboot/TWRP):", flush=True)
            time.sleep(0.05)
            result = watch(args.seconds, start, bootrom.port, preloader,
                           stop_on_reset=args.loop)
            print(f"watch ended ({result})", flush=True)
        with contextlib.suppress(Exception):
            bootrom.port.close()
        sys.stdout.flush()
        if not args.loop:
            break
        if args.runs and cycle >= args.runs:
            break
        if args.cold:
            power_cycle(args.power_cycle_cmd, start, cold=True,
                        cold_seconds=args.cold_seconds)
            bootrom = wait_for_bootrom(args.bootrom_timeout, start, args.power_cycle_cmd,
                                       allow_existing=False, cold=True,
                                       cold_seconds=args.cold_seconds)
        elif result == "reset":
            bootrom = wait_for_bootrom(args.bootrom_timeout, start, args.power_cycle_cmd,
                                       allow_existing=True, cold=False,
                                       cold_seconds=args.cold_seconds)
        else:
            # safety net: payload/loop timed out without a WDT reset -> hard cycle
            power_cycle(args.power_cycle_cmd, start, cold=False,
                        cold_seconds=args.cold_seconds)
            bootrom = wait_for_bootrom(args.bootrom_timeout, start, args.power_cycle_cmd,
                                       allow_existing=False, cold=False,
                                       cold_seconds=args.cold_seconds)
    # The USB handle belongs to a device that may have re-enumerated; skip pyusb teardown.
    os._exit(0)


if __name__ == "__main__":
    raise SystemExit(main())
