# `stage3/`: tethered BootROM chainloader payload

> **Independent research / tethered, or untethered with a donor preloader (this part stays on the tethered side) / BROM-open early units only / brick risk / no warranty / no Amazon firmware shipped.**
> This is not a self-boot solution: the payload is loaded from the host into SRAM on every
> power-on, and flash is not modified by this chain.

`stage3.bin` is the small payload that `tools/octave_tethered_boot.py` uploads after
kamakiri's BootROM stage1. It hands control to the device's **stock** preloader read from
your own backup's `boot0.bin`, with only the production-key RSA check bypassed in SRAM. The
stock preloader then loads the active slot's LK (`lk_b` for the permanent techo5 layout) and
the genuine TEE/ATF.

## What the payload does

1. A tiny stub at `0x00201000` copies the payload blob to `0x00100000` and branches there.
2. The payload sends the BootROM marker `0x7EAD0001`. The host answers by uploading
   `boot0.bin[0x800 : 0x800 + 0x23c3c]` (the stock preloader image with GFH header) to
   `0x00200d00`.
3. It checks the GFH magic `0x014D4D4D` and patches only the Thumb call at `0x00201E6E`
   (the preloader's production-key RSA verification call, `verify_prodkey`) to branch to a
   local stub that returns `r0 = 0`, `r1 = 1` and writes `r1` to `[sp, #0x14]`.
4. It sends marker `0x7EAD0002` (the host requires this before `fastboot continue`).
5. `stage3_jump` cleans the D-cache over the patched ranges, invalidates the caches, disables
   the MMU/alignment check/D-cache/I-cache, sets `r4 = 0x00102180`, and jumps to the
   preloader entry `0x00201000`.

The rest of the preloader's `verify_lk` runs unchanged. In particular it still reads the LK
anti-rollback version trailer and writes it to preloader BSS `0x102180`. **Do not patch
`0x00201DB0` to return early**: that skips the version write and the later anti-rollback
check hangs. Earlier experiments that patched `verify_lk` wholesale were wrong for this
reason.

## Build

Requirements: `clang`, `lld`, `llvm-objcopy`, `llvm-size`, and a checkout of
[R0rt1z2/kamakiri](https://github.com/R0rt1z2/kamakiri) branch `mt8516-donut` (the payload
compiles the upstream `brom-payload/common.c` and `libc.c` against headers from that tree;
it does not redistribute them).

```sh
export BP=/path/to/kamakiri/brom-payload
bash "$REPO/stage3/build.sh"
# -> stage3/stage3.bin, stage3/payload.bin, stage3/payload.elf, stage3/stub.elf
```

The build is reproducible for a given clang/LLVM version. With clang 23 the reference
result is 500 bytes,
SHA256 `0d8d914146bcfa56148b80c61fd98bda77cd7c236c6d592ad567eed8afb92b84`.
No prebuilt binary is shipped in this repository.

Clean up `stage3/obj`, `stage3/payload.*`, `stage3/stub.elf` and `stage3/stage3.bin` after
building if you do not want binaries in your working tree (`.gitignore` ignores them).

## Files

| File | Purpose |
| --- | --- |
| `build.sh` | builds the payload and the 500-byte `stage3.bin` stub image |
| `src/payload_recv.c` | preloader request, GFH check, call patch, marker sequence |
| `src/jump.S` | cache/MMU cleanup, preloader jump, `verify_prodkey_stub` |
| `src/payload_start.S` | payload entry: stack/BSS setup, calls `main` |
| `src/stub.S` | first-stage stub copying the payload to `0x00100000` |
| `src/payload.ld`, `src/stub.ld` | linker scripts (`0x00100000`, `0x00201000`) |
| `src/aeabi.c` | freestanding `__aeabi_*` helpers for the clang build |
| `src/include/` | minimal `inttypes.h` / `stdlib.h` shims for the kamakiri headers |

## License

The files in this directory are derived from / built against kamakiri, whose repository
carries per-file notices (GPL-2.0-or-later for the MediaTek driver code, MIT for its
HMAC code, 0BSD/Unlicense for nanoprintf; see `NOTICE`). To match the GPL-2.0-or-later
components it links with, this payload source is provided under
**GPL-2.0-or-later**; see `LICENSE`.
