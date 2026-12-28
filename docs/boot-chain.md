# Echo Studio (`octave`) boot chain and the tethered mechanism

> **Independent research / tethered, or untethered with a donor preloader / BROM-open
> early units only / brick risk / no warranty.** This page explains how the
> stock chain works, why the permanent layout lives in slot B, and what the
> tethered host/stage3 chain changes in SRAM only. On its own, it does not
> self-boot. The optional donor-preloader untethered route is in `untethered.md`
> and needs your own vulnerable pre-2023 preloader; the repository does not
> host one. The default chain described here is tethered.

## 1. Stock chain (unmodified)

```text
Power-on / Action held
  -> BootROM (MT8516, hardware code 0x8167)
       * normal boot: loads preloader from eMMC boot0 (GFH at offset 0x800)
       * Action held: exposes USB download mode 0e8d:0003 for ~5 s
  -> Preloader (0x00201000 in SRAM, 151,552 B, build 9eb982d-20231103_084705)
       * initialises DRAM/EMI/storage, GPT, boot mode
       * verifies LK/ATF/TEE with RSA-2048/SHA-256 against the Amazon prod key
       * reads LK anti-rollback version trailer and stores it in BSS 0x102180
       * loads active slot LK (BCB at misc+0x360; slot B = lk_b)
  -> LK (slot B: lk_b; stock base 0x41E00000, data size 0x39E6C)
       * loads TEE/ATF (tee1/tee2, verified), boot image from boot_b
       * stock path NOPs/appends skip_initramfs for system-as-root Fire OS
  -> Kernel (stock ARM64 Linux 4.4.22+ code from boot_b; appended DTBs patched to disable the vbusdetect GPIO)
       * stock cmdline + `bootopt=64S3,32N2,64N2` selects the 64-bit flag
  -> Fire OS / custom ramdisk
```

Measured security state on the tested BROM-open unit: `GET_TARGET_CONFIG =
0xE5` -> `SBC=1`, `SLA=0`, `DAA=1`. Writing an unsigned/patched LK to flash
does not survive the stock preloader's RSA check. The preloader is also the
2023-11-03 build with the patched overlap guard, so the old pre-2022 koboreru
TEE-header route (donut/cupcake style) does not work on the stock 2023
preloader. If you supply your own genuine pre-2023 octave preloader with
`check_part_overlapped` intact and a matching old TEE image, the optional
donor-preloader untethered route in `untethered.md` replaces `boot0`, `tee1`,
`expdb` and `lk_b` and cold-boots through the overlap primitive. The repository
does not host that preloader or TEE, or any prebuilt image. See also
`untethered-status.md`.

## 2. Permanent slot layout

| Area | Contents |
| --- | --- |
| `boot0`, `boot1` | stock preloader/IDME/key area, never written |
| `lk_a`, `boot_a`, `system_a` | stock Fire OS slot A, never written (revert path) |
| `lk_b` | kaeru-patched stock LK plus its `kaeru` sub-partition; written with full readback verification |
| `boot_b` | stock ARM64 kernel code with patched appended DTBs + techo5 rescue/switch_root ramdisk (<= 16 MiB) |
| `misc` | BCB slot A prio 14, slot B prio 15, active slot B (magic `0x42424100` at `0x360`) |
| `expdb`, `swdl` | stock-empty; not used as scratch (kaeru stage2 is inside `lk_b`) |
| `system_b`, `tee*`, `persist`, `kb`, `dkb`, `cache` | untouched |
| `userdata` | stock ext4 plus `/data/techo5-store/techo5` store and `/data/misc/echolocal` private state |

`kaeru-octave/configs/amazon/octave_defconfig` sets
`CONFIG_BOOTLOADER_PARTITION_NAME="lk_b"` so kaeru stage1 finds its `kaeru`
sub-image inside `lk_b` itself; `expdb` can stay empty. Kaeru also:

* forces the stock unlock check (`unlock_status: true`) and disables selinux /
  verity cmdline enforcement hooks;
* hooks the boot-image cmdline print to set `KERNEL_64BIT_FLAG_ADDR` (BSS
  `0x41E423F0`) from `bootopt=64...`, so the ARM64 kernel is selected;
* NOPs the `SKIP_INITRAMFS_BRANCH_ADDR` (`0x41E1D7A8`) branch so a custom
  boot image's initramfs is unpacked instead of mounting `system` directly;
* provides octave keys/BCB/slots/fastboot getvars and `oem print-bcb` /
  `oem reload-bcb`; `fastboot flash lk` is redirected to the `kaeru`
  sub-partition behavior of upstream kaeru (LED-ring hook and TWRP flow are not
  implemented).

## 3. Tethered chain (every power-on)

The flash contents `lk_b`/`boot_b` are permanent, but the preloader that
accepts `lk_b` is genuine flash code that would reject the unsigned kaeru LK.
So on every power-on the host provides a patched **SRAM copy** of the genuine
preloader; flash is not changed by the tether.

