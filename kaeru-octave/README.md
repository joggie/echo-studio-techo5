# `kaeru-octave/`: Echo Studio (octave) port for kaeru

> **Independent research / tethered, or untethered with a donor preloader / BROM-open early units only / brick risk / no warranty.**
> The default tethered layout puts the patched LK in `lk_b` (never `lk_a`). The optional
> donor-preloader untethered route writes an `expdb` kaeru image and needs your own
> vulnerable pre-2023 preloader; see `../docs/untethered.md`. The tethered route never
> touches `boot0`/`boot1`, and every write has to be readback-verified against a verified
> backup. RPMB anti-rollback counters only go up; never write RPMB.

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

## Untethered (expdb) build (optional donor-preloader route)

The optional untethered route uses a different kaeru image layout from the tethered
port. Apply `patches/untethered-expdb.diff` on top of the port files above (fresh
checkout) and use `../untethered/build_kaeru_expdb.sh`. The diff does two things:

* changes `CONFIG_BOOTLOADER_PARTITION_NAME` from `"lk_b"` to `"expdb"`. Kaeru stage1
  then looks for the `kaeru` sub-image inside `expdb`; the untethered preloader payload
  loads the LK portion from `expdb` at the LK load address (`0x41E00000`), and the
  `kaeru` sub-image has to live in the same partition.
* adds a guarded `FORCE_RETURN(ACTION_FASTBOOT_KEY_FUNC_ADDR, 0)` in `board_early_init`.
  `ACTION_FASTBOOT_KEY_FUNC_ADDR = 0x41E1ACF0` (in `mt8516-octave.h`) is the stock LK
  check behind the `"fastboot keys triggered"` message, which samples GPIO42 (Action).
  On the untethered route Action is held or taped for BootROM entry. Without this fix,
  stock LK forces fastboot after kaeru's own `boot_mode_select` and the unit stops at
  fastboot instead of booting `boot_b`. The fix only affects the untethered expdb build.
  The tethered `lk_b` build does not apply this diff and keeps the fastboot stop that
  the tethered host needs.

Build with `../untethered/build_kaeru_expdb.sh` on a fresh kaeru checkout with your own
extracted `lk.img`. Output goes to your private `$BUILD` and contains Amazon LK bytes, so
never commit it. `tools/octave_write_untethered.py` pads the resulting image to 10 MiB
and writes it to `expdb`. See `../docs/untethered.md` and `../untethered/README.md`.

## Upstream coordination

This is an independent port. Please coordinate with upstream kaeru for inclusion rather
than treating this directory as a fork. Upstream kaeru is AGPL-3.0-or-later; all files
here that modify or link with kaeru are provided under the same license. See `LICENSE`
and the top-level `NOTICE`/`CREDITS`.
