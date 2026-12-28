# Echo Studio 1st gen (`octave`): tethered techo5 port research

> **Independent research project.** Not affiliated with, sponsored by, or
> endorsed by Amazon, firebreak, kamakiri, kaeru, TECHO5, or their
> contributors.
>
> **Tethered by default, with an optional untethered route that requires a donor preloader.**
> Every power-on of the default port needs a host running the tethered
> chainloader (`tools/octave_tethered_boot.py`) and the physical Action-button
> gesture (or an equivalent dongle). There is also an optional untethered
> route that needs a donor preloader and cold-boots to techo5 with no host. It only works if
> you supply your own genuine **pre-2023 octave preloader with
> `check_part_overlapped` intact**; this repository does not host one. Slot A
> stays stock Fire OS, and techo5 runs from slot B with a persistent store on
> userdata.
>
> **BROM-open early manufacture units only.** Tested on an early-production
> Echo Studio 1st gen (`octave`, MediaTek MT8516/MT8167B) whose BootROM is
> reachable as `0e8d:0003` with the Action-button gesture. Later production
> units may differ; check your own unit before doing anything.
>
> **Brick risk. Make a full backup first.** Flashing or modifying `lk_b`,
> `boot_b`, `misc`, `expdb`, `swdl` or userdata can brick your device or lose
> data. The optional untethered route also writes `boot0`, `tee1` and `expdb`,
> using your own donor preloader/TEE and locally built images. Read this
> README and the handbook first. Make a complete backup and verify it. Keep
> slot A (`lk_a`, `boot_a`, `system_a`) untouched, read back every write, and
> keep a second offline copy of your backup. No warranty.
>
> **Anti-rollback/RPMB is a one-way door.** RPMB version counters only go up;
> a bad RPMB write can permanently brick the unit. Never write RPMB. The
> untethered write tool reads RPMB block 0 read-only and stops unless
> `--ar-versions` matches; see `docs/untethered.md` §2.
>
> **No Amazon firmware is shipped here.** You run this on your own device,
> with your own verified backup and your own locally extracted inputs. This
> repository contains only port/glue sources, build recipes, host tools, and
> documentation. It does not bundle Amazon firmware/OTAs, device dumps,
> DTBs/DTS, bootloader/preloader/LK/TEE/kernel files, key material,
> third-party project trees, Alpine/techo5 images, or extractor output.

## What this is

A research release of the Echo Studio 1st gen (`octave`) port that takes
a stock, BROM-open unit to **tethered techo5**: Linux (stock Amazon 4.4 ARM64
kernel + armv7 Alpine userland) running the TECHO5 `echod` voice satellite,
with Home Assistant ESPHome native API, Wi-Fi from the unit's own saved
network, the 24-module LED ring, 7-microphone FPGA array, and safe low-volume
CS42526 speaker playback. The repository also documents an **optional
donor-preloader untethered route** in `docs/untethered.md`. It needs your own
vulnerable pre-2023 preloader and does not ship as a prebuilt image.

Layout of the default tethered port (the optional untethered route changes
`boot0`, `tee1`, `expdb` and `lk_b` as described in `docs/untethered.md`):

| Slot / area | Content |
| --- | --- |
| slot A (`lk_a`, `boot_a`, `system_a`) | stock Fire OS, never modified |
| slot B (`lk_b`) | kaeru-patched stock LK (loaded by the tethered patched preloader each boot) |
| slot B (`boot_b`) | stock ARM64 kernel code with patched appended DTBs + techo5 rescue/switch_root ramdisk (<= 16 MiB) |
| slot B (`system_b`) | untouched |
| `misc` | Amazon/MTK BCB: slot A prio 14, slot B prio 15, active slot B |
| `expdb`, `swdl` | stock-empty (restored as part of the permanent layout) |
| `userdata` | Fire OS userdata plus `/data/techo5-store/techo5` persistent rootfs store, adopted Wi-Fi/FPGA firmware, private persistent echod/HA state and wake-word models |
| `boot0`, `boot1`, preloader, `tee1`/`tee2`, `persist`, `kb`/`dkb`, `cache` | never modified |

