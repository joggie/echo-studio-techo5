# `build/`: boot image, rootfs and echod glue

> **Independent research / tethered, or untethered with a donor preloader / BROM-open early units only / brick risk / no warranty / no Amazon firmware shipped.**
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
`techo5` checkout at the tested revision (commit `81925b6e` was used for validation),
then cross-build the daemon:

```sh
cd "$TECHO5"
git apply "$REPO/build/echod-octave.patch"
cd echod
GOOS=linux GOARCH=arm GOARM=7 CGO_ENABLED=0 \
    go build -tags "dot octave" \
    -ldflags='-s -w -X github.com/HuskerMinion/techo5/echod/internal/layout.Version=v0.1.0-octave' \
    -o "$BUILD/echod-octave" ./cmd/echod
```

The patch applies to a clean `techo5` checkout at the tested revision `81925b6e`.
Build with `-tags "dot octave"`; `go test -tags "dot octave" ./...` and
`go vet -tags "dot octave" ./...` pass, and the other dot, spot and panel build
tags still compile. The patch contains no keys, secrets or device binaries.

To refresh the octave port later, commit changes in the `techo5` checkout and run
`python3 tools/octave_sync_upstream.py --techo5 "$TECHO5" --update-docs`: it
fetches and rebases onto upstream, runs vet, the octave tests, the build-tag
matrix and a 32-bit ARM build, regenerates this patch, checks it applies to a
clean upstream worktree, and updates the tested-revision notes.

The patch adds the octave board (detected from `/proc/device-tree/model` containing
`octave`, or the idme device type id), the 9-channel FPGA capture path and
CS42526 playback path, 24-module dual-LP5036 LED ring support, the `gpio-privacy` mute
backend, and safe mixer defaults. The patch also adds the five-driver octave
playback chain in `internal/lib/asp/octave.go`, live Corner/Wall/Freespace room
placement, and the 3.5 mm analog line-in
pass-through in `internal/feature/linein` (a received track named "Line In" with
a **Line in** switch, on by default). It reads the unit's own
`audio-algorithms` files from the store (adopted from your `system_a` by the
rootfs boot script; never shipped here). The stock ALEX voltage and two-node
thermal protection stages are ported from the unit's own configs; the nonlinear
Bl(x)/Kms(x)/Le(x) correction and disabled excursion stages are not. Full-band
limiters and a fixed safe CS42526 output level remain the backstop.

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

* `$BACKUP/boot_b.img`: your own stock boot image whose ARM64 4.4.22+ kernel code and
  Android boot header are kept; the ramdisk, cmdline `initrd=` entry, and the
  appended Octave DTB `vbusdetect_gpio` property (disabled for the VBUS IRQ race) are
  changed. The compressed kernel Image is untouched. The builder verifies five
  `vbusdetect_gpio` properties in the appended Octave DTBs and fails if the stock
  image does not match.
* `$HW/i2s_to_spi_v209.bin`, `$HW/modules/*.ko`, `$HW/firmware/*`: from your own backup
  via `extract/extract_hardware_from_backup.py`.
* `$BUILD/echod-octave`: 32-bit ARM ELF from step 1.
* `$TECHO5_DOT/inputs/`: Alpine minirootfs, `apks-dot`/`apks-bt-dot`/`apks-rootfs-dot`,
  wake-word models. The rootfs takes D-Bus, Avahi, classic AirPlay and their small
  dependencies from these package folders.
* `$TECHO5_DOT/build/wpa_supplicant/wpa_supplicant`: patched supplicant.
* `$TECHO5/bin/techo5-librespot-arm` (or `--librespot`): optional Spotify Connect
  receiver, built with `$TECHO5/tools/linux/build-librespot.sh`. When missing, the rootfs
  is still built but Spotify Connect stays unavailable.
* `$TECHO5/bin/techo5-shairport-sync-arm` and `$TECHO5/bin/techo5-nqptp-arm` (or
  `--shairport` and `--nqptp`): optional AirPlay 2 receiver and clock, built with
  `$TECHO5/tools/linux/build-shairport-sync.sh`. Classic AirPlay uses Alpine's package;
  when the AirPlay 2 pair is missing, AirPlay stays classic.
