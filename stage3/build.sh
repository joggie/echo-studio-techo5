#!/usr/bin/env bash
# Build the USB-upload ("plan B") tethered chainloader stage3.bin.
# Requires clang, lld, llvm-objcopy, llvm-size and a checkout of
# R0rt1z2/kamakiri branch mt8516-donut. Set BP to its brom-payload directory.
set -euo pipefail
cd "$(dirname "$0")"
BP="${BP:-}"
[ -n "$BP" ] || { echo "set BP to the kamakiri brom-payload directory" >&2; exit 1; }
[ -d "$BP/drivers" ] || { echo "missing $BP/drivers" >&2; exit 1; }

CLANG=clang
CFLAGS=(--target=armv7a-none-eabi -mcpu=cortex-a9 -mthumb -mfloat-abi=soft -Os -ffreestanding
        -ffunction-sections -fdata-sections
        -fno-builtin-printf -fno-strict-aliasing -fno-builtin-memcpy
        -mno-unaligned-access -Wall -Wextra -Wno-unused-parameter
        -Wno-sign-compare -Wno-implicit-function-declaration -Wno-int-conversion
        -Wno-unused-variable -I"$BP" -Isrc/include)

rm -rf obj payload.elf payload.bin stub.elf stage3.bin
mkdir -p obj
for f in "$BP/common.c" "$BP/libc.c"; do
    "$CLANG" "${CFLAGS[@]}" -c "$f" -o "obj/$(basename "${f%.c}").o"
done
"$CLANG" "${CFLAGS[@]}" -c src/payload_recv.c -o obj/payload_recv.o
"$CLANG" "${CFLAGS[@]}" -c src/aeabi.c -o obj/aeabi.o
"$CLANG" --target=armv7a-none-eabi -c src/payload_start.S -o obj/payload_start.o
"$CLANG" --target=armv7a-none-eabi -c src/jump.S -o obj/jump.o

lld -flavor gnu -o payload.elf -T src/payload.ld obj/payload_start.o obj/payload_recv.o \
    obj/common.o obj/libc.o obj/aeabi.o obj/jump.o --entry=_start --gc-sections
llvm-objcopy -O binary payload.elf payload.bin
llvm-size payload.elf

clang --target=armv7a-none-eabi -c src/stub.S -o obj/stub.o
lld -flavor gnu -o stub.elf -T src/stub.ld obj/stub.o --entry=start
llvm-objcopy -O binary stub.elf stage3.bin
ls -l stage3.bin
sha256sum stage3.bin