Every power-on goes: host `octave_tethered_boot.py` -> BootROM (`0e8d:0003`)
-> kamakiri stage1 -> `stage3` from this repo -> stock preloader uploaded to
SRAM with only its production-key RSA check bypassed -> genuine preloader
loads `lk_b`/TEE/ATF -> kaeru fastboot `continue` -> `boot_b` kernel/ramdisk
-> store slot -> techo5. Nothing in flash is patched by the tethered chain;
the preloader trust bypass exists in SRAM for that boot only.

**Optional untethered route (donor preloader required):** if you supply a genuine pre-2023
octave preloader (`check_part_overlapped` intact), this route writes it to
`boot0`, a crafted TEE image to `tee1`, a kaeru image to `expdb`, and your stock
signed LK back to `lk_b`. The donor preloader then cold-boots through the
overlap primitive to the same `boot_b`, store and techo5. The repository gives
you the method, builders and restore tools, but **no donor preloader, TEE/LK
image or crafted image**. We validated it on one unit. It is reversible with a
verified backup, and nobody has independently reproduced it yet. Start with
`docs/untethered.md`; the anti-rollback (RPMB) rules in §2 are mandatory.

The rootfs also provides the TECHO5 setup page and keys-only SSH support. The
setup page on port 8181 is off by default and opened by holding the Action
button for 0.7 s or with the Home Assistant switch; a browser is then let in by
a press on the unit. SSH is off until enabled with an authorized key; dropbear
runs with password logins disabled. The boot script applies the inbound
firewall, sets `/proc` hidepid and kernel log/pointer restrictions, and keeps
SSH keys and host keys on userdata.

## Built with LLMs

This project was heavily vibe-coded. Most of the repository was written by
large language models working from prompts rather than typed by hand: one LLM
did the live work on the device, another read the firmware, wrote the tools and
docs, and worked out the boot chain. A human directed all of it, ran every step
against real hardware, and checked that the results were real, but did not
review every line by hand.

For a research dump that is the point, and it is why everything here rebuilds
from your own backup instead of from anything prebuilt. It also means you should
read the code and the handbook yourself before running them against your device.
This touches the boot chain and can brick a unit (see the banner above). Do not
flash anything you have not read and understood.

## Status: tested on one unit, not yet reproduced

This port was developed live on a single Echo Studio, by trial and error, and
the repository was written up afterward from that working setup. The chain it
describes does boot techo5 on that unit, repeatedly. What has not happened yet:
nobody has taken only this repository plus a fresh backup and rebuilt the whole
thing from scratch on another device.

So treat the handbook as a careful reconstruction of what worked, not a recipe
that has been run clean. Expect to debug. A step may be in the wrong order for
your unit, a pinned version may have drifted, or a detail that was obvious on
the original setup may be missing here. Make and verify your backup before you
start, since you would be the first to follow these exact notes end to end, with
all the brick risk that carries. If you get through it, please report back what
you had to change so this can become a tested recipe.

The optional untethered route in `docs/untethered.md` requires a donor
pre-2023 preloader and has the same one-unit caveat. We validated it on the same BROM-open unit with one
donor pre-2023 preloader. It is reversible with a verified backup, and nobody
has independently reproduced it yet from the repository sources and fresh
inputs.

## Repository layout

