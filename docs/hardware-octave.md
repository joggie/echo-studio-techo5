# Echo Studio 1st gen (`octave`) hardware

> **Independent research / tethered, or untethered with a donor preloader / BROM-open
> early units only / brick risk / no warranty / no Amazon firmware shipped.**
> The hardware facts below come from the stock device trees in the author's own
> backup, Amazon's public GPL kernel source, and read-only probing. No
> device-unique data or firmware bytes are included here. Extract your own
> DTBs/firmware locally with `extract/` and do not publish them.

## 1. Summary

| Item | Detail |
| --- | --- |
| Product | Echo Studio 1st generation, codename `octave` (retail model O2T2V3) |
| SoC | MediaTek MT8516 (`MT8167B` in the stock DT model string), ARMv7 little kernel / ARM64 stock kernel |
| CPU / RAM | quad-core ARM; 512 MiB RAM at `0x40000000` (`reg = <0x0 0x40000000 0x0 0x20000000>`) |
| Storage | eMMC: 4 MiB boot0 + 4 MiB boot1 areas, ~7.8 GB user area with 16-entry GPT |
| Boot chain | BootROM -> preloader (boot0) -> LK (`lk_a`/`lk_b`) + TEE/ATF (`tee1`/`tee2`) -> boot (`boot_a`/`boot_b`) -> system (`system_a`/`system_b`) |
| Kernel | Amazon Linux `4.4.22+` ARM64 (stock kernel code; boot image appended DTBs patched to disable `vbusdetect_gpio`), with 32-bit ARMv7 compat support for userland |
| Userland in this port | armv7/musl Alpine 3.24.2 + techo5 (`echod`) from a persistent rootfs store on `userdata` |
| Audio capture | 7-microphone array through iCE40UP5K FPGA (`amzn-mt-spi-pcm`) + 2x TLV320ADC5140 (i2c 0x4c/0x4d) |
| Audio playback | CS42526 codec on `i2c@1100b000` (0x4c), `HMDI_PLayback` PCM dev 0, 48 kHz S16, 6 channels (5 drivers plus one unused) |
| LED ring | 2x TI LP5036 on `i2c@11009000` (0x30, 0x31), 24 RGB modules in 12 logical segments |
| Wi-Fi | MediaTek MT7668 SDIO on `mmc@11130000`; modules `wlan_mt76x8_sdio*.ko` |
| Buttons | `volumeup` GPIO93, `volumedown` GPIO92, `action` GPIO42 (all active-low); `mute` GPIO14 (active-high) |
| USB | rear micro-USB service port; BootROM `0e8d:0003`, preloader META/TOOL `0e8d:2000`, fastboot `0bb4:0c01`, Fire OS MTP `0e8d:2008`; in Linux CDC-ACM `0e8d:2000` |
| Debug UART | `ttyMT0` @ 921600 on internal pads GPIO62 (RX)/GPIO63 (TX); no external connector |
| Security | Secure Boot Control fused; preloader verifies LK/ATF/TEE with RSA-2048; DAA fused; current preloader is 2023-era patched against the old koboreru TEE trick |

The stock DT model reads `Amazon Octave PRQ` on the tested unit with compatible
`"amzn,octave-prq", "amzn,octave"`; other build variants in the stock boot
image include `prehvt`, `hvt`, `hvt2`, `pvt`, `dvt`, `evt` and `prq`. The
echod patch detects octave from `/proc/device-tree/compatible` containing
`amzn,octave` rather than hardcoding any Amazon device-type id.

## 2. Memory map and reserved regions

* RAM: 512 MiB at `0x40000000`–`0x5FFFFFFF`.
* ATF reserved at `0x43000000`; `ram_console` at `0x44400000` (64 KiB);
  `pstore` at `0x44410000` (`0xe0000`); minirdump at `0x444f0000`.
* Kernel load address from the boot header `0x40080000`; tags `0x4e000000`.
* Ramdisk load: the boot header's stock address is `0x44000000`, but only the
  4 MiB hole before `ram_console@0x44400000` is available there. The final
  techo5 ramdisk is ~6.5 MiB, so the builder appends
  `initrd=0x50000000,<size>` and loads it at `0x50000000`, above ATF/console/
  pstore/tags.
