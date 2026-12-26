#!/usr/bin/env python3
"""Read-only full eMMC/GPT dump of the Echo Studio (octave, MT8516) via its BootROM.

This reuses firebreak's own, tested MT8516/donut kamakiri machinery (the SoC-level
handshake + stage1/stage2 payloads are not donut-specific) to get a payload Client,
then ONLY reads: GPT, IDME, boot0/boot1 and the requested partitions. It never
calls write_blocks / write_rpmb / any unlock plan. Nothing is written to the
device. For the full backup needed by this port, pass --all-partitions (the
default --skip omits system_a, system_b, userdata and cache for a quick dump).

Prerequisites
-------------
* The kamakiri-donut-v1.0.0 kit, unpacked, with
  brom-payload/stage1/stage1.bin (sha256 dd5dddcd…) and
  brom-payload/stage2/stage2.bin (sha256 f17b6a7a…). This script verifies both.
* libusb access to the BootROM 0e8d:0003. On Linux firebreak needs NO sudo
  (ELEVATES is macOS-only), but libusb must be allowed to open the port, i.e. a
  udev rule like the installed 0e8d:2000 one:
    SUBSYSTEM=="usb", ATTR{idVendor}=="0e8d", ATTR{idProduct}=="0003", \
        MODE="0660", GROUP="plugdev", TAG+="uaccess", ENV{ID_MM_DEVICE_IGNORE}="1"
  then: sudo udevadm control --reload-rules

Run it with firebreak's interpreter so firebreak + pyusb + libusb are importable:

  cd "$FIREBREAK"
  uv run python "$REPO/tools/octave_brom_dump.py" --kit "$KIT" --out "$BACKUP"

Start it, then: unplug the Studio's barrel power, HOLD the Action button, plug
power back in while holding, and keep holding until it says the bootrom answered.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import pathlib
import struct
import sys
import time

# firebreak's own primitives (run under its venv).
from firebreak.android.gpt import gpt_intact, partition_map
from firebreak.emmc import EmmcArea
from firebreak.kamakiri.donut_v1_0_0 import (
    MAXIMUM_BLOCKS,
    STAGE1_SHA256,
    Client,
    check_stage,
    start_stage2,
)
from firebreak.mediatek import kamakiri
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
    UsbdlError,
)

BLOCK = 512
STAGE1 = "brom-payload/stage1/stage1.bin"
STAGE2 = "brom-payload/stage2/stage2.bin"
HARDWARE_CODE_MT8516 = 0x8167
IDME_MAGIC = b"beefdeed"
BROM_WAIT_SECONDS = 600
BOOT_AREA_CAP = 0x400000  # 4 MiB: standard eMMC boot0/boot1 size on this family.
KICK_EVERY_BYTES = 1 << 20  # kick the watchdog ~every 1 MiB read.

START = time.monotonic()


def stamp() -> str:
    return f"[{time.monotonic() - START:8.2f}s]"


def log(message: str) -> None:
    print(f"{stamp()} {message}", flush=True)


def wait_for_bootrom() -> Bootrom:
    """Poll for 0e8d:0003 and return a handshaken Bootrom, or exit with guidance."""
    log(f"waiting up to {BROM_WAIT_SECONDS}s for the BootROM (0e8d:0003) — "
        "unplug power, HOLD Action, replug while holding.")
    deadline = time.monotonic() + BROM_WAIT_SECONDS
    while True:
        try:
            port = open_bootrom()
            break
        except NotThereError:
            if time.monotonic() >= deadline:
                sys.exit(f"{stamp()} no BootROM appeared in {BROM_WAIT_SECONDS}s.")
            time.sleep(PORT_POLL_INTERVAL)
        except NoAccessError as error:
            sys.exit(
                f"{stamp()} libusb cannot open 0e8d:0003 (permission denied): {error}\n"
                "Add a udev rule for the BootROM port and reload, e.g.:\n"
                '  echo \'SUBSYSTEM=="usb", ATTR{idVendor}=="0e8d", '
                'ATTR{idProduct}=="0003", MODE="0660", GROUP="plugdev", '
                'TAG+="uaccess", ENV{ID_MM_DEVICE_IGNORE}="1"\' '
                "| sudo tee /etc/udev/rules.d/73-octave-brom.rules\n"
                "  sudo udevadm control --reload-rules\n"
                "then re-run and repeat the gesture."
            )
        except (NoLibusbError, NoPyusbError, NotPermittedError) as error:
            sys.exit(f"{stamp()} cannot speak raw USB: {error}")
    log("BootROM appeared; handshaking.")
    client = Bootrom(port=port)
    client.handshake()
    code = client.hardware_code()
    log(f"hardware code = {code:#06x} "
        f"({'MT8516/MT8167 as expected' if code == HARDWARE_CODE_MT8516 else 'UNEXPECTED'})")
    if code != HARDWARE_CODE_MT8516:
        with contextlib.suppress(Exception):
            client.port.close()
        sys.exit(f"{stamp()} refusing to continue: not an MT8516 BootROM.")
    return client


def exploit(bootrom: Bootrom, kit: pathlib.Path) -> Client:
    stage1 = (kit / STAGE1).read_bytes()
    stage2 = (kit / STAGE2).read_bytes()
    check_stage(data=stage1, label="stage1.bin", wanted=STAGE1_SHA256)
    check_stage(data=stage2, label="stage2.bin", wanted=Client.SHA256)
    log(f"payloads verified (stage1 {len(stage1)} B, stage2 {len(stage2)} B); "
        "disabling watchdog and running the exploit.")
    bootrom.disable_watchdog()
    kamakiri.start_stage1(bootrom=bootrom, stage1=stage1)
    live = start_stage2(stage1=bootrom, stage2=stage2)
    log("stage2 running: read-only payload Client is live.")
    return live


def read_area(
    live: Client, *, first: int, sectors: int, path: pathlib.Path, label: str
) -> str:
    """Read `sectors` 512-byte blocks starting at `first`, stream to file, return sha256."""
    digest = hashlib.sha256()
    since_kick = 0
    done = 0
    last_report = time.monotonic()
    with path.open("wb") as handle:
        index = first
        remaining = sectors
        while remaining:
            count = min(MAXIMUM_BLOCKS, remaining)
            data = live.read_blocks(count=count, index=index)
            handle.write(data)
            digest.update(data)
            index += count
            remaining -= count
            done += len(data)
            since_kick += len(data)
            if since_kick >= KICK_EVERY_BYTES:
                live.kick()
                since_kick = 0
            now = time.monotonic()
            if now - last_report >= 5:
                pct = 100 * done / (sectors * BLOCK) if sectors else 100
                log(f"  {label}: {done / 1048576:.1f}/{sectors * BLOCK / 1048576:.1f} MiB "
                    f"({pct:.0f}%)")
                last_report = now
    hexd = digest.hexdigest()
    log(f"  {label}: {done} bytes, sha256 {hexd} -> {path.name}")
    return hexd


def dump(live: Client, out: pathlib.Path, *, skip: set[str], only: set[str] | None,
         full_user: bool) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    manifest: dict = {"block_size": BLOCK, "areas": {}, "gpt": {}}

    # --- GPT (user area, first 34 sectors: MBR + header + 128 entries) ---
    live.switch_partition(partition=EmmcArea.USER)
    gpt_raw = live.read_blocks(count=34, index=0)
    (out / "gpt-user-lba0-33.bin").write_bytes(gpt_raw)
    header = gpt_raw[BLOCK : 2 * BLOCK]
    entries = gpt_raw[2 * BLOCK : 2 * BLOCK + 128 * 128]
    intact = gpt_intact(entries=entries, header=header)
    log(f"GPT header 'EFI PART' + CRC intact: {intact}")
    parts = partition_map(entries=entries) if header[:8] == b"EFI PART" else {}
    backup_lba = struct.unpack("<Q", header[32:40])[0] if header[:8] == b"EFI PART" else 0
    total_sectors = backup_lba + 1 if backup_lba else 0
    manifest["gpt"] = {
        "intact": intact,
        "backup_lba": backup_lba,
        "total_sectors": total_sectors,
        "total_bytes": total_sectors * BLOCK,
        "partitions": {
            name: {"first": p.first, "sectors": p.sectors, "bytes": p.size}
            for name, p in parts.items()
        },
    }
    log(f"GPT: {len(parts)} partitions, device user area = "
        f"{total_sectors} sectors ({total_sectors * BLOCK / 1073741824:.2f} GiB)")
    for name, p in parts.items():
        log(f"    {name:16s} first={p.first:<10d} sectors={p.sectors:<10d} "
            f"{p.size / 1048576:.1f} MiB")

    # --- IDME (boot1, first 64 blocks) ---
    live.switch_partition(partition=EmmcArea.BOOT1)
    idme = live.read_blocks(count=64, index=0)
    (out / "boot1-idme-head.bin").write_bytes(idme)
    has_magic = idme.startswith(IDME_MAGIC)
    log(f"IDME (boot1): starts with {IDME_MAGIC.decode()}: {has_magic}")
    manifest["idme"] = {"magic": has_magic}
    log("    IDME head saved; inspect it locally (device identifiers are not printed)")

    # --- boot0 / boot1 full (capped at the standard 4 MiB) ---
    for area, fname in ((EmmcArea.BOOT0, "boot0.bin"), (EmmcArea.BOOT1, "boot1.bin")):
        live.switch_partition(partition=area)
        sectors = BOOT_AREA_CAP // BLOCK
        try:
            manifest["areas"][area.name] = {
                "bytes": sectors * BLOCK,
                "sha256": read_area(live, first=0, sectors=sectors,
                                    path=out / fname, label=area.name),
            }
        except (UsbdlError, OSError) as error:
            log(f"  {area.name}: stopped early ({error})")

    # --- per-partition dump (user area), smallest first so the quick wins land early ---
    live.switch_partition(partition=EmmcArea.USER)
    manifest["partitions"] = {}
    ordered = sorted(parts.items(), key=lambda kv: kv[1].sectors)
    for name, p in ordered:
        if only and name not in only:
            continue
        if name in skip:
            log(f"  skip {name} ({p.size / 1048576:.1f} MiB) — in skip set")
            continue
        safe = name.replace("/", "_")
        manifest["partitions"][name] = {
            "first": p.first,
            "sectors": p.sectors,
            "bytes": p.size,
            "sha256": read_area(live, first=p.first, sectors=p.sectors,
                                path=out / f"{safe}.img", label=name),
        }

    # --- optional full raw user-area image (the slow, complete backup) ---
    if full_user and total_sectors:
        log(f"full user-area image: {total_sectors * BLOCK / 1073741824:.2f} GiB "
            "(slow; Ctrl-C leaves everything above saved).")
        manifest["areas"]["USER"] = {
            "bytes": total_sectors * BLOCK,
            "sha256": read_area(live, first=0, sectors=total_sectors,
                                path=out / "user-area.img", label="USER"),
        }

    return manifest


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--kit", required=True, type=pathlib.Path,
                    help="unpacked kamakiri kit root (the dir holding brom-payload/)")
    ap.add_argument("--out", required=True, type=pathlib.Path, help="output directory")
    ap.add_argument("--skip", default="system_a,system_b,userdata,cache",
                    help="comma-separated GPT partitions NOT to dump "
                    "(default: the OTA-known OS slots, plus private/ephemeral data)")
    ap.add_argument("--only", default=None,
                    help="comma-separated: dump ONLY these GPT partitions")
    ap.add_argument("--all-partitions", dest="skip_none", action="store_true",
                    help="dump every GPT partition (override --skip)")
    ap.add_argument("--full-user", action="store_true",
                    help="also take the complete raw user-area image (~7 GiB, slow)")
    args = ap.parse_args()
    skip = set() if args.skip_none else {s for s in args.skip.split(",") if s}
    only = {s for s in args.only.split(",") if s} if args.only else None

    for rel in (STAGE1, STAGE2):
        if not (args.kit / rel).is_file():
            sys.exit(f"missing {args.kit / rel}; is --kit the kit root (holding brom-payload/)?")

    bootrom = wait_for_bootrom()
    try:
        live = exploit(bootrom, args.kit)
    except (UsbdlError, OSError, HandshakeTimeoutError) as error:
        with contextlib.suppress(Exception):
            bootrom.port.close()
        sys.exit(f"{stamp()} exploit failed: {error}. Power-cycle the Studio and retry.")

    try:
        manifest = dump(live, args.out, skip=skip, only=only, full_user=args.full_user)
    except KeyboardInterrupt:
        log("interrupted; partial dump kept.")
        manifest = {"interrupted": True}
    finally:
        with contextlib.suppress(Exception):
            live.port.close()

    (args.out / "manifest.json").write_text(json.dumps(manifest, indent=2))
    log(f"done. wrote {args.out}/manifest.json")
    log("power-cycle the Studio WITHOUT holding a button to return it to Fire OS.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
