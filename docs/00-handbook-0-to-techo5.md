# Handbook 0: Echo Studio (`octave`) stock -> tethered techo5

> **Independent research project. Not affiliated with, sponsored by, or
> endorsed by Amazon, firebreak, kamakiri, kaeru, or TECHO5.**
>
> **Tethered by default, with an optional donor-preloader untethered route.**
> Every power-on of this handbook's default port needs the host chainloader
> and the physical Action-button gesture (or a dongle). There is also an
> optional donor-preloader untethered route in `docs/untethered.md`. It needs a
> genuine **pre-2023 octave preloader with `check_part_overlapped` intact**
> that you supply yourself; the repository does not host one.
>
> **BROM-open early manufacture units only.** Tested on an early-production
> Echo Studio 1st gen (`octave`, MT8516/MT8167B) with a reachable BootROM
> (`0e8d:0003`).
>
> **Brick risk.** Make and verify a full backup before any write. The default
> tethered steps in this handbook only write slot B/scratch partitions
> (`misc expdb swdl boot_b lk_b`) and the store on `userdata`. They never
> write slot A (`lk_a`, `boot_a`, `system_a`), `boot0`/`boot1`/preloader,
> `tee*`, `persist`, `kb`/`dkb` or `cache`. The optional untethered extension
> also writes `boot0`, `tee1`, `expdb` and `lk_b`, using your own donor
> preloader/TEE and locally built images. Follow `docs/untethered.md` and
> never write RPMB. No warranty.
>
> **Anti-rollback/RPMB is a one-way door.** RPMB version counters only go up;
> a bad RPMB write can permanently brick the unit. Never write RPMB. See
> `docs/untethered.md` §2 before considering the untethered route.
>
> **No Amazon firmware is shipped here.** You supply your own backup and
> locally extracted inputs; third-party projects are cloned from upstream.

This walkthrough takes a stock unit to tethered techo5 with a persistent
rootfs store on userdata, then verifies the result and links the revert path.
The optional untethered extension is summarized in §13 and fully documented
in `docs/untethered.md`.

---

## 0. Support check and safety briefing

Proceed only if all of these are true:

* Echo Studio 1st gen (`octave`, MT8516/MT8167B), early/BROM-open unit.
* You have physical access to the rear micro-USB service port and the Action
  button (you will hold/press it for BootROM, or tape it while using a smart
  plug).
* You have a Linux host with enough disk space for a full backup (~9 GB+),
  build work dirs and extracted inputs, and a second offline copy location.
* The unit has been set up in Fire OS and has saved the Wi-Fi network you want
  techo5 to reuse (credentials stay on the device; nothing is committed).
* You can stop immediately if anything looks wrong. If a write fails or is
  interrupted, do not panic; power-cycle and re-verify from your backup.
* You understand that by default the device will not boot into techo5 on its
  own, so you need the tethered host chain at every power-on. There is an
  optional donor-preloader untethered route (`docs/untethered.md`), but it needs
  your own genuine pre-2023 octave preloader with `check_part_overlapped`
  intact (not hosted in this repository). It has been validated on one unit
  only, and the anti-rollback/RPMB rules must be followed. See
  `docs/untethered-status.md`.
* You understand this has not been reproduced clean by anyone else. It was
  developed live on one unit and written up afterward, so expect to debug,
  check each step against your own unit, and lean on your verified backup (see
  the "Status" section in the top-level `README.md`).

---

## 1. Host setup and environment variables

Install host tools (Debian/Ubuntu example; equivalents elsewhere):

```sh
sudo apt install git make python3 python3-venv python3-pip tar gzip unzip \
    clang lld llvm e2fsprogs device-tree-compiler libusb-1.0-0 \
    android-platform-tools curl xz-utils
# Go 1.26+ (from your distro only if new enough, else go.dev/dl)
# uv (https://docs.astral.sh/uv/)
```

Create a private work directory outside the repository and export the
placeholder variables used below:

```sh
export REPO=/path/to/echo-studio-techo5
export WORK=/path/to/private/echo-studio-work
mkdir -p "$WORK"
export BACKUP="$WORK/backup"
export HW="$WORK/hw"
export BUILD="$WORK/build"
export FIREBREAK="$WORK/firebreak"
export KIT="$WORK/kamakiri-kit"
export KAMAKIRI_SRC="$WORK/kamakiri-src"
export TECHO5="$WORK/techo5"
export TECHO5_DOT="$WORK/techo5-dot"
export KAERU="$WORK/kaeru"
export DTB_OUT="$WORK/dtb"
export OCTAVE_BACKUP_DIR="$BACKUP"
export OCTAVE_KAMAKIRI_KIT="$KIT"
# Set these for your unit/network (never commit them):
export OCTAVE_DEVICE_HOST="<device-ip>"
# Optional smart plug: export ECHO_PLUG_HOST="<plug-ip>" and KASA_BIN=... if needed
```

Install udev rules so your user can open the USB devices without `sudo`
(reload and replug; re-login if `plugdev` is new):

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

---

## 2. Fetch upstream dependencies and inputs

Nothing below is bundled in this repository; clone/fetch from upstream.

```sh
git clone https://github.com/Gamer92000/gamer-firebreak "$FIREBREAK"
(cd "$FIREBREAK" && uv sync)

git clone -b mt8516-donut https://github.com/R0rt1z2/kamakiri "$KAMAKIRI_SRC"

# Prebuilt kamakiri-donut v1.0.0 kit (stage1.bin / stage2.bin):
# obtain it via firebreak's documented download/cache flow (see
# firebreak docs/devices.md and its pinned SHA256 for kamakiri-donut-v1.0.0.zip),
# unpack the zip's kamakiri/ tree into $KIT so that
# $KIT/brom-payload/stage1/stage1.bin and $KIT/brom-payload/stage2/stage2.bin exist.

git clone https://github.com/R0rt1z2/kaeru "$KAERU"
git -C "$KAERU" checkout 7e114d76bab9e36dbbceb34071b2b0b3dcd5c85c

git clone https://github.com/HuskerMinion/techo5 "$TECHO5"
git clone https://github.com/HuskerMinion/techo5-dot "$TECHO5_DOT"
# Tested revisions: techo5 81925b6e, techo5-dot c57846e. Newer commits may
# need small patch/API adjustments; record what you use.

python3 "$TECHO5/tools/fetch-inputs.py" --device dot --dot "$TECHO5_DOT" --out "$TECHO5_DOT/inputs"
```

Build the patched `wpa_supplicant` required by the MT7668 driver (this takes a
while; needs network and `/usr/bin/pkg-config`):

```sh
(cd "$TECHO5_DOT" && bash tools/linux/build-wpa-supplicant.sh)
# -> $TECHO5_DOT/build/wpa_supplicant/wpa_supplicant
```

Note: `fetch-inputs.py` may warn that an upstream package pin is stale and
fetch a newer APK; `build/build_octave_boot.py` accepts the single fetched
revision of the same package if the exact pinned filename is absent. Do not
hand-edit files in `$TECHO5_DOT` unless you know why (and do not commit them
to this repo).

---

## 3. Check the unit (read-only)

Connect the unit's micro-USB port to the host and plug in barrel power. Run
from the firebreak environment:

```sh
cd "$FIREBREAK"
uv run python "$REPO/tools/usb_state_watch.py" --seconds 60   # in another terminal or before gestures
```

Power-cycle with the Action button held to confirm the BootROM appears as
`0e8d:0003` (the unit is dark); release after the window. Then check the
security state read-only:

```sh
cd "$FIREBREAK"
uv run python "$REPO/tools/octave_secureboot_check.py"
```

Expect hardware code `0x8167` and `GET_TARGET_CONFIG` low bits `SBC=1`,
`DAA=1`, `SLA=0` on tested units. If the BootROM never appears, stop; see
`docs/troubleshooting.md`.

---

## 4. Full backup and verification

Take a read-only dump of your own unit through BootROM + kamakiri stage2.
Start the tool, then power-cycle with Action held when it waits for BootROM:

```sh
mkdir -p "$BACKUP" && chmod 700 "$BACKUP"
cd "$FIREBREAK"
uv run python "$REPO/tools/octave_brom_dump.py" \
    --kit "$KIT" \
    --out "$BACKUP" \
    --all-partitions
```

This reads GPT, IDME, boot0/boot1 and every partition including `system_a`,
`system_b`, `userdata` and `cache` (~8 GB total; expect a long run over
BootROM). It never writes to the device. `manifest.json` in `$BACKUP` records
sizes and SHA256 for every partition/area; IDME identifiers are saved locally
in `boot1-idme-head.bin` and not printed.