* Amazon wake-word engine helpers (optional, not shipped here):
  `$TECHO5/bin/pryon_stream-arm`, `$TECHO5/bin/vendorwake-exec-arm`,
  `$TECHO5/bin/vendorwake.wasm.gz` and `$TECHO5/bin/wasm_exec.js` (or
  `--pryon-stream`, `--vendorwake-exec`, `--vendorwake-wasm`, `--wasm-exec`).
  `pryon_stream` is the armv7 bionic helper built with the Android NDK by
  `$TECHO5/tools/vendorwake/build.sh`, and the other files come from the same
  script; they can also be extracted from an upstream `techo5-dot` release
  rootfs. With both binaries present, the rootfs includes them and
  `techo5-vendor-wake-adopt`, and echod offers **Alexa (Amazon's engine)** by
  copying the engine from the unit's own read-only `system_a` at run time.
* Amazon wake-word engine helpers (optional, not shipped here):
  `$TECHO5/bin/pryon_stream-arm`, `$TECHO5/bin/vendorwake-exec-arm`,
  `$TECHO5/bin/vendorwake.wasm.gz` and `$TECHO5/bin/wasm_exec.js` (or
  `--pryon-stream`, `--vendorwake-exec`, `--vendorwake-wasm`, `--wasm-exec`).
  `pryon_stream` is the armv7 bionic helper built with the Android NDK by
  `$TECHO5/tools/vendorwake/build.sh`, and the other files come from the same
  script; they can also be extracted from an upstream `techo5-dot` release
  rootfs. With both binaries present, the rootfs includes them and
  `techo5-vendor-wake-adopt`, and echod offers **Alexa (Amazon's engine)** by
  copying the engine from the unit's own read-only `system_a` at run time.
* `btbridge` (or `--btbridge`) and a `--bt-modules` directory with
  `cmac.ko`, `bluetooth.ko` and `hci_vhci.ko` from
  `$TECHO5_DOT/tools/linux/build-bt-modules.sh` (built for the stock 4.4.22+
  kernel). When missing, the rootfs is built but Bluetooth does not start.
  Amazon's `btmtksdio.ko` and Bluetooth firmware are adopted from your own
  `system_a` into the store at boot and are never in the rootfs.

Outputs in `--out` (default `build/out`, git-ignored):

* `boot-octave-techo5.img`: stock kernel code and boot header from your backup,
  with the appended Octave DTBs' `vbusdetect_gpio` property renamed to
  `vbusdetect_gpix` to avoid the stock VBUS IRQ probe race, plus the techo5
  ramdisk (`initrd=0x50000000,<size>` when the ramdisk exceeds the 4 MiB hole
  at `0x44000000`). Padded only by the boot partition on write; must stay under
  16 MiB.
* `techo5-octave-rootfs.tar.gz`: rootfs slot tarball; no Wi-Fi credentials, HA keys or
  device-unique firmware are inside (those are adopted into the userdata store on device).
  It carries D-Bus, Avahi, BlueZ/bluez-alsa, `/usr/local/bin/techo5-librespot`, the AirPlay
  binaries, `/usr/local/bin/btbridge` and the built Bluetooth modules in
  `/usr/lib/techo5/modules/` when present. When the Amazon wake-word engine
  helpers are supplied, it also carries `/usr/local/lib/techo5/pryon_stream`,
  `vendorwake-exec` and the setup-page reader, plus
  `/usr/local/sbin/techo5-vendor-wake-adopt`; the Amazon engine and models
  themselves are never in the rootfs and are copied from `system_a` on demand. When the Amazon wake-word engine
  helpers are supplied, it also carries `/usr/local/lib/techo5/pryon_stream`,
  `vendorwake-exec` and the setup-page reader, plus
  `/usr/local/sbin/techo5-vendor-wake-adopt`; the Amazon engine and models
  themselves are never in the rootfs and are copied from `system_a` on demand.
* `rootfs-manifest.tsv`, `rootfs-sha256sum.txt`: for on-device readback verification by
  `tools/octave_deploy_store.py`.
* `rescue-initramfs.cpio.gz`: exact ramdisk embedded in the boot image.
* `boot-octave-techo5-debug.img`: only with `--debug-rescue` or `OCTAVE_DEBUG_RESCUE=1`,
  adds `techo5.rescue=1` for diagnostics (not for permanent use).

The rootfs boot script chmods `/` to 0755 so non-root services can traverse the
slot directory, applies `hidepid=2`, `dmesg_restrict=1` and `kptr_restrict=1`,
links `/root/.ssh` and `/etc/dropbear` to private userdata paths, and creates
the `/usr/sbin` tool links used by SSH sessions. The rescue initramfs applies
the firewall before Wi-Fi and starts keys-only dropbear on port 22 when an
authorized key is present on userdata.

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
