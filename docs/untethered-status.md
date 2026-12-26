# Untethered status

> **Independent research / tethered only / BROM-open early units only / brick
> risk / no warranty.**

## Status: tethered only

As of this release, the `octave` port does **not** self-boot into techo5.
Every power-on needs:

1. the physical Action button held during power-on (or taped/held by a
   dongle) so the BootROM exposes USB `0e8d:0003`, and
2. a host (or equivalent dongle) running `tools/octave_tethered_boot.py` to
   run the BootROM exploit, upload `stage3`, answer the preloader upload, and
   issue `fastboot continue` after the patched-preloader marker appears.

The permanent `lk_b` (kaeru) and `boot_b` (stock kernel + techo5 ramdisk) do
not change this: they are accepted only because the genuine stock preloader
copy running from SRAM that boot has its production-key RSA check bypassed.
Flash is not modified by the tethered chain.

## Why the flash-only route is blocked on tested units

Measured on a tested BROM-open unit via the BootROM `GET_TARGET_CONFIG`
command (read-only; `tools/octave_secureboot_check.py`):

```text
hardware code      = 0x8167
GET_TARGET_CONFIG  = 0x000000e5   (low 3 bits = 0b101)
  SBC (Secure Boot) = 1
  SLA               = 0
  DAA (signed DA)   = 1
```

* **Secure boot is enforced.** The preloader contains a full RSA-2048/SHA-256
  image-authentication path for LK, ATF and TEE and checks them against the
  Amazon production key. An unsigned kaeru-patched LK written to flash (for
  example `lk_a` or `lk_b`) is rejected by the stock preloader.
* **The current preloader is the 2023-era patched build**
  (`9eb982d-20231103_084705`). It contains overlap-range guards and lacks the
  old `check_part_overlapped` behavior; the donut/cupcake-style koboreru TEE
  header trick is not expected to work on it.
* **Preloader replacement/downgrade is not available.** Writing `boot0`/`boot1`
  requires a correctly signed preloader and is additionally constrained by
  anti-rollback; the device's rollback image versions are already at their
  minimum (`0x0001`). `boot0`/`boot1` are never written by this port.
* **RPMB/anti-rollback:** the kamakiri BootROM exploit exposes RPMB writes and
  the AR image versions are minimum, but that does not help without a
  preloader that can be subverted or an old signed vulnerable preloader.
* **DAA=1:** the preloader's USB META/TOOL window refuses an unsigned download
  agent; that is why the BootROM exploit (which runs before preloader
  verification) is used each boot.

The earlier hypothesis that `SBC=1` alone blocked everything was incomplete:
the donut recipe works on SBC-fused units because it downgrades `boot0` to an
old **Amazon-signed** preloader that is vulnerable to the TEE overlap trick,
then runs kaeru from a scratch partition. The blocker for octave is that no
old, signed, koboreru-vulnerable octave preloader is available in the public
OTA examined (only 2026 builds were found; the shipping unit carries the
2023-11-03 preloader).

## What would enable untethered operation

Not implemented or validated in this release; documented for researchers:

1. **Obtain an early signed octave preloader** (launch-era 2019/early 2020,
   from an old octave OTA or a dump from a never-updated unit) and verify it
   is koboreru-vulnerable. Then, in principle, the proven donut/cupcake route
   could be adapted: write the old signed preloader to `boot0`, port koboreru
   offsets/payload for octave, put a crafted TEE payload in `tee1` with stock
   TEE fallback, and place kaeru in `expdb`/`lk_b`. This is high-risk, requires
   a verified full backup, and has residual uncertainties (BootROM ARB eFuse
   behavior on preloader downgrade; exact octave offsets for koboreru). It is
   not shipped or claimed here.
2. **A new vulnerability in the 2023 preloader/LK/TEE** that survives the
   current signature and anti-rollback checks. None is known to this project.
3. **A hardware/software dongle that automates the tethered chain** (holds
   Action at power-on and drives the BootROM USB sequence from a small host).
   This still relies on the tethered mechanism per boot; it is not a device
   self-boot unlock and is not a change in trust model. The `--boot-techo5`
   retry loop in `tools/octave_tethered_boot.py` is the host-side behavior a
   dongle would need to reproduce (including preloader-upload/marker checks
   and retry on early reset).
4. **Custom signed bootloader/kernel** is not available: Amazon's signing keys
   are not public. The port keeps the stock signed ARM64 kernel and boots a
   custom ramdisk under the stock kernel.

## What is already solved

* Persistent techo5 rootfs store on userdata with slot selection, health
  commit, retry guard and rescue mode (`slotctl`, initramfs `/init`).
* Stable stock signed kernel + custom initramfs/rootfs boot under the
  tethered patched preloader; USB ACM console, Wi-Fi, echod/Home Assistant,
  LED ring, microphone array, safe speaker playback.
* Permanent slot-B/scratch layout that keeps slot A stock Fire OS untouched
  and provides a verified revert path (`docs/revert.md`).
* Host retry loop that absorbs the stock kernel's intermittent early-boot
  reset (10/10 cold starts validated, at most 2 attempts; 4 early resets
  absorbed).

## Do not

* Do not write `boot0`/`boot1`/preloader, slot A (`lk_a`, `boot_a`,
  `system_a`), `tee1`/`tee2`, `persist`, `kb`/`dkb` or `cache`.
* Do not publish or share your full backup, extracted DTBs/firmware, Wi-Fi
  credentials, or Home Assistant keys.
* Do not treat any untethered claim without a validated, reproducible
  mechanism and a tested revert path on a unit with a verified backup.