Verify the complete set and make a second offline copy (example uses `cp -a`
to your own offline location; never put backups in the repository):

```sh
python3 "$REPO/tools/octave_verify_backup.py" --backup-dir "$BACKUP"
# must end with: BACKUP_SET_VERIFIED_OK
cp -a "$BACKUP" /path/to/offline/second-copy
# verify the second copy again against manifest.json before proceeding
```

Do not continue unless `BACKUP_SET_VERIFIED_OK` succeeds. Treat `$BACKUP` as
private (it contains Amazon firmware, device-unique keys/IDME/userdata).

---

## 5. Extract your own hardware inputs

From your verified backup, extract the stock LK, FPGA bitstream, Wi-Fi
modules/firmware, and optionally the DTBs for reading hardware locally:

```sh
python3 "$REPO/extract/extract_hardware_from_backup.py" \
    --backup-dir "$BACKUP" --out-dir "$HW"

# optional: DTBs/DTS for reading hardware (keep private)
python3 "$REPO/extract/extract_dtb_from_boot.py" \
    --boot "$BACKUP/boot_b.img" --out "$DTB_OUT" --decompile
```

`$HW` contains `lk.img`, `i2s_to_spi_v209.bin`, `modules/*.ko`,
`firmware/*`. Do not commit `$HW` or `$DTB_OUT`.

---

## 6. Build `stage3.bin`

```sh
export BP="$KAMAKIRI_SRC/brom-payload"
bash "$REPO/stage3/build.sh"
mkdir -p "$BUILD"
cp "$REPO/stage3/stage3.bin" "$BUILD/stage3.bin"
ls -l "$BUILD/stage3.bin"   # reference: 500 bytes
```

Reference build with clang 23:
`sha256 0d8d914146bcfa56148b80c61fd98bda77cd7c236c6d592ad567eed8afb92b84`.
This payload is loaded into SRAM on every tethered boot and patches only the
preloader's production-key call at `0x00201e6e`; see `stage3/README.md`.

---

## 7. Build the `kaeru-octave` LK (`lk_b`)

Apply our port patch/files to your pinned kaeru checkout and build with the
shipped clang/lld wrappers:

```sh
git -C "$KAERU" apply "$REPO/kaeru-octave/patches/upstream-changes.diff"
mkdir -p "$KAERU/configs/amazon" "$KAERU/board/amazon/include"
cp "$REPO/kaeru-octave/configs/amazon/octave_defconfig" "$KAERU/configs/amazon/"
cp "$REPO/kaeru-octave/board/amazon/board-octave.c" "$KAERU/board/amazon/"
cp "$REPO/kaeru-octave/board/amazon/include/mt8516-octave.h" "$KAERU/board/amazon/include/"
cp "$REPO/kaeru-octave/build-support/aeabi_compat.S" "$KAERU/arch/arm/"

# ignore harmless clang warnings about GCC-only flags
make -C "$KAERU" octave_defconfig
make -C "$KAERU" -j"$(nproc)" \
    CROSS_COMPILE="$REPO/kaeru-octave/build-support/arm-clang-"

python3 -m venv "$WORK/kaeru-venv"
"$WORK/kaeru-venv/bin/pip" install -r "$KAERU/utils/requirements.txt"
"$WORK/kaeru-venv/bin/python" "$KAERU/utils/patch.py" \
    "$KAERU/configs/amazon/octave_defconfig" \
    "$HW/lk.img" kaeru -l stageone \
    -o "$BUILD/octave-kaeru-lk_b.bin"
ls -l "$BUILD/octave-kaeru-lk_b.bin"   # reference: 262248 bytes at tested revision
```

The defconfig uses `CONFIG_BOOTLOADER_PARTITION_NAME="lk_b"` so the kaeru
sub-image lives inside `lk_b` and `expdb` stays empty. Do not write this image
to `lk_a`; only `lk_b` is written later with readback verification.

---

## 8. Build patched `echod`, rootfs and boot image

Patch a clean techo5 checkout and cross-build `echod` for armv7:

```sh
git -C "$TECHO5" apply "$REPO/build/echod-octave.patch"
(cd "$TECHO5/echod" && \
    GOOS=linux GOARCH=arm GOARM=7 CGO_ENABLED=0 \
    go build -tags "dot octave" \
      -ldflags='-s -w -X github.com/HuskerMinion/techo5/echod/internal/layout.Version=v0.1.0-octave' \
    -o "$BUILD/echod-octave" ./cmd/echod)
ls -l "$BUILD/echod-octave"   # 32-bit ARM ELF
```

Optional sanity check of the LED tests:

```sh
(cd "$TECHO5/echod" && go test -tags "dot octave" ./internal/hardware/led ./internal/layout)
```

Now build the rootfs slot tarball and the boot image from your own inputs:

```sh
mkdir -p "$BUILD"
python3 "$REPO/build/build_octave_boot.py" \
    --backup-dir "$BACKUP" \
    --hw-dir "$HW" \
    --echod "$BUILD/echod-octave" \
    --techo5-dot "$TECHO5_DOT" \
    --techo5 "$TECHO5" \
    --out "$BUILD"
```

Expected outputs in `$BUILD`:

* `boot-octave-techo5.img` (stock ARM64 kernel code with patched appended DTBs + techo5 ramdisk, <= 16 MiB)
* `techo5-octave-rootfs.tar.gz`
* `rootfs-sha256sum.txt` and `rootfs-manifest.tsv`
* `rescue-initramfs.cpio.gz`

The script never bundles credentials/firmware: Wi-Fi modules/firmware and
the FPGA bitstream are adopted into the userdata store from the rescue
ramdisk; no Wi-Fi or HA secrets are in the rootfs.

---

## 9. Write the permanent partitions (BootROM, readback verified)

This writes only `misc`, `expdb`, `swdl`, `boot_b`, `lk_b` through BootROM +
kamakiri stage2 and verifies every readback SHA256. `misc` is generated as a
BCB selecting slot B (A prio 14, B prio 15); `expdb`/`swdl` are restored to
your stock-empty backup; `boot_b` gets your built image padded to 16 MiB;
`lk_b` gets your kaeru image padded to 1 MiB. Slot A and boot0/boot1 are not
touched.

Start the script, then power-cycle the unit with Action held when it waits for
BootROM (or have it ready):

```sh
cd "$FIREBREAK"
uv run python "$REPO/tools/octave_write_techo5.py" \
    --backup-dir "$BACKUP" --kit "$KIT" \
    --boot-image "$BUILD/boot-octave-techo5.img" \
    --lk-image "$BUILD/octave-kaeru-lk_b.bin"
```

Expect the `payload ...` lines followed by `WRITTEN ...: readback SHA256 MATCH`
for all five and final `TECHO5_PARTITIONS_WRITTEN_OK`. If a readback fails or
the run is interrupted, power-cycle and re-run (the backup remains the source
of truth). Do not proceed if any readback mismatched.

---

## 10. First tethered boot into rescue and store deployment

The device now has slot B images and an empty store; the first boot stays in
the ramdisk rescue environment. Use the tethered boot retry loop with
`--accept-rescue` (normal techo5 boots reject the rescue product by default).
Choose one power-cycle method:

* smart plug: `plug.py` with `ECHO_PLUG_HOST` set, or
* manual: add `--manual-power-cycle` and follow the prompt each attempt
  (remove power, keep Action held/taped, restore power, press Enter), or
* other switched power: `--power-cycle-cmd '<your command>'`.

Example (manual; add `--no-notify` if desired):

```sh
cd "$FIREBREAK"
uv run python "$REPO/tools/octave_tethered_boot.py" \
    --kit "$KIT" \
    --stage3 "$BUILD/stage3.bin" \
    --boot0 "$BACKUP/boot0.bin" \
    --boot-techo5 --accept-rescue --manual-power-cycle \
    --attempts 8 --techo5-timeout 15
# expect final: TECHO5_RESCUE_OK attempt=... elapsed=...
```

Each attempt: power-cycle with Action held -> BootROM `0e8d:0003` -> stage1 ->
stage3 preloader request/upload -> marker `0x7ead0002` -> fastboot `continue`
-> USB console `0e8d:2000` product `Echo Studio Linux rescue`. The current
builder disables the stock VBUS IRQ race in the appended Octave DTBs
(`docs/boot-chain.md` section 5), so early-boot resets are now a fallback that
still triggers automatic full retries; up to 8 attempts.

