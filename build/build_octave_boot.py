#!/usr/bin/env python3
"""Build the tethered Echo Studio (octave) techo5 artifacts from YOUR OWN
inputs and backups. This script ships no Amazon or third-party binaries:

  * boot-octave-techo5.img      stock ARM64 kernel code and Android boot
                                header from your own boot_b.img, appended
                                Octave DTBs with the vbusdetect_gpio property
                                disabled, and techo5 rescue/switch_root ramdisk
                                (<= 16 MiB; the compressed kernel Image is
                                never modified)
  * techo5-octave-rootfs.tar.gz persistent rootfs slot (Alpine armv7/musl +
                                techo5-dot base + octave overlay + your echod)
  * rootfs-manifest.tsv         path/size/sha256 of every rootfs file
  * rootfs-sha256sum.txt        busybox `sha256sum -c` list for on-device check
  * rescue-initramfs.cpio.gz    exact ramdisk embedded in the boot image

Inputs (all supplied by the user; see README.md and docs/00-handbook):
  --backup-dir   your verified full octave backup (boot_b.img, manifest.json)
  --hw-dir       output of extract/extract_hardware_from_backup.py
                 (i2s_to_spi_v209.bin, modules/*.ko, firmware/*)
  --echod        armv7 echod built from patched techo5/echod
                 (GOOS=linux GOARCH=arm GOARM=7 CGO_ENABLED=0 go build
                  -tags "dot octave" ...)
  --techo5-dot   checkout of https://github.com/HuskerMinion/techo5-dot
  --techo5       checkout of https://github.com/HuskerMinion/techo5 (NOTICE);
                 default: sibling directory of --techo5-dot
  --inputs       techo5-dot inputs/ filled by techo5/tools/fetch-inputs.py;
                 default: <techo5-dot>/inputs

Optional Amazon wake-word engine helpers (not shipped here; extract from a
techo5-dot release rootfs or build with techo5/tools/vendorwake/build.sh):
  --pryon-stream    armv7 bionic pryon_stream helper
  --vendorwake-exec armv7 static vendorwake-exec launcher
  --vendorwake-wasm gzipped setup-page reader (optional)
  --wasm-exec       Go wasm_exec.js for the reader (optional)
"""
from __future__ import annotations

import argparse
import glob
import hashlib
import os
import pathlib
import re
import shutil
import stat
import struct
import subprocess
import sys
import tarfile
import time
import zlib

HERE = pathlib.Path(__file__).resolve().parent
WIFI_MODULES = ["wlan_mt76x8_sdio_prealloc.ko", "wlan_mt76x8_sdio.ko"]
WIFI_FIRMWARE = [
    "WIFI_RAM_CODE_MT7668.bin",
    "WIFI_RAM_CODE2_SDIO_MT7668.bin",
    "mt7668_patch_e2_hdr.bin",
    "EEPROM_MT7668.bin",
    "TxPwrLimit_MT76x8.dat",
    "wifi.cfg",
]
# D-Bus, Avahi and their small dependencies, for Spotify Connect and later AirPlay. These are
# unpacked into the rootfs slot only; the rescue initramfs does not need them.
ROOTFS_APKS = [
    "avahi-0.9_rc4-r0.apk",
    "avahi-libs-0.9_rc4-r0.apk",
    "dbus-1.16.6-r0.apk",
    "libdaemon-0.14-r6.apk",
    "libevent-2.1.13-r0.apk",
    "libcap2-2.78-r0.apk",
    "libexpat-2.11.0-r0.apk",
    "libintl-1.0-r0.apk",
    "libgcc-15.2.0-r5.apk",
    # AirPlay (classic) and the libraries the AirPlay 2 build links against.
    "shairport-sync-5.5.1-r0.apk",
    "libconfig-1.8.2-r0.apk",
    "popt-1.19-r4.apk",
    "soxr-0.1.3-r7.apk",
    "libgomp-15.2.0-r5.apk",
    "libplist-2.7.0-r1.apk",
    "libsodium-1.0.22-r0.apk",
    "libgcrypt-1.12.2-r0.apk",
    "libgpg-error-1.61-r0.apk",
    "libuuid-2.42.3-r1.apk",
    "alsa-lib-1.2.15.3-r0.apk",
    "glib-2.88.4-r0.apk",
    "libffi-3.8.3-r0.apk",
    "libmount-2.42.3-r1.apk",
    "libblkid-2.42.3-r1.apk",
    "libeconf-0.8.3-r0.apk",
    "pcre2-10.49-r0.apk",
]
BOOT_IMAGE_NAME = "boot-octave-techo5.img"
ROOTFS_TAR_NAME = "techo5-octave-rootfs.tar.gz"
VBUS_DETECT_PROP = b"vbusdetect_gpio\0"
VBUS_DETECT_OFF = b"vbusdetect_gpix\0"


def align4(n: int) -> int:
    return (n + 3) & ~3


