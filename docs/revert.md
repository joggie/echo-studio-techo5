# Revert Echo Studio (`octave`) to stock Fire OS

> **Independent research / tethered, or untethered with a donor preloader / brick risk /
> no warranty.**
> Reverting uses **your own verified backup**. Never delete or move your
> backups; keep a second offline copy. For the default tethered port, this
> procedure never writes slot A (`lk_a`, `boot_a`, `system_a`),
> `boot0`/`boot1`/preloader, `tee1`/`tee2`, `persist`, `kb`/`dkb` or `cache`.
> If you used the optional donor-preloader untethered route
> (`docs/untethered.md`), it wrote `boot0`, `tee1`, `expdb` and `lk_b`. Restore
> those four first with `tools/octave_restore_untethered.py` (see below) as
> part of this revert. Never write RPMB; RPMB anti-rollback counters only go
> up.

The permanent techo5 layout only changes:

* slot B/scratch partitions: `lk_b`, `boot_b`, `misc`, `expdb`, `swdl`
  (slot A stays stock Fire OS throughout);
* userdata: adds `/data/techo5-store/techo5` (rootfs store + adopted
  firmware), `/data/misc/echolocal` (daemon/HA state, PSK, wake models) and
  `/data/techo5-linux` (logs, private Wi-Fi config). A raw restore of
  `userdata.img` from the backup removes all of it.

If you never deployed the store, userdata is unchanged; verify it instead of
rewriting.

### Before the stock revert: undo the optional untethered route

If the unit went through the donor-preloader untethered route, its flash differs
from the tethered layout in four areas: `boot0` (donor pre-2023 preloader),
`tee1` (crafted TEE), `expdb` (kaeru expdb image) and `lk_b` (stock signed
LK). Restore them from your own verified backup with full readback checks.
Use `--lk-image "$BUILD/octave-kaeru-lk_b.bin"` to return to the pre-untethered
tethered techo5 state, or leave it out to restore stock `lk_b`:

```sh
cd "$FIREBREAK"
uv run python "$REPO/tools/octave_restore_untethered.py" \
    --backup-dir "$BACKUP" --kit "$KIT"
# add --lk-image "$BUILD/octave-kaeru-lk_b.bin" to restore the tethered
# kaeru lk_b instead of stock lk_b
# expect: UNTETHERED_RESTORE_OK
```

The tool only reads RPMB block 0 and never writes it. `--check-ar-only`
prints the stored anti-rollback versions without writing flash. The tool
restores `boot0`, `tee1`, `expdb` and `lk_b` with full readback match, and it
leaves `misc`, `boot_b`, `swdl`, slot A and userdata alone. See
`docs/untethered.md` §7 for the full restore procedure and failure recovery.
After this, continue with the stock revert below. (The stock
`octave_restore_stock.py` also restores `misc expdb swdl boot_b lk_b` from the
same backup.)

## 0. Preflight

```sh
export REPO=/path/to/echo-studio-techo5
export WORK=/path/to/private/echo-studio-work
export BACKUP="$WORK/backup"
export FIREBREAK="$WORK/firebreak"
export KIT="$WORK/kamakiri"
export OCTAVE_BACKUP_DIR="$BACKUP"
export OCTAVE_KAMAKIRI_KIT="$KIT"
export OCTAVE_DEVICE_HOST="<device-ip>"

python3 "$REPO/tools/octave_verify_backup.py" --backup-dir "$BACKUP"
# must end with: BACKUP_SET_VERIFIED_OK
```

Requirements: the device is USB-connected (USB ACM console, `0e8d:2000`), the
backup directory contains `manifest.json`, `userdata.img`, `misc.img`,
`expdb.img`, `swdl.img`, `boot_b.img`, `lk_b.img`, and a verified second copy
exists offline. Keep the host tethered-boot script ready if you need to enter
rescue.

## 1. Restore userdata (only if the techo5 store was deployed)

Restoring the ~4 GiB raw `userdata.img` over BootROM is impractical; use the
running rescue environment with Wi-Fi:

1. On the device (techo5 shell or via tethered boot if needed), enter rescue
   for the next boot:

   ```sh
   slotctl rescue
   ```

   Then power-cycle through the tethered chain (host `--boot-techo5` will not
   succeed here because the rescue console product is `Echo Studio Linux
   rescue`; use `--boot-techo5 --accept-rescue` to stop after the rescue
   console appears). The ramdisk removes the `rescue` marker, stays in the
   ramdisk, and brings up the USB ACM shell and Wi-Fi from the unit's saved
   network.

2. In the rescue USB shell, unmount userdata so the raw partition is free:

   ```sh
   umount /data
   sync
   grep ' /data ' /proc/mounts && echo STILL_MOUNTED || echo UNMOUNTED
   ```

   Find the device's Wi-Fi address for the host:

   ```sh
   ip -4 addr show wlan0
   ```

   or check `/run/techo5/ip`/`techo5-net` output; export it as
   `OCTAVE_DEVICE_HOST` or pass `--host`.

