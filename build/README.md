# `build/`: boot image, rootfs and echod glue

> **Independent research / tethered or experimental untethered / BROM-open early units only / brick risk / no warranty / no Amazon firmware shipped.**
> The builder reads your own verified backup and your own extracted hardware inputs; nothing
> here bundles Amazon bytes or device secrets.

## Contents

| Path | Purpose |
| --- | --- |
| `build_octave_boot.py` | builds `techo5-octave-rootfs.tar.gz`, `boot-octave-techo5.img`, rescue initramfs and rootfs hash manifests |
| `rescue-init.sh` | `/init` for the reusable ramdisk: mounts userdata, adopts Wi-Fi/FPGA firmware into the store, selects a rootfs slot, hands over the watchdog feeder, `switch_root`s; falls back to USB ACM rescue with no store/bad tries/`techo5.rescue=1` |
| `rootfs/` | octave overlay for the persistent rootfs slot (`/etc/techo5/boot.sh`, `/etc/inittab`, `/etc/motd`, `/etc/profile.d/octave-note.sh`) |
| `echod-octave.patch` | octave support patch for TECHO5's `echod` (apply to your own `techo5` checkout) |

The base rootfs overlay, `wpa_supplicant`, `techo5-wlan-mac`, package lists, Alpine inputs,
wake-word models and `techo5/NOTICE` come from your own `techo5`/`techo5-dot` checkouts and
their `fetch-inputs.py` output. They are **not** redistributed here.

## 1. Build echod with octave support

Follow `docs/00-handbook-0-to-techo5.md`; in short, apply `echod-octave.patch` to a clean
`techo5` checkout at the tested revision (commit `5dda64a0` was used for validation),
then cross-build the daemon:

```sh
cd "$TECHO5"
git apply "$REPO/build/echod-octave.patch"
cd echod
GOOS=linux GOARCH=arm GOARM=7 CGO_ENABLED=0 \
    go build -tags "dot octave" -ldflags='-s -w' \
    -o "$BUILD/echod-octave" ./cmd/echod
```

The patch adds the octave board (detected from `/proc/device-tree/compatible` containing
`amzn,octave`, not from a hardcoded device type id), the 9-channel FPGA capture path and
CS42526 playback path, 24-module dual-LP5036 LED ring support, the `gpio-privacy` mute
backend, and safe audio defaults (CS42526 hardware volume fixed low, amp idle gate).
Playback DSP tuning is intentionally disabled (`DriverTuning=false`).

## 2. Build the rootfs and boot image

First complete the handbook's prepare steps: verified full backup, `extract/` outputs in
`$HW`, `techo5-dot/inputs` via `techo5/tools/fetch-inputs.py --device dot --dot . --out
inputs`, and `wpa_supplicant` built by `techo5-dot/tools/linux/build-wpa-supplicant.sh`
(mandatory on MT7668, because Alpine's stock supplicant fails association on this driver).

```sh
python3 "$REPO/build/build_octave_boot.py" \
    --backup-dir "$BACKUP" \
    --hw-dir "$HW" \
    --echod "$BUILD/echod-octave" \
    --techo5-dot "$TECHO5_DOT" \
    --techo5 "$TECHO5" \
    --out "$BUILD"
```

Inputs required by the script (it fails loudly if any are missing):

* `$BACKUP/boot_b.img`: your own stock boot image whose signed ARM64 4.4.22+ kernel and
  Android boot header are kept; only the ramdisk and cmdline `initrd=` entry are replaced.
* `$HW/i2s_to_spi_v209.bin`, `$HW/modules/*.ko`, `$HW/firmware/*`: from your own backup
  via `extract/extract_hardware_from_backup.py`.
* `$BUILD/echod-octave`: 32-bit ARM ELF from step 1.
* `$TECHO5_DOT/inputs/`: Alpine minirootfs, `apks-dot`/`apks-rootfs-dot`, wake-word models.
* `$TECHO5_DOT/build/wpa_supplicant/wpa_supplicant`: patched supplicant.
* `$TECHO5/NOTICE`: copied into the rootfs licenses directory.

Outputs in `--out` (default `build/out`, git-ignored):

* `boot-octave-techo5.img`: stock kernel + techo5 ramdisk (`initrd=0x50000000,<size>`
  when the ramdisk exceeds the 4 MiB hole at `0x44000000`), padded only by the boot
  partition on write; must stay under 16 MiB.
* `techo5-octave-rootfs.tar.gz`: rootfs slot tarball; no Wi-Fi credentials, HA keys or
  device-unique firmware are inside (those are adopted into the userdata store on device).
* `rootfs-manifest.tsv`, `rootfs-sha256sum.txt`: for on-device readback verification by
  `tools/octave_deploy_store.py`.
* `rescue-initramfs.cpio.gz`: exact ramdisk embedded in the boot image.
* `boot-octave-techo5-debug.img`: only with `--debug-rescue` or `OCTAVE_DEBUG_RESCUE=1`,
  adds `techo5.rescue=1` for diagnostics (not for permanent use).

The build work tree is left in `<out>/work` for inspection; delete it when done. Never
commit `build/out`, extracted firmware, backups, or built images.

## 3. Install

The generated artifacts are not written to the device by this script. The handbook uses
`tools/octave_write_techo5.py` (BootROM write + readback verification of `misc expdb swdl
boot_b lk_b`) and `tools/octave_deploy_store.py` (upload/unpack/verify the store into
userdata from the rescue environment). Slot A (`lk_a`, `boot_a`, `system_a`) is never
written.

## Coordination / attribution

The octave overlay and echod patch are original port glue derived from TECHO5 /
[techo5-dot](https://github.com/HuskerMinion/techo5-dot) (MIT). They are intended to be
proposed upstream or kept as a clean port; this repository does not re-host TECHO5 or its
binaries. See top-level `NOTICE`, `CREDITS` and `LICENSE`.
