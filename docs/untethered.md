# Untethered (koboreru) route: donor preloader required

> **Independent research project. Not affiliated with, sponsored by, or
> endorsed by Amazon, firebreak, kamakiri, kaeru, or TECHO5.**
>
> **Tethered or donor-preloader untethered.** The default port in this repository
> stays tethered: you need the host chainloader at every power-on. This page
> covers the optional untethered route, which cold-boots to techo5 with no host
> or kamakiri once a vulnerable pre-2023 preloader is in `boot0`. The chain
> itself has been validated on one BROM-open unit, including repeated clean cold
> boots. It is reversible with a verified backup; the donor pre-2023 preloader
> remains a hard prerequisite and nobody has independently reproduced it yet.
>
> **BROM-open early manufacture units only.** Tested on an early-production
> Echo Studio 1st gen (`octave`, MT8516/MT8167B) with a reachable BootROM
> (`0e8d:0003`). Later units may differ.
>
> **You must supply the pre-2023 preloader:** a genuine **pre-2023 octave
> preloader with the old `check_part_overlapped` primitive intact**, plus a
> matching old TEE image for the crafted TEE base. The repository does not carry
> one, nor a donor TEE image, stock LK/TEE, or any image built from them. Use
> your own, either from your own never-updated unit or wherever you sourced it,
> and never commit a preloader, donor dump or built image.
>
> **Brick risk. Anti-rollback is a one-way door.** RPMB version counters only
> go up; you cannot decrement them. A bad RPMB write can permanently brick the
> unit. This route writes `boot0`, `tee1`, `expdb` and `lk_b` on purpose. Keep
> a verified full backup and a second offline copy, read back every write, and
> never write RPMB. No warranty.
>
> **No Amazon firmware is shipped here.** Only builders, source and docs. You
> produce all images locally from your own inputs.

---

## 0. What this route does

On tested units the stock 2023 preloader has the overlap guard patched, so the
old donut/cupcake-style koboreru TEE-header trick does not work. This route
puts **your own older, Amazon-signed octave preloader** (pre-2023, vulnerable
to `check_part_overlapped`) in `boot0` and keeps the tethered port's slot-B
techo5 layout (`boot_b`, `misc`, userdata store). The flash changes are:

| Area | Tethered layout | Untethered layout |
| --- | --- | --- |
| `boot0` | stock 2023 preloader | **your donor pre-2023 preloader** |
| `tee1` | stock 2023 TEE | **your crafted TEE** (donor old TEE + payload) |
| `expdb` | stock-empty | **your kaeru expdb image** (with GPIO42 fix) |
| `lk_b` | kaeru LK (`lk_b` layout) | stock signed `lk_b` from your backup |
| `boot_b`, `misc`, `swdl`, userdata | tethered techo5 layout | same (not changed by this route) |

Nothing else is written: `lk_a`, `boot_a`, `system_a`, `tee2`, `kb`, `dkb`,
`persist`, `cache` and RPMB all stay as they are.

The untethered chain on the original unit:

```text
power-on (Action not required; if held, BootROM times out after ~4-5 s)
  -> BootROM 0e8d:0003 (unserved) -> boot0 donor pre-2023 preloader
  -> active slot B: stock signed lk_b passes verify_lk
  -> tee1: crafted TEE subimage ("lk", maddr=0xffffffff, dsize=0x102c04)
  -> part_load copies it to address 0; check_part_overlapped accepts "lk"
  -> low SRAM/bdev overwrite -> next block read calls payload at 0x101000
  -> payload loads kaeru LK from expdb to 0x41e00000, returns -1
  -> preloader falls back to stock tee2; AR gate (PL=TEE=LK=1) passes
  -> jumps to kaeru LK; kaeru ignores stock Action-key fastboot trigger
  -> boot_b (stock ARM64 kernel code with patched appended DTBs + techo5 ramdisk) -> techo5
  -> USB 0e8d:2000 product "Echo Studio Linux", echod running
```

This route builds on the tethered handbook. Follow
`00-handbook-0-to-techo5.md` first to build and write the slot-B techo5
layout and deploy the store, then apply this route. If you try it on a stock
Fire OS layout without the tethered `boot_b`/`misc`/store, the chain may still
boot a stock LK/kernel instead of techo5.

---

## 1. Inputs you must supply (keep them private)