```text
host power-cycle (Action held/taped) -> BootROM 0e8d:0003
  -> kamakiri stage1 (from user's kamakiri-donut checkout) via BootROM exploit
       (SBC/DAA enforced by silicon, but kamakiri runs before signature checks)
  -> host uploads stage3.bin to 0x00100000 (LOAD_STAGE2/START_STAGE2)
  -> stage3 stub copies payload to 0x00100000 and enters it
  -> payload sends marker 0x7EAD0001 over BootROM USB IN
  -> host uploads stock preloader slice boot0[0x800 : 0x800+0x23c3c]
     to 0x00200d00 (GFH magic 0x014D4D4D)
  -> payload validates GFH magic, patches ONLY the Thumb call at 0x00201E6E
     (the production-key RSA check call inside verify_lk) to a stub:
         movs r0,#0; movs r1,#1; str r1,[sp,#0x14]; bx lr
     sends marker 0x7EAD0002, cleans D-cache/I-cache, disables MMU/alignment/
     caches, sets r4=0x00102180, jumps to preloader entry 0x00201000
  -> genuine preloader runs normally (DRAM/EMI/storage/GPT/anti-rollback/
     TEE/ATF/LK load): the RSA production-key check returns success, but the
     LK anti-rollback version trailer is still read and written to 0x102180,
     and the rest of verify_lk runs unchanged
  -> preloader loads lk_b (kaeru) and tee/ATF -> LK fastboot 0bb4:0c01
  -> host runs `fastboot continue` (after marker 0x7EAD0002 verified)
  -> LK boots boot_b: stock ARM64 kernel + techo5 ramdisk
  -> ramdisk /init mounts userdata, adopts firmware, picks store slot,
     re-roots watchdog feeder, switch_root -> busybox init -> boot.sh
  -> USB ACM console 0e8d:2000 product "Echo Studio Linux", Wi-Fi, echod
```

Important details:

* **Do not patch `verify_lk` at `0x00201DB0` to return early.** That skips
  reading/writing the LK anti-rollback version to BSS `0x102180`, which makes
  the later anti-rollback check hang. The surgical `0x00201E6E` stub preserves
  the version write. `verify_prodkey` returns 0 on success in the preloader's
  convention; the stub also supplies the output word at `[sp,#0x14]` expected
  by the caller path.
* **MMU/cache state:** BootROM runs the payload with MMU and caches enabled.
  Preloader entry clears the BootROM page table/BSS; `stage3_jump` must clean
  D-cache over the patched ranges, invalidate caches, and disable MMU,
  alignment check, D-cache, and I-cache before entering preloader, matching a
  cold boot. Otherwise a later register store faults or patched bytes are lost.
* **Bootarg pointer:** preloader entry receives `r4 = 0x00102180` (readable
  SRAM scratch) and stores it for its bootarg global; it only hexdumps 16
  bytes at `+0x8ac`.
* **Why the host requires marker `0x7EAD0002`:** the stage3 payload sends it
  only after `recv_data` returns and the copy succeeded (low bits encode an
  error code; success is exactly `0x7EAD0002`). The host also verifies the
  preloader was actually uploaded before allowing `fastboot continue`.
  If either is missing, the attempt is power-cycled and retried.
* **Host retry loop:** `octave_tethered_boot.py --boot-techo5` power-cycles,
  waits for a fresh BootROM USB token (path+devnum, not just VID:PID), runs
  stage1/stage3, verifies preloader upload + marker, waits for fastboot,
  settles 0.5 s, runs `fastboot continue`, and watches for USB `0e8d:2000`
  with product exactly `Echo Studio Linux`. A drop back to BootROM or timeout
  triggers a full retry (default 8 attempts, 15 s console timeout). The rescue
  console product is `Echo Studio Linux rescue`; it is rejected by default and
  accepted only with `--accept-rescue` for the first no-store boot.

## 4. Boot image construction and ramdisk

`build/build_octave_boot.py` keeps the user's own stock `boot_b.img` kernel
code and header, replaces the ramdisk, patches the appended Octave DTBs'
`vbusdetect_gpio` property name to disable the stock VBUS-detect IRQ race,
recomputes the header sizes/addresses/SHA1, and appends to the stock cmdline:

```text
initrd=0x50000000,<ramdisk_gz_size>
```

* The stock header/DTB initrd hint is stale; the kernel needs the explicit
  `initrd=<addr>,<size>` cmdline because LK does not supply usable
  `linux,initrd-start/end` properties for this kernel.
* LK skips kernel verification because kaeru forces `unlock_status: true`
  (`androidboot.unlocked_kernel=true`). The compressed kernel Image stays
  byte-for-byte stock; only the appended Octave DTBs are patched at build
  time.
* `0x44000000` only has 4 MiB before `ram_console@0x44400000`; the techo5
  initramfs is ~6.5 MiB, so the builder uses proven-safe free RAM at
  `0x50000000` and checks the final image stays <= 16 MiB (boot_b partition).