```text
README.md                      this file (read the safety banner)
LICENSE                        MIT for original glue; component map
NOTICE                         per-component licenses and attribution
CREDITS                        upstream projects and contributors
CONTRIBUTING.md                contribution rules and hygiene
docs/
  00-handbook-0-to-techo5.md   end-to-end walkthrough: stock -> tethered techo5
  hardware-octave.md           hardware, audio, LED, Wi-Fi, buttons, partitions
  boot-chain.md                BootROM/preloader/LK/TEE/kernel and tethered chain
  untethered.md                donor-preloader untethered method, builders, AR rules and restore
  revert.md                    restore slot-B/scratch + userdata to stock
  troubleshooting.md           BROM, udev, retries, rescue, Wi-Fi, audio, HA, builds
  untethered-status.md         untethered route status, donor-preloader requirement, limits
tools/                         host-side tools (see tools/README.md)
  octave_brom_dump.py          read-only full backup via BootROM + kamakiri
  octave_verify_backup.py      verify backup vs manifest
  octave_secureboot_check.py   read SBC/SLA/DAA from BootROM
  octave_tethered_boot.py      tethered chain + --boot-techo5 retry loop
  octave_write_techo5.py       write misc/expdb/swdl/boot_b/lk_b + readback
  octave_write_untethered.py   write boot0/tee1/expdb/lk_b for untethered route + AR check
  octave_restore_untethered.py restore the four untethered areas; --check-ar-only
  octave_deploy_store.py       deploy/verify rootfs store from rescue
  octave_restore_stock.py      restore stock partitions from your backup
  octave_restore_userdata.py   restore/verify userdata from your backup
  studio_usb_probe.py          preloader USB window probe
  usb_state_watch.py           USB stage logger
  plug.py                      optional Kasa HS100 power control
untethered/                    donor-preloader untethered builders: payload, crafted TEE, expdb kaeru
kaeru-octave/                  port files/diffs for R0rt1z2/kaeru (AGPL-3.0-or-later)
stage3/                        tethered preloader chainloader payload source (GPL-2.0-or-later)
build/                         boot image/rootfs builder, echod patch, rootfs overlay, rescue init
extract/                       read-only extractors for your own backup (DTBs, LK, FPGA, Wi-Fi)
```

Each component directory has its own README with details and commands.

## Quick start

Read `docs/00-handbook-0-to-techo5.md` before touching the device. In short:

1. Verify the unit is BROM-open and read its security state (read-only):
   `tools/octave_secureboot_check.py`.
2. Make a **full** read-only backup of your own unit and verify it:
   `tools/octave_brom_dump.py --all-partitions` then
   `tools/octave_verify_backup.py`. Keep a second offline copy.
3. Extract your own hardware inputs from that backup:
   `extract/extract_hardware_from_backup.py` (and DTBs with
   `extract/extract_dtb_from_boot.py` for reading hardware locally).
4. Build locally: `stage3`, the `kaeru-octave` LK patch, patched `echod`,
   `techo5-dot` `wpa_supplicant`, rootfs and boot image.
5. Write only `misc expdb swdl boot_b lk_b` to slot B through BootROM with
   `tools/octave_write_techo5.py` (full readback verification).
6. First tethered boot into rescue (`--boot-techo5 --accept-rescue`), deploy
   the persistent store with `tools/octave_deploy_store.py`, verify every file
   hash on device, then tethered boot into techo5 (`--boot-techo5`).
7. Adopt the device in Home Assistant; keep the persistent PSK on userdata
   private. Revert with `docs/revert.md`.
8. **Optional donor-preloader untethered conversion:** only if you have your own
   genuine pre-2023 octave preloader (`check_part_overlapped` intact) and a
   matching old TEE image. Follow `docs/untethered.md` to build the payload,
   crafted TEE and expdb kaeru image, check RPMB read-only, and write
   `boot0`, `tee1`, `expdb` and `lk_b`. The repository does not host a donor
   preloader/TEE or crafted images. Do not run this on a stock 2023 preloader;
   anti-rollback/RPMB is a one-way door.

All commands assume environment placeholders (see the handbook):

```sh
export REPO=/path/to/echo-studio-techo5
export WORK=/path/to/private/echo-studio-work
export BACKUP="$WORK/backup" HW="$WORK/hw" BUILD="$WORK/build"
export FIREBREAK="$WORK/firebreak" KIT="$WORK/kamakiri"
export TECHO5="$WORK/techo5" TECHO5_DOT="$WORK/techo5-dot"
```

