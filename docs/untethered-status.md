# Untethered status

> **Independent research / tethered, or untethered with a donor preloader / BROM-open
> early units only / brick risk / no warranty / no Amazon firmware shipped.**
>
> **Anti-rollback warning:** RPMB version counters are a one-way door. Never
> write RPMB; a bad write can permanently brick the unit. See
> `untethered.md` §2.

## Status: optional untethered route, donor preloader required, validated on one unit

This release documents an **optional untethered route (donor preloader required)** alongside
the default tethered port. On the original BROM-open unit, with a genuine
pre-2023 octave preloader the author supplied locally, the chain cold-boots
from power-on to techo5 with no host, no kamakiri and no USB handshake. The
method, builders and restore tools ship as source and docs. **No firmware,
preloader, TEE, LK or prebuilt image ships here.**

Where things stand:

* **Validated on one unit, including repeated clean cold boots.** The mechanism
  itself is proven on the original BROM-open unit; nobody has yet reproduced it
  from this repository plus fresh inputs on another device, and the donor
  pre-2023 preloader remains a hard prerequisite.
* **Reversible with a verified full backup.** The route changes four areas
  (`boot0`, `tee1`, `expdb`, `lk_b`), and
  `tools/octave_restore_untethered.py` restores them with readback
  verification. We tested the restore to the pre-untethered tethered techo5
  state and applied the untethered set again on the original unit; the
  tethered chain then reached `TECHO5_BOOT_OK`.
* **You supply the pre-2023 preloader.** You need a genuine **pre-2023 octave
  preloader with `check_part_overlapped` intact**, plus a matching old TEE
  image for the crafted TEE base. The repository does not carry one. Use your
  own, either from your own never-updated unit or from wherever you sourced
  it, and never commit it.

## How the route works

Full handbook: `docs/untethered.md`. Builders: `untethered/`. Tools:
`tools/octave_write_untethered.py` and `tools/octave_restore_untethered.py`.
Kaeru changes for the `expdb` layout and the GPIO42 Action-key fix are in
`kaeru-octave/patches/untethered-expdb.diff`.

When the route is active, it sits on top of the tethered techo5 slot-B layout.
`boot_b`, `misc`, `swdl` and the userdata store stay as they are.

| Area | Untethered content |
| --- | --- |
| `boot0` | your own Amazon-signed **pre-2023** octave preloader (supplied by you) |
| `tee1` | your locally built crafted TEE image (donor old TEE + payload) |
| `expdb` | your locally built kaeru LK image (`CONFIG_BOOTLOADER_PARTITION_NAME="expdb"`, GPIO42 Action-key fix) |
| `lk_b` | your own **stock signed** `lk_b.img` from your verified backup |
| `tee2` | stock fallback after the crafted tee1 read returns -1 |

Boot flow on the tested unit:

```text
BootROM 0e8d:0003 (unserved, times out) -> boot0 donor pre-2023 preloader
  -> active lk_b (stock signed LK) verifies via verify_lk
  -> tee1 ATF verifies; crafted TEE sub-image ("lk", maddr=0xffffffff,
     dsize=0x102c04) is accepted by check_part_overlapped and copied to 0
  -> low-SRAM/bdev overwrite hijacks the block-device read method
  -> payload loads kaeru LK from expdb to 0x41e00000, returns -1
  -> stock tee2 fallback verifies; AR gate sees PL=TEE=LK=1 (no RPMB write)
  -> jumps to kaeru; kaeru ignores the stock GPIO42 Action-key fastboot check
  -> boot_b (stock ARM64 kernel code with patched appended DTBs + techo5 ramdisk) -> techo5
```

Once this is installed, normal power-on does **not** need Action. The preloader
runs from `boot0`, the payload and the rest of the chain run on their own, and
kaeru boots `boot_b` directly. If Action is held, the BootROM waits its 4 to 5
second window and then continues; the tested GPIO42 fix covers both cases.
Action is still how you force BootROM `0e8d:0003` for recovery or restore.

## Why a stock 2023 unit still needs a donor preloader

Measured on a tested BROM-open unit through the read-only BootROM
`GET_TARGET_CONFIG` command (`tools/octave_secureboot_check.py`):

```text
hardware code      = 0x8167
GET_TARGET_CONFIG  = 0x000000e5   (low 3 bits = 0b101)
  SBC (Secure Boot) = 1
  SLA               = 0
  DAA (signed DA)   = 1
```

* **Secure boot is enforced.** The preloader has a full RSA-2048/SHA-256 check
  for LK, ATF and TEE against the Amazon production key. The stock preloader
  rejects an unsigned kaeru LK in `lk_a` or `lk_b`.
