# `untethered/`: builders for the donor-preloader untethered (koboreru) route

> **Independent research / tethered, or untethered with a donor preloader / BROM-open
> early units only / brick risk / no warranty / no Amazon firmware shipped.**
>
> **Anti-rollback warning:** the RPMB version counters are a one-way door. Do
> not write RPMB; a bad write can permanently brick the unit. Read
> `../docs/untethered.md` before running anything here.

This directory holds the original builders and payload source for the optional
untethered route. There are no prebuilt images, Amazon binaries, donor dumps or
key material here. You build everything locally from inputs you supply.

## What you must supply yourself

The route needs a **genuine pre-2023 octave preloader with the old
`check_part_overlapped` primitive intact**, plus a matching old TEE image
(`atf` and `tee` sub-images) for the crafted TEE base. The repository does not
carry one. Use your own, either from your own never-updated unit or wherever
you sourced it. Never commit it, a donor dump or any image built from it.

The defaults match the 2021-03-26 octave preloader (the build with
`check_part_overlapped` at `0x213d34`). If your pre-2023 preloader is a
different build, check the primitive yourself and re-derive the low-SRAM
constants in `build_tee.py` and `payload/payload.S`.

## Inputs you must supply (keep them private)

| Input | Where it comes from | Used for |
| --- | --- | --- |
| `$BACKUP` | your own verified full backup (`manifest.json`, `boot0.bin`, `tee1.img`, `expdb.img`, `lk_b.img`) | the write tool reads stock `lk_b.img`; the restore tool reads `boot0.bin`/`tee1.img`/`expdb.img`/`lk_b.img`; `--preloader-image` uses your `boot0.bin` header |
| `$HW/lk.img` | your own stock LK extracted from your backup (`extract/extract_hardware_from_backup.py`) | kaeru build (`patch.py` input) |
| donor pre-2023 `boot0` image or preloader blob | **your own** old octave firmware or dump; never in this repo | written to `boot0` by `octave_write_untethered.py` |
| donor `tee1`/`tee2` image | **your own** old TEE image matching that preloader, with `atf` and `tee` sub-images | base for `build_tee.py` |
| `$KAERU` | fresh checkout of `R0rt1z2/kaeru` at tested commit `7e114d76bab9e36dbbceb34071b2b0b3dcd5c85c` | expdb kaeru build |
| `$WORK/kaeru-venv` | Python venv with `kaeru/utils/requirements.txt` (`liblk`, `pyasn1`, ...) | `build_tee.py` and `utils/patch.py` |
| built techo5 layout | follow the tethered handbook first, through `tools/octave_write_techo5.py` and store deployment | `misc`, `boot_b`, `userdata` store and techo5 boot image |

This route builds on the tethered techo5 layout. `boot_b` (stock signed kernel
plus techo5 ramdisk), `misc` (slot B active), `swdl` and the userdata store
come from the tethered handbook. The untethered route replaces `boot0`, `tee1`,
`expdb` and `lk_b`.

## Files

| File | Purpose |
| --- | --- |
| `payload/payload.S`, `payload/payload.ld` | preloader payload source and linker script (Thumb, linked at `0x101000`) |
| `build_payload.sh` | builds `$BUILD/payload.bin` with clang/lld/llvm-objcopy |
| `build_tee.py` | builds the crafted `tee1` image from your donor TEE and your payload |
| `build_kaeru_expdb.sh` | builds the `expdb` kaeru image from a fresh kaeru checkout and your `$HW/lk.img` |
| `../tools/octave_write_untethered.py` | writes `tee1`, `expdb`, stock `lk_b` (from backup) and `boot0` through BootROM with readback verification and a read-only RPMB AR check |
| `../tools/octave_restore_untethered.py` | restores `boot0`, `tee1`, `expdb`, `lk_b` from your verified backup (or `--lk-image` for the tethered kaeru state); `--check-ar-only` reads RPMB block 0 without writing |

The kaeru source changes (partition name `expdb` and the GPIO42 stock
Action-key fastboot fix) live under `../kaeru-octave/`:
`patches/untethered-expdb.diff` and the `ACTION_FASTBOOT_KEY_FUNC_ADDR` macro
in `../kaeru-octave/board/amazon/include/mt8516-octave.h`.

## Quick build, deploy and revert

Run these from the repository root with the handbook environment variables set
(`REPO`, `WORK`, `BACKUP`, `HW`, `BUILD`, `FIREBREAK`, `KIT`, `KAERU`):

```sh
# 1. payload
OUT="$BUILD/payload.bin" "$REPO/untethered/build_payload.sh"

# 2. crafted tee1 (from your own donor tee1 image)
"$WORK/kaeru-venv/bin/python" "$REPO/untethered/build_tee.py" \
    --donor-tee "$WORK/donor/tee1.img" \
    --payload "$BUILD/payload.bin" \
    --output "$BUILD/tee1-crafted.img"

# 3. expdb kaeru image (fresh kaeru checkout)
KAERU="$KAERU" LK_IMG="$HW/lk.img" OUT="$BUILD/octave-kaeru-expdb.bin" \
    PYTHON="$WORK/kaeru-venv/bin/python" "$REPO/untethered/build_kaeru_expdb.sh"

# 4. write (device in BootROM 0e8d:0003; Action held at power-on)
cd "$FIREBREAK"
uv run python "$REPO/tools/octave_write_untethered.py" \
    --backup-dir "$BACKUP" --kit "$KIT" \
    --boot0-image "$WORK/donor/boot0.img" \
    --tee-image "$BUILD/tee1-crafted.img" \
    --expdb-image "$BUILD/octave-kaeru-expdb.bin" \
    --ar-versions 0x0001,0x0001,0x0001

# 5. power-cycle normally (no host needed) and verify the console

# 6. restore the pre-untethered tethered techo5 state:
uv run python "$REPO/tools/octave_restore_untethered.py" \
    --backup-dir "$BACKUP" --kit "$KIT" \
    --lk-image "$BUILD/octave-kaeru-lk_b.bin"
```

`--ar-versions` has to match the stored RPMB block 0 versions `(PL, TEE, LK)`
exactly. The write tool stops otherwise, because a mismatch would make the
preloader write RPMB (and that only goes one way) or hang at the anti-rollback
gate. See `../docs/untethered.md` for the full method, boot flow, verification
and restore/revert steps.