| Input | Source | Notes |
| --- | --- | --- |
| `$BACKUP` | your own verified full backup (`tools/octave_brom_dump.py --all-partitions`) | needs `manifest.json`, `boot0.bin`, `tee1.img`, `expdb.img`, `lk_b.img`; keep a second offline copy |
| `$HW/lk.img` | extracted from your own backup by `extract/extract_hardware_from_backup.py` | stock LK used to build the expdb kaeru image |
| donor pre-2023 `boot0` image or preloader blob | your own old octave firmware/dump; never in this repository | full 4 MiB `boot0` image with GFH at `0x800`, or a raw preloader blob whose first word is GFH magic `0x014D4D4D` (placed over your own backup boot0 header) |
| donor old TEE image (`tee1`/`tee2`) | your own old firmware/dump matching your donor preloader; contains `atf` and `tee` sub-images | base for `untethered/build_tee.py`; its ATF sub-image must verify under the donor preloader |
| `$KAERU` | fresh checkout of `R0rt1z2/kaeru` at `7e114d76bab9e36dbbceb34071b2b0b3dcd5c85c` | external upstream; not bundled |
| `$WORK/kaeru-venv` | Python venv with `$KAERU/utils/requirements.txt` (`liblk`, `pyasn1`, ...) | runs `build_tee.py` and `utils/patch.py` |
| tethered techo5 layout | built with `00-handbook-0-to-techo5.md` (`misc`, `boot_b`, store on userdata) | this route overwrites `boot0`, `tee1`, `expdb`, `lk_b` |

The tested geometry came from the **2021-03-26 octave preloader** (build
descriptor `20210326_051211`; `check_part_overlapped` at `0x213d34`,
`verify_lk` at `0x201dc0`, TEE loader at `0x20df88`). A different pre-2023
preloader build needs its own verification; see §8.

None of these inputs, or anything built from them, belongs in git. The
repository ships source, builders and docs only; `.gitignore` excludes `*.img`,
`*.bin`, logs and work directories.

---

## 2. Anti-rollback rules (read this first)

The preloader has an anti-rollback (AR) gate at `0x20192c` (tested build).
It reads **RPMB block 0** and parses a 16-byte record:

| Offset | Field |
| --- | --- |
| `0x00..0x03` | magic `"AMZN"` |
| `0x04` | u16 header version |
| `0x06` | u16 reserved |
| `0x08` | u16 stored PL version |
| `0x0a` | u16 stored TEE version |
| `0x0c` | u16 stored LK version |
| `0x0e` | u16 checksum = `~folded u16 sum` of u16[0..6] |

It compares each stored value with the version of the code that is running:

* the current PL version getter (`0x201f44`) returns a constant `1` on the
  tested donor preloader;
* the current TEE version getter (`0x21ac90`) reads the u16 at `0x10a548`,
  which is set when the stock MTEE header is parsed during TEE verification;
* the current LK version getter (`0x201f38`) reads the u16 at `0x102180`,
  written by `verify_lk` from the LK trailer (`"LK"` marker + version at
  `image+size-0x104..-0x101`).

What happens:

* **stored > current:** it logs a rollback error and loops forever.
* **stored < current:** it logs an update, writes the new current value(s) into
  block 0, recomputes the checksum, gets the RPMB write counter through
  `0x2102d8`, and writes RPMB through `0x2104cc`.
* **stored == current:** no RPMB write, and boot continues.

**RPMB counters only go up.** You cannot decrement them. Do not write or zero
RPMB; a bad write can permanently brick the unit, and this route never writes
it. The tested donor preloader declares PL version `0x0001`, the stock TEE
version is `0x0001`, and the stock `lk_b` trailer version is `0x0001`. The
tested unit's stored RPMB block 0 is `AMZN`, header version 1, with
PL/TEE/LK `0x0001`/`0x0001`/`0x0001` and a valid checksum. Matching versions
are why this chain leaves RPMB alone.

Before writing anything, `tools/octave_write_untethered.py` reads RPMB block 0
read-only and checks the magic, checksum and header. It also requires
`--ar-versions PL,TEE,LK` to match the stored values **exactly**. If the header
version is 0 (the AR code would write RPMB to set it) or any value differs, the
tool stops before writing flash. If your donor preloader, stock TEE or stock LK
does not match your stored counters, **stop**. Do not try to raise counters,
and do not continue unless you fully understand what the AR gate will do.

