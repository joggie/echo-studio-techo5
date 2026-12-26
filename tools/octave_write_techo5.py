#!/usr/bin/env python3
"""Write the permanent tethered techo5 partitions to an Echo Studio (octave)
through the BootROM + kamakiri stage2, with full readback SHA256 verification.

Writes ONLY these five partitions:

  * misc    generated BCB: slot A prio 14, slot B prio 15, active slot B, zeroed
  * expdb   your stock expdb.img (expected empty)
  * swdl    your stock swdl.img (expected empty)
  * boot_b  your built boot-octave-techo5.img (padded to 16 MiB)
  * lk_b    your built kaeru lk_b image (padded to 1 MiB)

Never touches boot0/boot1/preloader, slot A (lk_a, boot_a, system_a),
system_b, kb/dkb, tee1/tee2, persist, cache, or userdata.

Run from the firebreak checkout with its Python environment so firebreak is
importable:

  cd "$FIREBREAK"
  uv run python "$REPO/tools/octave_write_techo5.py" \\
      --backup-dir "$BACKUP" --kit "$KIT" \\
      --boot-image "$BUILD/boot-octave-techo5.img" \\
      --lk-image "$BUILD/octave-kaeru-lk_b.bin"

The device must enter BootROM mode (0e8d:0003): power-cycle with the Action
button held when the script starts waiting.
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
MISC_SIZE = 524288
BOOT_SIZE = 16777216
LK_SIZE = 1048576
EXP_SIZE = 10485760
SWDL_SIZE = 33554432

PARTITIONS = [
    # name, LBA, partition size bytes
    ("misc", 51200, MISC_SIZE),
    ("expdb", 30720, EXP_SIZE),
    ("swdl", 150528, SWDL_SIZE),
    ("boot_b", 117760, BOOT_SIZE),
    ("lk_b", 18432, LK_SIZE),
]
BCB_OFFSET = 0x360
BCB_MAGIC = 0x42424100


def make_misc() -> bytes:
    """Empty misc image with Amazon/MTK BCB: slot A prio 14, slot B prio 15,
    both marked successful, so the preloader/LK select slot B (techo5)."""
    data = bytearray(MISC_SIZE)
    struct.pack_into("<I", data, BCB_OFFSET, BCB_MAGIC)
    data[BCB_OFFSET + 4] = 1  # version
    data[BCB_OFFSET + 5] = (1 << 7) | 14  # slot A: success=1, prio=14, tries=0
    data[BCB_OFFSET + 6] = (1 << 7) | 15  # slot B: success=1, prio=15, tries=0
    return bytes(data)


def wait_bootrom(timeout: float = 180.0) -> Bootrom:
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


def read_blocks(c, first: int, count: int, label: str = "") -> bytes:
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


def write_blocks(c, first: int, data: bytes, label: str = "") -> None:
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


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--backup-dir", required=True, type=pathlib.Path,
                    help="your own verified full backup directory")
    ap.add_argument("--kit", type=pathlib.Path,
                    default=pathlib.Path(os.environ.get("OCTAVE_KAMAKIRI_KIT", "kamakiri")),
                    help="kamakiri checkout/build root holding brom-payload/")
    ap.add_argument("--boot-image", required=True, type=pathlib.Path,
                    help="built boot-octave-techo5.img")
    ap.add_argument("--lk-image", required=True, type=pathlib.Path,
                    help="built kaeru lk_b image (octave-kaeru-lk_b.bin)")
    args = ap.parse_args(argv)

    backup = args.backup_dir
    manifest = json.loads((backup / "manifest.json").read_text())
    images: list[tuple[str, int, bytes, str]] = []

    def add(name: str, lba: int, size: int, data: bytes, source: str) -> None:
        if len(data) > size:
            raise SystemExit(f"{name}: image {len(data)} B exceeds partition {size} B")
        data = data + b"\0" * (size - len(data))
        sha = hashlib.sha256(data).hexdigest()
        print(f"payload {name:7s} LBA {lba:7d} {len(data):9d} B "
              f"(from {source}) sha256 {sha}", flush=True)
        images.append((name, lba, data, sha))

    misc = make_misc()
    add("misc", 51200, MISC_SIZE, misc, "generated BCB slot B active")

    for name, lba, size in PARTITIONS:
        if name not in ("expdb", "swdl"):
            continue
        p = backup / f"{name}.img"
        if not p.is_file():
            raise SystemExit(f"missing {p} in your backup")
        raw = p.read_bytes()
        if len(raw) != size:
            raise SystemExit(f"{p}: size {len(raw)} != expected {size}")
        info = manifest.get("partitions", {}).get(name)
        if info:
            if info.get("bytes") != size or \
                    info.get("sha256") != hashlib.sha256(raw).hexdigest():
                raise SystemExit(f"{p}: does not match manifest.json")
        add(name, lba, size, raw, p.name)

    boot = args.boot_image.read_bytes()
    if len(boot) < 64 or boot[:8] != b"ANDROID!":
        raise SystemExit(f"{args.boot_image}: not an Android boot image")
    add("boot_b", 117760, BOOT_SIZE, boot, args.boot_image.name)

    lk = args.lk_image.read_bytes()
    if len(lk) < 512 or struct.unpack_from("<I", lk, 0)[0] != 0x58881688:
        raise SystemExit(f"{args.lk_image}: not a MediaTek LK image")
    add("lk_b", 18432, LK_SIZE, lk, args.lk_image.name)

    print("waiting for BootROM (0e8d:0003)...", flush=True)
    b = wait_bootrom()
    print("BootROM ready; exploiting...", flush=True)
    live = exploit(b, args.kit)
    print("stage2 live; switching to USER...", flush=True)
    live.switch_partition(partition=EmmcArea.USER)
    for name, lba, data, sha in images:
        print(f"=== writing {name} at LBA {lba} ({len(data)} B) ===", flush=True)
        t0 = time.monotonic()
        write_blocks(live, lba, data, label=name)
        back = read_blocks(live, lba, len(data) // BLOCK, label=name)
        got = hashlib.sha256(back).hexdigest()
        if got != sha:
            raise SystemExit(f"READBACK_MISMATCH {name}: {got} != {sha}")
        print(f"WRITTEN {name}: readback SHA256 MATCH in "
              f"{time.monotonic() - t0:.1f}s {got}", flush=True)
    print("TECHO5_PARTITIONS_WRITTEN_OK", flush=True)
    print("Next: power-cycle through the tethered chain with no store on userdata; "
          "the ramdisk will stay in rescue. Then run tools/octave_deploy_store.py.",
          flush=True)
    with contextlib.suppress(Exception):
        live.port.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
