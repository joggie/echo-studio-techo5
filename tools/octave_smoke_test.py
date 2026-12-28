#!/usr/bin/env python3
"""Read-only post-deploy smoke test for a running Echo Studio over SSH.

Checks the active/booted rootfs slot, slot states and try count, echod and SSH processes, echod hash
(optionally against an expected build), listening service ports, free memory, disk use, recent
fatal/OOM lines, pstore and dmesg panic markers. It writes nothing on the device.
"""
from __future__ import annotations

import argparse
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from octave_ssh import Ssh  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--host", required=True, help="device IPv4 address")
    ap.add_argument("--ssh-key", type=pathlib.Path, default=None)
    ap.add_argument("--ssh-known-hosts", type=pathlib.Path, default=None)
    ap.add_argument("--ssh-port", type=int, default=22)
    ap.add_argument("--expected-echod-sha256", default="",
                    help="fail if /usr/local/bin/echod has another SHA-256")
    ap.add_argument("--min-mem-available-mb", type=int, default=32)
    args = ap.parse_args()

    ssh = Ssh(args.host, key=args.ssh_key, known_hosts=args.ssh_known_hosts, port=args.ssh_port)
    results: list[tuple[bool, str, str]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        results.append((ok, name, detail))

    def one(cmd: str, timeout: int = 20) -> str:
        return ssh.run(cmd, timeout=timeout).strip()

    try:
        slots = one("echo r=$(cat /run/techo5/slot 2>/dev/null); "
                    "echo a=$(cat /data/techo5-store/techo5/active 2>/dev/null); "
                    "echo t=$(cat /data/techo5-store/techo5/tries 2>/dev/null)")
        fields = dict(line.split("=", 1) for line in slots.splitlines() if "=" in line)
        run_slot, active, tries = fields.get("r", ""), fields.get("a", ""), fields.get("t", "")
        check("rootfs slot", run_slot in ("a", "b") and run_slot == active,
              f"booted={run_slot or '?'} active={active or '?'}")
        check("slot try count", tries == "0 healthy", tries or "unreadable")

        status = one("slotctl status 2>&1")
        good = all(f"slot {s}: good" in status for s in ("a", "b"))
        check("both slots good", good,
              " | ".join(line.strip() for line in status.splitlines() if "slot " in line)[:240])

        pids = one("echo e=$(pidof echod 2>/dev/null); echo d=$(pidof dropbear 2>/dev/null)").splitlines()
        pfield = dict(line.split("=", 1) for line in pids if "=" in line)
        check("echod running", bool(pfield.get("e")), f"pid={pfield.get('e', '')}")
        check("SSH running", bool(pfield.get("d")), f"pid={pfield.get('d', '')}")

        sha = one("sha256sum /usr/local/bin/echod 2>/dev/null | awk '{print $1}'")
        if args.expected_echod_sha256:
            check("echod SHA-256", sha == args.expected_echod_sha256, sha or "unreadable")
        else:
            check("echod SHA-256", bool(sha), sha or "unreadable")

        ports = one("netstat -lnt 2>/dev/null | grep -E ':(22|6053|8928)[[:space:]]' || true")
        for port in ("22", "6053", "8928"):
            present = f":{port}" in ports
            check(f"listen {port}/tcp", present, "" if present else "not in netstat")

        mem = one("awk '/MemAvailable/{a=$2} /MemTotal/{t=$2} END{printf \"%d %d\", a, t}' /proc/meminfo")
        try:
            avail_kb, total_kb = (int(x) for x in mem.split())
            avail_mb = avail_kb // 1024
            check("memory available", avail_mb >= args.min_mem_available_mb,
                  f"{avail_mb} MiB of {total_kb // 1024} MiB")
        except ValueError:
            check("memory available", False, f"unreadable: {mem!r}")

        ep = pfield.get("e", "").split()[0] if pfield.get("e") else ""
        if ep:
            rss = one(f"awk '/VmRSS/{{print $2}}' /proc/{ep}/status 2>/dev/null")
            try:
                rss_mb = int(rss) // 1024
                check("echod RSS", rss_mb < 256, f"{rss_mb} MiB")
            except ValueError:
                check("echod RSS", False, "unreadable")
        else:
            check("echod RSS", False, "no pid")

        disk = one("df -P /data | awk 'NR==2{gsub(\"%\",\"\",$5); print $5}'")
        try:
            pct = int(disk)
            check("userdata free", pct < 95, f"{pct}% used")
        except ValueError:
            check("userdata free", False, f"unreadable: {disk!r}")

        log_bad = one("tail -n 800 /data/techo5-linux/echod.log 2>/dev/null | "
                      "grep -E 'fatal error|panic:|out of memory' | tail -n 5 | tr '\\n' '|'")
        check("echod log fatal/OOM", log_bad == "", log_bad[:240])

        pstore = one("ls /sys/fs/pstore 2>/dev/null | tr '\\n' ' '")
        check("pstore empty", pstore == "", pstore)

        dmesg_bad = one("dmesg 2>/dev/null | grep -iE 'kernel panic|BUG:|out of memory|oom-kill' | "
                        "tail -n 5 | tr '\\n' '|'")
        check("dmesg panic/BUG/OOM", dmesg_bad == "", dmesg_bad[:240])
    except Exception as e:
        check("SSH checks", False, f"{type(e).__name__}: {e}")

    failed = [r for r in results if not r[0]]
    for ok, name, detail in results:
        print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f": {detail}" if detail else ""))
    print(f"{len(results) - len(failed)}/{len(results)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
