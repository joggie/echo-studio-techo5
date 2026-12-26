# Echo Studio 1st gen (`octave`): tethered techo5 port research

> **Independent research project.** Not affiliated with, sponsored by, or
> endorsed by Amazon, firebreak, kamakiri, kaeru, TECHO5, or their
> contributors.
>
> **Tethered only. It does not self-boot.** Every power-on needs a host
> running the tethered chainloader (`tools/octave_tethered_boot.py`) and the
> physical Action-button power-on gesture (or an equivalent dongle). Slot A
> stays stock Fire OS; techo5 runs from slot B with a persistent store on
> userdata.
>
> **BROM-open early manufacture units only.** Tested on an early-production
> Echo Studio 1st gen (`octave`, MediaTek MT8516/MT8167B) whose BootROM is
> reachable as `0e8d:0003` with the Action-button gesture. Later production
> units may differ; check your own unit before doing anything.
>
> **Brick risk. Make a full backup first.** Flashing or modifying `lk_b`,
> `boot_b`, `misc`, `expdb`, `swdl`, or userdata can brick your device or lose
> data. Read this README and the handbook first; make a complete backup and
> verify it; keep slot A (`lk_a`, `boot_a`, `system_a`) untouched; readback
> verify every write; keep a second offline copy of your backup. No warranty.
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
CS42526 speaker playback.

Permanent layout:

| Slot / area | Content |
| --- | --- |
| slot A (`lk_a`, `boot_a`, `system_a`) | stock Fire OS, never modified |
| slot B (`lk_b`) | kaeru-patched stock LK (loaded by the tethered patched preloader each boot) |
| slot B (`boot_b`) | stock signed ARM64 kernel + techo5 rescue/switch_root ramdisk (<= 16 MiB) |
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
  revert.md                    restore slot-B/scratch + userdata to stock
  troubleshooting.md           BROM, udev, retries, rescue, Wi-Fi, audio, HA, builds
  untethered-status.md         why it is tethered; what untethered would require
tools/                         host-side tools (see tools/README.md)
  octave_brom_dump.py          read-only full backup via BootROM + kamakiri
  octave_verify_backup.py      verify backup vs manifest
  octave_secureboot_check.py   read SBC/SLA/DAA from BootROM
  octave_tethered_boot.py      tethered chain + --boot-techo5 retry loop
  octave_write_techo5.py       write misc/expdb/swdl/boot_b/lk_b + readback
  octave_deploy_store.py       deploy/verify rootfs store from rescue
  octave_restore_stock.py      restore stock partitions from your backup
  octave_restore_userdata.py   restore/verify userdata from your backup
  studio_usb_probe.py          preloader USB window probe
  usb_state_watch.py           USB stage logger
  plug.py                      optional Kasa HS100 power control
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
* Physical access to the rear micro-USB service port and the Action button.
  A Kasa/TP-Link HS100 smart plug is optional (`plug.py`); otherwise use
  `--power-cycle-cmd` or cycle power manually.
* udev/libuser access to `0e8d:0003` (BootROM), `0e8d:2000` (USB console) and
  `0bb4:0c01` (fastboot) for your user (see `docs/troubleshooting.md`).

## Key limitations

* **Tethered only**: every power-on requires the host and Action-button
  gesture; see `docs/untethered-status.md` for the technical status.
* **Early-production/BROM-open units only**; SBC/DAA are fused on tested
  units and the stock preloader verifies LK/TEE/ATF. The current 2023
  preloader is patched against the known koboreru TEE trick; do not expect a
  flash-only unlock.
* **Intermittent early-boot reset**: the stock kernel occasionally resets
  ~8–9 s after `fastboot continue`; the `--boot-techo5` loop absorbs it with
  full power-cycle retries (10/10 cold starts validated, at most 2 attempts).
  The ramdisk feeds the MTK watchdog across `switch_root` and keeps a 5-try
  rescue guard.
* **Audio defaults are safe/quiet**: CS42526 hardware volume is fixed low
  (-27.5 dB) with an amp idle gate; vendor DSP/EQ tuning is not adopted
  (`DriverTuning=false`). Playback is flat until measured.
* **Privacy mute latch**: the stock `gpio-privacy` driver can be engaged by
  software, but only a physical mute-button press releases the hardware latch.
* **Bluetooth audio is not part of this port**; Wi-Fi/voice/HA/LED/buttons are.
* **No prebuilt binaries or firmware** are provided; builds use your own
  backup/extracted inputs and upstream source.

## Documentation

Start with `docs/00-handbook-0-to-techo5.md`. Reference pages:
`docs/hardware-octave.md`, `docs/boot-chain.md`, `docs/revert.md`,
`docs/troubleshooting.md`, `docs/untethered-status.md`.

## License

Original port glue/docs/tools: MIT (`LICENSE`). `kaeru-octave/`:
AGPL-3.0-or-later (`kaeru-octave/LICENSE`). `stage3/`: GPL-2.0-or-later
(`stage3/LICENSE`). Files derived from TECHO5/techo5-dot: MIT with notice in
`NOTICE`. Third-party projects are not re-hosted; see `NOTICE` and `CREDITS`.
