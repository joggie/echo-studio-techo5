#!/usr/bin/env python3
"""Restore Echo Studio (octave) partitions from your own verified backup via
BootROM + kamakiri stage2, with full readback hash verification against
<backup-dir>/manifest.json.

Requires the device to be in BootROM mode (0e8d:0003): power-cycle the device
with the Action button held. This script never writes boot0/boot1,
system_a/b, userdata, persist, kb, dkb, tee1/tee2.
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import pathlib
import sys
import time

from firebreak.emmc import EmmcArea
from firebreak.kamakiri.donut_v1_0_0 import (MAXIMUM_BLOCKS, STAGE1_SHA256, Client,
                                             check_stage, start_stage2)
from firebreak.mediatek import kamakiri
from firebreak.mediatek.libusb import open_bootrom
from firebreak.mediatek.usbdl import Bootrom

BLOCK = 512

# (name, LBA, size, order): restore boots/misc/zeros first, LK last.
PARTITIONS = [
    ('misc',   51200,  524288),
    ('expdb',  30720,  10485760),
    ('swdl',   150528, 33554432),
    ('boot_a', 84992,  16777216),
    ('boot_b', 117760, 16777216),
    ('lk_a',   6144,   1048576),
    ('lk_b',   18432,  1048576),
]


def wait_bootrom(timeout=180):
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        try:
            port = open_bootrom()
            b = Bootrom(port=port)
            b.handshake()
            if b.hardware_code() != 0x8167:
                raise SystemExit('unexpected hardware code')
            return b
        except Exception:
            time.sleep(0.1)
    raise SystemExit('no BootROM')


def exploit(b, kit: pathlib.Path):
    s1 = (kit / 'brom-payload/stage1/stage1.bin').read_bytes()
    s2 = (kit / 'brom-payload/stage2/stage2.bin').read_bytes()
    check_stage(data=s1, label='stage1', wanted=STAGE1_SHA256)
    check_stage(data=s2, label='stage2', wanted=Client.SHA256)
    b.disable_watchdog()
    kamakiri.start_stage1(bootrom=b, stage1=s1)
    return start_stage2(stage1=b, stage2=s2)


def read_blocks(c, first, count, label=''):
    out = bytearray()
    i = first
    rem = count
    since = 0
    done = 0
    while rem:
        n = min(MAXIMUM_BLOCKS, rem)
        out += c.read_blocks(count=n, index=i)
        i += n
        rem -= n
        since += n
        done += n
        if since >= 2048:
            c.kick()
            since = 0
        if label and (done // 2048) != ((done - n) // 2048):
            print(f'  read {label}: {done*BLOCK//1048576} MiB / {count*BLOCK//1048576} MiB', flush=True)
    return bytes(out)


def write_blocks(c, first, data, label=''):
    assert len(data) % BLOCK == 0
    total = len(data) // BLOCK
    done = 0
    since = 0
    while done < total:
        n = min(MAXIMUM_BLOCKS, total - done)
        c.write_blocks(data=data[done*BLOCK:(done+n)*BLOCK], index=first+done)
        done += n
        since += n
        if since >= 2048:
            c.kick()
            since = 0
        if label and (done // 2048) != ((done - n) // 2048):
            print(f'  write {label}: {done*BLOCK//1048576} MiB / {total*BLOCK//1048576} MiB', flush=True)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('partitions', nargs='*',
                    help='partition subset to restore (default: misc expdb swdl boot_b lk_b; '
                         'slot A partitions are only written when named explicitly)')
    ap.add_argument('--backup-dir', type=pathlib.Path,
                    default=pathlib.Path(os.environ.get('OCTAVE_BACKUP_DIR', 'backup')),
                    help='directory holding your own octave backup and manifest.json')
    ap.add_argument('--kit', type=pathlib.Path,
                    default=pathlib.Path(os.environ.get('OCTAVE_KAMAKIRI_KIT', 'kamakiri')),
                    help='unpacked kamakiri kit root holding brom-payload/')
    args = ap.parse_args(argv)
    backup = args.backup_dir
    manifest = json.loads((backup / 'manifest.json').read_text())
    available = {name: (lba, size) for name, lba, size in PARTITIONS}
    selected = args.partitions
    if selected:
        unknown = [n for n in selected if n not in available]
        if unknown:
            raise SystemExit(f'unknown partition name(s): {", ".join(unknown)}; choose from {", ".join(available)}')
        order = [name for name, _, _ in PARTITIONS if name in selected]
    else:
        order = [name for name, _, _ in PARTITIONS]
    images = []
    for name in order:
        lba, size = available[name]
        data = (backup / f'{name}.img').read_bytes()
        assert len(data) == size, (name, len(data), size)
        sha = hashlib.sha256(data).hexdigest()
        want = manifest['partitions'][name]['sha256']
        assert sha == want, (name, sha, want)
        assert manifest['partitions'][name]['first'] == lba
        images.append((name, lba, data, sha))
        print(f'backup OK: {name:7s} {size:9d} B sha256 {sha}', flush=True)

    print('waiting for BootROM...', flush=True)
    b = wait_bootrom()
    print('BootROM ready; exploiting...', flush=True)
    live = exploit(b, args.kit)
    print('stage2 live; switching to USER...', flush=True)
    live.switch_partition(partition=EmmcArea.USER)

    for name, lba, data, sha in images:
        print(f'=== restoring {name} at LBA {lba} ({len(data)} B) ===', flush=True)
        t0 = time.monotonic()
        write_blocks(live, lba, data, label=name)
        back = read_blocks(live, lba, len(data) // BLOCK, label=name)
        got = hashlib.sha256(back).hexdigest()
        if got != sha:
            print(f'FAIL {name}: readback sha256 {got} != {sha}', flush=True)
            raise SystemExit(3)
        print(f'RESTORED {name}: readback SHA256 MATCH in {time.monotonic()-t0:.1f}s', flush=True)

    print('ALL_STOCK_PARTITIONS_RESTORED_OK', flush=True)
    with contextlib.suppress(Exception):
        live.port.close()


if __name__ == '__main__':
    main()
