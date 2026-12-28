# Troubleshooting

> **Independent research / tethered, or untethered with a donor preloader / BROM-open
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

* The old intermittent reset ~8-9 s after `fastboot continue` was a race in
  the stock USB driver: `mt_usb_ext_vbus_detect_init()` requested the
  VBUS-detect IRQ before initializing the delayed work that its handler
  schedules. With USB attached, the IRQ fired during probe, `mod_timer()` hit
  `BUG_ON(!timer->function)`, and `CONFIG_PANIC_ON_OOPS=y` panicked and reset
  the SoC. Current `boot-octave-techo5.img` builds rename `vbusdetect_gpio`
  to `vbusdetect_gpix` in the appended Octave DTBs, so `mt_usb_init()` logs
  `mt_usb: cannot find vbusdetect_gpio, vbus detection not supported`, skips
  the VBUS IRQ, and the USB ACM gadget still connects. Rebuild and rewrite
  `boot_b` if an older image still resets. pstore evidence from before the
  fix shows `Oops#1 Part1`, `Panic#2 Part1` and `console-ramoops`.
* `--boot-techo5` still retries the full power-cycle/tether chain on
  timeout/reset (default 8 attempts, 15 s console timeout). Logs show
  `TECHO5_BOOT_RETRY reason=reset|timeout|rescue|...` and
  `TECHO5_BOOT_OK`/`TECHO5_BOOT_FAILED`. This is not store/rootfs corruption.
* Disabling the VBUS-detect GPIO means cable unplug/replug detection and OTG
  host switching are not active; the Echo is a self-powered USB peripheral and
  the gadget connects at boot with VBUS assumed present.
* **Rescue console product:** `Echo Studio Linux rescue` (vs normal `Echo
  Studio Linux`). The default `--boot-techo5` rejects rescue and retries. Use
  `--boot-techo5 --accept-rescue` only for the first no-store boot / when you
  deliberately want rescue (e.g. `slotctl rescue`, deploy, restore userdata).
* The ramdisk stays in rescue when: no store on userdata, `rescue` marker is
  present, `tries >= 5` (five unhealthy boots in a row), or cmdline has
  `techo5.rescue=1` (debug image).
* Rescue applies the firewall before Wi-Fi and, when
  `/data/misc/echolocal/ssh/authorized_keys` is non-empty, starts keys-only
  dropbear on port 22 with the same host key as slot boots. Without a key,
  only the USB console is available. The deploy and userdata restore tools
  use firewall-permitted ports 8181 and 8928 for their temporary transfers.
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
* To deploy without the USB ACM console, use `--transport ssh` with
  `--ssh-key` and optionally `--ssh-known-hosts`; add `--enter-rescue` to run
  `slotctl rescue` over SSH and cold-cycle the smart plug (`ECHO_PLUG_HOST`)
  before deploying. The rescue firewall allows the upload ports 8181 and 8928.
* After the boot has committed healthy, run
  `python3 tools/octave_smoke_test.py --host "$OCTAVE_DEVICE_HOST"`
  (optionally with `--expected-echod-sha256`) to check slots, tries, echod,
  ports, memory, disk, pstore and recent fatal/OOM lines over SSH.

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

* Safe defaults: CS42526 AOUT1/2/3 = 240 (-7.5 dB),
  `Ext_Speaker_Amp_Switch=Off`/`Ext_Speaker_Amp_Mute=On` at idle, software
  volume 15 in validated tests. Do not replay stock `mixer_paths.xml` maximum
  volumes or loud tones. The startup log's `octave driver tuning loaded` line
  includes `alex_protection="[Woofer Tweeter MidRight MidTop MidLeft]"` when
  the unit's ALEX configs loaded; missing or unsupported ALEX stages are logged
  as `octave ALEX protection` warnings. The voltage and thermal compressors are
  ported; the nonlinear Bl(x)/Kms(x)/Le(x) correction and disabled excursion
  stages are not, so keep levels sensible.
