#!/usr/bin/env bash
# Build the expdb kaeru LK image for the donor-preloader untethered route.
#
# Run this on a fresh checkout of R0rt1z2/kaeru at the tested commit
# 7e114d76bab9e36dbbceb34071b2b0b3dcd5c85c. It applies the normal octave port
# (kaeru-octave/patches/upstream-changes.diff), copies the port files, and
# applies kaeru-octave/patches/untethered-expdb.diff. That diff:
#   * sets CONFIG_BOOTLOADER_PARTITION_NAME="expdb", so stage1 looks for the
#     kaeru sub-image in expdb. The untethered preloader payload loads the LK
#     part from expdb at the LK load address.
#   * patches the stock GPIO42 (Action) fastboot-key check at 0x41E1ACF0 to
#     return 0, so holding Action for BootROM entry does not force fastboot.
#
# Usage:
#   KAERU="$KAERU" LK_IMG="$HW/lk.img" OUT="$BUILD/octave-kaeru-expdb.bin" \
#       PYTHON="$WORK/kaeru-venv/bin/python" ./untethered/build_kaeru_expdb.sh
#
# PYTHON needs kaeru's utils/requirements.txt installed (liblk, pyasn1).
# The output contains Amazon LK bytes. Keep it as a local build artifact and
# never commit it.
set -euo pipefail
REPO=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)

KAERU="${KAERU:?set KAERU to a fresh echo-studio kaeru checkout}"
LK_IMG="${LK_IMG:?set LK_IMG to your own extracted stock lk.img}"
OUT="${OUT:?set OUT to the output path in your private build directory}"
PYTHON="${PYTHON:-python3}"

abspath() {
    case "$1" in
        /*) printf '%s\n' "$1" ;;
        *)  printf '%s/%s\n' "$PWD" "$1" ;;
    esac
}
LK_IMG=$(abspath "$LK_IMG")
OUT=$(abspath "$OUT")

[ -d "$KAERU/.git" ] || { echo "KAERU is not a git checkout: $KAERU" >&2; exit 1; }
[ -f "$LK_IMG" ] || { echo "missing LK_IMG: $LK_IMG" >&2; exit 1; }
if [ -n "$(git -C "$KAERU" status --porcelain)" ]; then
    echo "KAERU checkout is not clean; use a fresh checkout at 7e114d76bab9e36dbbceb34071b2b0b3dcd5c85c" >&2
    exit 1
fi

git -C "$KAERU" apply "$REPO/kaeru-octave/patches/upstream-changes.diff"
mkdir -p "$KAERU/configs/amazon" "$KAERU/board/amazon/include"
cp "$REPO/kaeru-octave/configs/amazon/octave_defconfig" "$KAERU/configs/amazon/"
cp "$REPO/kaeru-octave/board/amazon/board-octave.c" "$KAERU/board/amazon/"
cp "$REPO/kaeru-octave/board/amazon/include/mt8516-octave.h" "$KAERU/board/amazon/include/"
cp "$REPO/kaeru-octave/build-support/aeabi_compat.S" "$KAERU/arch/arm/"
git -C "$KAERU" apply "$REPO/kaeru-octave/patches/untethered-expdb.diff"

make -C "$KAERU" octave_defconfig
make -C "$KAERU" -j"$(nproc)" \
    CROSS_COMPILE="$REPO/kaeru-octave/build-support/arm-clang-"

mkdir -p "$(dirname -- "$OUT")"
(cd "$KAERU" && "$PYTHON" utils/patch.py \
    configs/amazon/octave_defconfig \
    "$LK_IMG" kaeru -l stageone \
    -o "$OUT")
ls -l "$OUT"
sha256sum "$OUT"
echo "KAERU_EXPDB_BUILD_OK"
