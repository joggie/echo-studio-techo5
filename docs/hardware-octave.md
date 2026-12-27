# Echo Studio 1st gen (`octave`) hardware

> **Independent research / tethered or experimental untethered / BROM-open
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
| Kernel | Amazon Linux `4.4.22+` ARM64 (signed boot image), with 32-bit ARMv7 compat support for userland |
| Userland in this port | armv7/musl Alpine 3.24.2 + techo5 (`echod`) from a persistent rootfs store on `userdata` |
| Audio capture | 7-microphone array through iCE40UP5K FPGA (`amzn-mt-spi-pcm`) + 2x TLV320ADC5140 (i2c 0x4c/0x4d) |
| Audio playback | CS42526 codec on `i2c@1100b000` (0x4c), `HMDI_PLayback` PCM dev 0, 48 kHz S16 stereo |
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
  kernel at offset 512 (decompressed ~11.98 MiB). The stock kernel has built-in
  audio/USB/MT7668 support and `CONFIG_COMPAT=y`.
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
  `Ch1..4 Gain A/B` 0–42 dB. The iCE40UP5K-UWG30 FPGA (rev 209 accepted range
  30–251) is reset on GPIO18, SPI mode 3 @ 100 MHz on `spi@1100c000`, CDONE on
  GPIO99, and requests `i2s_to_spi_v209.bin` (104,177 B) which is embedded in
  the stock kernel via `CONFIG_EXTRA_FIRMWARE`, not in `/system/vendor/firmware`.
  `extract/extract_hardware_from_backup.py` recovers it from your own
  `boot_b.img`.
* **Playback (CS42526):** physical speaker path is PCM device 0
  (`HMDI_PLayback` -> HDMIO backend -> `cs42526` on `i2c@1100b000` at 0x4c,
  reset GPIO10); device 6 (`DL1_Playback`) only reaches a dummy I2S backend.
  CS42526 supports only 48 kHz, S16_LE stereo. Controls include
  `CS42526 Volume Control AOUT1/2/3` (0.5 dB steps, 255 = 0 dB),
  `CS42526 SHUTDOWN`, `CS42526 Init`, `Ext_Speaker_Amp_Switch`,
  `Ext_Speaker_Amp_Mute`. Stock `mixer_paths.xml` sets near-maximum volume and
  unmutes the external amp; echod instead fixes AOUT at 200 (-27.5 dB) and
  gates the amp off/muted when idle. Woofer fault GPIO27 and OTW GPIO43
  (active-low) are present in the DT.
* Echod's `routeInputsOctave` writes the stock capture route (AIN Mux EXT ADC,
  DAIBT Mux MRG, AFE/ADC5140 slot offsets/digital volumes/DRE/reset, Aux audio,
  SPDIF) and sets analog gains. Capture/playback tuning is intentionally
  conservative for the first port (`DriverTuning=false`).

## 6. LEDs

Two TI LP5036 drivers on `i2c@11009000` (addresses 0x30/0x31), 12 RGB modules
each (24 total; sysfs `lp5036:ledmod_0`..`lp5036:ledmod_23`, attributes
include `color`/`multi_intensity`, `brightness`, `max_brightness`, `trigger`).
The 12 logical ring segments each drive two adjacent modules; `echod` scans
contiguous numeric module directories and maps segment n to modules 2n/2n+1
(`classPerSeg = count / 12`). Ring physical order assumes sequential
`ledmod_0..23`; verify visually if an effect looks mirrored.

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
* Bluetooth audio is not part of this port; the minimal octave rootfs focuses
  on Wi-Fi, voice/HA, LED and buttons. (`btmtksdio.ko` exists in the stock
  system modules but no Bluetooth stack is wired into this port.)

## 8. Buttons, privacy mute, watchdog, power

* gpio-keys: volume-up GPIO93, volume-down GPIO92, action GPIO42 (active-low,
  key code 138/115/114), mute GPIO14 (active-high, key code 113). The Action
  button is the BootROM-gesture / boot-mode key; echod receives it too.
* Privacy mute uses the stock `gpio-privacy` platform driver
  (`/sys/devices/platform/gpio-privacy/state`, write `1` to `enable` to cut
  microphones). Software can engage it, but **only a physical mute-button
  press releases the hardware latch**; echod's latch returns `errButtonOnly`
  for software unmute and voice turns refuse while muted.
* MTK watchdog resets after ~5 s unless fed; the techo5 ramdisk opens
  `/dev/watchdog` in the first seconds and re-roots a feeder across
  `switch_root` so only one process holds it. The stock kernel occasionally
  resets ~8–9 s after `fastboot continue` (even with a minimal initramfs);
  the host `--boot-techo5` loop retries the whole chain.
* Power: barrel input; smart-plug power cycling must allow ~5 s for internal
  capacitance to drain off USB. Action button hold at power-on enters BootROM
  on early units; without a host serving BootROM the window times out and
  boot continues/falls to fastboot.

## 9. Security state and extraction boundaries

* Tested unit read via BootROM `GET_TARGET_CONFIG`: `0xE5` low bits
  `SBC=1, SLA=0, DAA=1`. Secure boot is enforced by the preloader; the
  tethered chain bypasses only the production-key RSA check in SRAM for that
  boot (see `boot-chain.md`).
* Never write `boot0`/`boot1` (preloader), `lk_a`/`boot_a`/`system_a` (slot A),
  `tee1`/`tee2`, `persist`, `kb`/`dkb`, or `cache`. Back them up and verify.
* Your own extracted DTBs, LK, FPGA bitstream, Wi-Fi modules/firmware and
  partition backups are private device/vendor data; keep them outside the repo.