def cpio_entry(out, ino: int, name: str, mode: int, data: bytes = b"",
               rdev: tuple[int, int] = (0, 0)) -> None:
    nb = name.encode() + b"\0"
    hdr = b"070701" + b"".join(b"%08x" % x for x in (
        ino, mode, 0, 0, 2 if stat.S_ISDIR(mode) else 1, 0, len(data),
        0, 0, rdev[0], rdev[1], len(nb), 0,
    ))
    out.write(hdr)
    out.write(nb)
    out.write(b"\0" * (align4(110 + len(nb)) - (110 + len(nb))))
    out.write(data)
    out.write(b"\0" * (align4(len(data)) - len(data)))


def emit_path(out, state, path: pathlib.Path, rel: str) -> None:
    st = path.lstat()
    ino = state["ino"]
    state["ino"] += 1
    if stat.S_ISLNK(st.st_mode):
        cpio_entry(out, ino, rel, 0o120777, os.readlink(path).encode())
        return
    if stat.S_ISDIR(st.st_mode):
        cpio_entry(out, ino, rel, 0o040000 | stat.S_IMODE(st.st_mode))
        if rel == "dev":
            for name, major, minor, perm in [
                ("console", 5, 1, 0o600), ("null", 1, 3, 0o666),
                ("kmsg", 1, 11, 0o600), ("watchdog", 10, 130, 0o600),
            ]:
                cpio_entry(out, state["ino"], f"dev/{name}",
                           0o020000 | perm, rdev=(major, minor))
                state["ino"] += 1
        for child in sorted(path.iterdir(), key=lambda p: p.name):
            if rel == "dev" and child.name in ("console", "null", "kmsg", "watchdog"):
                continue
            emit_path(out, state, child, f"{rel}/{child.name}")
        return
    if stat.S_ISREG(st.st_mode):
        cpio_entry(out, ino, rel, 0o100000 | stat.S_IMODE(st.st_mode), path.read_bytes())
        return
    print(f"skip special {rel} mode {oct(st.st_mode)}")


def extract_tar(path: pathlib.Path, dest: pathlib.Path, extra=()) -> None:
    subprocess.run(
        ["tar", "--warning=no-unknown-keyword", "-xzf", str(path), "-C", str(dest), *extra],
        check=True)


def copy_tree(src: pathlib.Path, dest: pathlib.Path) -> None:
    for dirpath, dirnames, filenames in os.walk(src):
        rel = pathlib.Path(dirpath).relative_to(src)
        ddir = dest / rel
        if ddir.is_symlink():
            ddir.unlink()
        ddir.mkdir(parents=True, exist_ok=True)
        for name in list(dirnames):
            sp = pathlib.Path(dirpath) / name
            dp = ddir / name
            if sp.is_symlink():
                if dp.exists() or dp.is_symlink():
                    if dp.is_dir() and not dp.is_symlink():
                        shutil.rmtree(dp)
                    else:
                        dp.unlink()
                os.symlink(os.readlink(sp), dp)
                dirnames.remove(name)
            elif dp.is_symlink():
                dp.unlink()
        for name in filenames:
            sp = pathlib.Path(dirpath) / name
            dp = ddir / name
            if dp.is_symlink() or dp.exists():
                if dp.is_dir() and not dp.is_symlink():
                    shutil.rmtree(dp)
                else:
                    dp.unlink()
            if sp.is_symlink():
                os.symlink(os.readlink(sp), dp)
            else:
                shutil.copy2(sp, dp)


def chmod_scripts(root: pathlib.Path) -> None:
    for path in root.rglob("*"):
        if path.is_symlink() or not path.is_file():
            continue
        rel = path.relative_to(root)
        parts = rel.parts
        try:
            head = path.open("rb").read(2)
        except OSError:
            head = b""
        if head == b"#!" or (parts and parts[0] in ("bin", "sbin", "usr") and "local" in parts) \
                or rel.as_posix() in ("sbin/init", "lib/techo5-fsck.sh", "init"):
            path.chmod(0o755)
        elif rel.parent.as_posix() == "etc/techo5" and path.suffix == ".sh":
            path.chmod(0o755)


def require_file(path: pathlib.Path, what: str) -> pathlib.Path:
    if not path.is_file():
        sys.exit(f"missing {what}: {path}")
    if path.stat().st_size == 0:
        sys.exit(f"empty {what}: {path}")
    return path