* Stock kernel reserved memory layout includes the ATF/console/pstore regions
  above; do not shrink or overwrite them.

## 3. Partition layout (GPT, 512-byte sectors)

| # | Name | LBA | Size | Role / notes |
| ---: | --- | ---: | ---: | --- |
| 1 | `kb` | 2048 | 1 MiB | device-unique key block; back it up, never write it |
| 2 | `dkb` | 4096 | 1 MiB | device-unique key block; back it up, never write it |
| 3 | `lk_a` | 6144 | 1 MiB | slot A stock LK (never written by this port) |
| 4 | `tee1` | 8192 | 5 MiB | stock ATF/TEE image |
| 5 | `lk_b` | 18432 | 1 MiB | slot B LK; receives kaeru-patched LK |
| 6 | `tee2` | 20480 | 5 MiB | stock ATF/TEE image (identical to `tee1` on stock) |
| 7 | `expdb` | 30720 | 10 MiB | stock-empty; left empty (kaeru lives in `lk_b`) |
| 8 | `misc` | 51200 | 512 KiB | A/B BCB (`bootloader_control` at offset `0x360`) |
| 9 | `persist` | 52224 | 16 MiB | ext4 calibration/NVRAM, device-unique |
| 10 | `boot_a` | 84992 | 16 MiB | slot A stock Fire OS boot; never written |
| 11 | `boot_b` | 117760 | 16 MiB | slot B techo5 boot image |
| 12 | `swdl` | 150528 | 32 MiB | stock-empty; left empty |
| 13 | `system_a` | 216064 | ~1.6 GiB | slot A stock Fire OS system (ext4); never written |
| 14 | `system_b` | 3558400 | ~1.6 GiB | slot B stock system; never written |
| 15 | `cache` | 6900736 | 32 MiB | stock cache; never written |
| 16 | `userdata` | 6966272 | ~4.0 GiB | ext4 userdata; hosts techo5 store and private state |

BCB format (verified against the stock misc image): `magic = 0x42424100`
(little-endian bytes `00 41 42 42`) at `0x360`, `version = 1` at `0x364`;
slot metadata bytes at `0x365` (slot A) and `0x366` (slot B) are packed
`priority:4 | tries:3 | success:1`. The permanent layout is
`A = 0x8e` (prio 14, tries 0, success 1) and `B = 0x8f` (prio 15, tries 0,
success 1), selecting slot B.

## 4. Boot and security features

* BootROM: MT8516 hardware code `0x8167`; Action-hold power-on enters USB
  download mode `0e8d:0003` briefly (no LED, device is dark). The BootROM
  exposes `GET_TARGET_CONFIG` (0xD8): on tested units `SBC=1`, `DAA=1`,
  `SLA=0` (secured production device). kamakiri bypasses the BootROM check.
* Preloader: stored at the start of `boot0` (GFH at offset `0x800`, 151,552 B,
  build `9eb982d-20231103_084705`), starts at `0x00201000` after the BootROM
  copies it to SRAM. It initialises DRAM/EMI/storage, reads GPT, loads and
  RSA-2048/SHA-256 verifies LK/ATF/TEE against the Amazon production key,
  checks the LK anti-rollback version trailer (written to BSS `0x102180`), then
  loads the active slot's LK. Its code contains the patched 2023-era overlap
  guard; the old pre-2022 koboreru TEE-header trick is not expected to work.
* LK: stock LK build `6f7225e-20230407_021107`, base `0x41E00000`, GFH data
  size `0x39E6C`, 512-byte header, RSA signature trailer `0x104` bytes; image
  file is 241,664 bytes at the start of a 1 MiB partition. Stock LK is ARMv7
  Little Kernel with Amazon fastboot, A/B slot/BCB, one-time unlock cert code.
  Stock boot path appends `skip_initramfs` for normal boots and expects a
  boot header that tells it the 64-bit kernel flag; the kaeru octave port
  fixes both (see `docs/boot-chain.md`).