* `cd /sys/class/sound/card0` / `echod tools mixer` / `echod tools mic -t 2`
  check capture and playback. Playback should show `channels: 6` in
  `/proc/asound/card0/pcm0p/sub0/hw_params` when the five-driver tuning loaded.
  Capture is card 0 device 1, 9 channels S24_3LE with a minimum 513-frame
  period; echod opens it with period=513, periods=2.
* Tuning files live in `/store/techo5/audio-algorithms` and are adopted from
  the unit's own `system_a` at boot. echod logs `octave driver tuning loaded`
  with the five driver EQ file names and `channels=6`. If those files are
  missing, echod logs `the octave driver tuning is not available, playing
  untuned` and falls back to the old safe stereo path. Re-run the boot script
  or copy the files from your own `system_a`; never commit them.
* If the speaker is silent, check the external amp idle gate/mute controls and
  CS42526 init/SHUTDOWN. A pop or crackle right after a long idle (the amp
  sleeps after 10 s) is the amplifier waking: the gate now waits 800 ms after
  raising `Ext_Speaker_Amp_Switch` before releasing `Ext_Speaker_Amp_Mute`,
  matching stock `mixer_paths.xml`'s woofer-pop delay, instead of the old
  75 ms. Older rootfs builds can crackle once after each idle sleep. If the
  microphones are silent, check the physical
  mute latch (`/sys/devices/platform/gpio-privacy/state`). Software cannot
  release a latched mute; press the physical mute button once. While muted the
  mute button's red LED is lit; the full ring is off by default and only turns
  red if an effect is chosen for **Ring while muted**.
* Echo cancellation on the Studio uses a software reference built from the
  mono average of the five rendered drivers; capture loopback channels 7 and
  8 are silent in the six-channel speaker path. A healthy log over music
  shows `echo cancellation running engine=builtin ref_dbfs=...` and
  `echo cancellation idle best_db=...` around 15 to 21 dB on one unit at
  volume 15. If it shows `best_db` near 0, or repeated `echo cancellation
  running` at `ref_dbfs` near -75 dBFS, the booted rootfs predates this fix.
  Wake words over music depend on this cancellation.
* Wake-word models are copied to `/data/misc/echolocal/models/`; echod logs
  should show `board=octave`, `privacy: mute backend backend=gpio-privacy`, and
  wake detection scores. The HA Bass, Treble and Clearer speech controls now
  run in the loaded octave chain. On octave, Bass and Treble are normal main
  card controls rather than Configuration-category entities.
* Microphone calibration is read from `/proc/idme/miccal.0..6` at startup and
  the log shows `microphone calibration loaded source=/proc/idme/miccal mics=7`.
  If it shows `microphone calibration unavailable; using unity trim`, check
  that those IDME files are readable and non-zero; unity trim leaves the array
  working without the factory per-channel trims. A healthy wake test logs
  `wake detected ... crossing=... cutoff=0.85` and `sent audio ... clipped=0`.
* Room placement on the Echo Studio is the **Room placement** select (Corner,
  Wall, Freespace; default Wall) in the device's Configuration entities. Echod
  logs `restored what=room_placement using=Wall` at startup and `octave room
  placement room=...` when the write loop applies a change; Freespace is the
  stock bypass and removes the room EQ. If the select is missing, the booted
  rootfs predates this echod feature.
* Temporary test changes (echo cancellation, mixing, ducking, volume) should
  be restored to safe defaults in `/data/misc/echolocal/state.json` and HA.

## 9. LED ring

`lp5036:ledmod_0..23` are 24 modules; 12 logical segments map to adjacent
module pairs (segment n -> modules 2n, 2n+1). `echod tools led seg 0 ff0000`
must light modules 0/1 and `seg 11 0000ff` modules 22/23, `all` all 24, `off`
blank. Verified on hardware: increasing module and segment order runs clockwise
seen from above, with segment 0 spanning the bottom between the volume-up and
volume-down buttons, and no split pairs. If a future unit's effects look
mirrored or shifted, document the measured module order and adjust the mapping
rather than guessing.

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
  optional donor-preloader untethered route (`tee1`, `expdb`, `lk_b`, `boot0`)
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
  `techo5` checkout at a compatible commit (tested `81925b6e`). Build with
  `GOOS=linux GOARCH=arm GOARM=7 CGO_ENABLED=0 go build -tags "dot octave"
  -ldflags='-s -w -X github.com/HuskerMinion/techo5/echod/internal/layout.Version=v0.1.0-octave'
  ./cmd/echod`. The builder rejects non-32-bit-ARM ELFs. The patch applies
  to clean `81925b6e` and passes `go test -tags "dot octave" ./...` and
  `go vet -tags "dot octave" ./...`; the dot, dot cannoli, dot donut, spot,
  panel and untagged builds still compile.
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

