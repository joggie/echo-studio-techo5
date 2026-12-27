# Troubleshooting

> **Independent research / tethered or experimental untethered / BROM-open
> early units only / brick risk / no warranty.** When you ask for help, scrub
> logs first: no serials, device type IDs, Wi-Fi SSID/PSK, HA PSKs or entry
> IDs, MAC addresses, private IPs, private paths, donor preloader/TEE or images.
> Never write RPMB; anti-rollback counters only go up.

## 1. BootROM is not appearing

Symptoms: `octave_tethered_boot.py`, `octave_brom_dump.py` or
`octave_write_techo5.py` waits for `0e8d:0003` and times out.

* The Action-hold gesture must be done **while power is removed**: unplug
  barrel power, hold the Action button, plug power back in while holding, keep
  holding until the tool prints the handshake/hardware code, then release by
  the script's popup/instruction. The BootROM window is short (~5 s).
* The unit shows **no LED** in BootROM/kamakiri mode; darkness is normal.
* Use `python3 tools/usb_state_watch.py --seconds 90` while power-cycling to
  see which USB IDs appear:
  `0e8d:0003` BootROM, `0e8d:2000` preloader, `0bb4:0c01` fastboot,
  `0e8d:2008` Fire OS. If only `0e8d:2008` appears, Action was not held or
  the unit is not BROM-open; do not proceed.
* If using a smart plug (`plug.py`), verify `ECHO_PLUG_HOST` and the `kasa`
  binary (`KASA_BIN`), and allow ~5 s for capacitance to drain; `plug.py
  power_cycle` waits until USB disappears. Alternatively use
  `--power-cycle-cmd '...'` or cycle power manually.
* A previous hung BootROM session can stay enumerated; the scripts require a
  fresh USB token (sysfs path + devnum) after a power-cycle. Power-cycle again
  if a stale `0e8d:0003` lingers.
* If a full Fire OS boot occurred and the taped Action button is no longer
  detected, re-seat the button/tape and power-cycle.

## 2. Permission errors (`NoAccessError`, libusb, ttyACM)

Add udev rules for all relevant USB/tty IDs (run as root, then reload/trigger
and replug; log out/in if you added yourself to `plugdev`):

```sh
sudo tee /etc/udev/rules.d/73-octave.rules >/dev/null <<'EOF'
SUBSYSTEM=="usb", ATTR{idVendor}=="0e8d", ATTR{idProduct}=="0003", MODE="0660", GROUP="plugdev", TAG+="uaccess", ENV{ID_MM_DEVICE_IGNORE}="1"
SUBSYSTEM=="usb", ATTR{idVendor}=="0e8d", ATTR{idProduct}=="2000", MODE="0660", GROUP="plugdev", TAG+="uaccess"
SUBSYSTEM=="tty", ATTRS{idVendor}=="0e8d", ATTRS{idProduct}=="2000", MODE="0660", GROUP="plugdev", TAG+="uaccess"
SUBSYSTEM=="usb", ATTR{idVendor}=="0bb4", ATTR{idProduct}=="0c01", MODE="0660", GROUP="plugdev", TAG+="uaccess"
SUBSYSTEM=="usb", ATTR{idVendor}=="0e8d", ATTR{idProduct}=="2008", MODE="0660", GROUP="plugdev", TAG+="uaccess"
EOF
sudo udevadm control --reload-rules
sudo udevadm trigger
```

Run recording/exploit scripts from the firebreak checkout with its environment
(`cd "$FIREBREAK" && uv run python "$REPO/tools/..."`) so `firebreak`, `pyusb`
and `libusb` are importable. `studio_usb_probe.py` additionally needs
`pyserial`; it is available in firebreak's environment.

## 3. Tethered boot: stage3 and preloader markers

`tools/octave_tethered_boot.py` logs markers (`0x7ead0001`,
`0x7ead0002`, etc.) and refuses to continue unless the preloader slice was
uploaded and `0x7ead0002` was seen.

* **No `0x7ead0001` / no preloader upload:** make sure `--boot0
  "$BACKUP/boot0.bin"` is passed, the backup is complete (4 MiB boot0), and
  stage3 was built from this repo's `stage3/` (`stage3/build.sh` with `BP`
  pointing at your kamakiri `brom-payload`). Rebuild or check the `stage3.bin`
  size/hash (reference 500 B,
  `0d8d914146bcfa56148b80c61fd98bda77cd7c236c6d592ad567eed8afb92b84`).
* **Hang at anti-rollback / no fastboot:** you likely used an old stage3 that
  patched `verify_lk` at `0x00201db0` to return early. That skips writing the
  LK anti-rollback version to `0x102180` and breaks the later check. Rebuild
  from `stage3/` (surgical Thumb call patch at `0x00201e6e` with the
  `verify_prodkey_stub` preserving `str r1,[sp,#0x14]`).
