#!/usr/bin/env python3
"""Read-only extractor for the Echo Studio (octave) build inputs that must come
from your OWN device backup, never from this repository.

From a verified full backup directory:

  * lk.img                     stock LK, taken from the start of lk_a.img
                               (needed by kaeru's utils/patch.py)
  * i2s_to_spi_v209.bin        FPGA microphone-array bitstream embedded in the
                               stock kernel inside boot_b.img (builtin firmware)
  * modules/*.ko               MT7668 SDIO Wi-Fi modules from system_a.img
  * firmware/*                 MT7668 firmware/config from system_a.img

Nothing is written into the backup directory. Without system_a.img the Wi-Fi
files cannot be extracted; without boot_b.img the FPGA firmware cannot be
extracted. The output directory is private and must never be committed.

Example:

  python3 extract/extract_hardware_from_backup.py \\
      --backup-dir "$BACKUP" --out-dir "$HW"
"""
from __future__ import annotations

import argparse
import hashlib
import pathlib
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib

# Stock LK occupies the first 0x3B000 bytes of the 1 MiB lk_a/lk_b partition.
LK_IMAGE_SIZE = 0x3B000
LK_GFH_MAGIC = 0x58881688

# Stock kernel wraps a gzip kernel inside an MTK GFH header; the embedded
# iCE40 FPGA bitstream is 104177 bytes and starts at the Lattice header.
FPGA_SIGNATURE = b"\xff\x00Lattice\x00iCEcube2"
FPGA_FW_SIZE = 104177
FPGA_PART = b"iCE40UP5K-UWG30"

WIFI_MODULES = [
    "wlan_mt76x8_sdio_prealloc.ko",
    "wlan_mt76x8_sdio.ko",
]
WIFI_FIRMWARE = [
    "WIFI_RAM_CODE_MT7668.bin",
    "WIFI_RAM_CODE2_SDIO_MT7668.bin",
    "mt7668_patch_e2_hdr.bin",
    "EEPROM_MT7668.bin",
    "TxPwrLimit_MT76x8.dat",
    "wifi.cfg",
]


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def extract_lk(backup: pathlib.Path, lk_name: str, out_path: pathlib.Path) -> None:
    src = backup / lk_name
    if not src.is_file():
        sys.exit(f"missing {src} (need your own stock lk_a.img backup)")
    with src.open("rb") as f:
        data = f.read(LK_IMAGE_SIZE)
    if len(data) != LK_IMAGE_SIZE:
        sys.exit(f"{src} is too small for the stock LK image")
    magic, size = struct.unpack_from("<II", data, 0)
    if magic != LK_GFH_MAGIC:
        sys.exit(f"{src}: unexpected LK GFH magic {magic:#010x}")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(data)
    print(f"LK: {out_path.name} {len(data)} B sha256 {sha256(data)} "
          f"(GFH size field {size:#x})")


def extract_fpga(boot_path: pathlib.Path, out_path: pathlib.Path) -> None:
    if not boot_path.is_file():
        sys.exit(f"missing {boot_path} (need your own stock boot_b.img backup)")
    img = boot_path.read_bytes()
    if len(img) < 2048 or img[:8] != b"ANDROID!":
        sys.exit(f"{boot_path}: not an Android boot image")
    kernel_size, = struct.unpack_from("<I", img, 8)
    page_size, = struct.unpack_from("<I", img, 36)
    if page_size < 2048 or page_size & (page_size - 1):
        sys.exit(f"{boot_path}: unexpected page size {page_size}")
    kernel = img[page_size:page_size + kernel_size]
    gz_offset = kernel.find(b"\x1f\x8b\x08")
    if gz_offset < 0:
        sys.exit(f"{boot_path}: no gzip kernel payload found")
    try:
        dec = zlib.decompressobj(16 + zlib.MAX_WBITS)
        payload = dec.decompress(kernel[gz_offset:]) + dec.flush()
    except zlib.error as error:
        sys.exit(f"{boot_path}: kernel gzip decompression failed: {error}")
    pos = payload.find(FPGA_SIGNATURE)
    if pos < 0:
        sys.exit(f"{boot_path}: embedded FPGA bitstream signature not found "
                 "(is this the stock Echo Studio kernel?)")
    fw = payload[pos:pos + FPGA_FW_SIZE]
    if len(fw) != FPGA_FW_SIZE or FPGA_PART not in fw[:128]:
        sys.exit(f"{boot_path}: unexpected embedded FPGA bitstream layout")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(fw)
    print(f"FPGA: {out_path.name} {len(fw)} B sha256 {sha256(fw)}")


def debugfs_dump(system_img: pathlib.Path, image_path: str, dest: pathlib.Path,
                 debugfs: str) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        dest.unlink()
    result = subprocess.run(
        [debugfs, "-R", f"dump {image_path} {dest}", str(system_img)],
        capture_output=True, text=True)
    if result.returncode != 0 or not dest.is_file() or dest.stat().st_size == 0:
        details = (result.stderr or result.stdout).strip()
        sys.exit(f"debugfs could not extract {image_path} from {system_img}: {details}")


def extract_wifi(backup: pathlib.Path, out_dir: pathlib.Path) -> None:
    system_img = backup / "system_a.img"
    if not system_img.is_file():
        sys.exit(f"missing {system_img} (need your own full system_a.img backup)")
    debugfs = shutil.which("debugfs")
    if not debugfs:
        sys.exit("debugfs not found (install e2fsprogs)")
    modules_dir = out_dir / "modules"
    firmware_dir = out_dir / "firmware"
    for name in WIFI_MODULES:
        dest = modules_dir / name
        debugfs_dump(system_img, f"/system/lib/modules/{name}", dest, debugfs)
        print(f"Wi-Fi module: {dest.relative_to(out_dir)} {dest.stat().st_size} B")
    for name in WIFI_FIRMWARE:
        dest = firmware_dir / name
        debugfs_dump(system_img, f"/system/vendor/firmware/{name}", dest, debugfs)
        print(f"Wi-Fi firmware: {dest.relative_to(out_dir)} {dest.stat().st_size} B")


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--backup-dir", required=True, type=pathlib.Path,
                    help="your own verified full octave backup directory")
    ap.add_argument("--out-dir", required=True, type=pathlib.Path,
                    help="private output directory for extracted hardware files")
    ap.add_argument("--boot-image", type=pathlib.Path, default=None,
                    help="stock boot image to read the FPGA bitstream from "
                         "(default: <backup-dir>/boot_b.img)")
    ap.add_argument("--lk-image", default="lk_a.img",
                    help="partition image holding the stock LK (default: lk_a.img)")
    args = ap.parse_args()

    backup = args.backup_dir
    if not backup.is_dir():
        sys.exit(f"backup directory not found: {backup}")
    args.out_dir.mkdir(parents=True, exist_ok=True)

    extract_lk(backup, args.lk_image, args.out_dir / "lk.img")
    boot_path = args.boot_image or (backup / "boot_b.img")
    extract_fpga(boot_path, args.out_dir / "i2s_to_spi_v209.bin")
    extract_wifi(backup, args.out_dir)
    print(f"hardware inputs extracted into {args.out_dir} from your own backup; "
          "this directory contains device firmware and must not be committed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