The stock preloader also runs a normal RPMB dummy-block self-test (`0x2105a0`,
with messages such as `[RPMB] dummy write done`) after a TEE load succeeds.
That is stock preloader behaviour, not an AR counter update. Do not modify or
write RPMB yourself. After boot you can read block 0 again with
`tools/octave_restore_untethered.py --check-ar-only`.

---

## 3. The overlap primitive and control transfer

### 3.1 `check_part_overlapped`

In the tested donor build, `check_part_overlapped` is at `0x213d34` in the
preloader. The VA mapping is `VA = boot0_file_offset + 0x200500`, so the
preloader GFH at boot0 offset `0x800` lands at `0x200d00`. `part_load`
(`0x213e44`) calls it at `0x213f72`.

The function keeps a four-entry name table at `0x223d94`:

| index | string | pointer |
| --- | --- | --- |
| 0 | `"lk"` | `0x220815` |
| 1 | `"lk_a"` | `0x21c497` |
| 2 | `"lk_b"` | `0x21c49c` |
| 3 | `"uboot"` | `0x220935` |

The claimed region starts empty: start/end at `0x223da4` / `0x223da8` are
zero. The header name at byte offset `+8` is compared case-sensitively with
`strcmp` (`0x2161cc`). On a match, the function stores `[maddr, maddr+dsize-1]`
in the saved region and returns early, which skips the overlap panic. With no
match, it panics if the candidate range overlaps the saved region.

MediaTek image/partition header layout:

| Offset | Field |
| --- | --- |
| `+0x00` | magic `0x58881688` |
| `+0x04` | `dsize` |
| `+0x08` | `name[32]` |
| `+0x28` | `maddr` |
| `+0x2c` | `mode` |

`part_load` checks bounds before the overlap call:

* `dsize <= part_sectors * blksz`
* `dsize <= 0x40000000 + memory_size - maddr`

If `mode == 0` and `maddr == 0xFFFFFFFF`, `maddr` falls back to the caller's
`*addr` pointer.

### 3.2 Crafted TEE sub-image

The donor TEE image holds two sub-images in order: `atf` (`0x200` header +
data) and `tee` (`0x200` header + data). The preloader TEE loader (`0x20df88`)
first loads and verifies ATF, then loads the second sub-image at offset
`0x200 + ATF_size` with caller `*addr = 0`. The crafted header goes on that
second sub-image:

* `name = "lk"` (matches the name table so overlap is skipped)
* `maddr = 0xFFFFFFFF`, `mode = 0` (falls back to caller `*addr = 0`)
* `dsize = 0x102c04` (covers payload, forged BSS and bdev read pointer)
* data = donor TEE data truncated to `0x102c04`, with the payload embedded at
  `0x101000` and the forged BSS blob at `0x102180..0x102c03`

The ATF sub-image stays untouched. The copy to address 0 still passes the
TEE partition size (5 MiB) and memory bounds checks; the `"lk"` name match is
what suppresses the overlap panic.

### 3.3 Low-SRAM geometry and forged BSS (tested donor build)

| Item | Address | Forged value / note |
| --- | --- | --- |
| payload | `0x101000` | Thumb entry, max `0x1180` bytes before BSS |
| forged BSS start | `0x102180` | data offsets `0x102180..0x102c03` |
| LK current AR version (u16) | `0x102180` | `0x0001` (preserve for AR gate; do not clobber) |
| bdev list head | `0x102188` | `0x102a28` |
| bdev 64-bit size accumulators | `0x102a20` / `0x102a24` | `0` / `0` |
| **bdev struct base** | **`0x102a28`** | id `1`, blksz `0x200`, +8 `0x200` |
| bdev next | `0x102a44` | `0` |
| **bdev read method** | **`0x102a48`** | `0x101001` (payload address \| Thumb bit) |
| bdev write method | `0x102a4c` | `0` |
| `g_dram_buf` pointer | `0x102994` | `0x42000000` (`DRAM_BUF`) |
| bootarg pointer | `0x102a0c` | `0x102180` (safe readable dummy; preloader only reads `+0x8ac`) |

One detail bit us during bring-up: on this preloader the real block-device
struct starts at **`0x102a28`**, not `0x102a20`. `0x102a20` is a separate
64-bit size accumulator just before it. `boot_device_init` (`0x20ec54`) memsets
`0x102a28..0x102a53`, and `blkdev_register` (`0x202414`) is called with
`0x102a28`. So the read method is at `0x102a48`. With the 8-byte offset wrong,
the hijacked read pointer stays zero and the unit hangs after the preloader
window.