* **`preloader-patch-marker-missing`:** the payload rejected the uploaded
  preloader (bad GFH magic or wrong backup). Restore/verify `boot0.bin` from
  your backup and confirm `boot0[0x800:0x804]` starts with the MTK GFH magic.
* **Wrong hardware code:** script refuses anything other than `0x8167`.
  Confirm you are on the intended MT8516/MT8167B Echo Studio and not another
  MediaTek device.

## 4. fastboot / `fastboot continue`

* Fastboot is `0bb4:0c01`; ensure `fastboot` (Android platform-tools) is on
  PATH or pass `--fastboot-cmd /path/to/fastboot`.
* A `fastboot continue` timeout is not fatal: the device may reboot before
  acknowledging; the script watches USB afterwards.
* If the device stays in fastboot and doesn't boot, power-cycle and retry;
  verify `lk_b` was written with readback match and `misc` selects slot B.
* Stock LK (after revert) is locked: `unlock_status: false`; `fastboot
  continue` boots verified stock Fire OS only.

## 5. Early-boot reset / retries / rescue

* Known intermittent reset: stock kernel resets ~8–9 s after `fastboot
  continue`, before the console enumerates; USB drops back to `0e8d:0003`.
  `--boot-techo5` retries the full power-cycle/tether chain (default 8
  attempts, 15 s console timeout). Logs show `TECHO5_BOOT_RETRY
  reason=reset|timeout|rescue|...` and `TECHO5_BOOT_OK`/`TECHO5_BOOT_FAILED`.
  This is not store/rootfs corruption; retry.
* **Rescue console product:** `Echo Studio Linux rescue` (vs normal `Echo
  Studio Linux`). The default `--boot-techo5` rejects rescue and retries. Use
  `--boot-techo5 --accept-rescue` only for the first no-store boot / when you
  deliberately want rescue (e.g. `slotctl rescue`, deploy, restore userdata).
* The ramdisk stays in rescue when: no store on userdata, `rescue` marker is
  present, `tries >= 5` (five unhealthy boots in a row), or cmdline has
  `techo5.rescue=1` (debug image).
* From the rescue USB shell:
  * `cat /data/techo5-linux/first-boot.log` and `dmesg` show boot progress;
  * `/sbin/techo5-retry` resets `tries` to `0 retry` and syncs (reboot after);
  * check `/data/techo5-store/techo5/{active,tries,slots/*.state}`;
  * to redeploy the rootfs slot, unmount/remount as needed and rerun
    `tools/octave_deploy_store.py`.
* Avoid rapid stress boots: every boot consumes one try; if echod doesn't
  stay up for the health check (~90 s), `tries` increments. The normal health
  commit writes `tries = 0 healthy` and `slotctl commit`.

## 6. Store deployment fails

`tools/octave_deploy_store.py` needs the rescue environment with:

* USB ACM console at `/dev/ttyACM0` (root shell; no login prompt expected),
* Wi-Fi associated from the unit's saved Fire OS network and an IP reachable
  from the host (`--host "$DEVICE_IP"` or `OCTAVE_DEVICE_HOST`). If the device
  never saved a network in Fire OS, use the rescue shell's `wifi-set`/network
  tools or configure Wi-Fi before starting; without an IP the host cannot
  connect to `nc` on the device.
* `/data` mounted (rescue init mounts `/dev/mmcblk0p16` at `/data`). The
  script uploads the tar + checksums, verifies SHA256 on device, unpacks slot
  `a`, verifies every file with busybox `sha256sum -c`, copies
  `/lib/modules/techo5/*.ko` and `/lib/firmware/*` into the store, copies wake
  models, writes markers, syncs and unmounts `/data`.
* Check the expected lines: `TAR_RC=0`, `HASH_RC=0`, `... UMOUNTED`,
  `STORE_DEPLOY_OK`. If the upload connection fails, confirm `--host` and that
  the device IP is on the same reachable network; check rescue shell `ip -4
  addr show wlan0` and `cat /run/techo5/ip`.
* The tarball/checksums must come from the same build; missing files cause a
  hash check failure and you should redeploy.

## 7. Wi-Fi does not associate

* The rootfs/rescue reuses the unit's own saved Fire OS network:
  `/data/misc/wifi/wpa_supplicant.conf` on userdata is read by `techo5-net`
  and copied privately to `/data/techo5-linux/wpa_supplicant.conf` (0600). If
  Fire OS never saved a network, no credentials exist; configure the network
  on the device (`wifi-set`/`techo5-net` helpers) or in Fire OS first.
