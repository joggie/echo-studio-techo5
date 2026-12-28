#!/usr/bin/env python3
"""Restore the four areas changed by the donor-preloader untethered (koboreru)
route on an Echo Studio (octave), using your own verified full backup, through
BootROM + kamakiri stage2 with full readback SHA256 checks.

It restores these in order:

  * tee1   your backup tee1.img (stock TEE image)
  * expdb  your backup expdb.img (stock-empty, or whatever is in your backup)
  * lk_b   stock lk_b.img from your backup, or --lk-image <built kaeru lk_b>
           to go back to the tethered techo5 kaeru layout
  * boot0  your backup boot0.bin (stock preloader) in the BOOT0 area

It does not touch misc, boot_b, swdl, slot A (lk_a, boot_a, system_a), tee2,
kb/dkb, persist, cache, userdata or RPMB. It only reads the RPMB
anti-rollback block and never writes it. --check-ar-only does that read-only
check and exits without writing anything.

Power-cycle with the Action button held when the script starts waiting for
BootROM mode (0e8d:0003).

Examples (from the firebreak checkout environment):

  cd "$FIREBREAK"
  # back to the pre-untethered tethered techo5 state (needs your built kaeru lk_b):
  uv run python "$REPO/tools/octave_restore_untethered.py" \\
      --backup-dir "$BACKUP" --kit "$KIT" \\
      --lk-image "$BUILD/octave-kaeru-lk_b.bin"

  # back to stock lk_b / stock Fire OS base:
  uv run python "$REPO/tools/octave_restore_untethered.py" \\
      --backup-dir "$BACKUP" --kit "$KIT"

  # read-only anti-rollback check:
  uv run python "$REPO/tools/octave_restore_untethered.py" \\
      --backup-dir "$BACKUP" --kit "$KIT" --check-ar-only
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import pathlib
import struct
import time

from firebreak.emmc import EmmcArea
from firebreak.kamakiri.donut_v1_0_0 import (
    MAXIMUM_BLOCKS,
    STAGE1_SHA256,
    Client,
    check_stage,
    start_stage2,
)
from firebreak.mediatek import kamakiri
from firebreak.mediatek.libusb import open_bootrom
from firebreak.mediatek.usbdl import Bootrom

BLOCK = 512
BOOT0_SIZE = 4194304
TEE1_SIZE = 5242880
EXPDB_SIZE = 10485760
LK_B_SIZE = 1048576
TEE1_LBA = 8192
EXPDB_LBA = 30720
LK_B_LBA = 18432


def wait_bootrom(timeout: float) -> Bootrom:
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        try:
            port = open_bootrom()
            b = Bootrom(port=port)
            b.handshake()
            if b.hardware_code() != 0x8167:
                raise SystemExit("unexpected hardware code; refusing")
            return b
        except Exception:
            time.sleep(0.1)
    raise SystemExit("no BootROM appeared")


def exploit(b: Bootrom, kit: pathlib.Path) -> Client:
    s1 = (kit / "brom-payload/stage1/stage1.bin").read_bytes()
    s2 = (kit / "brom-payload/stage2/stage2.bin").read_bytes()
    check_stage(data=s1, label="stage1", wanted=STAGE1_SHA256)
    check_stage(data=s2, label="stage2", wanted=Client.SHA256)
    b.disable_watchdog()
    kamakiri.start_stage1(bootrom=b, stage1=s1)
    return start_stage2(stage1=b, stage2=s2)


def read_blocks(c: Client, first: int, count: int, label: str = "") -> bytes:
    out = bytearray()
    i = first
    rem = count
    since = 0
    done = 0
    while rem:
        n = min(MAXIMUM_BLOCKS, rem)
        out += c.read_blocks(count=n, index=i)
        i += n
        rem -= n
        since += n
        done += n
        if since >= 2048:
            c.kick()
            since = 0
        if label and (done // 4096) != ((done - n) // 4096):
            print(f"  read {label}: {done * BLOCK // 1048576} MiB / "
                  f"{count * BLOCK // 1048576} MiB", flush=True)
    return bytes(out)


def write_blocks(c: Client, first: int, data: bytes, label: str = "") -> None:
    assert len(data) % BLOCK == 0
    total = len(data) // BLOCK
    done = 0
    since = 0
    while done < total:
        n = min(MAXIMUM_BLOCKS, total - done)
        c.write_blocks(data=data[done * BLOCK:(done + n) * BLOCK], index=first + done)
        done += n
        since += n
        if since >= 2048:
            c.kick()
            since = 0
        if label and (done // 4096) != ((done - n) // 4096):
            print(f"  write {label}: {done * BLOCK // 1048576} MiB / "
                  f"{total * BLOCK // 1048576} MiB", flush=True)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def parse_ar_block(rpmb: bytes) -> dict | None:
    if len(rpmb) < 16 or rpmb[:4] != b"AMZN":
        return None
    words = struct.unpack_from("<8H", rpmb, 0)
    s = sum(words[:7])
    while s >> 16:
        s = (s >> 16) + (s & 0xFFFF)
    calc = (~s) & 0xFFFF
    return {
        "hdr": words[2], "rsvd": words[3], "pl": words[4], "tee": words[5],
        "lk": words[6], "stored_cksum": words[7], "calc_cksum": calc,
        "valid": words[7] == calc,
    }


def read_ar(live: Client, *, required: bool) -> dict | None:
    try:
        rpmb = live.read_rpmb()
    except Exception as error:
        msg = f"could not read RPMB block0 read-only: {error}"
        if required:
            raise SystemExit(msg)
        print(f"WARNING: {msg}", flush=True)
        return None
    ar = parse_ar_block(rpmb)
    if ar is None:
        msg = "RPMB block0 is not a valid AMZN anti-rollback block"
        if required:
            raise SystemExit(msg)
        print(f"WARNING: {msg}", flush=True)
        return None
    print(f"RPMB stored hdr={ar['hdr']:#06x} PL={ar['pl']:#06x} TEE={ar['tee']:#06x} "
          f"LK={ar['lk']:#06x} checksum={ar['stored_cksum']:#06x} "
          f"({'valid' if ar['valid'] else 'BAD CHECKSUM'})", flush=True)
    return ar


def load_backup_image(backup: pathlib.Path, manifest: dict, name: str, filename: str,
                      size: int) -> tuple[bytes, str]:
    info = manifest.get("partitions", {}).get(name)
    if not info:
        raise SystemExit(f"{backup}/manifest.json has no {name} partition entry")
    path = backup / filename
    if not path.is_file():
        raise SystemExit(f"missing backup file: {path}")
    data = path.read_bytes()
    if len(data) != size:
        raise SystemExit(f"{path}: size {len(data)} != expected {size}")
    got = sha256(data)
    if got != info.get("sha256"):
        raise SystemExit(f"{path}: sha256 {got} != manifest.json {info.get('sha256')}")
    return data, got


def load_boot0_backup(backup: pathlib.Path, manifest: dict) -> tuple[bytes, str]:
    info = manifest.get("areas", {}).get("BOOT0")
    if not info:
        raise SystemExit(f"{backup}/manifest.json has no BOOT0 area entry")
    path = backup / "boot0.bin"
    if not path.is_file():
        raise SystemExit(f"missing backup file: {path}")
    data = path.read_bytes()
    if len(data) != BOOT0_SIZE:
        raise SystemExit(f"{path}: size {len(data)} != expected {BOOT0_SIZE}")
    got = sha256(data)
    if got != info.get("sha256"):
        raise SystemExit(f"{path}: sha256 {got} != manifest.json {info.get('sha256')}")
    return data, got


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--backup-dir", type=pathlib.Path,
                    default=pathlib.Path(os.environ.get("OCTAVE_BACKUP_DIR", "backup")),
                    help="your own verified full backup directory")
    ap.add_argument("--kit", type=pathlib.Path,
                    default=pathlib.Path(os.environ.get("OCTAVE_KAMAKIRI_KIT", "kamakiri")),
                    help="unpacked kamakiri kit root holding brom-payload/")
    ap.add_argument("--lk-image", type=pathlib.Path, default=None,
                    help="optional built kaeru lk_b image (octave-kaeru-lk_b.bin) to restore "
                         "the tethered techo5 state instead of stock lk_b from backup")
    ap.add_argument("--check-ar-only", action="store_true",
                    help="only read and print RPMB block0 anti-rollback fields; write nothing")
    ap.add_argument("--timeout", type=float, default=180.0)
    args = ap.parse_args(argv)

    images: list[tuple[str, str, int, int, bytes, str]] = []
    # (name, kind, lba, size, data, sha) with kind 'user' or 'boot0'
    if not args.check_ar_only:
        backup = args.backup_dir
        manifest = json.loads((backup / "manifest.json").read_text())
        tee1, tee1_sha = load_backup_image(backup, manifest, "tee1", "tee1.img", TEE1_SIZE)
        expdb, expdb_sha = load_backup_image(backup, manifest, "expdb", "expdb.img", EXPDB_SIZE)
        boot0, boot0_sha = load_boot0_backup(backup, manifest)
        if args.lk_image:
            raw = args.lk_image.read_bytes()
            if not 0 < len(raw) <= LK_B_SIZE:
                raise SystemExit(f"{args.lk_image}: size {len(raw)} not in 1..{LK_B_SIZE}")
            if struct.unpack_from("<I", raw, 0)[0] != 0x58881688:
                raise SystemExit(f"{args.lk_image}: not a MediaTek LK image")
            lk_b = raw + b"\0" * (LK_B_SIZE - len(raw))
            lk_sha = sha256(lk_b)
            lk_source = f"{args.lk_image} (built kaeru lk_b)"
        else:
            lk_b, lk_sha = load_backup_image(backup, manifest, "lk_b", "lk_b.img", LK_B_SIZE)
            lk_source = "backup stock lk_b.img"
        print(f"backup OK: tee1  {TEE1_SIZE} B sha256 {tee1_sha}", flush=True)
        print(f"backup OK: expdb {EXPDB_SIZE} B sha256 {expdb_sha}", flush=True)
        print(f"backup OK: boot0 {BOOT0_SIZE} B sha256 {boot0_sha}", flush=True)
        print(f"LK source: {lk_source} sha256 {lk_sha}", flush=True)
        images = [
            ("tee1", "user", TEE1_LBA, TEE1_SIZE, tee1, tee1_sha),
            ("expdb", "user", EXPDB_LBA, EXPDB_SIZE, expdb, expdb_sha),
            ("lk_b", "user", LK_B_LBA, LK_B_SIZE, lk_b, lk_sha),
            ("boot0", "boot0", 0, BOOT0_SIZE, boot0, boot0_sha),
        ]

    print("waiting for BootROM (0e8d:0003)...", flush=True)
    b = wait_bootrom(args.timeout)
    print("BootROM ready; exploiting...", flush=True)
    live = exploit(b, args.kit)
    try:
        print("--- read-only RPMB block0 anti-rollback check ---", flush=True)
        ar = read_ar(live, required=args.check_ar_only)
        if args.check_ar_only:
            print("RPMB_AR_READ_OK", flush=True)
            return 0
        if ar is not None and not ar["valid"]:
            print("WARNING: RPMB block0 checksum is invalid; restore will still restore flash, "
                  "but do not let the preloader write RPMB.", flush=True)

        for name, kind, lba, size, data, expected_sha in images:
            if kind == "boot0":
                print(f"=== restoring {name} in BOOT0 area ({len(data)} B) ===", flush=True)
                live.switch_partition(partition=EmmcArea.BOOT0)
                first = 0
            else:
                print(f"=== restoring {name} at LBA {lba} ({len(data)} B) ===", flush=True)
                live.switch_partition(partition=EmmcArea.USER)
                first = lba
            t0 = time.monotonic()
            write_blocks(live, first, data, label=name)
            back = read_blocks(live, first, len(data) // BLOCK, label=name)
            got = sha256(back)
            if back != data or got != expected_sha:
                raise SystemExit(f"READBACK_MISMATCH {name}: got {got} expected {expected_sha}")
            print(f"RESTORED {name}: readback SHA256 MATCH in {time.monotonic() - t0:.1f}s {got}",
                  flush=True)

        print("UNTETHERED_RESTORE_OK", flush=True)
        if args.lk_image:
            print("Next: power-cycle through the tethered handbook "
                  "(tools/octave_tethered_boot.py --boot-techo5) to boot tethered techo5.",
                  flush=True)
        else:
            print("Next: power-cycle normally without Action held to boot stock Fire OS; "
                  "for full stock/userdata cleanup follow docs/revert.md.", flush=True)
    finally:
        with contextlib.suppress(Exception):
            live.port.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
