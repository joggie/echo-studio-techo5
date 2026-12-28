# Contributing

This is an independent, safety-sensitive hardware research project for the
Echo Studio 1st generation (`octave`, MT8516). Contributions are welcome, but
please read the safety and hygiene rules first.

## Scope

In scope:

* octave-specific port glue for TECHO5/techo5-dot, echod, kaeru-octave, the
  tethered stage3 payload, the donor-preloader untethered builders/payload/docs,
  host tools, builders and documentation,
* bug fixes and clarity improvements in the extractors, backup/restore/write
  tools, and hardware / boot-chain / untethered documentation,
* coordination with upstream kaeru, TECHO5/techo5-dot and firebreak (link to
  upstream issues/PRs rather than forking their code here).

Out of scope:

* bundling or re-hosting Amazon firmware, OTA files, backups, partition images,
  DTBs/DTS, bootloader/TEE/kernel binaries, key material, or third-party
  project trees (kamakiri, kaeru upstream, firebreak, techo5/techo5-dot,
  Alpine packages, wake-word models),
* untethered bypass instructions outside the documented donor-preloader route in
  `docs/untethered.md`, or anything that relies on a hosted donor preloader,
  donor TEE image, donor dump or prebuilt crafted image. The repository hosts
  none; users supply their own inputs.
* instructions or tooling that writes slot A (`lk_a`, `boot_a`, `system_a`),
  `boot0`/`boot1`, the preloader, `tee*`, `persist`, `kb`/`dkb` or `cache` on
  the default tethered route, or that writes RPMB on either route. The explicit
  donor-preloader untethered route may write only the four documented areas
  (`boot0` with the user's donor preloader, `tee1`, `expdb`, `lk_b`) through
  readback-verified tooling.

## Hard rules for contributions

1. **Never include firmware or private device data.** No `*.img`, `*.bin`
   (bootloader, preloader, LK, TEE, kernel or firmware), `boot0`/`boot1`,
   donor pre-2023 preloader/TEE images or dumps, crafted TEE/expdb/boot0
   images, dumps, extracted DTB/DTS, key blocks (`kb`/`dkb`), OTA files,
   `*.ko` or backups.
2. **Scrub secrets and personal data.** No device serials or device type IDs,
   no Wi-Fi SSIDs or PSKs, no Home Assistant keys, tokens or entry IDs, no MAC
   addresses tied to a unit, no internal IP addresses, no private backup paths
   or absolute home paths, and no donor-image hashes that point at a private
   dump. Use placeholders such as `$REPO`, `$WORK`, `$BACKUP`, `$FIREBREAK`,
   `$KIT`, `$BUILD`, `$HW`, `$DEVICE_IP`.
   Do not add logs you cannot safely scrub.
3. **Preserve the revert path and anti-rollback safety.** Tooling and docs must
   keep slot A stock and must not delete, overwrite or move user backups. Every
   partition write must be verified by readback. Never write RPMB or encourage
   raising anti-rollback counters; they only go up, and a bad write can
   permanently brick the unit. The untethered route must keep its
   readback-verified restore path (`tools/octave_restore_untethered.py`) and
   its read-only RPMB block 0 check.
4. **Respect licenses and attribution.** Port files for kaeru remain
   AGPL-3.0-or-later; stage3 remains GPL-2.0-or-later; files derived from
   TECHO5 remain MIT with its notice; do not add code incompatible with those
   licenses. Update `NOTICE`/`CREDITS` when adding derived work.
5. **Do not re-host third-party code.** Reference upstream URLs and document
   fetching/building. Small patch diffs against a clearly named upstream
   revision are fine; full trees are not.

## Testing

* Host-side scripts: `python3 -m py_compile` at minimum; test extractors
  against a private local backup (never commit the outputs).
* echod patch: run `go test -tags "dot octave" ./internal/hardware/led
  ./internal/layout` (and broader tests where practical) against a clean
  upstream checkout with the patch applied.
* kaeru port: build cleanly against the stated upstream commit and confirm the
  produced `lk_b` image and partition size, without flashing slot A.
* Hardware changes: describe the unit revision, backup verification, exact
  partitions written and read back, and keep a tested revert path. Do not
  include private serials, donor image hashes or serials, or logs in the
  report. For untethered changes, also state the donor preloader/TEE build you
  used locally, the read-only RPMB block 0 result and the restore verification.
  Never attach an Amazon binary or built image.

## Reporting issues

Include the repository revision, host tool versions, the exact command, and
scrubbed output. Never paste Wi-Fi credentials, HA keys/entry IDs, device
serials, full `dmesg`/echod logs without checking them, or backup contents.

By contributing you agree that your contribution is licensed under the
component's existing license and that you have the right to submit it.
