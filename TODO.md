# TODO

- Step 13 early-boot reset root cause fixed in the boot image by disabling the `vbusdetect_gpio` property in the appended Octave DTBs. The tradeoff is no USB VBUS unplug/replug detection or OTG host switching; if that is ever needed, fix the `mt_usb_ext_vbus_detect_init()` ordering in a custom kernel.
- Step 14 hardening: the setup page is press-gated and SSH is keys-only and off until enabled. `echod tools security-check` still reports `mounts_root_and_tmpfs` because rootfs slots and `/store` live on userdata and stay writable; do not remount them read-only while running.
- Step 15 echod patch refreshed: applies cleanly to the upstream base, builds with `-tags "dot octave"`, full tests and vet pass, and the other board build tags still compile.
- Upstream refresh 2026-12-28: rebased the octave port onto techo5 `81925b6e` (1108 upstream commits). Rebuilt echod and rootfs, deployed to slot `a`, and verified boot, `0 healthy`, services, SSH and avahi; slot `b` remains the previous good fallback. The boot image is unchanged because the kernel/ramdisk inputs did not change.
- Amazon wake-word engine 2026-12-28: added optional `pryon_stream`, `vendorwake-exec` and setup-page reader helpers to the octave rootfs build, plus an octave `techo5-vendor-wake-adopt` script that copies Amazon's Pryon engine and Alexa model from read-only `system_a` into `/store/techo5/vendor-wake`. Deployed to slot `b` (slot `a` remains the previous good fallback); `vendorwake-exec test` on the device accepts the Alexa clip. The helpers come from upstream techo5-dot and are kept out of the release repository; the engine itself is never shipped and is copied from the unit's own Fire OS on demand.
- ALEX driver protection: voltage and two-node thermal compressors run from the unit's own ALEX configs. A bounded nonlinear Bl(x)/Kms(x)/Le(x) loudspeaker observer and the excursion average/peak and crash limiter stages are implemented from the same configs; the stock configs leave the excursion stages off, and the high-pass voltage compressor remains not ported. Full-band limiters, throttle and -7.5 dB CS42526 output remain the backstop.
- Boot health: echod logs a periodic `memory health` line with kernel available memory and Go heap/sys/gc values, diagnostics reports memory available, and `octave_smoke_test.py` checks memory, pstore, dmesg and fatal/OOM lines after deploys. The earlier one-off sendspin OOM has not recurred; watch the memory health line and smoke test if it does.
- Workflow tools added: `octave_deploy_store.py --transport ssh --enter-rescue` deploys over keys-only SSH and the smart plug, `octave_smoke_test.py` runs read-only post-deploy checks, and `octave_sync_upstream.py` automates the next upstream rebase, test/build matrix, patch regeneration and clean-apply check. AirPlay sets volume now defaults on for octave.

- Echo reference / wake word over music 2026-12-28: the capture loopback slots are silent under the octave five-driver six-channel stream, so octave now feeds echod's echo canceller from the mono average of the five rendered drivers (software reference). Deployed to slot `a` and verified: Sendspin music at volume 15 logged `best_db=21.379` / `last_db=15.174` (previously near 0), and `octave_smoke_test.py` passed 15/15. Wake-word validation over music is pending user confirmation.

## Later / optional

- Cold-boot stress test after the latest rootfs: repeat several smart-plug cycles and confirm `0 healthy`, empty pstore, good slots and passing `octave_smoke_test.py`.
- AirPlay end-to-end and multi-room validation: test volume, pause/next/stop and grouping/sync with the other techo5 dots now that `AirPlay sets the volume` defaults on.
- ALEX acoustic validation: test near maximum volume with bass-heavy content and confirm the limiters and thermal gain behave; the stock excursion stages remain off and the high-pass voltage compressor is still unported.
- Watch the new `memory health` logs and smoke-test checks if the earlier one-off sendspin OOM recurs.
- Log housekeeping: add rotation or retention for the persistent echod log if the device will run for months.
- Periodic upstream check: run `tools/octave_sync_upstream.py` later to pick up new techo5 changes with the automated test/build/patch flow.
- Backup and restore confidence: run `octave_restore_userdata.py --verify` or exercise the rescue restore path if it has not been tested since the hardening changes.
- USB VBUS/OTG fix remains dependent on obtaining the matching Octave 4.4.22 kernel source and build path.