* Boot image: Android boot v0 header (`ANDROID!`), page size 2048, kernel
  load `0x40080000`, ramdisk load `0x44000000`, tags `0x4e000000`, cmdline
  starts with `bootopt=64S3,32N2,64N2 buildvariant=user veritykeyid=...`.
  Kernel payload is 6,227,568 B; inside is an MTK GFH wrapper with the gzip
  kernel at offset 512 (decompressed ~11.98 MiB) followed by 19 appended DTBs
  (including five Octave ones). The stock kernel has built-in audio/USB/MT7668
  support and `CONFIG_COMPAT=y`. The builder renames `vbusdetect_gpio` to
  `vbusdetect_gpix` in the five Octave DTBs to avoid the stock VBUS IRQ race;
  the compressed kernel Image stays unchanged.
* Debug: stock kernel's Android USB gadget (`/sys/class/android_usb/android0`)
  is used for the CDC-ACM console (`functions=acm`, VID `0e8d`, PID `2000`).
  `CONFIG_DEVTMPFS` is off, so init/rootfs create `/dev` nodes manually.

## 5. Audio

* Machine driver: `mt8516-soc-octave-card`, ALSA card `mt-snd-card`; 11 PCM
  devices including `00-00 HMDI_PLayback`, `00-01 TDM_Capture`, `00-06
  DL1_Playback`.
* **Capture (FPGA / ADC5140):** `amzn-mt-spi-pcm` is PCM device 1, 9 channels
  `S24_3LE` (27 bytes/frame), rates 16/48/96 kHz (constraint 8k–96k).
  Channels 0–6 are the seven microphones; channels 7–8 are the card's own
  playback loopback (bit-exact zero when silent; coherent with a played tone).
  Hardware period minimum is 513 frames (13,851 B) and 1–10 periods; echod
  opens it with period=513, periods=2 while application frames stay 20 ms.
  The 2x TLV320ADC5140 converters provide 4 channels each (7 used),
  `Ch1..4 Gain A/B` 0-42 dB. Echod applies the unit's factory microphone
  calibration from `/proc/idme/miccal.0..6` (Q14 fixed point, 16384 = 0 dB,
  one value per captured microphone channel) to decoded microphone samples and
  to the center-mic diagnostic path; the playback reference is not trimmed.
  The values are device-specific and read at run time, never stored in the
  image or repository. With the 20 dB default gain, speech from the front
  measured within about 2 dB across all seven channels, so no further gain
  change was needed. The iCE40UP5K-UWG30 FPGA (rev 209 accepted range
  30–251) is reset on GPIO18, SPI mode 3 @ 100 MHz on `spi@1100c000`, CDONE on
  GPIO99, and requests `i2s_to_spi_v209.bin` (104,177 B) which is embedded in
  the stock kernel via `CONFIG_EXTRA_FIRMWARE`, not in `/system/vendor/firmware`.
  `extract/extract_hardware_from_backup.py` recovers it from your own
  `boot_b.img`.
* **Echo reference:** channels 7 and 8 carry a played two-channel tone on
  PCM device 0, but they stay silent while the five-driver six-channel
  stream runs. Echod therefore uses the software reference in `lib/echoref`,
  fed from the mono average of the five rendered drivers, just as the
  vendor ASR pipeline takes the speaker's five-channel output as its
  reference (`asp.cfg`). On a unit playing Sendspin music at volume 15, the
  canceller logged `best_db=21.379` and `last_db=15.174`; before this
  change the same music logged `best_db` near 0.
* **Playback (CS42526):** physical speaker path is PCM device 0
  (`HMDI_PLayback` -> HDMIO backend -> `cs42526` on `i2c@1100b000` at 0x4c,
  reset GPIO10); device 6 (`DL1_Playback`) only reaches a dummy I2S backend.
  CS42526 takes 48 kHz, S16_LE, up to 8 channels; the Studio uses six: the
  five drivers in the order woofer, tweeter, mid right, mid top, mid left,
  plus one unused channel. Controls include
  `CS42526 Volume Control AOUT1/2/3` (0.5 dB steps, 255 = 0 dB),
  `CS42526 SHUTDOWN`, `CS42526 Init`, `Ext_Speaker_Amp_Switch`,
  `Ext_Speaker_Amp_Mute`. Stock `mixer_paths.xml` sets near-maximum volume and
  unmutes the external amp; echod fixes the AOUTs at 240 (-7.5 dB), enables
  `Woofer Fault Handler`, and gates the amp off/muted when idle. The idle gate
  waits 800 ms after raising `Ext_Speaker_Amp_Switch` before releasing
  `Ext_Speaker_Amp_Mute`, matching stock `mixer_paths.xml`'s woofer-pop delay
  (the previous 75 ms settle could crackle on wake). Woofer fault GPIO27 and
  OTW GPIO43 (active-low) are present in the DT.
