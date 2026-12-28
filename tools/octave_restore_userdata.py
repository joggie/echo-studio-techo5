#!/usr/bin/env python3
"""Write/verify the octave userdata backup over the network from a running
RAM-only Linux image (M3/M4 rescue) whose /dev/mmcblk0p16 is not mounted.

  python3 tools/octave_restore_userdata.py write
  python3 tools/octave_restore_userdata.py verify

The device is reached over the USB ACM console (default /dev/ttyACM0) and
Wi-Fi IPv4 (set --host or OCTAVE_DEVICE_HOST). The raw image is streamed with busybox
`nc` + `dd`; verification streams the partition back and checks its size and
SHA256 against the backup manifest. Refuses to write while any filesystem is
mounted from /dev/mmcblk0p16.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import pathlib
import select
import socket
import sys
import termios
import time

CHUNK = 1 << 20


class Acm:
    def __init__(self, port: str):
        self.fd = os.open(port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        a = termios.tcgetattr(self.fd)
        a[0] = 0
        a[1] = 0
        a[3] = 0
        a[2] = (a[2] & ~(termios.CSIZE | termios.PARENB)) | termios.CS8 | termios.CREAD | termios.CLOCAL
        a[6][termios.VMIN] = 0
        a[6][termios.VTIME] = 0
        termios.tcsetattr(self.fd, termios.TCSANOW, a)
        self.drain(0.1)
        os.write(self.fd, b'stty -echo\n')
        self.drain(0.15)

    def drain(self, wait=0.1):
        t = time.monotonic() + wait
        out = b''
        while time.monotonic() < t:
            r, _, _ = select.select([self.fd], [], [], 0.05)
            if r:
                try:
                    d = os.read(self.fd, 65536)
                except BlockingIOError:
                    continue
                out += d
        return out

    def read_until(self, marker: bytes, timeout=10):
        t = time.monotonic() + timeout
        out = b''
        while time.monotonic() < t:
            r, _, _ = select.select([self.fd], [], [], 0.1)
            if r:
                try:
                    d = os.read(self.fd, 65536)
                except BlockingIOError:
                    continue
                if d:
                    out += d
                    if marker in out:
                        break
        if marker not in out:
            raise TimeoutError(f'marker {marker!r} not seen; tail={out[-500:]!r}')
        return out

    def run(self, cmd: str, timeout=15) -> str:
        self.drain(0.02)
        bm = b'__B__'
        em = b'__E__'
        os.write(self.fd, ('echo __B''__; %s; echo __E''__\n' % cmd).encode())
        out = self.read_until(em, timeout)
        i = out.find(bm)
        j = out.find(em, i + len(bm))
        return out[i + len(bm):j].decode('utf-8', 'replace')

    def close(self):
        try:
            os.write(self.fd, b'stty echo\n')
            time.sleep(0.05)
        except Exception:
            pass
        os.close(self.fd)


def load_backup(backup: pathlib.Path) -> tuple[pathlib.Path, int, str]:
    manifest = json.loads((backup / 'manifest.json').read_text())
    info = manifest['partitions']['userdata']
    return backup / 'userdata.img', info['bytes'], info['sha256']


def ensure_free(acm: Acm):
    out = acm.run("grep -q '/dev/mmcblk0p16' /proc/mounts && echo MOUNTED || echo FREE")
    if 'FREE' not in out:
        raise SystemExit('userdata (/dev/mmcblk0p16) is mounted on the device; unmount it first (e.g. umount /data)')
    out = acm.run("[ -b /dev/mmcblk0p16 ] || mknod -m 600 /dev/mmcblk0p16 b 179 16; [ -b /dev/mmcblk0p16 ] && echo BLOCK_OK || echo NO_BLOCK")
    if 'BLOCK_OK' not in out:
        raise SystemExit('no /dev/mmcblk0p16 on device')


def connect(host: str, port: int, timeout=15):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            return socket.create_connection((host, port), timeout=5)
        except OSError:
            time.sleep(0.1)
    raise SystemExit(f'could not connect to {host}:{port}')


def cmd_write(acm: Acm, host: str, port: int, image: pathlib.Path, expected_size: int, expected_sha: str):
    ensure_free(acm)
    st = image.stat()
    if st.st_size != expected_size:
        raise SystemExit(f'{image}: size {st.st_size} != manifest {expected_size}')
    h = hashlib.sha256()
    with image.open('rb') as f:
        while True:
            b = f.read(CHUNK)
            if not b:
                break
            h.update(b)
    if h.hexdigest() != expected_sha:
        raise SystemExit(f'{image}: backup SHA256 does not match manifest')
    acm.run(f"rm -f /tmp/ud-write.rc /tmp/ud-write.err; "
            f"(/bin/busybox.static nc -l -s 0.0.0.0 -p {port} < /dev/null | /bin/busybox.static dd of=/dev/mmcblk0p16 bs=1M 2>/tmp/ud-write.err; "
            f"sync; echo $? >/tmp/ud-write.rc) >/dev/null 2>&1 & echo UD_RECV_STARTED")
    s = connect(host, port)
    s.settimeout(30)
    sent = 0
    last_report = 0
    t0 = time.monotonic()
    with image.open('rb') as f:
        while True:
            b = f.read(CHUNK)
            if not b:
                break
            s.sendall(b)
            sent += len(b)
            if sent - last_report >= (128 << 20):
                print(f'  sent {sent/1048576:.0f} / {expected_size/1048576:.0f} MiB ({sent/(time.monotonic()-t0)/1048576:.1f} MiB/s)', flush=True)
                last_report = sent
    s.shutdown(socket.SHUT_WR)
    s.close()
    print(f'sent {sent}/{expected_size} bytes in {time.monotonic()-t0:.1f}s', flush=True)
    deadline = time.monotonic() + 120
    rc = None
    while time.monotonic() < deadline:
        out = acm.run('cat /tmp/ud-write.rc 2>/dev/null || true')
        if out.strip().isdigit():
            rc = out.strip()
            break
        time.sleep(0.5)
    err = acm.run('cat /tmp/ud-write.err 2>/dev/null || true').strip()
    print(f'device dd rc={rc} err={err!r}', flush=True)
    if rc != '0':
        raise SystemExit('device write failed')


def cmd_verify(acm: Acm, host: str, port: int, expected_size: int, expected_sha: str):
    acm.run(f"(/bin/busybox.static dd if=/dev/mmcblk0p16 bs=1M 2>/dev/null | /bin/busybox.static nc -l -s 0.0.0.0 -p {port}) >/dev/null 2>&1 & echo UD_SEND_STARTED")
    s = connect(host, port)
    s.settimeout(60)
    h = hashlib.sha256()
    total = 0
    last_report = 0
    t0 = time.monotonic()
    while True:
        try:
            d = s.recv(CHUNK)
        except socket.timeout:
            raise SystemExit(f'timeout reading back at {total} bytes')
        if not d:
            break
        h.update(d)
        total += len(d)
        if total - last_report >= (128 << 20):
            print(f'  read {total/1048576:.0f} / {expected_size/1048576:.0f} MiB ({total/(time.monotonic()-t0)/1048576:.1f} MiB/s)', flush=True)
            last_report = total
    s.close()
    sha = h.hexdigest()
    print(f'readback {total}/{expected_size} bytes in {time.monotonic()-t0:.1f}s sha256={sha}', flush=True)
    if total != expected_size or sha != expected_sha:
        raise SystemExit(f'USERDATA_VERIFY_FAILED: want {expected_size} {expected_sha}')
    print('USERDATA_VERIFY_OK', flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('action', choices=['write', 'verify', 'both'])
    ap.add_argument('--acm', default='/dev/ttyACM0')
    ap.add_argument('--host', default=os.environ.get('OCTAVE_DEVICE_HOST'),
                    help='device Wi-Fi IPv4 address (or set OCTAVE_DEVICE_HOST)')
    ap.add_argument('--backup-dir', type=pathlib.Path,
                    default=pathlib.Path(os.environ.get('OCTAVE_BACKUP_DIR', 'backup')),
                    help='directory holding your own octave backup and manifest.json')
    ap.add_argument('--port', type=int, default=8181,
                    help='TCP port for the userdata write (firewall allows 8181)')
    ap.add_argument('--port2', type=int, default=8928,
                    help='TCP port for the userdata readback (firewall allows 8928)')
    a = ap.parse_args()
    if not a.host:
        raise SystemExit('set --host to the device Wi-Fi IPv4 address or export OCTAVE_DEVICE_HOST')
    image, size, sha = load_backup(a.backup_dir)
    acm = Acm(a.acm)
    try:
        if a.action in ('write', 'both'):
            cmd_write(acm, a.host, a.port, image, size, sha)
        if a.action in ('verify', 'both'):
            cmd_verify(acm, a.host, a.port2, size, sha)
    finally:
        acm.close()


if __name__ == '__main__':
    main()