### 3.4 Control transfer

`part_load` copies data through the chunked helper at `0x20245c`. On each
iteration that helper loads the bdev read method from `[bdev + 0x20]` and calls
it with `(bdev, blknr, blks, bounce_buf, part)`. During the crafted TEE copy,
the chunk that covers `0x102a48` overwrites the read-method pointer with
`0x101001`. The next chunk read then does `blx r5` into the payload at
`0x101000` (Thumb), while `part_load` is still copying and before TEE
verification runs.

The payload (`untethered/payload/payload.S`) does this:

1. Saves your caller's stack pointer and moves to a private stack just below
   the payload (`0x101000 - 0x40`).
2. Clears the bdev list head at `0x102188`.
3. Calls `boot_device_init` at `0x20ec54` (Thumb `0x20ec55`). This re-registers
   the real block device and re-initialises the storage-info struct at
   `0x102ae8` through `0x20fed4(0,2)`.
4. Calls `part_get("expdb")` (`0x213c48`) and
   `part_load(bdev, part, &addr=0x41e00000, offset=0, &size)` (`0x213e44`).
   Because `expdb` is not named `lk_a` or `lk_b`, `part_load` skips
   `verify_lk` and copies the kaeru LK image (stock LK plus kaeru
   stage1/stage2) to `0x41e00000`.
5. Returns `-1` (read error) to abort the crafted TEE1 load. Main (`0x20e138`)
   retries the second TEE name `"tee2"` at `0x20e3be`. Stock `tee2` loads and
   verifies, which sets the TEE current version to 1. The AR gate then sees
   PL=TEE=LK=1 and does not write RPMB, and the preloader jumps to the LK at
   `0x41e00000` (kaeru).

### 3.5 Why `lk_b` stays stock and kaeru comes from `expdb`

`part_load` loads and verifies the active LK **before** TEE loads. It compares
the partition name, case-sensitively, with `lk_a`/`lk_b`; on a match it calls
`verify_lk` at `0x201dc0`. In the tested donor build that includes the
production-key RSA call at `0x201e7e` and the trailer-version write to
`0x102180`. An unsigned kaeru LK in the active slot fails here, before the
crafted TEE is read. That is why:

* `lk_b` must contain your stock signed LK from the backup (or another LK
  signed by a key your donor preloader accepts).
* Kaeru lives in `expdb` and is loaded by the payload. This skips the
  active-slot verify path because `part_load` only calls `verify_lk` for the
  names `lk_a` and `lk_b`.
* The kaeru image is built with `CONFIG_BOOTLOADER_PARTITION_NAME="expdb"`, so
  stage1 scans `expdb` for the `kaeru` sub-image.

The donor preloader also verifies your stock `tee2` on fallback. The tested
2021 preloader accepted the tested unit's stock 2023 LK and TEE images. If
your donor preloader rejects your stock signed LK or stock TEE2, the chain
stops before payload or before booting. The unit is still recoverable through
BootROM with Action held. Use a donor preloader/TEE set that matches your
stock signed LK/TEE, or do not go ahead.

### 3.6 Fixing the stock GPIO42 Action-key fastboot trigger in kaeru

Even after kaeru's `boot_mode_select` leaves the boot mode as NORMAL, stock
mt_boot runs its own fastboot-key check. `0x41E1DB26` calls `0x41E1ACF0`,
which reads GPIO42 (Action, active low) through `0x41E0F3BE`. If the pin is
low, it prints `fastboot keys triggered, enter fastboot`, returns 1, and
mt_boot sets boot mode to `0x63` (FASTBOOT). Since Action is taped or held
down for BootROM entry on this setup, the untethered kaeru build adds
`FORCE_RETURN(0x41E1ACF0, 0)` in `board_early_init`, using
`ACTION_FASTBOOT_KEY_FUNC_ADDR` from `mt8516-octave.h` and
`kaeru-octave/patches/untethered-expdb.diff`. Kaeru's own `boot_mode_select`
still handles volume keys, BCB, RTC and IDME, so the explicit
fastboot/recovery paths remain. The tethered `lk_b` build deliberately leaves
this patch out: the tethered host helper expects fastboot so it can send
`fastboot continue`.

---

## 4. Build the local images