The optional donor-preloader untethered route is documented in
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

## 14. Home Assistant update card

The current octave build is stamped `v0.1.0-octave` and compiles no update
channel. Its update package returns `Published() == false`, and its rootfs
architecture key is `arm-octave`, so it cannot pick a `techo5-dot` `arm-dot`
asset even if releases are added later.

Home Assistant should show no firmware update. If an older `v0.0.0-dev` build
already created an update card, reload the ESPHome integration or restart
Home Assistant to clear the cached offer. Do not install an update offered by
that older build: it was the Echo Dot 2 rootfs and would unpack it into
`slot b`.

## 15. Spotify Connect and AirPlay streaming

* Spotify Connect needs the D-Bus and Avahi packages and `/usr/local/bin/techo5-librespot`
in the rootfs. Build librespot with `techo5/tools/linux/build-librespot.sh` and pass it to
`build_octave_boot.py` with `--librespot` (or leave the default
`$TECHO5/bin/techo5-librespot-arm` in place).
* `streaming: Spotify Connect is on, but this image does not carry librespot and avahi`
means an older rootfs without those files is still booted. Deploy a rootfs built with the
current builder.
* `Avahi error: Setting up dns-sd failed: I/O error: No such file or directory` usually means
`/var/run` is a real directory instead of the Alpine `../run` symlink, because the Avahi APK
contains `var/run/`. The builder now restores the symlink after unpacking the rootfs APKs.
Check that `/run/dbus/system_bus_socket` and `/run/avahi-daemon/socket` exist while Spotify
Connect is enabled.
* The Spotify switch is off by default. Turn on **Spotify Connect** in Home Assistant; echod
starts D-Bus, Avahi and librespot as the `streaming` user. The firewall already accepts the
Spotify Connect port (4070/tcp).

* AirPlay needs D-Bus, Avahi and either Alpine's `/usr/bin/shairport-sync` (classic) or
the built pair `/usr/local/bin/techo5-shairport-sync` and `/usr/local/bin/techo5-nqptp`.
The builder includes the classic package and copies the AirPlay 2 pair when built with
`techo5/tools/linux/build-shairport-sync.sh`. AirPlay 2 also uses `/dev/shm`, which the
boot script mounts, and the firewall's AirPlay rules.
* If AirPlay is on but no receiver runs, check the echod log for `streaming: on` and for
shairport-sync or nqptp errors. The metadata warning about an empty
`metadata.cover_art_cache_directory` is harmless.
* On octave, **AirPlay sets the volume** is on by default: the iPhone slider
moves the device volume and shairport-sync ignores the sender's own scaling,
which fixed AirPlay being much quieter than the voice path. Turn the switch off
under Configuration if you prefer the sender's independent slider.
* If AirPlay is silent or the iPhone drops back to the phone, check that
`/run/techo5-airplay2-jump` says `INPUT 2 -i wlan0` and that
`iptables-legacy -S INPUT` contains `-A INPUT -i wlan0 -j TECHO5-AP2` while the
AirPlay 2 receiver runs. Restarting echod reinstalls the jump; running
`techo5-firewall` manually flushes INPUT until echod starts streaming again.

* DLNA audio is built into echod: turn on the **DLNA** switch and it answers on
port 8181 (`/dlna/device.xml`) and SSDP port 1900/udp. `dlna: renderer on` in the
echod log confirms it is running. DLNA video needs a separate `techo5-ffmpeg`
binary; without it the renderer offers audio only.

## 16. Bluetooth