3. On the host, stream your verified `userdata.img` into `/dev/mmcblk0p16`
   and read the whole partition back to verify size and SHA256 against the
   backup manifest (the script refuses if `/dev/mmcblk0p16` is mounted):

   ```sh
   python3 "$REPO/tools/octave_restore_userdata.py" both \
       --host "$OCTAVE_DEVICE_HOST" \
       --backup-dir "$BACKUP" \
       --acm /dev/ttyACM0
   # must end with: USERDATA_VERIFY_OK
   ```

   If the store was never created, only verify the existing partition:

   ```sh
   python3 "$REPO/tools/octave_restore_userdata.py" verify \
       --host "$OCTAVE_DEVICE_HOST" --backup-dir "$BACKUP"
   ```

   The raw image must be restored byte-for-byte; do not mount it read-write on
   the host. `userdata.img` was dumped before techo5 was installed; it may
   carry ext4 journal/recovery state as dumped.

## 2. Restore slot-B/scratch partitions via BootROM

This restores stock `misc` (stock BCB), `expdb` and `swdl` (stock-empty),
`boot_b` (stock Fire OS boot) and `lk_b` (stock LK). `lk_a`, `boot_a`,
`system_a` are not written. Each partition is written through BootROM +
kamakiri stage2 and read back with full SHA256 verification against
`manifest.json`.

Put the device into BootROM mode (0e8d:0003): power-cycle with the Action
button held while the script waits. Run from the firebreak checkout with its
environment:

```sh
cd "$FIREBREAK"
uv run python "$REPO/tools/octave_restore_stock.py" \
    --backup-dir "$BACKUP" --kit "$KIT" \
    misc expdb swdl boot_b lk_b
# must end with: ALL_STOCK_PARTITIONS_RESTORED_OK
```

With no partition names, `octave_restore_stock.py` defaults to the same
slot-B/scratch subset. Naming `boot_a`/`lk_a` explicitly is possible for
compatibility but is not needed and is discouraged, since slot A is already stock.
If a write is interrupted, power-cycle and rerun; the backup remains the
source of truth.

## 3. Prove stock boot without tethering

Stop any host tethered-boot script (no kamakiri/BootROM exploit running).
Release the Action button (if taped) and power-cycle the unit normally.

* Without Action held: the stock preloader verifies and loads the restored
  stock LK and boots Fire OS from eMMC. USB enumerates `0e8d:2008` (Fire OS
  MTP); no host exploit/tether is involved.
* If Action is held: the BootROM window times out and the stock LK enters its
  locked fastboot (`0bb4:0c01`). Confirm stock state:

  ```sh
  fastboot getvar unlock_status     # expect: unlock_status: false
  fastboot getvar kaeru-version     # expect empty / not present on stock LK
  fastboot getvar current-slot      # any stock slot boots Fire OS; check against backup
  fastboot continue                 # boots restored stock boot_b / Fire OS
  ```

  `fastboot continue` on stock LK runs the normal verified boot of the
  restored stock `boot_b`; Fire OS enumerates as `0e8d:2008`. Release the
  Action hold for an ordinary unattended power-on.

## 4. Optional: return to tethered techo5

To install techo5 again after a revert:

1. Rebuild or reuse your locally built artifacts (never committed):
   `stage3/stage3.bin`, `octave-kaeru-lk_b.bin`,
   `boot-octave-techo5.img`, `techo5-octave-rootfs.tar.gz`,
   `rootfs-sha256sum.txt`.
2. Write `misc expdb swdl boot_b lk_b` with
   `tools/octave_write_techo5.py --backup-dir "$BACKUP" --kit "$KIT"
   --boot-image "$BUILD/boot-octave-techo5.img" --lk-image
   "$BUILD/octave-kaeru-lk_b.bin"` while the device is in BootROM mode;
   verify all readbacks match.
3. First tethered boot to rescue (`--boot-techo5 --accept-rescue`), deploy
   the store with `tools/octave_deploy_store.py --rootfs-tar ... --checksums
   ... --host "$DEVICE_IP"`, then boot normally through `--boot-techo5`.
4. Home Assistant will need to adopt the device again because the persistent
   PSK was removed with the restored stock userdata.

## 5. What is never touched

* `boot0`, `boot1` (preloader/IDME/key area): the default tethered techo5 port
  and this stock revert never write them. The optional untethered route does
  write your own donor preloader to `boot0` on purpose; undo that first with
  `tools/octave_restore_untethered.py` from your backup.
* `lk_a`, `boot_a`, `system_a` (slot A): stock Fire OS throughout; the
  permanent techo5 layout and the untethered route do not modify them.
* `tee2`, `persist`, `kb`, `dkb`, `cache`, `system_b`: this revert leaves them
  alone, and so does the untethered route. Only the optional untethered route
  changes `tee1`, and `tools/octave_restore_untethered.py` restores it.
* **RPMB** is never written by any script here. Anti-rollback counters only go
  up, so do not modify them.
* Keep the original backup directory and its second offline copy; do not
  delete them after reverting.
