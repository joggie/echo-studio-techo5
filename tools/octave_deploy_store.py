#!/usr/bin/env python3
"""Deploy the persistent techo5 rootfs store into userdata from the tethered
Echo Studio (octave) rescue environment, then verify every file on device.

The device must be sitting in the rescue ramdisk (no store yet, or rescue
marker set) with either its USB ACM console at /dev/ttyACM0 or keys-only SSH
on port 22, and Wi-Fi associated so the host can reach it at --host (or
OCTAVE_DEVICE_HOST). With --transport ssh, --enter-rescue first runs
``slotctl rescue`` over SSH and cycles the smart plug (ECHO_PLUG_HOST), so the
USB console is not needed. It uploads:

  * techo5-octave-rootfs.tar.gz   -> /data/techo5-rootfs.tar.gz
  * rootfs-sha256sum.txt          -> /data/rootfs-sha256sum.txt

then unpacks slot a, verifies every file hash with busybox sha256sum -c,
creates the store markers, adopts the rescue's Wi-Fi/FPGA firmware into the
store, copies wake-word models to persistent state, syncs and unmounts /data.

Example:

  python3 "$REPO/tools/octave_deploy_store.py" \\
      --rootfs-tar "$BUILD/techo5-octave-rootfs.tar.gz" \\
      --checksums "$BUILD/rootfs-sha256sum.txt" \\
      --host "$DEVICE_IP"
"""
from __future__ import annotations

import argparse
import hashlib
import os
import pathlib
import socket
import subprocess
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from octave_restore_userdata import Acm  # noqa: E402  (same directory)
from octave_ssh import Ssh  # noqa: E402  (same directory)


def upload(acm: Acm, local: pathlib.Path, remote: str, host: str, port: int) -> str:
    data_sha = hashlib.sha256()
    with local.open("rb") as f:
        while True:
            b = f.read(4 << 20)
            if not b:
                break
            data_sha.update(b)
    want = data_sha.hexdigest()
    size = local.stat().st_size
    acm.run(f"rm -f /tmp/up.rc /tmp/up.err; "
            f"(/bin/busybox.static nc -l -s 0.0.0.0 -p {port} < /dev/null | "
            f"/bin/busybox.static dd of={remote} bs=1M 2>/tmp/up.err; "
            f"sync; echo $? >/tmp/up.rc) >/dev/null 2>&1 & echo UP_STARTED", timeout=15)
    deadline = time.monotonic() + 10
    s = None
    while time.monotonic() < deadline:
        try:
            s = socket.create_connection((host, port), timeout=5)
            break
        except OSError:
            time.sleep(0.1)
    if s is None:
        raise SystemExit(f"upload connect failed to {host}:{port}")
    s.settimeout(60)
    sent = 0
    h = hashlib.sha256()
    t0 = time.monotonic()
    with local.open("rb") as f:
        while True:
            b = f.read(1 << 20)
            if not b:
                break
            h.update(b)
            sent += len(b)
            s.sendall(b)
    s.shutdown(socket.SHUT_WR)
    s.close()
    if sent != size or h.hexdigest() != want:
        raise SystemExit(f"{local}: local stream size/hash mismatch")
    deadline = time.monotonic() + 90
    rc = None
    while time.monotonic() < deadline:
        out = acm.run("cat /tmp/up.rc 2>/dev/null || true")
        if out.strip().isdigit():
            rc = out.strip()
            break
        time.sleep(0.2)
    err = acm.run("cat /tmp/up.err 2>/dev/null || true").strip()
    print(f"uploaded {local.name}: {sent} B in {time.monotonic() - t0:.1f}s "
          f"sha256={want} device_rc={rc} err={err!r}", flush=True)
    if rc != "0":
        raise SystemExit(f"upload failed for {local.name}: rc={rc} err={err!r}")
    dev = acm.run(f"/bin/busybox.static sha256sum {remote}").strip()
    if want not in dev:
        raise SystemExit(f"device hash mismatch for {remote}: {dev!r}")
    return want