* Bluetooth needs four modules: Amazon's `btmtksdio.ko` from the unit's own
`system_a` (adopted into `/store/techo5/modules` at boot) and the built
`cmac.ko`, `bluetooth.ko`, `hci_vhci.ko` in `/usr/lib/techo5/modules`. The built
modules must have vermagic `4.4.22+ SMP preempt mod_unload aarch64`.
* `techo5-dot/tools/linux/build-bt-modules.sh` builds the modules. With OpenSSL
3.5 on the build host, `scripts/extract-cert` may fail to link because the
ENGINE API was removed; use OpenSSL 1.1 or stub the PKCS#11 ENGINE block in
`scripts/extract-cert.c` (the build does not use a PKCS#11 token). Pass the
resulting module directory with `--bt-modules` and the `btbridge` binary with
`--btbridge`.
* At boot, `btmtksdio` creates `/dev/stpbt`; `btbridge` creates `hci0`; then
`techo5-bt` starts `bluetoothd` and `bluealsa`. `techo5-bt` can take up to a
minute on the first start while `btmgmt` commands time out; the echod log's
`bluetooth up address=...` line means it is ready. Pair a phone or check the
Home Assistant Bluetooth proxy after that.

## 17. Line in

* The 3.5 mm analog input needs the CS42526 capture path and echod's `linein`
feature (built only on octave). At boot the log should show
`service started service="line in"` and `line in: listening card=0 device=2`.
Turn on the **Line in** switch in Home Assistant if it is off (it is on by
default).
* `line in: signal detected; playing` and `playing received audio from="Line In"
rate=48000 channels=2` mean a source above about -60 dBFS RMS started playback;
`line in: track ended why="source quiet"` follows about 2.5 s after the source
stops. A source already live when the capture opens starts after about 64 ms.
* `line in: capture stopped` with a mixer or ALSA error means the capture device
(PCM device 2) is busy or a control is missing. Stop any other test that holds
`hw:0,2` (for example a serial probe) and check `cat /proc/asound/pcm`.
* The feature sets `CS42526 ADC Gain` to 30 (+15 dB, the maximum) and applies a
fixed +15 dB digital boost with a per-block peak limiter. With a phone or
portable source, music measured around -50 dBFS RMS at 0 dB ADC gain and lands
near -20 dBFS RMS after both stages, close to streaming playback at the same
volume step.
* If line-in is audible only when touching the plug or only as static, check the
speaker volume step first. The echod log prints `volume step=5 of=30` after a
restart and state.json keeps `speaker.volume`; step 5 is -39 dB, so even normal
music is nearly inaudible there. Steps around 15 to 20 are normal listening
levels. Raise the speaker volume and the source's own output before changing the
capture gain.
* A source that is still too hot after the limiter can clip inside the CS42526
ADC itself at +15 dB gain; lower the source's output. A quieter source cannot be
raised further in this build without accepting more noise.
* When another source replaces the speaker's track (Bluetooth, AirPlay, DLNA or
pressing stop), line-in drops out and does not reclaim the speaker while the
line source stays live. Let the line source go quiet for about 2.5 s and play
again, or stop and resume it, to trigger a fresh start. A voice reply that holds
the speaker pauses the line-in track and it resumes afterward.
* The optical mini-TOSLINK path (`hw:0,10`, `ULM_Capture`, `SPDIF In En`) is
present in the stock kernel but is not wired into echod yet. Analog 3.5 mm input
is the supported path in this build.

## 18. SSH, setup page and hardening

* **SSH does not listen:** it is off by default and needs both an authorized
  key and enabled state. In Home Assistant call the `ssh_keys` action with the
  public key line, then turn on the **SSH** switch; echod logs
  `ssh: authorized keys replaced` and `ssh: listening port=22`. On a bench
  unit you can write the public key to
  `/data/misc/echolocal/ssh/authorized_keys` (directory 700, file 600) and set
  `"security": {"ssh": true}` in `/data/misc/echolocal/state.json` while
  echod is stopped, then restart it. Check that `/root/.ssh` points to
  `/data/misc/echolocal/ssh` and `/etc/dropbear` points to
  `/data/techo5-linux/dropbear`. Password logins are intentionally disabled,
  so `Permission denied (publickey)` without a key is expected.