Never commit `$WORK`, `$BACKUP`, `$HW`, `$BUILD` or logs.

## Requirements (host)

* Linux host with Python 3, `git`, `make`, `tar`, `gzip`, `clang`, `lld` and
  LLVM binutils (`llvm-ar/nm/objcopy/objdump/strip`), `dtc`, `debugfs`
  (e2fsprogs), `fastboot`, `uv`, `libusb`, Go 1.26+ for echod.
* External upstream checkouts (not bundled):
  [firebreak](https://github.com/Gamer92000/gamer-firebreak),
  [kamakiri](https://github.com/R0rt1z2/kamakiri) branch `mt8516-donut`,
  [kaeru](https://github.com/R0rt1z2/kaeru),
  [techo5](https://github.com/HuskerMinion/techo5),
  [techo5-dot](https://github.com/HuskerMinion/techo5-dot), and the inputs
  fetched by `techo5/tools/fetch-inputs.py --device dot --dot . --out inputs`.
  Python `liblk`/`pyasn1` (from kaeru's `utils/requirements.txt`) are needed
  for the tethered kaeru build and the optional untethered `build_tee.py`.
* Physical access to the rear micro-USB service port and the Action button.
  A Kasa/TP-Link HS100 smart plug is optional (`plug.py`); otherwise use
  `--power-cycle-cmd` or cycle power manually.
* udev/libuser access to `0e8d:0003` (BootROM), `0e8d:2000` (USB console) and
  `0bb4:0c01` (fastboot) for your user (see `docs/troubleshooting.md`).

## Key limitations

* **Default tethered; untethered needs your own pre-2023 donor preloader.** Every power-on of the default port needs the host and the
  Action-button gesture. The optional untethered route (`docs/untethered.md`)
  can boot straight to techo5 only if you supply a genuine pre-2023 octave
  preloader (`check_part_overlapped` intact). The repo does not host one. We
  validated it on one unit, and nobody has independently reproduced it yet.
  Its restore path is documented and uses readback verification. See
  `docs/untethered-status.md`.
* **Early-production/BROM-open units only**; SBC/DAA are fused on tested
  units and the stock preloader verifies LK/TEE/ATF. The current 2023
  preloader is patched against the known koboreru TEE trick; do not expect a
  flash-only unlock without a vulnerable donor preloader.
* **Anti-rollback/RPMB is a one-way door.** Never write RPMB. The untethered
  write tool reads RPMB block 0 read-only and stops unless `--ar-versions`
  matches. A bad RPMB write can permanently brick the unit.
* **Early-boot reset fixed in the boot image**: the stock USB driver requested
  the VBUS-detect IRQ before initializing the delayed work that its handler
  schedules. When VBUS was high at boot, the IRQ handler hit a BUG in
  `mod_timer()` and the kernel panicked and reset at ~8-9 s. The builder now
  disables the `vbusdetect_gpio` property in the appended Octave DTBs, which
  skips that IRQ path; the USB gadget still connects and the console works.
  The `--boot-techo5` retry loop and watchdog feeder remain as fallbacks.
* **Slot filesystem stays writable.** Rootfs slots and `/store` live on
  userdata, so `echod tools security-check` still flags the read-only root and
  `/store` check. The sysctl, firewall, open-port and permission checks pass.
  SSH is keys-only and off unless enabled; the setup page requires an
  on-device press.
* **Audio uses the Studio's own five-driver tuning, with limits.** echod loads
  the unit's own `audio-algorithms` files from the store (adopted from your
  `system_a` at boot; never shipped here) and drives five channels (woofer,
  tweeter, mid right, mid top, mid left) with the stock crossovers, driver EQ,
  content/room/volume EQ, matrix and full-band limiters. CS42526 output stays
  at 240 (-7.5 dB) with the amp idle gate. ALEX driver protection loads the
  unit's own voltage and two-node thermal compressors from its
  `ALEXDriverCorrectionConfig*.cfg` files: peak voltage on the woofer and mids
  and coil/magnet temperature limits on all five drivers. The nonlinear
  Bl(x)/Kms(x)/Le(x) correction and the excursion stages (disabled in the
  stock configs) are not ported, so keep levels sensible. If the tuning files
  are missing, playback falls back to the safe untuned two-channel path.
  The 7-microphone array reads the unit's own factory trims from
  `/proc/idme/miccal.0..6` at run time and applies them per channel; the values
  are device-specific and never go into the image or repository. A **Room
  placement** select (Corner, Wall, Freespace; default Wall) switches the stock
  room EQ filters live in the five-driver chain, with Freespace as bypass.
* **Wake words:** the rootfs ships echod's built-in microWakeWord and openWakeWord
  models. When the rootfs also carries the Amazon engine helpers
  (`/usr/local/lib/techo5/pryon_stream`, `vendorwake-exec` and the setup-page
  reader), Home Assistant also offers **Alexa (Amazon's engine)**. Choosing it
  copies `libpryon.so`, the bionic linker and the Alexa model from your own
  stock `system_a` into the userdata store; none of Amazon's files are shipped
  here. Detection is local, while the request still goes to Home Assistant.
  The **Wake word tone** select on the assistant sub-device (under
  Configuration in Home Assistant) chooses Home Assistant, None, Chirp, Ding
  or Rise; **None** disables the wake sound for that slot, and the follow-up
  tone follows it unless set separately.
* **Home Assistant update card is disabled in this build.** echod reports
  `v0.1.0-octave` and compiles no update channel for octave (no `techo5-dot`
  releases, and its architecture key is `arm-octave`). Older `v0.0.0-dev`
  builds offered the Echo Dot 2 release, which must not be installed; reload
  the ESPHome integration or restart Home Assistant if the old card is still
  shown.
* **Privacy mute latch**: the stock `gpio-privacy` driver can be engaged by
  software, but only a physical mute-button press releases the hardware latch.
  The mute button's red LED lights while cut; choose an effect for **Ring while
  muted** in Home Assistant if the full ring should also show it.
* **Streaming:** Spotify Connect (librespot), AirPlay, DLNA audio and Bluetooth
  audio work when the rootfs has the matching packages and built binaries.
  AirPlay uses the patched AirPlay 2 shairport-sync and nqptp when built, or
  Alpine's classic receiver as fallback. Bluetooth uses Amazon's btmtksdio
  adopted from your own `system_a` plus built Bluetooth modules, BlueZ and
  bluez-alsa. DLNA video needs a separate techo5-ffmpeg build. Wi-Fi, voice, HA,
  LED and buttons work. On octave, **AirPlay sets the volume** defaults on: the
  iPhone AirPlay slider moves the Studio's device volume and shairport-sync
  sends the audio at full level, avoiding the quiet two-volume arrangement.
* **Line in:** the 3.5 mm analog input is captured through the CS42526 ADC
  (`hw:0,2`) and played through the speaker as a received track named "Line In".
  A **Line in** switch in Home Assistant (on by default) turns the pass-through
  off; the optical mini-TOSLINK path is not wired into this port yet.
* **No prebuilt binaries or firmware** are provided; builds use your own
  backup/extracted inputs and upstream source.

## Documentation

Start with `docs/00-handbook-0-to-techo5.md`. Reference pages:
`docs/hardware-octave.md`, `docs/boot-chain.md`, `docs/revert.md`,
`docs/troubleshooting.md`, `docs/untethered.md`, `docs/untethered-status.md`.

## License

Original port glue/docs/tools: MIT (`LICENSE`). `kaeru-octave/`:
AGPL-3.0-or-later (`kaeru-octave/LICENSE`). `stage3/`: GPL-2.0-or-later
(`stage3/LICENSE`). Files derived from TECHO5/techo5-dot: MIT with notice in
`NOTICE`. Third-party projects are not re-hosted; see `NOTICE` and `CREDITS`.
