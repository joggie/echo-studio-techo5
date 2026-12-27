#!/usr/bin/env bash
# Build the untethered preloader payload binary.
# Usage: OUT="$BUILD/payload.bin" ./untethered/build_payload.sh
# Needs clang, lld and llvm-objcopy. The output is a local build artifact;
# do not commit it.
set -euo pipefail
cd "$(dirname "$0")"

OUT="${OUT:-${1:-}}"
[ -n "$OUT" ] || { echo "set OUT=/path/to/payload.bin (or pass it as the first argument)" >&2; exit 1; }

TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

clang --target=armv7-none-eabi -mthumb -mfloat-abi=soft -ffreestanding \
    -c payload/payload.S -o "$TMP/payload.o"
lld -flavor gnu -T payload/payload.ld "$TMP/payload.o" -o "$TMP/payload.elf"
llvm-objcopy -O binary "$TMP/payload.elf" "$OUT"

size=$(wc -c < "$OUT")
if [ "$size" -gt 4480 ]; then
    echo "payload is $size bytes; maximum before forged BSS is 4480 bytes" >&2
    exit 1
fi
ls -l "$OUT"
sha256sum "$OUT"