* **Line in (3.5 mm combo jack):** the analog input is digitized by the CS42526
  ADC and captured through `AIN Mux` EXT ADC, `O09 I03 Switch` / `O10 I04 Switch`
  and the VUL front end as PCM device 2 (`MultiMedia1_Capture`), 48 kHz S16_LE
  stereo. The stock `Aux_Audio_Enable` control is already set by
  `routeInputsOctave`. A phone or portable source measured around -50 dBFS RMS
  at 0 dB, so echod's `linein` feature (octave only) sets `CS42526 ADC Gain` to
  30 (+15 dB, the maximum) and applies a fixed +15 dB digital boost with a
  per-block peak limiter. That puts the measured music near -20 dBFS RMS, close
  to streaming playback at the same volume step, while hotter sources are turned
  down before clipping. The feature plays a live source through the speaker as a
  received track named "Line In" and exposes a **Line in** switch (on by
  default). The combo jack's optical mini-TOSLINK input goes to the MT8167 S/PDIF
  receiver (PCM device 10, `ULM_Capture`, with `SPDIF In En`) and is not wired
  into this port yet.
* Echod's `routeInputsOctave` writes the stock capture route (AIN Mux EXT ADC,
  DAIBT Mux MRG, AFE/ADC5140 slot offsets/digital volumes/DRE/reset, Aux audio,
  SPDIF) and sets analog gains.
* **Playback chain:** the unit's own `/vendor/etc/audio-algorithms` files are
  copied once from `system_a` into `/store/techo5/audio-algorithms` by the
  rootfs boot script; they are vendor data and never go into the rootfs or
  repository. Echod loads `AFE.cfg`, `GlobalEQ.cfg`, `UserEQ.cfg`,
  `CEQ_Singleton_Left/Right.cfg`, the stock room filters `RoomEQ_Corner.cfg`,
  `RoomEQ_Wall.cfg` and `RoomEQ_Freespace.cfg`, `VolEQ_10..100.cfg`,
  `Crossover_Singleton_*`, the vendor-matching `DEQ_*` files and the
  `music_volTab`. It runs stereo through the content/user/room/volume EQ,
  splits it with the stock `MatrixMixerSingleton` weights into the five driver
  channels, applies each driver's crossover and DEQ (including the tweeter
  phase delay), and runs a per-driver full-band limiter using the
  `Full Band Limiter` settings from `AFE.cfg`. A +4 dB low shelf below 120 Hz
  is applied in front of the matrix for a more obvious default bass response,
  and the hot woofer throttle follows `Woofer Audio Throttling`. The **Room
  placement** select in Home Assistant chooses Corner, Wall (default) or
  Freespace; the room cascade switches coefficients in place, keeping filter
  history, and Freespace is the stock bypass file (identity, no room EQ). At
  100 Hz the loaded filters measure about -3.1 dB on Wall and -6.2 dB on
  Corner. The stock `ALEX Driver Correction` module loads the unit's own
  `ALEXDriverCorrectionConfig*.cfg` files (vendor-matching `TYM_` / `GGE_`
  variants when present) and runs its enabled protection stages after each
  driver's full-band limiter: the peak voltage compressor on the woofer and the
  three mids (`threshold_voltage` 16.34 V woofer, 14.3 V mids; attack 1-2 ms,
  release 20-100 ms) and the thermal compressor on all five drivers using the
  two-node voice-coil/magnet thermal model (`rvc_25`, `r_tv`, `r_tm`, `c_tv`,
  `c_tm`; thresholds 150 C, tweeter magnet 100 C). The thermal gain is a
  conservative proportional reduction once a node passes its limit. A bounded
  nonlinear loudspeaker observer computes Bl(x), Kms(x) and Le(x) from the same
  config's offsets, scaling and polynomial coefficients and drives the
  excursion average, excursion peak and crash limiter stages; the stock
  configs leave those excursion stages disabled. The high-pass voltage
  compressor is also disabled in the stock configs and is not ported. The
  full-band limiters, woofer throttle and lowered CS42526 output remain the
  safety backstop. If any required tuning file is missing, echod logs the error
  and falls back to the safe untuned two-channel path.