* The MT7668 SDIO driver requires the `wlan_mt76x8_sdio_prealloc.ko` module
  before `wlan_mt76x8_sdio.ko` and the six firmware files in the store's
  `firmware/`; verify they were adopted (`ls /data/techo5-store/techo5/
  {modules,firmware}`).
* Use the patched `wpa_supplicant` built by
  `techo5-dot/tools/linux/build-wpa-supplicant.sh`; Alpine's stock build
  fails association on MT7668 (RSNE replay-counter mismatch). The builder
  copies your built supplicant into the rootfs.
* Logs: `/data/techo5-linux/wpa.log`, `dmesg | grep -iE 'mtk|sdio|wlan|
  wlanProbe'`, and `/run/techo5/net.err` in rootfs. Do not print SSID/PSK.

## 8. Audio

* Defaults are deliberately quiet: CS42526 AOUT1/2/3 = 200 (-27.5 dB),
  `Ext_Speaker_Amp_Switch=Off`/`Ext_Speaker_Amp_Mute=On` at idle, software
  volume 15 in validated tests. Do not replay stock `mixer_paths.xml` maximum
  volumes or loud tones.
* `cd /sys/class/sound/card0` / `echod tools mixer` / `echod tools mic -t 2`
  check capture and playback. Capture is card 0 device 1, 9 channels S24_3LE
  with a minimum 513-frame period; echod opens it with period=513, periods=2.
* If the speaker is silent, check the external amp idle gate/mute controls and
  CS42526 init/SHUTDOWN; if the microphones are silent, check the physical
  mute latch (`/sys/devices/platform/gpio-privacy/state`). Software cannot
  release a latched mute; press the physical mute button once.
* Wake-word models are copied to `/data/misc/echolocal/models/`; echod logs
  should show `board=octave`, `privacy: mute backend backend=gpio-privacy`, and
  wake detection scores; no vendor DSP tuning is applied (`DriverTuning=false`).
* Temporary test changes (echo cancellation, mixing, ducking, volume) should
  be restored to safe defaults in `/data/misc/echolocal/state.json` and HA.

## 9. LED ring

`lp5036:ledmod_0..23` are 24 modules; 12 logical segments map to adjacent
module pairs (segment n -> modules 2n, 2n+1). `echod tools led seg 0 ff0000`
must light modules 0/1, `seg 11 0000ff` modules 22/23, `all` all 24, `off`
blank. If effects look mirrored or shifted, the physical module order may
differ; document and adjust the mapping rather than guessing.

## 10. Home Assistant adoption / Noise errors

* echod advertises ESPHome native API (TCP 6053) via mDNS; Home Assistant
  discovers `_esphomelib._tcp` and creates a zeroconf ESPHome flow. Confirm
  the flow with empty input to create/load the device entry; echod logs
  `api: a Home Assistant added this device and set its key`, writes the
  persistent PSK to `/data/misc/echolocal/psk` (45 B, 0600), and re-advertises
  `key=set`.
* On the adoption/reconnect burst, a couple of one-time
  `client connected in plaintext but this device requires Noise` lines can
  appear while HA reconnects; they should not repeat on later boots. If the
  entry fails persistently, remove the HA entry, confirm `/data/misc/
  echolocal/psk` persistence/permissions (do not print its contents), reboot
  through the tethered chain, and re-adopt.
* Never paste the PSK, HA entry IDs/tokens, MAC suffix device names with
  private context, or full logs into public issues.

## 11. Backup / restore issues

* `octave_brom_dump.py` defaults to skipping `system_a,system_b,userdata,cache`
  for a quick M0-style dump. For the full backup needed by this repo use
  `--all-partitions` (and optionally `--full-user` for a raw user-area image);
  this is slow (~several GiB over BootROM). `manifest.json` records every
  partition and area.
* `octave_verify_backup.py` must print `BACKUP_SET_VERIFIED_OK`; if a file is
  missing or mismatched, re-dump/repair the backup and verify again before any
  write or revert.
* `octave_restore_stock.py` defaults to slot-B/scratch `misc expdb swdl boot_b
  lk_b`; it verifies each backup file against `manifest.json` and readback
  SHA256 after writing. Slot A partitions are only written if explicitly
  named.
* `octave_restore_untethered.py` restores the four areas changed by the
  optional experimental untethered route (`tee1`, `expdb`, `lk_b`, `boot0`)
  from your verified backup (or `--lk-image` for the tethered kaeru `lk_b`),
  with readback checks. It never writes RPMB; `--check-ar-only` only reads and
  prints RPMB block 0. Run it before `octave_restore_stock.py` if you used the
  untethered route. See `docs/untethered.md` §7.
* `octave_restore_userdata.py` refuses if `/dev/mmcblk0p16` is mounted on the
  device: unmount `/data` in rescue first. It streams bytes with busybox
  `nc`+`dd`; do not mount the raw `userdata.img` read-write on the host.