### 10.1 Get the rescue device address

Connect to the USB ACM console (root shell; `/dev/ttyACM0`, e.g. `screen
/dev/ttyACM0` or `picocom`). Wait for Wi-Fi association (the rescue uses the
unit's saved Fire OS network). In the device shell:

```sh
ip -4 addr show wlan0
# or: ifconfig wlan0
# also: cat /data/techo5-linux/first-boot.log
```

Do not print/paste the address or logs publicly. Export it on the host as
`OCTAVE_DEVICE_HOST` (or pass `--host`). If no address appears, see
`docs/troubleshooting.md` section 6/7.

### 10.2 Deploy and verify the persistent store

From the host (pure Python 3, can run outside firebreak's venv):

```sh
python3 "$REPO/tools/octave_deploy_store.py" \
    --rootfs-tar "$BUILD/techo5-octave-rootfs.tar.gz" \
    --checksums "$BUILD/rootfs-sha256sum.txt" \
    --host "$OCTAVE_DEVICE_HOST" \
    --acm /dev/ttyACM0
```

It uploads the tarball and checksums to `/data`, verifies the tarball SHA256
on device, unpacks slot `a`, verifies every file with busybox `sha256sum -c`,
writes store markers (`active=a`, `slots/a.state=good`, `tries=0 install`),
copies MT7668 modules/firmware and the FPGA bitstream from the rescue into
the store, copies wake-word models to persistent state, syncs, and unmounts
`/data`. Expect `TAR_RC=0`, `HASH_RC=0`, `... UNMOUNTED`, and
`STORE_DEPLOY_OK`.

---

## 11. Boot techo5 (normal tethered start) and verify

Now the store exists, so boot without `--accept-rescue` (rescue consoles are
rejected and retried). Example with manual power cycling:

```sh
cd "$FIREBREAK"
uv run python "$REPO/tools/octave_tethered_boot.py" \
    --kit "$KIT" \
    --stage3 "$BUILD/stage3.bin" \
    --boot0 "$BACKUP/boot0.bin" \
    --boot-techo5 --manual-power-cycle \
    --attempts 8 --techo5-timeout 15
# expect final: TECHO5_BOOT_OK attempt=... elapsed=...
```

If using the smart plug, omit `--manual-power-cycle` and set
`ECHO_PLUG_HOST`. Each attempt powers on with Action held/taped, runs the
tethered chain, verifies preloader upload + `0x7ead0002`, runs `fastboot
continue`, and waits for USB product exactly `Echo Studio Linux`. The
builder disables the stock VBUS IRQ race that caused the old early-boot
resets, and the retry loop remains as a fallback; 24/24 cold starts succeeded
in validation after the fix.

### 11.1 Verify the running system

Connect to the USB ACM console (`Echo Studio Linux`) and check (do not paste
logs/secrets publicly):

```sh
cat /etc/techo5-release
cat /run/techo5/slot
cat /data/techo5-store/techo5/tries
cat /data/techo5-store/techo5/slots/a.state
pidof echod
tail -n 40 /data/techo5-linux/echod.log
ip -4 addr show wlan0
```

* The rootfs slot is on `/data/techo5-store/techo5/slots/a`; echod logs should
  show `board=octave`, `privacy: mute backend backend=gpio-privacy`, wake-word
  models loaded, and the ESPHome API on TCP 6053. After echod stays up, the
  boot script runs `slotctl commit` and writes `tries = 0 healthy`.
* Optional remote access: send your public key with the Home Assistant
  `ssh_keys` action and turn on the **SSH** switch; echod starts dropbear on
  TCP 22 with password logins disabled. The setup page at
  `http://<device>:8181/setup` is off until opened with the Home Assistant
  switch or an Action hold of 0.7 s, and a waiting browser is let in by an
  Action press. The boot script applies the firewall and hardening sysctls,
  and rescue uses the same userdata key on port 22 when one is present.
* Check the LED ring from the console (optional, safe):
  `echod tools led seg 0 ff0000`, `seg 11 0000ff`, `all 00ff00`, `off`.
* Check the mixer safe defaults: CS42526 AOUT volumes at 240 (-7.5 dB),
  external amp muted/off when idle; do not raise to stock maximum levels.
  `echod tools mic -t 2` should show 9-channel capture with active mics
  (channels 0 to 6) and zero reference channels when quiet. echod should log
  `octave driver tuning loaded` and playback should show six channels.
* The physical mute latch can only be released by the physical mute button;
  see `docs/troubleshooting.md` section 8.

### 11.2 Adopt in Home Assistant

1. Ensure Home Assistant and the device are on the same network. echod
   advertises ESPHome native API via mDNS (`_esphomelib._tcp`).
2. In Home Assistant, add the discovered ESPHome device (zeroconf) and
   confirm with empty input. echod logs the key provisioning, writes the
   persistent Noise PSK to `/data/misc/echolocal/psk` (mode 0600), and
   re-advertises `key=set`.
3. Keep the PSK/entry IDs private. A couple of one-time
   `client connected in plaintext but this device requires Noise` lines during
   the adoption/reconnect burst are expected; they should not recur.
4. Test a quiet wake-word -> HA pipeline -> spoken reply at safe volume
   (volume 15 and CS42526 AOUT 200 in validation). Temporary echo-cancel/
   ducking/mixing changes must be restored to safe defaults afterwards.

---

## 12. Every power-on, and returning to stock

* **Every techo5 power-on (default tethered path)**: run the tethered start
  with `--boot-techo5`, `--boot0 "$BACKUP/boot0.bin"`, `--stage3
  "$BUILD/stage3.bin"`, `--kit "$KIT"`, and your chosen power-cycle method.
  The default device does not self-boot into techo5 without the host/dongle.
* **Do not expect stock boot to work while `lk_b` is kaeru**: the stock
  preloader on flash rejects the unsigned LK; stock Fire OS remains safe in
  slot A and is reached by reverting slot-B/scratch partitions.
* **Revert to stock**: follow `docs/revert.md` to restore userdata from your
  verified `userdata.img` (from rescue with `/data` unmounted), restore
  `misc expdb swdl boot_b lk_b` from your backup via BootROM with readback
  verification, then prove stock boot without tethering.
* **Troubleshooting**: `docs/troubleshooting.md`. **Hardware/boot details**:
  `docs/hardware-octave.md`, `docs/boot-chain.md`. **Untethered route**:
  `docs/untethered.md`, `docs/untethered-status.md`.

Keep `$BACKUP` and its second offline copy intact. Never commit `$WORK`,
`$BACKUP`, `$HW`, `$DTB_OUT`, `$BUILD` or logs to the repository.

---

## 13. Optional donor-preloader untethered route

The steps above produce the default tethered setup. This optional extension
cold-boots from power-on to the same slot-B techo5 with no host or dongle, but
**only if you supply your own genuine pre-2023 octave preloader with the old
`check_part_overlapped` primitive intact and a matching old TEE image**. The
repository does not host a pre-2023 preloader, donor TEE, stock LK/TEE or any
crafted image. The stock 2023 preloader shipped on tested units has the
overlap guard patched and does not work for this route.

The full method, builders, anti-rollback rules and restore steps are in
`docs/untethered.md`, with builders under `untethered/`.

1. Finish the tethered layout above (slot B `boot_b`, `misc`, userdata store).
2. Build the preloader payload, crafted `tee1` image (from your donor old TEE)
   and `expdb` kaeru image (from a fresh kaeru checkout and your `$HW/lk.img`).
3. Read RPMB block 0 read-only and check that stored `(PL,TEE,LK)` matches the
   versions your donor preloader, stock TEE and stock LK will present. RPMB
   counters only go up; never write RPMB. On the tested stock unit all are
   `0x0001`.
4. With the device in BootROM, run `tools/octave_write_untethered.py` to write
   `tee1`, `expdb`, stock `lk_b` (from your backup), then your donor `boot0`.
   It checks every readback and requires `--ar-versions` to match.
5. Power-cycle normally (no host). You should see USB `0e8d:2000` product
   `Echo Studio Linux` without fastboot. Verify the cmdline and read AR again
   in read-only mode.
6. To revert, run `tools/octave_restore_untethered.py` with your verified
   backup (and `--lk-image "$BUILD/octave-kaeru-lk_b.bin"` to return to the
   tethered techo5 state), then run the tethered handbook boot check. Restore
   uses readback verification and was validated on the original unit, but
   nobody has independently reproduced it yet. Keep your backup and its
   offline copy intact.
