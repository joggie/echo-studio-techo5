#!/usr/bin/env python3
"""Verify the full Echo Studio (octave) backup set against manifest.json.

Checks every partition and boot area listed in the manifest (including
userdata, system_a/system_b and cache) by exact size and SHA256. Read-only:
never talks to the device.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import pathlib
import sys


def sha256(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        while True:
            b = f.read(4 << 20)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--backup-dir', type=pathlib.Path,
                    default=pathlib.Path(os.environ.get('OCTAVE_BACKUP_DIR', 'backup')),
                    help='directory holding your own octave backup and manifest.json')
    args = ap.parse_args()
    backup = args.backup_dir
    manifest = json.loads((backup / 'manifest.json').read_text())
    ok = True
    for name, info in manifest['partitions'].items():
        p = backup / f'{name}.img'
        if not p.exists():
            print(f'MISSING {name}.img')
            ok = False
            continue
        size = p.stat().st_size
        digest = sha256(p)
        good = size == info['bytes'] and digest == info['sha256']
        print(f'{"OK" if good else "FAIL":4s} {name:8s} {size:10d} B  {digest}')
        ok = ok and good
    for area, info in manifest['areas'].items():
        p = backup / ('boot0.bin' if area == 'BOOT0' else 'boot1.bin')
        if not p.exists():
            print(f'MISSING {p.name}')
            ok = False
            continue
        size = p.stat().st_size
        digest = sha256(p)
        good = size == info['bytes'] and digest == info['sha256']
        print(f'{"OK" if good else "FAIL":4s} {area:8s} {size:10d} B  {digest}')
        ok = ok and good
    print('BACKUP_SET_VERIFIED_OK' if ok else 'BACKUP_SET_VERIFY_FAILED')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