def enter_rescue(args) -> None:
    ssh = Ssh(args.host, user=args.ssh_user, port=args.ssh_port,
              key=args.ssh_key, known_hosts=args.ssh_known_hosts)
    print(ssh.run("slotctl rescue; sync; echo RESCUE_MARKED", timeout=20).strip(), flush=True)
    env = os.environ.copy()
    if not env.get("ECHO_PLUG_HOST"):
        raise SystemExit("--enter-rescue needs ECHO_PLUG_HOST for tools/plug.py")
    subprocess.run([sys.executable, str(HERE / "plug.py"), "cycle", "--seconds", "10"],
                   check=True, env=env)
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        try:
            out = ssh.run("test -f /etc/techo5-release && echo NORMAL || echo RESCUE", timeout=8)
        except TimeoutError:
            out = ""
        if out.strip().splitlines()[-1:] == ["RESCUE"]:
            print("rescue SSH up", flush=True)
            return
        time.sleep(2)
    raise SystemExit("timed out waiting for rescue SSH after power cycle")


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--rootfs-tar", required=True, type=pathlib.Path)
    ap.add_argument("--checksums", type=pathlib.Path, default=None,
                    help="rootfs-sha256sum.txt (default: next to --rootfs-tar)")
    ap.add_argument("--host", default=os.environ.get("OCTAVE_DEVICE_HOST"),
                    help="device Wi-Fi IPv4 address in rescue (or OCTAVE_DEVICE_HOST)")
    ap.add_argument("--transport", choices=("acm", "ssh"), default="acm",
                    help="command channel to the rescue shell (default: acm)")
    ap.add_argument("--acm", default="/dev/ttyACM0")
    ap.add_argument("--ssh-key", type=pathlib.Path, default=None,
                    help="private key for --transport ssh (default: ssh client default)")
    ap.add_argument("--ssh-known-hosts", type=pathlib.Path, default=None,
                    help="known_hosts file for --transport ssh")
    ap.add_argument("--ssh-user", default="root")
    ap.add_argument("--ssh-port", type=int, default=22)
    ap.add_argument("--enter-rescue", action="store_true",
                    help="with --transport ssh, run slotctl rescue and power-cycle the Echo "
                         "through the smart plug before deploying")
    ap.add_argument("--port", type=int, default=8181,
                    help="TCP port for the rootfs upload (firewall allows 8181)")
    ap.add_argument("--port2", type=int, default=8928,
                    help="TCP port for the checksum upload (firewall allows 8928)")
    ap.add_argument("--slot", default="a", choices=["a", "b"])
    args = ap.parse_args()
    if not args.host:
        raise SystemExit("set --host to the device Wi-Fi IPv4 address or export OCTAVE_DEVICE_HOST")
    rootfs_tar = args.rootfs_tar.resolve()
    checksums = (args.checksums.resolve() if args.checksums
                 else rootfs_tar.parent / "rootfs-sha256sum.txt")
    if not rootfs_tar.is_file():
        raise SystemExit(f"missing {rootfs_tar}")
    if not checksums.is_file():
        raise SystemExit(f"missing {checksums}")

    if args.enter_rescue:
        if args.transport != "ssh":
            raise SystemExit("--enter-rescue requires --transport ssh")
        if not args.ssh_key:
            print("note: using the default ssh key for --transport ssh", file=sys.stderr)
        enter_rescue(args)
    if args.transport == "ssh":
        acm = Ssh(args.host, user=args.ssh_user, port=args.ssh_port,
                  key=args.ssh_key, known_hosts=args.ssh_known_hosts)
    else:
        acm = Acm(args.acm)
    try:
        print(acm.run("grep ' /data ' /proc/mounts; echo ---; "
                      "cat /proc/cmdline | tr ' ' '\\n' | grep -E 'techo5|initrd' || true; "
                      "echo ---; /bin/busybox.static ls /lib/modules/techo5 /lib/firmware",
                      timeout=15).strip(), flush=True)
        upload(acm, rootfs_tar, "/data/techo5-rootfs.tar.gz", args.host, args.port)
        upload(acm, checksums, "/data/rootfs-sha256sum.txt", args.host, args.port2)
        slot = args.slot
        S = "/data/techo5-store/techo5"
        out = acm.run(
            "BB=/bin/busybox.static; "
            f"$BB mkdir -p {S}/slots/{slot} {S}/modules {S}/firmware "
            "/data/techo5-linux /data/misc/echolocal/models; "
            f"$BB rm -rf {S}/slots/{slot}; $BB mkdir -p {S}/slots/{slot}; "
            f"$BB tar -xzf /data/techo5-rootfs.tar.gz -C {S}/slots/{slot}; "
            "echo TAR_RC=$?; "
            f"(cd {S}/slots/{slot} && $BB sha256sum -c /data/rootfs-sha256sum.txt "
            ">/tmp/verify.log 2>&1); echo HASH_RC=$?; "
            "echo OK=$($BB grep -c ': OK$' /tmp/verify.log) "
            "BAD=$($BB grep -vc ': OK$' /tmp/verify.log); "
            "$BB rm -f /data/techo5-rootfs.tar.gz /data/rootfs-sha256sum.txt; "
            "$BB sync", timeout=120)
        print(out.strip(), flush=True)
        if "TAR_RC=0" not in out or "HASH_RC=0" not in out:
            raise SystemExit("rootfs unpack or hash verification failed")

        out = acm.run(
            f"S={S}; BB=/bin/busybox.static; "
            ": > $S/.techo5-store; "
            f"echo good > $S/slots/{slot}.state; echo {slot} > $S/active; "
            'echo "0 install" > $S/tries; rm -f $S/rescue; '
            "$BB cp /lib/modules/techo5/wlan_mt76x8_sdio_prealloc.ko "
            "/lib/modules/techo5/wlan_mt76x8_sdio.ko $S/modules/; "
            "$BB cp /lib/firmware/* $S/firmware/; "
            "$BB cp $S/slots/"
            f"{slot}/usr/share/techo5/models/* /data/misc/echolocal/models/; "
            "for d in /data/techo5-store /data/techo5-store/techo5 "
            "$S/slots $S/slots/a $S/slots/b $S/modules $S/firmware "
            "/data/techo5-linux /data/misc/echolocal /data/misc/echolocal/models; do "
            "[ -d \"$d\" ] && $BB chmod 700 \"$d\"; done; "
            "for f in $S/.techo5-store $S/slots/a.state $S/slots/b.state "
            "$S/active $S/tries; do [ -f \"$f\" ] && $BB chmod 600 \"$f\"; done; "
            "$BB sync; "
            "echo MARKERS; cat $S/active $S/slots/"
            f"{slot}.state; cat $S/tries; "
            "echo MODULES=$($BB ls $S/modules | $BB wc -l) "
            "FW=$($BB ls $S/firmware | $BB wc -l) "
            "MODELS=$($BB ls /data/misc/echolocal/models | $BB wc -l); "
            "$BB umount /data; echo UMOUNT_RC=$?; $BB sync; "
            "grep -q ' /data ' /proc/mounts && echo STILL_MOUNTED || echo UNMOUNTED",
            timeout=45)
        print(out.strip(), flush=True)
        if "UNMOUNTED" not in out:
            raise SystemExit("userdata (/data) did not unmount cleanly")
        print("STORE_DEPLOY_OK", flush=True)
        print("Now power-cycle the Echo (smart plug or power button) to boot slot "
              f"{slot}.", flush=True)
    finally:
        acm.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
