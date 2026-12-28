#!/usr/bin/env python3
"""Install the donor-preloader untethered (koboreru) boot chain on an Echo Studio
(octave) through BootROM + kamakiri stage2, with full readback verification.

You need your own genuine pre-2023 octave preloader with the old
check_part_overlapped primitive intact, plus a matching old TEE image. The
repository hosts no preloader, TEE, LK or crafted image. This tool only writes
images you built from your own inputs.

It writes only these four areas, in this order:

  * tee1   your locally built crafted TEE image (untethered/build_tee.py)
  * expdb  your locally built kaeru LK image (untethered/build_kaeru_expdb.sh)
  * lk_b   your own stock signed lk_b.img from your verified backup
  * boot0  your own donor pre-2023 boot0 image (or --preloader-image placed at
           offset 0x800 over your own backup boot0 header)

It never writes lk_a, boot_a, system_a, tee2, boot_b, misc, swdl, kb/dkb,
persist, cache, userdata or RPMB. RPMB anti-rollback counters only go up, so
treat them as a one-way door. The tool reads RPMB block 0 read-only, checks
the checksum and requires --ar-versions to match the stored (PL, TEE, LK)
versions exactly. Otherwise it refuses to write.

Run it from the firebreak checkout with its Python environment so firebreak is
importable:

  cd "$FIREBREAK"
  uv run python "$REPO/tools/octave_write_untethered.py" \\
      --backup-dir "$BACKUP" --kit "$KIT" \\
      --boot0-image "$WORK/donor/boot0.img" \\
      --tee-image "$BUILD/tee1-crafted.img" \\
      --expdb-image "$BUILD/octave-kaeru-expdb.bin" \\
      --ar-versions 0x0001,0x0001,0x0001

Power-cycle with the Action button held when the script starts waiting for
BootROM mode (0e8d:0003).
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import pathlib
import struct
import sys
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
GFH_MAGIC = 0x014D4D4D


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


def parse_ar_versions(text: str) -> tuple[int, int, int]:
    parts = [p.strip() for p in text.replace(",", " ").split()]
    if len(parts) != 3:
        raise SystemExit("--ar-versions needs three values: PL,TEE,LK (e.g. 0x0001,0x0001,0x0001)")
    vals = tuple(int(p, 0) for p in parts)
    if any(v < 0 or v > 0xFFFF for v in vals):
        raise SystemExit("--ar-versions values must fit in 16 bits")
    return vals  # type: ignore[return-value]


def parse_ar_block(rpmb: bytes) -> dict | None:
    if len(rpmb) < 16 or rpmb[:4] != b"AMZN":
        return None
    words = struct.unpack_from("<8H", rpmb, 0)
    hdr = words[2]
    rsvd = words[3]
    pl, tee, lk = words[4], words[5], words[6]
    stored_ck = words[7]
    s = sum(words[:7])
    while s >> 16:
        s = (s >> 16) + (s & 0xFFFF)
    calc = (~s) & 0xFFFF
    return {
        "hdr": hdr, "rsvd": rsvd, "pl": pl, "tee": tee, "lk": lk,
        "stored_cksum": stored_ck, "calc_cksum": calc,
        "valid": stored_ck == calc,
    }


def load_verified(path: pathlib.Path, expected_sha: str, size: int | None = None) -> bytes:
    if not path.is_file():
        raise SystemExit(f"missing file: {path}")
    data = path.read_bytes()
    if size is not None and len(data) != size:
        raise SystemExit(f"{path}: size {len(data)} != expected {size}")
    got = sha256(data)
    if got != expected_sha:
        raise SystemExit(f"{path}: sha256 {got} != expected {expected_sha}")
    return data


def load_stock_lk(backup: pathlib.Path, manifest: dict) -> tuple[bytes, int]:
    info = manifest.get("partitions", {}).get("lk_b")
    if not info:
        raise SystemExit(f"{backup}/manifest.json has no lk_b partition entry")
    data = load_verified(backup / "lk_b.img", info["sha256"], LK_B_SIZE)
    if len(data) < 0x200:
        raise SystemExit("backup lk_b.img is too small")
    magic, dsize = struct.unpack_from("<II", data, 0)
    if magic != 0x58881688:
        raise SystemExit("backup lk_b.img does not start with MediaTek image magic 0x58881688")
    if 0x200 + dsize > len(data):
        raise SystemExit("backup lk_b.img header data_size is out of range")
    image = data[0x200:0x200 + dsize]
    if image[dsize - 0x104:dsize - 0x102] != b"LK":
        raise SystemExit("backup lk_b.img has no LK version trailer")
    lk_version = struct.unpack_from(">H", image, dsize - 0x102)[0]
    return data, lk_version


def load_boot0(args, backup: pathlib.Path, manifest: dict) -> bytes:
    if args.boot0_image and args.preloader_image:
        raise SystemExit("give only one of --boot0-image / --preloader-image")
    if args.boot0_image:
        data = args.boot0_image.read_bytes()
        if len(data) != BOOT0_SIZE:
            raise SystemExit(f"{args.boot0_image}: donor boot0 image must be exactly {BOOT0_SIZE} B")
        if struct.unpack_from("<I", data, 0x800)[0] != GFH_MAGIC:
            raise SystemExit(f"{args.boot0_image}: no preloader GFH at offset 0x800")
        return data
    if args.preloader_image:
        blob = args.preloader_image.read_bytes()
        if not 4 <= len(blob) <= BOOT0_SIZE - 0x800:
            raise SystemExit(f"{args.preloader_image}: preloader blob size out of range")
        if struct.unpack_from("<I", blob, 0)[0] != GFH_MAGIC:
            raise SystemExit(f"{args.preloader_image}: first word is not GFH magic 0x014D4D4D")
        info = manifest.get("areas", {}).get("BOOT0")
        if not info:
            raise SystemExit(f"{backup}/manifest.json has no BOOT0 area entry")
        template = load_verified(backup / "boot0.bin", info["sha256"], BOOT0_SIZE)
        data = bytearray(BOOT0_SIZE)
        data[:0x800] = template[:0x800]  # keep your own EMMC_BOOT header
        data[0x800:0x800 + len(blob)] = blob
        return bytes(data)
    raise SystemExit("supply --boot0-image (4 MiB donor boot0) or --preloader-image")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--backup-dir", type=pathlib.Path,
                    default=pathlib.Path(os.environ.get("OCTAVE_BACKUP_DIR", "backup")),
                    help="your own verified full backup directory (manifest.json, lk_b.img, boot0.bin)")
    ap.add_argument("--kit", type=pathlib.Path,
                    default=pathlib.Path(os.environ.get("OCTAVE_KAMAKIRI_KIT", "kamakiri")),
                    help="unpacked kamakiri kit root holding brom-payload/")
    ap.add_argument("--boot0-image", type=pathlib.Path,
                    help="your own donor 4 MiB boot0 image (pre-2023 preloader GFH at 0x800)")
    ap.add_argument("--preloader-image", type=pathlib.Path,
                    help="alternate: donor preloader blob starting with GFH magic; placed at "
                         "boot0 offset 0x800 over your own backup boot0 header")
    ap.add_argument("--tee-image", required=True, type=pathlib.Path,
                    help="your locally built crafted tee1 image (untethered/build_tee.py)")
    ap.add_argument("--expdb-image", required=True, type=pathlib.Path,
                    help="your locally built kaeru expdb image (untethered/build_kaeru_expdb.sh)")
    ap.add_argument("--ar-versions", required=True,
                    help="stored/current anti-rollback versions PL,TEE,LK to verify against RPMB "
                         "block0, e.g. 0x0001,0x0001,0x0001 (must match exactly)")
    ap.add_argument("--timeout", type=float, default=180.0)
    args = ap.parse_args(argv)

    backup = args.backup_dir
    manifest = json.loads((backup / "manifest.json").read_text())
    stock_lk_b, stock_lk_version = load_stock_lk(backup, manifest)
    ar_pl, ar_tee, ar_lk = parse_ar_versions(args.ar_versions)
    if ar_lk != stock_lk_version:
        raise SystemExit(
            f"--ar-versions LK value {ar_lk:#06x} does not match the stock lk_b.img trailer "
            f"version {stock_lk_version:#06x}; refusing")

    boot0 = load_boot0(args, backup, manifest)
    tee_raw = args.tee_image.read_bytes()
    if not 0 < len(tee_raw) <= TEE1_SIZE:
        raise SystemExit(f"{args.tee_image}: size {len(tee_raw)} not in 1..{TEE1_SIZE}")
    if struct.unpack_from("<I", tee_raw, 0)[0] != 0x58881688:
        raise SystemExit(f"{args.tee_image}: not a MediaTek TEE image (bad magic)")
    tee_image = tee_raw + b"\0" * (TEE1_SIZE - len(tee_raw))

    expdb_raw = args.expdb_image.read_bytes()
    if not 0 < len(expdb_raw) <= EXPDB_SIZE:
        raise SystemExit(f"{args.expdb_image}: size {len(expdb_raw)} not in 1..{EXPDB_SIZE}")
    if struct.unpack_from("<I", expdb_raw, 0)[0] != 0x58881688:
        raise SystemExit(f"{args.expdb_image}: not a MediaTek LK image (bad magic)")
    expdb_image = expdb_raw + b"\0" * (EXPDB_SIZE - len(expdb_raw))

    images = [
        ("tee1", TEE1_LBA, tee_image, TEE1_SIZE),
        ("expdb", EXPDB_LBA, expdb_image, EXPDB_SIZE),
        ("lk_b", LK_B_LBA, stock_lk_b, LK_B_SIZE),
    ]
    for name, lba, data, size in images:
        print(f"payload {name:7s} LBA {lba:7d} {len(data):9d} B sha256 {sha256(data)}", flush=True)
    print(f"payload boot0   BOOT0-area {len(boot0):9d} B sha256 {sha256(boot0)}", flush=True)
    print(f"anti-rollback expected PL/TEE/LK = {ar_pl:#06x}/{ar_tee:#06x}/{ar_lk:#06x}", flush=True)

    print("waiting for BootROM (0e8d:0003)...", flush=True)
    b = wait_bootrom(args.timeout)
    print("BootROM ready; exploiting...", flush=True)
    live = exploit(b, args.kit)
    try:
        # Read-only RPMB block 0 check before touching flash.
        print("--- read-only RPMB block0 anti-rollback check ---", flush=True)
        try:
            rpmb = live.read_rpmb()
        except Exception as error:
            raise SystemExit(
                "could not read RPMB block0 read-only; refusing to write without an AR check: "
                f"{error}")
        ar = parse_ar_block(rpmb)
        if ar is None:
            raise SystemExit("RPMB block0 is not a valid AMZN anti-rollback block; refusing")
        print(f"RPMB stored hdr={ar['hdr']:#06x} PL={ar['pl']:#06x} TEE={ar['tee']:#06x} "
              f"LK={ar['lk']:#06x} checksum={ar['stored_cksum']:#06x}", flush=True)
        if not ar["valid"]:
            raise SystemExit(
                f"RPMB block0 checksum mismatch (stored {ar['stored_cksum']:#06x}, "
                f"calculated {ar['calc_cksum']:#06x}); refusing")
        if ar["hdr"] == 0:
            raise SystemExit("RPMB AR header version is 0; the preloader would write RPMB to "
                             "initialise it (one-way door). Refusing")
        if (ar["pl"], ar["tee"], ar["lk"]) != (ar_pl, ar_tee, ar_lk):
            raise SystemExit(
                f"RPMB_AR_MISMATCH: stored {ar['pl']:#06x}/{ar['tee']:#06x}/{ar['lk']:#06x} "
                f"!= supplied {ar_pl:#06x}/{ar_tee:#06x}/{ar_lk:#06x}. Refusing to write: "
                "do not let the preloader bump RPMB counters; re-check your donor preloader, "
                "stock TEE and stock LK versions")
        print("RPMB_AR_MATCH (read-only check passed; no RPMB write performed)", flush=True)

        live.switch_partition(partition=EmmcArea.USER)
        for name, lba, data, size in images:
            print(f"=== writing {name} at LBA {lba} ({len(data)} B) ===", flush=True)
            t0 = time.monotonic()
            write_blocks(live, lba, data, label=name)
            back = read_blocks(live, lba, len(data) // BLOCK, label=name)
            got = sha256(back)
            if back != data:
                raise SystemExit(f"READBACK_MISMATCH {name}: {got} != {sha256(data)}")
            print(f"WRITTEN {name}: readback SHA256 MATCH in {time.monotonic() - t0:.1f}s {got}",
                  flush=True)

        print(f"=== writing boot0 (BOOT0 area, {len(boot0)} B) ===", flush=True)
        live.switch_partition(partition=EmmcArea.BOOT0)
        t0 = time.monotonic()
        write_blocks(live, 0, boot0, label="boot0")
        back = read_blocks(live, 0, len(boot0) // BLOCK, label="boot0")
        got = sha256(back)
        if back != boot0:
            raise SystemExit(f"READBACK_MISMATCH boot0: {got} != {sha256(boot0)}")
        print(f"WRITTEN boot0: readback SHA256 MATCH in {time.monotonic() - t0:.1f}s {got}",
              flush=True)
        print("UNTETHERED_IMAGES_WRITTEN_OK", flush=True)
        print("Next: power-cycle normally (Action not required; if held, BootROM times out "
              "and continues). Expect preloader 0e8d:2000 then Echo Studio Linux.")
    except SystemExit as error:
        print(f"UNTETHERED_WRITE_REFUSED/FAILED: {error}", flush=True)
        print("No automatic restore was attempted. Keep the unit in BootROM recovery reach: "
              "power-cycle with Action held and run tools/octave_restore_untethered.py.",
              flush=True)
        raise
    finally:
        with contextlib.suppress(Exception):
            live.port.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