## 12. Build issues

* **Missing Alpine/APK/models/wpa_supplicant:** run
  `python3 "$TECHO5/tools/fetch-inputs.py" --device dot --dot "$TECHO5_DOT"
  --out "$TECHO5_DOT/inputs"` and build the patched supplicant with
  `(cd "$TECHO5_DOT" && bash tools/linux/build-wpa-supplicant.sh)`.
  `build_octave_boot.py` accepts a single fetched revision if an upstream
  package pin names an older APK, but errors on missing/multiple inputs.
* **echod patch or build fails:** apply `build/echod-octave.patch` to a clean
  `techo5` checkout at a compatible commit (tested `5dda64a0`). Build with
  `GOOS=linux GOARCH=arm GOARM=7 CGO_ENABLED=0 go build -tags "dot octave"
  -ldflags='-s -w' ./cmd/echod`. The builder rejects non-32-bit-ARM ELFs.
* **Boot image > 16 MiB:** the builder errors rather than truncating. Check
  that you did not include debug extras or a wrong initramfs; the standard
  ramdisk is ~6.5 MiB and final image ~12.8 MiB.
* **`debugfs` missing:** install e2fsprogs to extract Wi-Fi modules/firmware
  from `system_a.img` without mounting.
* **kaeru build:** install `utils/requirements.txt` in a venv (includes
  `liblk` from git, `capstone`, `pyasn1`); use the shipped wrappers with
  `CROSS_COMPILE="$REPO/kaeru-octave/build-support/arm-clang-"`. Use the
  correct stock `lk.img` extracted from your own `lk_a.img`.
* **stage3 build:** set `BP` to your kamakiri `brom-payload` directory; it
  needs `common.c`, `libc.c` and headers from kamakiri plus clang/lld/LLVM
  tools. Output should be 500 bytes.

## 13. Untethered route issues

The optional experimental untethered route is documented in
`docs/untethered.md`. It needs your own genuine pre-2023 octave preloader with
`check_part_overlapped` intact and a matching old TEE image. The repo does not
host either.

* **`octave_write_untethered.py` stops with `RPMB_AR_MISMATCH` or an invalid
  RPMB block:** do not bypass it, and never write RPMB. Compare the printed
  stored header/PL/TEE/LK values with your donor preloader's declared PL
  version, your stock TEE version and your stock LK trailer version (the tested
  stock unit had `0x0001` for all three). A mismatch means the preloader's AR
  gate would hang (stored > current) or write RPMB to raise counters (stored <
  current, one-way door). Stop and investigate; restore from backup if needed.
* **`--ar-versions` LK mismatch:** the LK value has to equal the version in your
  backup `lk_b.img` trailer (`image+size-0x102..-0x101`). The tool parses and
  checks it. Do not hand-edit the backup.
* **Boot stops at fastboot `0bb4:0c01` instead of Echo Studio Linux:** either
  the stock LK GPIO42 Action-key fastboot check (`0x41E1ACF0`) was not
  neutralized in the expdb kaeru image, or you wrote the tethered `lk_b` kaeru
  image to `expdb` instead of the untethered build. Rebuild with
  `untethered/build_kaeru_expdb.sh` (which applies
  `kaeru-octave/patches/untethered-expdb.diff`) and rewrite `expdb`. The
  tethered `lk_b` build keeps the fastboot stop on purpose.
* **Hangs or USB goes dark after the preloader `0e8d:2000` window:** the crafted
  TEE/payload geometry does not match your preloader, or the payload did not
  load `expdb`. Check that the donor TEE image matches the donor preloader and
  that your pre-2023 preloader uses the tested geometry (or re-derive the
  `build_tee.py` overrides and payload addresses). On the 2021-03-26 build the
  real bdev base is `0x102a28` and the read method is `0x102a48`. Recover via
  BootROM with Action held and `octave_restore_untethered.py`.
* **Stock preloader rejects the chain, or there is no TEE fallback:** your
  BootROM (SBC) has to accept the donor preloader, and that preloader has to
  accept your stock signed `lk_b` and stock `tee2`. The tested donor 2021
  preloader accepted the tested stock 2023 LK/TEE. If yours does not, the chain
  stops before payload or before booting; restore from backup and stay tethered.
* **Restore does not boot techo5 after `--lk-image`:** `misc` must still select
  the techo5 slot B, and `boot_b` must still contain the techo5 boot image. Run
  the tethered handbook boot helper (`tools/octave_tethered_boot.py
  --boot-techo5 --attempts 8`) and confirm `TECHO5_BOOT_OK`; early resets are
  retried.
* **Never commit** a donor preloader/TEE image, donor dump, stock LK/TEE or
  crafted/built image. The repository ships none. Keep all of them in `$WORK`
  and scrub your logs.
