# `kaeru-octave/`: Echo Studio (octave) port for kaeru

> **Independent research / tethered only / BROM-open early units only / brick risk / no warranty.**
> Only the permanent tethered layout is documented here: the patched LK is written to
> `lk_b` (never `lk_a`), `boot0`/`boot1`/preloader are never touched, and every write must
> be readback-verified against a verified backup.

This directory contains **only our port files and diffs** for
[R0rt1z2/kaeru](https://github.com/R0rt1z2/kaeru) (AGPL-3.0-or-later), not an upstream
copy. Get upstream yourself, apply the patch, copy these files in, and build locally. No
prebuilt LK image is shipped.

Tested against upstream commit `7e114d7` (`kaeru: Add support for Amazon Echo Link
(sapphire)`) on the stock Echo Studio LK `6f7225e-20230407_021107` (base `0x41E00000`,
data size `0x39E6C`, signature trailer `0x104`). A clean build at that commit produces a
262,248-byte patched `lk_b` image with our `lk_b` defconfig; the image contains the kaeru
payload inside the LK image plus the `kaeru` sub-partition, so the stock `expdb` stays
empty.

## What the port changes

* `configs/amazon/octave_defconfig`: addresses verified from the stock LK/preloader;
  `CONFIG_BOOTLOADER_PARTITION_NAME="lk_b"` makes stage1 find the `kaeru` sub-partition
  inside `lk_b` itself; `CONFIG_AMZN_BCB_SUPPORT`, `IDMELIB_SUPPORT`,
  `STORAGE_SUPPORT`, `BOOTLOADER_MESSAGE_SUPPORT`, `FASTBOOT_HELP_COMMAND` enabled;
  board-verified fastboot, slot/BCB, PMIC/RTC, GPIO and 64-bit boot hooks.
* `board/amazon/include/mt8516-octave.h`: verified octave addresses (see comments in the
  header), board name, recovery partition `swdl`, volume keys GPIO93/92, Action GPIO42,
  mute GPIO14, `KERNEL_64BIT_FLAG_ADDR=0x41E423F0`, and
  `SKIP_INITRAMFS_BRANCH_ADDR=0x41E1D7A8` (the port NOPs the stock `skip_initramfs`
  branch so a custom boot image's initramfs is unpacked).
* `board/amazon/board-octave.c`: volume-key GPIO setup/read for fastboot boot-key
  handling.
* `patches/upstream-changes.diff` lists the tracked-file changes against upstream:
  `AMAZON_OCTAVE` Kconfig/Makefile entries, include of the octave header in
  `mt8516-common.h`, `#ifdef` guards around the 64-bit cmdline hook for boards without a
  verified flag address, the `SKIP_INITRAMFS_BRANCH_ADDR` NOP, and adding
  `arch/arm/aeabi_compat.S` to `arch/arm/Makefile` while keeping `cache-ops.o`.
* `build-support/` holds the clang/lld build shims used because the host had no ARM cross GCC:
  wrappers for `gcc/as/ld/ar/nm/objcopy/objdump/strip`, a minimal `inttypes.h` shim and
  `aeabi_compat.S` (provides the `__aeabi_mem*`/`__aeabi_unwind*` symbols clang emits).

The LED-ring hook and `recovery -> swdl` TWRP flow are not implemented; the stock volume
keys, slots, BCB, fastboot getvars (`unlock_status: true`, `kaeru-version`,
`oem print-bcb`, `oem reload-bcb`) and stock ARM64 kernel boot are the validated surface.

## Build

Prerequisites: `git`, `make`, `clang`, `lld`/`llvm-ar`/`llvm-nm`/`llvm-objcopy`/`llvm-objdump`/
`llvm-strip`, Python 3 with `capstone`, `pyasn1` and `liblk` (from kaeru's
`utils/requirements.txt`), plus your own extracted stock `lk.img`
(`extract/extract_hardware_from_backup.py`).

```sh
export KAERU="$WORK/kaeru"
git clone https://github.com/R0rt1z2/kaeru "$KAERU"
git -C "$KAERU" checkout 7e114d76bab9e36dbbceb34071b2b0b3dcd5c85c
git -C "$KAERU" apply "$REPO/kaeru-octave/patches/upstream-changes.diff"
mkdir -p "$KAERU/configs/amazon" "$KAERU/board/amazon/include"
cp "$REPO/kaeru-octave/configs/amazon/octave_defconfig" "$KAERU/configs/amazon/"
cp "$REPO/kaeru-octave/board/amazon/board-octave.c" "$KAERU/board/amazon/"
cp "$REPO/kaeru-octave/board/amazon/include/mt8516-octave.h" "$KAERU/board/amazon/include/"
cp "$REPO/kaeru-octave/build-support/aeabi_compat.S" "$KAERU/arch/arm/"

make -C "$KAERU" octave_defconfig
make -C "$KAERU" -j"$(nproc)" \
    CROSS_COMPILE="$REPO/kaeru-octave/build-support/arm-clang-"

python3 -m venv "$WORK/kaeru-venv"
"$WORK/kaeru-venv/bin/pip" install -r "$KAERU/utils/requirements.txt"
"$WORK/kaeru-venv/bin/python" "$KAERU/utils/patch.py" \
    "$KAERU/configs/amazon/octave_defconfig" \
    "$HW/lk.img" kaeru -l stageone \
    -o "$BUILD/octave-kaeru-lk_b.bin"
ls -l "$BUILD/octave-kaeru-lk_b.bin"   # 262248 bytes at the tested upstream commit
```

Notes:

* The build wrappers are invoked through `CROSS_COMPILE`; `arm-clang-gcc` adds the
  `inttypes.h` shim from this `build-support/` directory and targets
  `armv7a-none-eabi`/soft-float. Override `CLANG_INCLUDE` if you need another include dir.
* `make` can print harmless clang warnings about GCC-only warning flags.
* Do not use `lk_a` as the output target. Write only `lk_b` through BootROM with full
  readback verification (`tools/octave_write_techo5.py`), keeping the verified stock
  `lk_a.img`/`boot_a.img`/`system_a.img` backup untouched as the revert path.
* If your stock LK differs from `6f7225e-20230407_021107`, the addresses in
  `mt8516-octave.h`/`octave_defconfig` must be re-derived and re-validated before writing
  anything.

## Upstream coordination

This is an independent port. Please coordinate with upstream kaeru for inclusion rather
than treating this directory as a fork. Upstream kaeru is AGPL-3.0-or-later; all files
here that modify or link with kaeru are provided under the same license. See `LICENSE`
and the top-level `NOTICE`/`CREDITS`.
