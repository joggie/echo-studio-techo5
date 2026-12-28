# `extract/`: read-only extractors for your own backup

> **Independent research / tethered, or untethered with a donor preloader / BROM-open early units only / brick risk / no warranty / no Amazon firmware shipped.**
> This repository ships **no Amazon firmware, DTBs, backups, or key material**.
> Everything this directory produces is derived from *your own* verified device
> backup and stays private on your machine.

These scripts are strictly read-only on the input backup.

## 1. Extract the device trees from your stock boot image

The stock Echo Studio boot image carries multiple FDT blobs (board revisions).
They are useful for reading hardware facts (GPIOs, I2C/SPI buses, audio, LED,
Wi-Fi, memory), but the extracted files are Amazon firmware data and must not be
committed or shared.

```sh
python3 "$REPO/extract/extract_dtb_from_boot.py" \
    --boot "$BACKUP/boot_b.img" \
    --out "$WORK/dtb" --decompile
```

`--decompile` needs `dtc` installed. Inspect the `.dts` files locally; the file
containing `amzn,octave-prq` (or the compatible matching your unit) describes
the shipping hardware.

## 2. Extract the build inputs from your backup

`build/build_octave_boot.py` needs:

* stock `lk.img` (the start of your `lk_a.img`, for `kaeru`'s patch utility),
* `i2s_to_spi_v209.bin`, the FPGA microphone-array bitstream built into your
  stock kernel (`boot_b.img`),
* the MT7668 SDIO Wi-Fi modules and firmware from `/system` in `system_a.img`.

```sh
python3 "$REPO/extract/extract_hardware_from_backup.py" \
    --backup-dir "$BACKUP" \
    --out-dir "$HW"
```

The output directory contains `lk.img`, `i2s_to_spi_v209.bin`, `modules/` and
`firmware/`. It requires `debugfs` (from e2fsprogs) to read `system_a.img`
without mounting it. Treat the whole output directory as private device data.

## Notes

* `system_a.img` is ~1.7 GiB and must be present in `$BACKUP`; if you took the
  quick default BootROM dump, re-dump with `--all-partitions` (see the
  handbook) or provide a full backup from your own unit.
* The extractors do not unlock, write, or modify any partition and do not talk
  to USB or the device.
* Do not publish `$WORK/dtb`, `$HW`, or anything extracted here.
