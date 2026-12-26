#!/usr/bin/env python3
"""Read-only extractor for the flattened device trees appended to an Echo Studio
(octave) stock boot image (boot_a.img or boot_b.img from your own backup).

The stock Amazon boot image carries several FDT blobs (prehvt/hvt/hvt2/pvt/dvt/
evt/prq/... board variants). This script scans the image for the FDT magic
0xd00dfeed, validates the big-endian totalsize, and writes each complete blob
to an output directory. It never modifies the input image.

Examples:

  python3 extract/extract_dtb_from_boot.py \\
      --boot "$BACKUP/boot_b.img" --out "$WORK/dtb"

  # also decompile with dtc when it is installed
  python3 extract/extract_dtb_from_boot.py \\
      --boot "$BACKUP/boot_b.img" --out "$WORK/dtb" --decompile

The output files are private extracts of your own device's firmware. Inspect
them locally (for example `grep` the .dts for compatible/model/memory/GPIO) and
do not commit them to a public repository.
"""
from __future__ import annotations

import argparse
import pathlib
import shutil
import struct
import subprocess
import sys
import time

FDT_MAGIC = b"\xd0\x0d\xfe\xed"
FDT_MIN_SIZE = 64


def find_fdts(data: bytes) -> list[tuple[int, int]]:
    """Return (offset, totalsize) for each valid FDT blob in `data`."""
    found: list[tuple[int, int]] = []
    pos = 0
    while True:
        idx = data.find(FDT_MAGIC, pos)
        if idx < 0:
            break
        if idx + 40 <= len(data):
            totalsize = struct.unpack_from(">I", data, idx + 4)[0]
            version = struct.unpack_from(">I", data, idx + 20)[0]
            last_comp = struct.unpack_from(">I", data, idx + 24)[0]
            if (FDT_MIN_SIZE <= totalsize <= len(data) - idx
                    and totalsize % 4 == 0 and version >= 16 and last_comp <= 17):
                found.append((idx, totalsize))
                pos = idx + totalsize
                continue
        pos = idx + 4
    return found


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--boot", required=True, type=pathlib.Path,
                    help="stock boot_a.img or boot_b.img from your own backup")
    ap.add_argument("--out", required=True, type=pathlib.Path,
                    help="output directory for extracted .dtb (and optional .dts) files")
    ap.add_argument("--decompile", action="store_true",
                    help="also run dtc -I dtb -O dts for each blob (needs dtc)")
    ap.add_argument("--prefix", default="octave-dtb",
                    help="output filename prefix (default: octave-dtb)")
    args = ap.parse_args()

    if not args.boot.is_file():
        sys.exit(f"missing boot image: {args.boot}")
    dtc = shutil.which("dtc") if args.decompile else None
    if args.decompile and not dtc:
        sys.exit("--decompile requested but dtc was not found on PATH")

    data = args.boot.read_bytes()
    blobs = find_fdts(data)
    if not blobs:
        sys.exit(f"no valid FDT blobs found in {args.boot}")

    args.out.mkdir(parents=True, exist_ok=True)
    index = 0
    for offset, totalsize in blobs:
        index += 1
        blob = data[offset:offset + totalsize]
        stem = f"{args.prefix}-{index:02d}-0x{offset:x}"
        dtb_path = args.out / f"{stem}.dtb"
        dtb_path.write_bytes(blob)
        print(f"{index:2d} offset=0x{offset:x} size={totalsize} -> {dtb_path.name}")
        if dtc:
            dts_path = args.out / f"{stem}.dts"
            result = subprocess.run(
                [dtc, "-q", "-I", "dtb", "-O", "dts", "-o", str(dts_path), str(dtb_path)],
                capture_output=True, text=True)
            if result.returncode == 0 and dts_path.exists():
                print(f"   decompiled -> {dts_path.name}")
            else:
                msg = (result.stderr or result.stdout).strip().splitlines()
                print(f"   dtc failed: {msg[0] if msg else 'unknown error'}")
    print(f"extracted {len(blobs)} FDT blob(s) from your own backup image; "
          "these are private firmware extracts, do not publish them")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