These steps assume the environment variables from `00-handbook-0-to-techo5.md`
(`REPO`, `WORK`, `BACKUP`, `HW`, `BUILD`, `FIREBREAK`, `KIT`, `KAERU`).

### 4.1 Payload

```sh
OUT="$BUILD/payload.bin" "$REPO/untethered/build_payload.sh"
ls -l "$BUILD/payload.bin"   # reference: 104 bytes at this source revision
```

You need `clang`, `lld` and `llvm-objcopy`. The linker script stops the build
if the payload runs into `0x102180`.

### 4.2 Crafted TEE image

Use a Python environment that has `liblk` and `pyasn1` (for example
`"$WORK/kaeru-venv/bin/python"`):

```sh
"$WORK/kaeru-venv/bin/python" "$REPO/untethered/build_tee.py" \
    --donor-tee "$WORK/donor/tee1.img" \
    --payload "$BUILD/payload.bin" \
    --output "$BUILD/tee1-crafted.img" \
    --expect-donor-sha256 "<your donor tee1 sha256, optional>"
```

The builder checks the donor TEE layout (`atf` then `tee`, plus a liblk round
trip), leaves ATF alone, sets the `tee` sub-image header to `name="lk"`,
`memory_address=0xFFFFFFFF`, `mode=0`, `data_size=0x102c04`, embeds the
payload and BSS at the addresses in §3.3, then re-parses and checks the
output. The defaults match the tested 2021 preloader. Only override
`--payload-addr`, `--bss-start`, `--data-size`, `--bdev-addr` and the other
geometry options after you have re-derived them for a different pre-2023
preloader build. The default `--lk-version 0x0001` keeps the LK AR version in
BSS; it must match your stored RPMB LK counter (see §2).

### 4.3 Kaeru `expdb` image

Use a fresh kaeru checkout at the tested commit:

```sh
KAERU="$KAERU" LK_IMG="$HW/lk.img" OUT="$BUILD/octave-kaeru-expdb.bin" \
    PYTHON="$WORK/kaeru-venv/bin/python" \
    "$REPO/untethered/build_kaeru_expdb.sh"
```

The script applies `kaeru-octave/patches/upstream-changes.diff`, copies the
octave port files, applies `kaeru-octave/patches/untethered-expdb.diff` (the
`expdb` partition name and the GPIO42 Action-key fix), builds kaeru with the
clang/lld wrappers, and runs `utils/patch.py` to produce the LK + kaeru image.
It needs a clean checkout and stops on a dirty one. The output contains Amazon
LK bytes, so treat it as a local build artifact and never commit it. Reference
size at this revision: 262,248 bytes.

---

## 5. Write the untethered set (with readback)

Before you start:

* Full backup verified (`tools/octave_verify_backup.py` →
  `BACKUP_SET_VERIFIED_OK`) and second offline copy exists.
* The tethered techo5 layout (`misc` slot B active, `boot_b` techo5 image,
  userdata store) is installed from `00-handbook-0-to-techo5.md` (or an
  equivalent known-good layout).
* You know your stored RPMB `(PL, TEE, LK)` versions and the versions your
  donor preloader/stock TEE/stock LK will present. On the tested stock unit
  these are all `0x0001`.

Run from the firebreak environment. Start the tool, then power-cycle with
**Action held** to enter BootROM `0e8d:0003`:

```sh
cd "$FIREBREAK"
uv run python "$REPO/tools/octave_write_untethered.py" \
    --backup-dir "$BACKUP" --kit "$KIT" \
    --boot0-image "$WORK/donor/boot0.img" \
    --tee-image "$BUILD/tee1-crafted.img" \
    --expdb-image "$BUILD/octave-kaeru-expdb.bin" \
    --ar-versions 0x0001,0x0001,0x0001
```

If you have a raw donor preloader blob (first word `0x014D4D4D`) instead of a
full 4 MiB donor `boot0` image, replace `--boot0-image ...` with
`--preloader-image "$WORK/donor/preloader.bin"`; the tool keeps your own
backup `boot0`'s EMMC_BOOT header (bytes `0..0x7ff`) and places the donor
preloader at `0x800`.

What it does:

1. Checks `$BACKUP/lk_b.img` against `manifest.json`, reads the stock LK
   trailer version, and stops if it does not equal the `LK` value in
   `--ar-versions`.