* **SSH session PATH misses tools:** the boot script links `slotctl`,
  `wifi-set`, `to-twrp` and `techo5-net` into `/usr/sbin`; use
  `/usr/local/sbin/<tool>` or a login shell if an older rootfs is booted.
* **Setup page returns 404:** the page is off unless opened by holding Action
  for 0.7 s or by the Home Assistant **Setup page** switch. Open
  `http://<device>:8181/setup`, then press Action once to let the waiting
  browser in. The page closes after 7 minutes idle or an hour at most; closing
  it also ends sessions. Logs, diagnostics and the settings download require
  that same session; requests without it are refused.
* **Avahi or streaming receivers fail after a boot:** check `/` permissions
  with `ls -ld /`. The slot directory must be 0755 so the `avahi` and
  `streaming` users can traverse it; the boot script sets this, and an older
  slot missing that line shows `streaming: avahi stopped err="exit status
  255"`. Redeploy a current rootfs or `chmod 755 /`.
* **Hardening self-check:** `echod tools security-check` should pass
  `sysctl_kernel`, `open_ports` and the mount-permission checks. The
  `mounts_root_and_tmpfs` failure for a writable `/` and `/store` is expected
  on octave because rootfs slots and the store live on userdata; do not try to
  remount them read-only while the system is running. `22/tcp` is allowed only
  while the SSH switch is on.

## 19. Wake words and Amazon's engine

**Alexa (Amazon's engine)** is only offered when the rootfs has
`/usr/local/lib/techo5/pryon_stream` and
`/usr/local/lib/techo5/vendorwake-exec` plus
`/usr/local/sbin/techo5-vendor-wake-adopt`. Rebuild and redeploy the rootfs
with those helper files (`build_octave_boot.py --pryon-stream ... --vendorwake-exec ...`)
if the choice is absent in Home Assistant; the built-in microWakeWord and
openWakeWord models work without them.

Choosing it copies Amazon's engine and Alexa model from the unit's own
read-only `system_a` (`/dev/mmcblk0p13`) into `/store/techo5/vendor-wake`
(about 35 MiB). The release repository and rootfs never contain Amazon's
engine. Test the sandbox from SSH with a 16 kHz mono WAV:

```sh
/usr/local/lib/techo5/vendorwake-exec test --store /store/techo5 \
  --wav /tmp/clip.wav --realtime
```

A working helper prints `ACCEPT keyword="ALEXA"` and exits 0. The Studio's
4.4 kernel has no pid, net, ipc or uts namespace, so the sandbox logs that it
runs without them; the mount namespace, chroot, dropped uid, rlimits and
seccomp filter still apply. Wake detection is local, and the following voice
turn still goes to Home Assistant.

## 19. Wake words and Amazon's engine

**Alexa (Amazon's engine)** is only offered when the rootfs has
`/usr/local/lib/techo5/pryon_stream` and
`/usr/local/lib/techo5/vendorwake-exec` plus
`/usr/local/sbin/techo5-vendor-wake-adopt`. Rebuild and redeploy the rootfs
with those helper files (`build_octave_boot.py --pryon-stream ... --vendorwake-exec ...`)
if the choice is absent in Home Assistant; the built-in microWakeWord and
openWakeWord models work without them.

Choosing it copies Amazon's engine and Alexa model from the unit's own
read-only `system_a` (`/dev/mmcblk0p13`) into `/store/techo5/vendor-wake`
(about 35 MiB). The release repository and rootfs never contain Amazon's
engine. Test the sandbox from SSH with a 16 kHz mono WAV:

```sh
/usr/local/lib/techo5/vendorwake-exec test --store /store/techo5 \
  --wav /tmp/clip.wav --realtime
```

A working helper prints `ACCEPT keyword="ALEXA"` and exits 0. The Studio's
4.4 kernel has no pid, net, ipc or uts namespace, so the sandbox logs that it
runs without them; the mount namespace, chroot, dropped uid, rlimits and
seccomp filter still apply. Wake detection is local, and the following voice
turn still goes to Home Assistant.