* **The 2023 preloader has the overlap guard patched.** It lacks the old
  `check_part_overlapped` behavior, so the donut/cupcake-style koboreru TEE
  header trick does not work on it.
* **You cannot downgrade from the stock 2023 preloader or the public OTA we
  examined.** Writing `boot0`/`boot1` needs a correctly signed preloader and is
  limited by anti-rollback. The route therefore needs a **genuine pre-2023
  Amazon-signed octave preloader** that predates the overlap guard. The
  repository does not carry one and offers no Amazon downgrade. On the tested
  unit the donor was a 2021-03-26 octave preloader with
  `check_part_overlapped` intact, and it accepted the unit's stock signed 2023
  LK and TEE images.
* **RPMB anti-rollback counters only go up.** On the tested stock unit,
  header/PL/TEE/LK are 1/1/1/1 with a valid checksum, and the donor preloader,
  stock TEE and stock LK present versions 1/1/1. The AR gate sees equal values
  and writes nothing to RPMB. A mismatch would either hang the unit (stored >
  current) or make the preloader write RPMB to raise counters (stored <
  current). **Never write RPMB, and do not continue on a mismatch.** The write
  tool reads RPMB block 0 read-only and stops unless `--ar-versions` matches.
* **DAA=1.** The preloader's USB META/TOOL window rejects an unsigned download
  agent, which is why the BootROM exploit (before preloader verification) is
  used for backup, deploy and restore.

## Ways to get untethered operation

1. **Use the donor-preloader route here** with your own pre-2023 preloader and
   matching old TEE image, as described in `docs/untethered.md`. You need a
   verified full backup, a tested restore path and careful anti-rollback
   checks. The repository ships builders and docs, not a prebuilt unlock.
2. **A new vulnerability in the 2023 preloader/LK/TEE** that survives the
   current signature and anti-rollback checks. None is known to this project.
3. **A hardware or software dongle for the tethered chain.** It would hold
   Action at power-on and drive the BootROM USB sequence from a small host.
   This still depends on the per-boot tethered mechanism; it does not unlock
   self-boot and does not change the trust model. The `--boot-techo5` retry
   loop in `tools/octave_tethered_boot.py` shows the host behavior a dongle
   would need, including preloader upload, marker checks and retry after an
   early reset.
4. **A custom signed bootloader or kernel** is not possible without Amazon's
   signing keys. The port keeps the stock ARM64 kernel code and boots a custom
   ramdisk under it; the boot image also disables `vbusdetect_gpio` in the
   appended Octave DTBs. LK skips kernel verification because kaeru forces
   `unlock_status: true` (`androidboot.unlocked_kernel=true`).

## What is already solved

* A persistent techo5 rootfs store on userdata with slot selection, health
  commit, retry guard and rescue mode (`slotctl`, initramfs `/init`).
* A stable stock ARM64 kernel with a custom initramfs/rootfs and patched
  appended DTBs, booting under both the tethered patched preloader and, on the
  tested unit with a donor pre-2023 preloader, the untethered kaeru `expdb`
  chain.
* USB ACM console, Wi-Fi, echod/Home Assistant, LED ring, microphone array and
  the five-driver octave playback chain (stock audio tuning adopted from the
  unit's own `system_a`, safe CS42526 level, full-band limiters).
* A slot-B/scratch layout that leaves slot A stock Fire OS alone and has a
  verified revert path (`docs/revert.md` for stock, §7 of
  `docs/untethered.md` for the four untethered areas).
* The stock VBUS-detect IRQ race that caused the intermittent early-boot
  reset is fixed in the boot image (see `docs/boot-chain.md` section 5;
  24/24 clean cold boots after the fix). The tethered `--boot-techo5` retry
  loop remains as a fallback, and an untethered cold boot that does reset
  re-enters the BootROM/preloader chain on its own.

## Do not

* On the default tethered route, do not write `boot0`/`boot1`/preloader, slot A
  (`lk_a`, `boot_a`, `system_a`), `tee1`/`tee2`, `persist`, `kb`/`dkb` or
  `cache`.
* On the donor-preloader untethered route, write only the four documented areas
  (`boot0`, `tee1`, `expdb`, `lk_b`) through the readback-verified tool. Never
  write `lk_a`/`boot_a`/`system_a`, `tee2`, `persist`, `kb`/`dkb`, `cache`,
  `userdata` from this route, or RPMB. Keep `boot_b`, `misc` and the store from
  the tethered layout.
* Do not publish or share your full backup, donor preloader, donor TEE, donor
  dump, built images, extracted DTBs/firmware, Wi-Fi credentials or Home
  Assistant keys. Never commit an Amazon binary or an image built from one.
* Do not trust an untethered claim without a validated mechanism, a tested
  readback-verified revert path and a verified backup. The route here is
  experimental and validated on one unit only.