## 6. LEDs

Two TI LP5036 drivers on `i2c@11009000` (addresses 0x30/0x31), 12 RGB modules
each (24 total; sysfs `lp5036:ledmod_0`..`lp5036:ledmod_23`, attributes
include `color`/`multi_intensity`, `brightness`, `max_brightness`, `trigger`).
The 12 logical ring segments each drive two adjacent modules; `echod` scans
contiguous numeric module directories and maps segment n to modules 2n/2n+1
(`classPerSeg = count / 12`). Verified on hardware on 2026-12-28 with a
red/green/blue/white repeating pattern: `ledmod_0..23` run sequentially
clockwise seen from above, each pair spans one equal 30-degree segment with no
split colors, and the RGB order is correct. Segment 0 starts at the bottom
between the volume-up and volume-down buttons (modules 0/1) and segment 11 ends
back at its counterclockwise edge (modules 22/23); increasing segment index is
clockwise.

## 7. Wi-Fi and Bluetooth

* Wi-Fi is MT7668 over SDIO (`mmc@11130000`, 4-bit, SDR104, PMU enable
  GPIO24, EINT GPIO11); the USB variant node is disabled. Stock modules in
  `/system/lib/modules/`: `wlan_mt76x8_sdio_prealloc.ko` (8,488 B) then
  `wlan_mt76x8_sdio.ko` (~2.2 MB), vermagic `4.4.22+ ... aarch64`; module
  signing is off. Required firmware files in `/system/vendor/firmware/`:
  `WIFI_RAM_CODE_MT7668.bin`, `WIFI_RAM_CODE2_SDIO_MT7668.bin`,
  `mt7668_patch_e2_hdr.bin`, `EEPROM_MT7668.bin`, `TxPwrLimit_MT76x8.dat`,
  `wifi.cfg`. The driver loads its own firmware via `request_firmware`.
* This port extracts those files from your own `system_a.img` and adopts them
  into the store's `modules/` and `firmware/` directories on first rescue
  boot / deploy; the rootfs itself carries none. `techo5-wlan-mac` sets a
  stable `wlan0` address before association.
* Alpine's stock `wpa_supplicant` advertises 16 PTKSA replay counters in its
  RSNE when the AP has WMM, while the MT7668 driver puts its own RSNE in the
  association request; the AP sees mismatched RSNEs and drops the station.
  Build `wpa_supplicant` with `techo5-dot/tools/linux/build-wpa-supplicant.sh`
  (the same fix used for the donut/MT7668 class) and pass it to the builder.
* **Streaming:** the rootfs carries D-Bus, Avahi, BlueZ/bluez-alsa, the patched
  `techo5-librespot` receiver, the AirPlay receivers and `btbridge` with the
  built Bluetooth modules when supplied. Spotify Connect, AirPlay (AirPlay 2
  when built, classic fallback), DLNA audio, Bluetooth audio and the 3.5 mm
  analog line-in pass-through work as switches/features in Home Assistant.
  Bluetooth uses Amazon's `btmtksdio.ko` and firmware adopted from the unit's
  own `system_a`; DLNA video needs a separate `techo5-ffmpeg` build, and optical
  line-in is not wired in yet.

## 8. Wake words