class Build:
    def __init__(self, args):
        self.a = args
        self.dot = args.techo5_dot.resolve()
        self.techo5 = args.techo5.resolve() if args.techo5 else self.dot.parent / "techo5"
        self.inputs = args.inputs.resolve() if args.inputs else self.dot / "inputs"
        self.backup = args.backup_dir.resolve()
        self.hw = args.hw_dir.resolve()
        self.overlay = (args.overlay or (HERE / "rootfs")).resolve()
        self.rescue_init = (args.rescue_init or (HERE / "rescue-init.sh")).resolve()
        self.out = args.out.resolve()
        self.work = args.work.resolve()
        self.common = self.work / "common"
        self.rootfs = self.work / "rootfs-tree"
        self.rescue = self.work / "rescue-tree"
        self.alpine = self._find_alpine()
        self.base_overlay = self.dot / "tools/linux/rootfs"
        self.notice = self.techo5 / "NOTICE"
        self.librespot = (args.librespot.resolve() if args.librespot
                          else self.techo5 / "bin/techo5-librespot-arm")
        self.shairport = (args.shairport.resolve() if args.shairport
                          else self.techo5 / "bin/techo5-shairport-sync-arm")
        self.nqptp = (args.nqptp.resolve() if args.nqptp
                      else self.techo5 / "bin/techo5-nqptp-arm")
        self.btbridge = (args.btbridge.resolve() if args.btbridge
                         else self.dot / "bin/btbridge")
        self.bt_modules = args.bt_modules.resolve() if args.bt_modules else None
        self.pryon_stream = (args.pryon_stream.resolve() if args.pryon_stream
                             else self.techo5 / "bin/pryon_stream-arm")
        self.vendorwake_exec = (args.vendorwake_exec.resolve() if args.vendorwake_exec
                                else self.techo5 / "bin/vendorwake-exec-arm")
        self.vendorwake_wasm = (args.vendorwake_wasm.resolve() if args.vendorwake_wasm
                                else self.techo5 / "bin/vendorwake.wasm.gz")
        self.wasm_exec = (args.wasm_exec.resolve() if args.wasm_exec
                          else self.techo5 / "bin/wasm_exec.js")

    def _find_alpine(self) -> pathlib.Path:
        found = sorted(glob.glob(str(self.inputs / "alpine-minirootfs-*-armv7.tar.gz")))
        if not found:
            sys.exit(f"no Alpine armv7 minirootfs in {self.inputs}; run "
                     "techo5/tools/fetch-inputs.py --device dot --dot . --out inputs")
        if len(found) > 1:
            sys.exit(f"more than one Alpine minirootfs in {self.inputs}: keep one: {found}")
        return pathlib.Path(found[0])

    def validate_inputs(self) -> None:
        require_file(self.rescue_init, "rescue init script")
        require_file(self.overlay / "etc/techo5/boot.sh", "rootfs boot script")
        require_file(self.notice, "techo5 NOTICE (clone HuskerMinion/techo5 or pass --techo5)")
        if not (self.dot / "tools/linux/rootfs").is_dir():
            sys.exit(f"not a techo5-dot checkout: {self.dot}")
        require_file(self.dot / "tools/linux/packages-rescue.txt", "packages-rescue.txt")
        require_file(self.dot / "tools/linux/rootfs-cannoli/usr/local/sbin/techo5-wlan-mac",
                     "techo5-wlan-mac")
        require_file(self.backup / "manifest.json", "backup manifest.json")
        stock_boot = self.stock_boot()
        require_file(stock_boot, "stock boot image from your backup")
        require_file(self.a.echod, "armv7 echod binary")
        elf = self.a.echod.read_bytes()[:20]
        if len(elf) < 20 or elf[:4] != b"\x7fELF" or elf[5] != 1 or \
                struct.unpack_from("<H", elf, 18)[0] != 40:
            sys.exit(f"{self.a.echod}: not a 32-bit little-endian ARM ELF")
        wpa = self.wpa_supplicant()
        require_file(wpa, "wpa_supplicant")
        for name in WIFI_MODULES:
            require_file(self.hw / "modules" / name, "Wi-Fi module from extract_hardware")
        for name in WIFI_FIRMWARE:
            require_file(self.hw / "firmware" / name, "Wi-Fi firmware from extract_hardware")
        require_file(self.hw / "i2s_to_spi_v209.bin", "FPGA bitstream from extract_hardware")
        has_pryon, has_exec = self.pryon_stream.is_file(), self.vendorwake_exec.is_file()
        if has_pryon != has_exec:
            sys.exit("vendor wake needs both --pryon-stream and --vendorwake-exec "
                     f"(got pryon_stream={has_pryon}, vendorwake-exec={has_exec})")
        if has_pryon:
            for path, what in ((self.pryon_stream, "pryon_stream"),
                               (self.vendorwake_exec, "vendorwake-exec")):
                require_file(path, what)
                elf = path.read_bytes()[:20]
                if len(elf) < 20 or elf[:4] != b"\x7fELF" or elf[4] != 1 or elf[5] != 1 or \
                        struct.unpack_from("<H", elf, 18)[0] != 40:
                    sys.exit(f"{path}: {what} is not a 32-bit little-endian ARM ELF")
        wasm_pair = self.vendorwake_wasm.is_file() and self.wasm_exec.is_file()
        if self.a.vendorwake_wasm is not None or self.a.wasm_exec is not None:
            if not wasm_pair:
                sys.exit("pass both --vendorwake-wasm and --wasm-exec for the setup page reader")
        models = [m for m in glob.glob(str(self.inputs / "models" / "*.tflite"))
                  if pathlib.Path(m).name != "terminator.tflite"]
        if not models:
            sys.exit(f"no wake-word models in {self.inputs / 'models'}; run fetch-inputs.py")

    def stock_boot(self) -> pathlib.Path:
        return self.a.stock_boot.resolve() if self.a.stock_boot else self.backup / "boot_b.img"

    def wpa_supplicant(self) -> pathlib.Path:
        return (self.a.wpa_supplicant.resolve() if self.a.wpa_supplicant
                else self.dot / "build/wpa_supplicant/wpa_supplicant")

    def rescue_apks(self) -> list[pathlib.Path]:
        names = []
        for line in (self.dot / "tools/linux/packages-rescue.txt").read_text().splitlines():
            line = line.strip()
            if line.endswith(".apk") and not line.startswith("#"):
                names.append(line)
        tz = []
        for d in ("apks-dot", "apks-rootfs-dot"):
            tz = sorted(glob.glob(str(self.inputs / d / "tzdata-*.apk")))
            if tz:
                break
        if not tz:
            sys.exit(f"missing tzdata APK in {self.inputs}/apks-{{dot,rootfs-dot}} "
                     "(run techo5 fetch-inputs.py)")
        names.append(pathlib.Path(tz[0]).name)
        out = []
        for name in names:
            p = self.inputs / "apks-dot" / name
            if not p.exists():
                p = self.inputs / "apks-rootfs-dot" / name
            if not p.exists():
                # Alpine keeps only the newest build; if upstream's pin names an
                # older revision, accept the single fetched revision of the same package.
                base = re.sub(r"-[^-]+-r\d+$", "", name[:-4])
                cands = []
                for d in ("apks-dot", "apks-rootfs-dot"):
                    cands += sorted(glob.glob(str(self.inputs / d / f"{base}-*.apk")))
                if len(cands) == 1:
                    p = pathlib.Path(cands[0])
                    print(f"note: {name} not fetched; using {p.name} for the same package")
                else:
                    sys.exit(f"missing APK {name} in techo5-dot inputs "
                             f"(fetched candidates: {[pathlib.Path(c).name for c in cands]})")
            out.append(p)
        return out

    def rootfs_apk_names(self) -> list[str]:
        names = list(ROOTFS_APKS)
        bt_list = self.dot / "tools/linux/packages-bt.txt"
        if bt_list.is_file():
            for line in bt_list.read_text().splitlines():
                line = line.strip()
                if line.endswith(".apk") and not line.startswith("#") and line not in names:
                    names.append(line)
        return names

    def rootfs_apks(self) -> list[pathlib.Path]:
        out = []
        for name in self.rootfs_apk_names():
            found = None
            for d in ("apks-rootfs-dot", "apks-bt-dot", "apks-dot"):
                p = self.inputs / d / name
                if p.exists():
                    found = p
                    break
            if found is None:
                base = re.sub(r"-[^-]+-r\d+$", "", name[:-4])
                cands = []
                for d in ("apks-rootfs-dot", "apks-bt-dot", "apks-dot"):
                    cands += sorted(glob.glob(str(self.inputs / d / f"{base}-*.apk")))
                if len(cands) == 1:
                    found = pathlib.Path(cands[0])
                    print(f"note: {name} not fetched; using {found.name} for the same package")
                else:
                    sys.exit(f"missing APK {name} in techo5-dot inputs "
                             f"(fetched candidates: {[pathlib.Path(c).name for c in cands]})")
            out.append(found)
        return out

    def build_common(self) -> None:
        if self.common.exists():
            shutil.rmtree(self.common)
        self.common.mkdir(parents=True)
        extract_tar(self.alpine, self.common, ("--no-same-owner",))
        for apk in self.rescue_apks():
            extract_tar(apk, self.common, ("--no-same-owner", "--exclude=.PKGINFO",
                                           "--exclude=.SIGN.*", "--exclude=.post-install",
                                           "--exclude=.pre-install"))
        copy_tree(self.base_overlay, self.common)
        wpa = self.common / "sbin/wpa_supplicant"
        shutil.copy2(self.wpa_supplicant(), wpa)
        wpa.chmod(0o755)
        wlan_mac = self.common / "usr/local/sbin/techo5-wlan-mac"
        shutil.copy2(self.dot / "tools/linux/rootfs-cannoli/usr/local/sbin/techo5-wlan-mac", wlan_mac)
        wlan_mac.chmod(0o755)
        bb = self.common / "bin/busybox.static"
        if bb.exists() or bb.is_symlink():
            bb.unlink()
        os.symlink("busybox", bb)
        lic = self.common / "usr/share/licenses/techo5"
        lic.mkdir(parents=True, exist_ok=True)
        shutil.copy2(self.notice, lic / "NOTICE")
        for d in ("dev", "dev/pts", "dev/shm", "proc", "sys", "run", "tmp", "data", "store", "mnt"):
            (self.common / d).mkdir(parents=True, exist_ok=True)
        for a, b in [("etc/localtime", "/data/misc/echolocal/localtime"),
                     ("etc/timezone", "/data/misc/echolocal/timezone")]:
            p = self.common / a
            if p.exists() or p.is_symlink():
                if p.is_dir() and not p.is_symlink():
                    shutil.rmtree(p)
                else:
                    p.unlink()
            os.symlink(b, p)
        if not (self.common / "sbin/mdev").exists() and not (self.common / "sbin/mdev").is_symlink():
            os.symlink("/bin/busybox.static", self.common / "sbin/mdev")
        p = self.common / "etc/wpa_supplicant.conf"
        if p.exists() or p.is_symlink():
            p.unlink()
        chmod_scripts(self.common)

    def build_rootfs(self) -> None:
        if self.rootfs.exists():
            shutil.rmtree(self.rootfs)
        shutil.copytree(self.common, self.rootfs, symlinks=True)
        for apk in self.rootfs_apks():
            extract_tar(apk, self.rootfs, ("--no-same-owner", "--exclude=.PKGINFO",
                                           "--exclude=.SIGN.*", "--exclude=.post-install",
                                           "--exclude=.pre-install"))
        for rel in ("etc/avahi/services/ssh.service", "etc/avahi/services/sftp-ssh.service"):
            p = self.rootfs / rel
            if p.exists() or p.is_symlink():
                p.unlink()
        # The Avahi APK carries var/run/ as a directory and overwrites Alpine's var/run -> ../run
        # symlink. librespot and libdbus look for sockets under /run (the daemon's paths), so restore
        # the symlink; otherwise they fail with "No such file or directory".
        vr = self.rootfs / "var/run"
        if vr.is_symlink() or vr.is_file():
            vr.unlink()
        elif vr.is_dir():
            shutil.rmtree(vr)
        os.symlink("../run", vr)
        copy_tree(self.overlay, self.rootfs)
        if self.pryon_stream.is_file() and self.vendorwake_exec.is_file():
            vwdir = self.rootfs / "usr/local/lib/techo5"
            vwdir.mkdir(parents=True, exist_ok=True)
            for src, name, mode in (
                (self.pryon_stream, "pryon_stream", 0o755),
                (self.vendorwake_exec, "vendorwake-exec", 0o755),
            ):
                dst = vwdir / name
                if dst.exists() or dst.is_symlink():
                    dst.unlink()
                shutil.copy2(src, dst)
                dst.chmod(mode)
            if self.vendorwake_wasm.is_file() and self.wasm_exec.is_file():
                for src, name in ((self.vendorwake_wasm, "vendorwake.wasm.gz"),
                                  (self.wasm_exec, "wasm_exec.js")):
                    dst = vwdir / name
                    if dst.exists() or dst.is_symlink():
                        dst.unlink()
                    shutil.copy2(src, dst)
                    dst.chmod(0o644)
            print(f"vendor wake: {self.pryon_stream} -> /usr/local/lib/techo5/pryon_stream, "
                  f"{self.vendorwake_exec} -> /usr/local/lib/techo5/vendorwake-exec")
        else:
            print("no vendor wake helpers (--pryon-stream and --vendorwake-exec): "
                  "Alexa (Amazon's engine) will not be offered")
        eb = self.rootfs / "usr/local/bin/echod"
        if eb.exists() or eb.is_symlink():
            eb.unlink()
        shutil.copy2(self.a.echod, eb)
        eb.chmod(0o755)
        librespot = self.rootfs / "usr/local/bin/techo5-librespot"
        if librespot.exists() or librespot.is_symlink():
            librespot.unlink()
        if self.librespot.is_file():
            shutil.copy2(self.librespot, librespot)
            librespot.chmod(0o755)
            print(f"librespot: {self.librespot} -> /usr/local/bin/techo5-librespot")
        else:
            print(f"no librespot at {self.librespot}: the image will not offer Spotify Connect "
                  "(build techo5/tools/linux/build-librespot.sh or pass --librespot)")
        if self.shairport.is_file() and self.nqptp.is_file():
            for src, name in ((self.shairport, "techo5-shairport-sync"), (self.nqptp, "techo5-nqptp")):
                dst = self.rootfs / "usr/local/bin" / name
                if dst.exists() or dst.is_symlink():
                    dst.unlink()
                shutil.copy2(src, dst)
                dst.chmod(0o755)
            print(f"AirPlay 2: {self.shairport} -> /usr/local/bin/techo5-shairport-sync, "
                  f"{self.nqptp} -> /usr/local/bin/techo5-nqptp")
        else:
            print(f"no AirPlay 2 binaries at {self.shairport} and {self.nqptp}: AirPlay stays classic "
                  "(build techo5/tools/linux/build-shairport-sync.sh or pass --shairport and --nqptp)")
        btbridge = self.rootfs / "usr/local/bin/btbridge"
        if btbridge.exists() or btbridge.is_symlink():
            btbridge.unlink()
        if self.btbridge.is_file():
            shutil.copy2(self.btbridge, btbridge)
            btbridge.chmod(0o755)
            print(f"btbridge: {self.btbridge} -> /usr/local/bin/btbridge")
        else:
            print(f"no btbridge at {self.btbridge}: Bluetooth will not start "
                  "(build techo5/cmd/btbridge or pass --btbridge)")
        btdir = self.rootfs / "usr/lib/techo5/modules"
        btmods = [] if self.bt_modules is None else [self.bt_modules / (m + ".ko")
                                                    for m in ("cmac", "bluetooth", "hci_vhci")]
        if btmods and all(m.is_file() for m in btmods):
            btdir.mkdir(parents=True, exist_ok=True)
            for m in btmods:
                dst = btdir / m.name
                if dst.exists() or dst.is_symlink():
                    dst.unlink()
                shutil.copy2(m, dst)
                dst.chmod(0o644)
            print(f"Bluetooth modules: {self.bt_modules} -> /usr/lib/techo5/modules")
        else:
            print("no Bluetooth modules (--bt-modules with cmac.ko, bluetooth.ko, hci_vhci.ko): "
                  "Bluetooth will not start")
        models = self.rootfs / "usr/share/techo5/models"
        models.mkdir(parents=True, exist_ok=True)
        for m in sorted((self.inputs / "models").glob("*")):
            if m.name in ("terminator.json", "terminator.tflite") or not m.is_file():
                continue
            shutil.copy2(m, models / m.name)
        (self.rootfs / "etc/techo5-release").write_text(
            "techo5-octave v0.1.0-octave (Echo Studio octave port; stock 4.4.22+ kernel, "
            "armv7 userland, store on userdata)\n")
        ep = self.rootfs / "sbin/eapol_test"
        if ep.exists() or ep.is_symlink():
            ep.unlink()
        chmod_scripts(self.rootfs)
        (self.rootfs / "etc/techo5/boot.sh").chmod(0o755)

        tar_path = self.out / ROOTFS_TAR_NAME
        manifest_path = self.out / "rootfs-manifest.tsv"
        sum_path = self.out / "rootfs-sha256sum.txt"
        entries = []
        for dirpath, dirnames, filenames in os.walk(self.rootfs):
            dirnames.sort()
            filenames.sort()
            rel_dir = pathlib.Path(dirpath).relative_to(self.rootfs)
            for d in dirnames:
                p = pathlib.Path(dirpath) / d
                entries.append((p, (rel_dir / d).as_posix()))
            for f in filenames:
                p = pathlib.Path(dirpath) / f
                entries.append((p, (rel_dir / f).as_posix()))
        entries.sort(key=lambda x: x[1])
        manifest_lines = []
        sum_lines = []
        for p, rel in entries:
            st = p.lstat()
            if stat.S_ISREG(st.st_mode):
                h = hashlib.sha256()
                with p.open("rb") as f:
                    while True:
                        b = f.read(4 << 20)
                        if not b:
                            break
                        h.update(b)
                digest = h.hexdigest()
                manifest_lines.append(f"{rel}\t{st.st_size}\t{digest}\n")
                sum_lines.append(f"{digest}  ./{rel}\n")
        manifest_path.write_text("".join(manifest_lines))
        sum_path.write_text("".join(sum_lines))

        with tarfile.open(tar_path, "w:gz", compresslevel=6) as tf:
            def tarinfo(p: pathlib.Path, rel: str):
                st = p.lstat()
                ti = tarfile.TarInfo(rel)
                ti.uid = ti.gid = 0
                ti.uname = ti.gname = "root"
                ti.mtime = int(time.time())
                if stat.S_ISLNK(st.st_mode):
                    ti.type = tarfile.SYMTYPE
                    ti.mode = 0o777
                    ti.linkname = os.readlink(p)
                    return ti, None
                if stat.S_ISDIR(st.st_mode):
                    ti.type = tarfile.DIRTYPE
                    ti.mode = stat.S_IMODE(st.st_mode)
                    return ti, None
                ti.type = tarfile.REGTYPE
                ti.mode = stat.S_IMODE(st.st_mode)
                ti.size = st.st_size
                return ti, p
            for p, rel in entries:
                ti, src = tarinfo(p, rel)
                if src is None:
                    tf.addfile(ti)
                else:
                    with src.open("rb") as f:
                        tf.addfile(ti, f)
        print(f"rootfs: entries={len(entries)} files={len(manifest_lines)} "
              f"tar.gz={tar_path.stat().st_size} B sha256={hashlib.sha256(tar_path.read_bytes()).hexdigest()}")

    def build_rescue(self) -> bytes:
        if self.rescue.exists():
            shutil.rmtree(self.rescue)
        shutil.copytree(self.common, self.rescue, symlinks=True)
        for rel in ("usr/share/zoneinfo", "sbin/eapol_test", "usr/share/man",
                    "usr/share/doc", "usr/share/licenses"):
            p = self.rescue / rel
            if p.is_dir() and not p.is_symlink():
                shutil.rmtree(p)
            elif p.exists() or p.is_symlink():
                p.unlink()
        mods = self.rescue / "lib/modules/techo5"
        fw = self.rescue / "lib/firmware"
        mods.mkdir(parents=True, exist_ok=True)
        fw.mkdir(parents=True, exist_ok=True)
        for n in WIFI_MODULES:
            shutil.copy2(self.hw / "modules" / n, mods / n)
        for n in WIFI_FIRMWARE:
            shutil.copy2(self.hw / "firmware" / n, fw / n)
        shutil.copy2(self.hw / "i2s_to_spi_v209.bin", fw / "i2s_to_spi_v209.bin")
        shutil.copy2(self.rescue_init, self.rescue / "init")
        (self.rescue / "init").chmod(0o755)
        chmod_scripts(self.rescue)
        cpio_path = self.out / "rescue-initramfs.cpio"
        with open(cpio_path, "wb") as out:
            state = {"ino": 1}
            for child in sorted(self.rescue.iterdir(), key=lambda p: p.name):
                emit_path(out, state, child, child.name)
            cpio_entry(out, 0, "TRAILER!!!", 0)
            out.write(b"\0" * ((-out.tell()) % 512))
        gz_path = self.out / "rescue-initramfs.cpio.gz"
        with open(gz_path, "wb") as gz:
            subprocess.run(["gzip", "-6", "-n", "-c", str(cpio_path)], stdout=gz, check=True)
        ram = gz_path.read_bytes()
        print(f"rescue ramdisk: cpio={cpio_path.stat().st_size} gzip={len(ram)} "
              f"sha256={hashlib.sha256(ram).hexdigest()}")
        return ram

    def patch_boot_dtbs(self, kernel: bytes, source: pathlib.Path) -> bytes:
        """Disable the stock VBUS-detect GPIO in every appended Octave DTB.

        mt_usb_ext_vbus_detect_init() requests the VBUS-detect IRQ before it
        initializes the delayed work that the handler schedules. If the line
        is already high when the IRQ is unmasked, the handler reaches
        mod_timer() with a zeroed timer function and the kernel panics. The
        property rename makes of_get_named_gpio("vbusdetect_gpio") fail and
        sets vbus_detect_supported = false, so the broken IRQ path is not
        registered. The compressed kernel Image is not touched.
        """
        if kernel[:4] != bytes.fromhex("88168858"):
            sys.exit(f"{source}: kernel payload does not start with the MediaTek GFH magic")
        if len(kernel) < 0x200 or \
                struct.unpack_from("<I", kernel, 4)[0] != len(kernel) - 0x200:
            sys.exit(f"{source}: unexpected MediaTek GFH size field")
        count = kernel.count(VBUS_DETECT_PROP)
        if count != 5:
            sys.exit(f"{source}: expected 5 Octave DTB vbusdetect_gpio properties, found {count}")
        z = zlib.decompressobj(16 + zlib.MAX_WBITS)
        z.decompress(kernel[0x200:])
        if not z.eof:
            sys.exit(f"{source}: kernel gzip stream is incomplete")
        dtb_start = len(kernel) - len(z.unused_data)
        start = 0
        while True:
            pos = kernel.find(VBUS_DETECT_PROP, start)
            if pos < 0:
                break
            if pos < dtb_start:
                sys.exit(f"{source}: vbusdetect_gpio appears before the appended DTBs")
            start = pos + 1
        return kernel.replace(VBUS_DETECT_PROP, VBUS_DETECT_OFF)

    def build_boot(self, ram: bytes, debug_rescue: bool) -> None:
        stock_boot = self.stock_boot()
        bootimg = stock_boot.read_bytes()
        if len(bootimg) < 64 or bootimg[:8] != b"ANDROID!":
            sys.exit(f"{stock_boot}: not an Android boot image")
        magic, ks, ka, rs, ra, ss, sa, ta, page, hv, osv = struct.unpack_from("<8s10I", bootimg, 0)
        if page != 2048 or hv != 0 or ss != 0:
            sys.exit(f"{stock_boot}: unexpected boot header (page={page}, hv={hv}, ss={ss})")
        kernel = bootimg[page:page + ks]
        if len(kernel) != ks:
            sys.exit(f"{stock_boot}: truncated kernel")
        kernel = self.patch_boot_dtbs(kernel, stock_boot)
        if len(ram) <= 4 * 1024 * 1024:
            addr = 0x44000000
        else:
            addr = 0x50000000
        old = bootimg[64:576].split(b"\0")[0]
        extra = b" techo5.rescue=1" if debug_rescue else b""
        cmdline = old + extra + f" initrd=0x{addr:x},{len(ram)}".encode()
        if len(cmdline) >= 512:
            sys.exit("kernel command line does not fit the boot header")
        header = bytearray(bootimg[:page])
        header[8:12] = struct.pack("<I", len(kernel))
        header[16:20] = struct.pack("<I", len(ram))
        header[20:24] = struct.pack("<I", addr)
        header[64:576] = cmdline.ljust(512, b"\0")
        sha1 = hashlib.sha1(kernel + struct.pack("<I", len(kernel)) + ram +
                            struct.pack("<I", len(ram)) + bytes(4)).digest()
        header[576:608] = sha1.ljust(32, b"\0")
        kpad = -(-len(kernel) // page) * page
        img = (bytearray(header) + kernel.ljust(kpad, b"\0") +
               ram.ljust(-(-len(ram) // page) * page, b"\0"))
        if len(img) > 16 * 1024 * 1024:
            sys.exit(f"boot image {len(img)} B exceeds the 16 MiB boot_b partition")
        name = "boot-octave-techo5-debug.img" if debug_rescue else BOOT_IMAGE_NAME
        img_path = self.out / name
        img_path.write_bytes(img)
        print(f"boot: kernel={len(kernel)} ramdisk={len(ram)} load=0x{addr:x} "
              f"end=0x{addr + len(ram):x} image={len(img)} B "
              f"sha256={hashlib.sha256(img).hexdigest()}")
        print(f"boot image written: {img_path}")


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--backup-dir", required=True, type=pathlib.Path,
                    help="your own verified full backup directory")
    ap.add_argument("--hw-dir", required=True, type=pathlib.Path,
                    help="output directory of extract/extract_hardware_from_backup.py")
    ap.add_argument("--echod", required=True, type=pathlib.Path,
                    help="armv7 echod built from patched techo5/echod")
    ap.add_argument("--techo5-dot", required=True, type=pathlib.Path,
                    help="checkout of HuskerMinion/techo5-dot")
    ap.add_argument("--techo5", type=pathlib.Path, default=None,
                    help="checkout of HuskerMinion/techo5 (default: sibling of --techo5-dot)")
    ap.add_argument("--inputs", type=pathlib.Path, default=None,
                    help="fetched techo5-dot inputs directory (default: <techo5-dot>/inputs)")
    ap.add_argument("--wpa-supplicant", type=pathlib.Path, default=None,
                    help="armv7 wpa_supplicant built by techo5-dot "
                         "(default: <techo5-dot>/build/wpa_supplicant/wpa_supplicant)")
    ap.add_argument("--librespot", type=pathlib.Path, default=None,
                    help="armv7 librespot built by techo5/tools/linux/build-librespot.sh "
                         "(default: <techo5>/bin/techo5-librespot-arm)")
    ap.add_argument("--shairport", type=pathlib.Path, default=None,
                    help="armv7 AirPlay 2 shairport-sync built by techo5/tools/linux/build-shairport-sync.sh "
                         "(default: <techo5>/bin/techo5-shairport-sync-arm)")
    ap.add_argument("--nqptp", type=pathlib.Path, default=None,
                    help="armv7 nqptp from the same build "
                         "(default: <techo5>/bin/techo5-nqptp-arm)")
    ap.add_argument("--btbridge", type=pathlib.Path, default=None,
                    help="armv7 btbridge built from techo5/cmd/btbridge "
                         "(default: <techo5-dot>/bin/btbridge)")
    ap.add_argument("--bt-modules", type=pathlib.Path, default=None,
                    help="directory with cmac.ko, bluetooth.ko and hci_vhci.ko built by "
                         "techo5-dot/tools/linux/build-bt-modules.sh")
    ap.add_argument("--pryon-stream", type=pathlib.Path, default=None,
                    help="armv7 bionic pryon_stream helper for Amazon's wake engine "
                         "(default: <techo5>/bin/pryon_stream-arm)")
    ap.add_argument("--vendorwake-exec", type=pathlib.Path, default=None,
                    help="armv7 static vendorwake-exec launcher "
                         "(default: <techo5>/bin/vendorwake-exec-arm)")
    ap.add_argument("--vendorwake-wasm", type=pathlib.Path, default=None,
                    help="gzipped setup-page reader wasm (default: <techo5>/bin/vendorwake.wasm.gz)")
    ap.add_argument("--wasm-exec", type=pathlib.Path, default=None,
                    help="Go wasm_exec.js for the setup-page reader (default: <techo5>/bin/wasm_exec.js)")
    ap.add_argument("--stock-boot", type=pathlib.Path, default=None,
                    help="stock boot image from your backup (default: <backup>/boot_b.img)")
    ap.add_argument("--overlay", type=pathlib.Path, default=None,
                    help="octave rootfs overlay directory (default: build/rootfs)")
    ap.add_argument("--rescue-init", type=pathlib.Path, default=None,
                    help="rescue /init script (default: build/rescue-init.sh)")
    ap.add_argument("--out", type=pathlib.Path, default=HERE / "out",
                    help="output directory (default: build/out)")
    ap.add_argument("--work", type=pathlib.Path, default=None,
                    help="temporary build tree (default: <out>/work)")
    ap.add_argument("--debug-rescue", action="store_true",
                    help="also build a diagnostic image that forces techo5.rescue=1")
    args = ap.parse_args()
    if args.work is None:
        args.work = args.out / "work"

    b = Build(args)
    b.validate_inputs()
    b.out.mkdir(parents=True, exist_ok=True)
    if b.work.exists():
        shutil.rmtree(b.work)
    b.work.mkdir(parents=True)
    b.build_common()
    b.build_rootfs()
    ram = b.build_rescue()
    b.build_boot(ram, debug_rescue=args.debug_rescue or bool(os.environ.get("OCTAVE_DEBUG_RESCUE")))
    print("done. Output files are in", b.out)
    print("Work directory retained at", b.work, "(delete it when finished)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