2. Checks your donor `boot0` image (`4 MiB`, GFH magic at `0x800`), crafted
   TEE image (MediaTek magic, at most 5 MiB), and kaeru expdb image (MediaTek
   magic, at most 10 MiB).
3. Waits for BootROM, runs kamakiri stage2, and reads RPMB block 0
   **read-only**. It checks `AMZN`, the checksum, a nonzero header version, and
   that stored `(PL,TEE,LK)` equals `--ar-versions`. If anything fails, it
   stops before writing flash.
4. Writes `tee1` (5 MiB), `expdb` (10 MiB padded), `lk_b` (your stock 1 MiB
   from backup), then `boot0` (4 MiB in the BOOT0 area). Every write is read
   back and compared by SHA256; a mismatch stops with an error.
5. Prints `UNTETHERED_IMAGES_WRITTEN_OK`.

Do not ignore a readback mismatch. If a write fails, BootROM is still
reachable with Action held at power-on; run the restore tool in §7.

---

## 6. Cold boot and verification (no host)

Power-cycle the unit normally. You do **not** need to hold Action. If you do
hold it, the BootROM exposes `0e8d:0003` for about 4 to 5 seconds, times out
with no host serving it, and continues. Without Action it may go straight to
the preloader. No `octave_tethered_boot.py`, kamakiri or host is involved.

USB timeline on the tested unit (with Action held; times vary):

```text
0e8d:0003   BootROM (unserved, times out)
0e8d:2000   product "MT65xx Preloader"   (~preloader USB window)
0e8d:2000   product "Echo Studio Linux"  (techo5 console; no fastboot)
```

You should not see `0bb4:0c01` fastboot here; the GPIO42 fix lets kaeru boot
`boot_b` directly. (Fastboot triggered by volume-down, BCB, RTC or IDME is
separate.)

On the USB ACM console (`Echo Studio Linux`) verify:

```sh
cat /proc/cmdline
# expects androidboot.pl_build_desc=<your donor preloader build>,
# stock lk_build_desc, androidboot.pl/tee/lk_version=0x0001, rpmb_state=1
pidof echod
cat /run/techo5/slot
cat /etc/techo5-release
```

The boot image from the current builder disables the stock VBUS-detect IRQ
race that caused the old intermittent early-boot reset; see
`docs/boot-chain.md` section 5. If you still boot an older image or hit any
other reset, the chain goes back through the BootROM/preloader on its own. If
Action is held, the BootROM waits its 4 to 5 second window first. If you end
up in fastboot instead, either the
expdb kaeru image does not have the GPIO42 patch or it is not the image you
wrote, or a volume/BCB/RTC/IDME boot mode got selected.

After boot, verify the AR block is still untouched (read-only; needs BootROM,
so power-cycle with Action held when the tool waits):

```sh
cd "$FIREBREAK"
uv run python "$REPO/tools/octave_restore_untethered.py" \
    --backup-dir "$BACKUP" --kit "$KIT" --check-ar-only
# prints RPMB stored hdr/PL/TEE/LK/checksum and RPMB_AR_READ_OK
```

It must still show your expected stored versions and a valid checksum.

---

## 7. Restore and revert

The restore tool checks every readback against your backup/manifest (or
against the built kaeru image for `--lk-image`). It only reads RPMB and never
writes it. BootROM is always available before the preloader, so you can recover
by power-cycling with Action held and running the tool.

### 7.1 Back to the pre-untethered tethered techo5 state

If you started from the tethered handbook layout and still have your built
`$BUILD/octave-kaeru-lk_b.bin` (the tethered `lk_b` build; rebuild it per
`kaeru-octave/README.md` if needed):

```sh
cd "$FIREBREAK"
uv run python "$REPO/tools/octave_restore_untethered.py" \
    --backup-dir "$BACKUP" --kit "$KIT" \
    --lk-image "$BUILD/octave-kaeru-lk_b.bin"
```

The tool restores these in order, with a full readback SHA256 check:

* `tee1` ← backup `tee1.img` (stock TEE)
* `expdb` ← backup `expdb.img` (stock-empty)
* `lk_b` ← `$BUILD/octave-kaeru-lk_b.bin` padded to 1 MiB (tethered kaeru)
* `boot0` ← backup `boot0.bin` (stock 2023 preloader)

`misc` (slot B) and `boot_b` (techo5 image) stay untouched. Then run the
tethered chain check from `00-handbook-0-to-techo5.md`:

```sh
cd "$FIREBREAK"
uv run python "$REPO/tools/octave_tethered_boot.py" \
    --kit "$KIT" --stage3 "$BUILD/stage3.bin" \
    --boot0 "$BACKUP/boot0.bin" --boot-techo5 \
    --attempts 8 --techo5-timeout 15
# expect TECHO5_BOOT_OK (early resets are retried)
```

We ran this exact path on the original unit: restore to the pre-untethered
tethered techo5 state, then apply untethered again. `TECHO5_BOOT_OK` showed up
after restore. Nobody has repeated it on a second unit yet.

### 7.2 Back to stock `lk_b`, or preparing for a full stock revert

Leave out `--lk-image`:

```sh
cd "$FIREBREAK"
uv run python "$REPO/tools/octave_restore_untethered.py" \
    --backup-dir "$BACKUP" --kit "$KIT"
```

This restores `tee1`, `expdb`, `boot0` and stock `lk_b` from your backup. The
stock 2023 preloader will verify stock LK/TEE and boot whatever is in
`boot_b`. If `boot_b`, `misc` and userdata still hold the techo5 layout, follow
`docs/revert.md` to restore `misc expdb swdl boot_b lk_b` and userdata and
prove a stock Fire OS boot. With Action held, stock LK goes to its locked
fastboot. Without Action and without a tether, it boots the stock image in
`boot_b`; use `docs/revert.md` first if `boot_b` or userdata still contain
techo5.

### 7.3 If a write or boot fails

1. Do not panic, and do not move or delete the backup. BootROM runs before the
   preloader, so the unit stays recoverable as long as BootROM is reachable:
   power-cycle with Action held and wait for `0e8d:0003`.
2. Run `tools/octave_restore_untethered.py` (with or without `--lk-image`, as
   needed). Check every `RESTORED ... readback SHA256 MATCH` line.
3. Run `tools/octave_verify_backup.py --backup-dir "$BACKUP"` again and keep
   the second offline copy.

On the original unit, the recovery order was: restore the four areas with
readback, then do a tethered boot to techo5. If BootROM never shows up, stop
and check the Action gesture, USB and udev first (`troubleshooting.md`). Do not
improvise writes.

---

## 8. Status, limits and caveats

* **One unit so far.** We validated the untethered chain, the GPIO42 fix, the
  readback write flow and the restore-to-tethered path on one BROM-open Echo
  Studio with one donor 2021 preloader/TEE set. We are shipping source,
  builders and docs for review and reproduction, not claiming it works on
  every unit.
* **You need your own pre-2023 preloader.** The tested stock 2023 preloader
  has the overlap guard patched and cannot run this route. The repository does
  not carry a pre-2023 preloader, donor TEE, stock LK/TEE or crafted image, so
  you supply your own. Without a genuine pre-2023 octave preloader with
  `check_part_overlapped` intact, stay tethered.
* **Geometry depends on the preloader build.** The addresses in §3 are for the
  tested 2021-03-26 preloader. Another pre-2023 build may use different
  offsets, TEE header layout or bdev/loader addresses. Check your binary in a
  disassembler, override the `build_tee.py` options and payload addresses, and
  validate again before writing. Do not assume the values carry over.
* **Key acceptance.** Your BootROM (SBC) has to accept the donor preloader, and
  that preloader has to accept your stock signed `lk_b` and `tee2`. The tested
  donor accepted the tested stock 2023 images. If yours does not, the chain
  stops; recover through BootROM.
* **Anti-rollback.** Never let the current PL/TEE/LK version exceed the stored
  RPMB counters, and never write RPMB. A mismatch causes a hang (stored >
  current) or an RPMB counter bump (stored < current), which only goes one way.
  The write tool refuses unless the RPMB block matches `--ar-versions` and has
  a valid checksum and nonzero header.
* **No Amazon firmware is shipped.** The repository contains no `*.img`/`*.bin`
  firmware, donor dump, keys or device-unique data. Keep build outputs, backups
  and logs private; never commit them.
* **No warranty, brick risk.** You are responsible for your own device, backup
  and restore. If anything looks unexpected, stop and restore from your
  verified backup.

Thanks to davidwatters for sharing the pre-2021 Echo Studio eMMC dump that
made the untethered validation possible. None of that dump is hosted here, and
you still need to supply your own pre-2023 preloader and matching TEE image.