echod includes local microWakeWord and openWakeWord models. The stock `system_a`
also carries Amazon's Pryon wake-word engine (`/system/lib/libpryon.so`,
`/system/bin/linker` and `/system/local/models/keyword/en-US/ALEXA`). When the
octave rootfs includes `/usr/local/lib/techo5/pryon_stream`,
`/usr/local/lib/techo5/vendorwake-exec` and
`/usr/local/sbin/techo5-vendor-wake-adopt`, Home Assistant offers **Alexa
(Amazon's engine)** beside the built-in models. Choosing it runs the adopt
script, which mounts `system_a` read-only at `/dev/mmcblk0p13` and copies the
engine and model into `/store/techo5/vendor-wake` (about 35 MiB); no Amazon
files are in the rootfs or release repository. The helper runs in the same
namespace, rlimit and seccomp sandbox as on upstream techo5. Detection stays
local; the resulting voice request still goes to Home Assistant.

## 9. Buttons, privacy mute, watchdog, power

* gpio-keys: volume-up GPIO93, volume-down GPIO92, action GPIO42 (active-low,
  key code 138/115/114), mute GPIO14 (active-high, key code 113). The Action
  button is the BootROM-gesture / boot-mode key; echod receives it too.
* Privacy mute uses the stock `gpio-privacy` platform driver
  (`/sys/devices/platform/gpio-privacy/state`, write `1` to `enable` to cut
  microphones). Software can engage it, but **only a physical mute-button
  press releases the hardware latch**; echod's latch returns `errButtonOnly`
  for software unmute and voice turns refuse while muted. The mute button's own
  red LED follows the hardware latch, so it lights whenever the microphones are
  cut. The 24-module ring stays dark by default while muted; the **Ring while
  muted** select in Home Assistant can run any ring effect in red if wanted.
* MTK watchdog resets after ~5 s unless fed; the techo5 ramdisk opens
  `/dev/watchdog` in the first seconds and re-roots a feeder across
  `switch_root` so only one process holds it. The older intermittent reset at
  ~8-9 s after `fastboot continue` was the stock VBUS-detect IRQ race; the
  boot image disables `vbusdetect_gpio` in the appended Octave DTBs (see
  `docs/boot-chain.md` section 5). The host `--boot-techo5` loop still retries
  the whole chain as a fallback.
* Power: barrel input; smart-plug power cycling must allow ~5 s for internal
  capacitance to drain off USB. Action button hold at power-on enters BootROM
  on early units; without a host serving BootROM the window times out and
  boot continues/falls to fastboot.

## 10. Security state and extraction boundaries

* Remote access: the setup page is served by echod at
  `http://<device>:8181/setup` only while open. It is off by default and opens
  by holding Action for 0.7 s or with the Home Assistant switch; a browser is
  then let in by a press on the unit, and the page closes after 7 minutes idle
  or an hour at most. Logs, diagnostics and settings require that session.
  SSH is off by default and keys-only: echod starts dropbear with `-s` on port
  22 after an authorized key is stored and the SSH switch is on (the Home
  Assistant `ssh_keys` action sends keys over the encrypted link). Key files
  live in `/data/misc/echolocal/ssh`, host keys in
  `/data/techo5-linux/dropbear`; `/root/.ssh` and `/etc/dropbear` are
  symlinks to those private userdata paths. Rescue uses the same host key and
  authorized key on port 22 when a key is present.
* Hardening: `techo5-firewall` sets INPUT policy DROP and allows only the
  service ports; boot applies `hidepid=2`, `dmesg_restrict=1`,
  `kptr_restrict=1` and the protected link/fifo/regular sysctls the kernel
  supports; `/data/misc/echolocal`, `/data/techo5-linux`, SSH directories and
  logs are root-only; the builder removes Avahi's SSH service files. The
  rootfs slot directory is chmod 0755 so Avahi and the streaming receivers can
  traverse `/`. `echod tools security-check` passes the sysctl, firewall,
  open-port and permission checks; it still reports the writable root and
  `/store` because both are on userdata for this port.
* Tested unit read via BootROM `GET_TARGET_CONFIG`: `0xE5` low bits
  `SBC=1, SLA=0, DAA=1`. Secure boot is enforced by the preloader; the
  tethered chain bypasses only the production-key RSA check in SRAM for that
  boot (see `boot-chain.md`).
* Never write `boot0`/`boot1` (preloader), `lk_a`/`boot_a`/`system_a` (slot A),
  `tee1`/`tee2`, `persist`, `kb`/`dkb`, or `cache`. Back them up and verify.
* Your own extracted DTBs, LK, FPGA bitstream, Wi-Fi modules/firmware and
  partition backups are private device/vendor data; keep them outside the repo.