* The rescue initramfs:
  1. mounts proc/sys/dev/devpts/run/tmp and creates static `/dev` nodes
     (no devtmpfs in this kernel);
  2. starts the MTK watchdog feeder immediately (`/dev/watchdog`), re-roots
     it into the chosen slot before `switch_root` so the single-open device
     stays fed across the switch;
  3. mounts userdata `/dev/mmcblk0p16` at `/data` (`noatime,commit=60`,
     fallback `noatime`), adopts `/lib/modules/techo5/*.ko` and
     `/lib/firmware/*` (MT7668 modules/firmware + `i2s_to_spi_v209.bin`) into
     the store;
  4. with no store, a `rescue` marker, `tries >= 5`, or cmdline
     `techo5.rescue=1`, applies the inbound firewall and stays in the rescue
     ramdisk (USB ACM root shell, Wi-Fi from the stock saved network,
     `/sbin/techo5-retry`, and keys-only dropbear on port 22 when an
     authorized key exists on userdata);
  5. otherwise increments `tries`, runs `slotctl next` to pick the active
     rootfs slot (validating `sbin/init`, `bin/busybox.static`,
     `etc/techo5/boot.sh`, `usr/local/bin/echod`), bind-mounts it, moves
     kernel mounts, and `switch_root`s to `/sbin/init`.
* Persistent rootfs slot (`build/rootfs/etc/techo5/boot.sh` + inittab)
  mounts userdata/store, sets up the USB ACM console (`Echo Studio Linux`),
  starts Wi-Fi association in the background, writes `/run/techo5/ready`,
  touches persistent state directories, and lets busybox init supervise
  `techo5-run` (echod), `techo5-console`, `techo5-logs`. It also chmods `/` to
  0755 for non-root services, applies the firewall and the hardening sysctls,
  and links `/root/.ssh` and `/etc/dropbear` to private userdata directories.
  After echod stays up it commits the slot (`slotctl commit`) and resets
  `tries` to `0 healthy`.

## 5. Watchdog and early-boot reset

* The MTK watchdog resets after ~5 s if not fed. The initramfs feeder must
  start before slow mounts and must keep feeding across `switch_root` (it
  chroots into `/newroot` and keeps the open fd). The rootfs boot script must
  not open `/dev/watchdog` a second time.
* The former intermittent reset at ~8-9 s after `fastboot continue` was a
  race in the stock USB driver at ~0.99 s. `mt_usb_ext_vbus_detect_init()`
  requested the VBUS-detect IRQ before `INIT_DELAYED_WORK()` initialized
  `vd_pin_work`. With USB attached, the level IRQ fired as soon as it was
  enabled; `mt_usb_vbus_detect_int()` called `schedule_delayed_work()` on the
  zeroed work/timer, and `mod_timer()` hit `BUG_ON(!timer->function)` in an
  interrupt. `CONFIG_PANIC_ON_OOPS=y` turned that into a panic, and the 5 s
  panic timeout rebooted the SoC, matching the observed ~8-9 s reset.
* The builder avoids the race by renaming `vbusdetect_gpio` to
  `vbusdetect_gpix` in the appended Octave DTBs. `of_get_named_gpio()` then
  fails, `vbus_detect_supported` stays false, and `mt_usb_init()` skips the
  VBUS IRQ registration (`mt_usb: cannot find vbusdetect_gpio, vbus detection
  not supported`). With `CONFIG_MTK_SMART_BATTERY` off, the driver still
  reports VBUS present and the USB ACM gadget connects. Verified with 24
  consecutive smart-plug cold boots (pstore empty after every boot) and a
  fastboot reboot after flashing the patched boot image.
* `--boot-techo5` still retries on timeout/reset and the initramfs still feeds
  the watchdog across `switch_root`; keep the 5-try rescue guard. Disabling
  VBUS detection means USB unplug/replug detection and OTG host switching are
  not used; the Echo is a self-powered USB peripheral.
* Because each boot takes one try, avoid rapid stress boots; after 5 unhealthy
  boots the ramdisk stays in rescue until `/sbin/techo5-retry` clears tries
  (or you redeploy/mark the slot good).

## 6. Store layout on userdata

```text
/data/techo5-store/techo5/
  .techo5-store          marker
  active                 active slot (a or b)
  tries                  boot try count / "0 healthy"
  slots/a                persistent rootfs (Alpine 3.24.2 armv7/musl + techo5)
  slots/a.state          good | trial ... | bad
  slots/b, b.state       optional second slot
  rescue                 present: next boot stays in ramdisk rescue, then removed
  modules/               adopted MT7668 SDIO modules
  firmware/              adopted MT7668 firmware + i2s_to_spi_v209.bin
/data/misc/echolocal/    persistent daemon state, wake models, Noise PSK
/data/techo5-linux/      persistent logs + private wpa_supplicant.conf (0600)
```

No Wi-Fi credentials, HA Noise PSK, or device-unique firmware are baked into
the rootfs tarball. The unit's saved Fire OS network config
(`/data/misc/wifi/wpa_supplicant.conf` on device) is read by `techo5-net` and
persisted privately as `/data/techo5-linux/wpa_supplicant.conf` (mode 0600);
echod's HA Noise PSK is persisted at `/data/misc/echolocal/psk` (mode 0600).
