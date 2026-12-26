# `tools/`: host-side tools

> **Independent research / tethered only / BROM-open early units only / brick risk / no warranty.**
> These tools operate on **your own** Echo Studio and **your own** verified backup. They
> never write `boot0`/`boot1`/preloader, slot A (`lk_a`, `boot_a`, `system_a`), `tee*`,
> `persist`, `kb`/`dkb`, or `cache`.

All scripts run from the firebreak checkout with firebreak's environment
(`cd "$FIREBREAK" && uv run python "$REPO/tools/..."`) except the pure-stdlib file
uploader/verifier which can run with `python3`. Use placeholders/env vars instead of
hardcoding your IPs or paths.

| Script | What it does |
| --- | --- |
| `octave_secureboot_check.py` | read-only BootROM handshake + `GET_TARGET_CONFIG` (SBC/SLA/DAA) check; confirms a secured production unit and BROM access |
| `usb_state_watch.py` | dependency-free USB VID:PID logger (BootROM `0e8d:0003`, preloader `0e8d:2000`, fastboot `0bb4:0c01`, Fire OS `0e8d:2008`) |
| `studio_usb_probe.py` | probes the short preloader `0e8d:2000` serial window (read-only by default; optional handshake/offer) |
| `octave_brom_dump.py` | read-only full partition/boot-area dump through BootROM + kamakiri stage2; writes `manifest.json` with sizes and SHA256. Use `--all-partitions` for the full backup (system/userdata/cache included) |
| `octave_verify_backup.py` | checks every backup file and boot area against `manifest.json`; must end `BACKUP_SET_VERIFIED_OK` |
| `octave_tethered_boot.py` | tethered chainloader: kamakiri stage1 -> `stage3.bin` -> stock preloader with surgical RSA-check bypass -> fastboot -> optional `--boot-techo5` retry loop watching for the `Echo Studio Linux` USB console |
| `octave_write_techo5.py` | writes only `misc expdb swdl boot_b lk_b` through BootROM + kamakiri stage2 with full readback SHA256 verification; generates BCB slot B active and pads images |
| `octave_deploy_store.py` | from the rescue shell over USB ACM + network: uploads the rootfs tar + checksums, unpacks slot `a`, verifies every file, creates store markers, adopts Wi-Fi/FPGA firmware, copies wake models, unmounts `/data` |
| `octave_restore_stock.py` | restores `misc expdb swdl boot_b lk_b` (or explicitly named partitions) from your own verified backup via BootROM + kamakiri stage2, with readback verification; defaults to slot-B/scratch only |
| `octave_restore_userdata.py` | streams your own `userdata.img` to `/dev/mmcblk0p16` (`write`), or reads it back (`verify`), from a running rescue shell with userdata unmounted, checking size/SHA256 against the manifest |
| `plug.py` | optional Kasa/TP-Link HS100 smart-plug power control for cold power cycles (`ECHO_PLUG_HOST`, `KASA_BIN`) |

## Common environment

```sh
export REPO=/path/to/echo-studio-techo5
export WORK=/path/to/private/echo-studio-work
export BACKUP="$WORK/backup"
export FIREBREAK="$WORK/firebreak"
export KIT="$WORK/kamakiri"
export BUILD="$WORK/build"
export OCTAVE_BACKUP_DIR="$BACKUP"
export OCTAVE_KAMAKIRI_KIT="$KIT"
export OCTAVE_DEVICE_HOST="<device-ip>"
export ECHO_PLUG_HOST="<plug-ip>"
```

`plug.py` shells out to the `kasa` CLI from `python-kasa` (`KASA_BIN` if it is not on
`PATH`). The tethered boot retry loop accepts `--power-cycle-cmd` instead if you use
another switched plug or manual power cycling.

## Local-data hygiene

Backups, manifests, extracted DTBs/firmware, built images and logs contain device-unique
or vendor data. Keep them in `$WORK`, never in the repository. `extract/` writes private
extracts; do not commit them. `octave_brom_dump.py` saves device identifiers to
`boot1-idme-head.bin` and does not print them.
