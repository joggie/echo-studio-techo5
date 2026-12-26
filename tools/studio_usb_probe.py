#!/usr/bin/env python3
"""Probe the Echo Studio's micro-USB preloader window (MediaTek 0e8d:2000).

The Echo Studio (octave, MT8516) has a rear micro-USB service port. At every
power-on it briefly enumerates as MediaTek's preloader USB download mode
(0e8d:2000), then leaves USB and boots Fire OS (0e8d:2008).

This script watches for the 0e8d:2000 window and can optionally speak the
same handshake / download protocol firebreak's `mediatek/bl2.py` uses for
BL2 (cannoli) and the preloader window (laser):

  a0 -> 5f, 0a -> f5, 50 -> af, 05 -> fa           (MTK download handshake)
  d7 <0x200000> <len> <0>  ... image ...   checksum ... d5 <0xffffffff>
                                                    (send DA / jump DA)

Read-only by default: it only listens. `--handshake` sends the four handshake
bytes (no payload). `--offer FILE` additionally sends FILE through the D7
sequence (this is the "same logic as firebreak" attempt; on refusal the
preloader may sit in its USB mode until a power cycle; nothing is written to
flash by the upload itself, the preloader decides whether to accept it).

Run with firebreak's venv (it has pyserial):

  cd "$FIREBREAK"
  uv run python "$REPO/tools/studio_usb_probe.py" --seconds 30
  uv run python "$REPO/tools/studio_usb_probe.py" --seconds 30 --handshake
  uv run python "$REPO/tools/studio_usb_probe.py" --seconds 30 --offer /path/to/image.bin

Start the script, then power-cycle the Echo (unplug power, plug it back in).
"""

from __future__ import annotations

import argparse
import errno
import struct
import sys
import time

try:
    import serial
    import serial.tools.list_ports
except ImportError:  # pragma: no cover
    sys.exit(
        "pyserial is missing. Run this with firebreak's interpreter, e.g.:\n"
        "  cd firebreak && uv run python ../tools/studio_usb_probe.py --seconds 30 --handshake"
    )

USB_ID = (0x0E8D, 0x2000)
POLL = 0.02
OPEN_GRACE = 1.5
ECHO_WAIT = 0.5


def stamp(start: float) -> str:
    return f"[{time.monotonic() - start:6.3f}s]"


def describe(p) -> str:
    return (
        f"{p.device} {p.vid:04x}:{p.pid:04x} "
        f"desc={p.description!r} product={p.product!r} "
        f"manufacturer={p.manufacturer!r} hwid={p.hwid!r}"
    )


def find_ports() -> list:
    return [
        p
        for p in serial.tools.list_ports.comports()
        if (p.vid, p.pid) == USB_ID
    ]


def wait_for_one(start: float, deadline: float, say_idle: bool):
    while time.monotonic() < deadline:
        ports = find_ports()
        if len(ports) > 1:
            print(f"{stamp(start)} multiple 0e8d:2000 ports; connect only the Echo:", flush=True)
            for p in ports:
                print("   ", describe(p), flush=True)
        if ports:
            return ports[0]
        time.sleep(POLL)
    if say_idle:
        print(f"{stamp(start)} no 0e8d:2000 port seen.", flush=True)
    return None


def open_port(start: float, p, deadline: float):
    """Open the CDC ACM port, retrying while udev is still setting its mode/group.

    The node can exist for a few tens of ms before udev applies the
    plugdev/uaccess rule, so an EACCES right at appearance is expected and is
    retried (firebreak docs/unlocking.md: "udev can set a new port's mode a
    moment after it appears, so a first failure alone means nothing").
    """
    began = time.monotonic()
    last = None
    saw_eacces = False
    while time.monotonic() < deadline and time.monotonic() - began < OPEN_GRACE:
        try:
            return serial.Serial(
                p.device,
                baudrate=921600,
                dsrdtr=False,
                rtscts=False,
                timeout=0.1,
                write_timeout=5,
                xonxoff=False,
            )
        except (serial.SerialException, OSError) as error:
            last = error
            if getattr(error, "errno", None) == errno.EACCES:
                saw_eacces = True
            # A port that has already left USB will not come back under the same node.
            if not any(q.device == p.device for q in find_ports()):
                break
            time.sleep(POLL)
    if last is not None:
        hint = (
            " (permission denied; need dialout/plugdev or uaccess for 0e8d:2000 — "
            "see /etc/udev/rules.d/73-cannoli.rules; and check udevadm control --reload-rules)"
            if saw_eacces
            else ""
        )
        print(f"{stamp(start)} could not open {p.device} within {OPEN_GRACE:g}s: {last}{hint}", flush=True)
    return None


def read_exact(port: "serial.Serial", start: float, count: int, seconds: float) -> bytes:
    got = bytearray()
    end = time.monotonic() + seconds
    while len(got) < count and time.monotonic() < end:
        try:
            chunk = port.read(count - len(got))
        except (serial.SerialException, OSError):
            break
        got.extend(chunk)
    return bytes(got)


def send(port: "serial.Serial", start: float, data: bytes, label: str = "") -> None:
    try:
        n = port.write(data)
    except (serial.SerialException, OSError) as error:
        print(f"{stamp(start)} tx {label or data.hex(' ')}: write failed: {error}", flush=True)
        raise
    print(f"{stamp(start)} tx {label or data.hex(' ')} ({n} B)", flush=True)


def expect(port, start, wanted: bytes, *, seconds: float = ECHO_WAIT, label: str = "") -> bool:
    got = read_exact(port, start, len(wanted), seconds)
    ok = got == wanted
    print(
        f"{stamp(start)} rx {got.hex(' ') or '(nothing)'}"
        + (f"  expected {wanted.hex(' ')} -> {'OK' if ok else 'MISMATCH'}")
        + (f"  [{label}]" if label else ""),
        flush=True,
    )
    return ok


def scan_until(port: "serial.Serial", wanted: bytes, seconds: float) -> bytes:
    """Read one byte at a time until the buffer ENDS WITH wanted, or timeout.

    Mirrors firebreak.mediatek.bl2.until_read: leading stale bytes (echoes left
    in the CDC-ACM buffer, a ModemManager probe, the preloader's own reply to an
    earlier byte) are tolerated instead of counting as a mismatch. That matters
    because re-sending a handshake byte to "retry" instead pushes an extra byte
    into the preloader's handshake state machine and desyncs it (observed on
    octave 2026-12-23: re-sending 0a three times then left 50 echoing itself).
    """
    got = bytearray()
    end = time.monotonic() + seconds
    while time.monotonic() < end and not got.endswith(wanted):
        try:
            chunk = port.read(1)
        except (serial.SerialException, OSError):
            break
        got.extend(chunk)
    return bytes(got)


def handshake(port, start, window_end: float) -> bool:
    """Send the four MTK download-handshake bytes the way firebreak's bl2.py does.

    Only the FIRST byte (a0) is retried (the preloader may not be listening for
    the first ~100 ms of its window). Once a0->5f is seen, 0a/50/05 are each sent
    EXACTLY ONCE and the reply stream is scanned until it ends with the
    complement; a later byte is never re-sent, so the handshake FSM stays in sync.
    """
    port.dtr = False
    port.rts = True

    # Step 1: a0 -> 5f, retried (firebreak START_ATTEMPTS = 6).
    synced = False
    last_got = b""
    for attempt in range(6):
        remaining = window_end - time.monotonic()
        if remaining <= 0.02:
            break
        if attempt:
            try:
                port.reset_input_buffer()
            except (serial.SerialException, OSError):
                # The window can close mid-handshake; tcflush then raises EIO.
                break
            time.sleep(0.02)
        send(port, start, b"\xa0")
        got = scan_until(port, b"\x5f", min(ECHO_WAIT, remaining))
        last_got = got or last_got
        if got.endswith(b"\x5f"):
            extra = got[:-1]
            note = f" (skipped stale {extra.hex(' ')})" if extra else ""
            print(f"{stamp(start)} rx {got.hex(' ')} -> OK{note}", flush=True)
            synced = True
            break
        shown = got[:32].hex(' ') + (" ..." if len(got) > 32 else "")
        print(f"{stamp(start)} rx {shown or '(nothing)'} (want 5f, attempt {attempt + 1})", flush=True)
    if not synced:
        # octave (2026-12-23): the preloader does NOT answer a0->5f; it streams the
        # ASCII beacon "READY" and waits for a META sync word (METAMETA/ADVEMETA/
        # FACTFACT) per its own strings. That is the preloader's META/TOOL listener,
        # a different protocol from the BROM/BL2 download handshake.
        if b"READY" in last_got:
            print(
                f"{stamp(start)} preloader is beaconing ASCII 'READY' (META/TOOL listener), "
                "not the a0->5f BROM/BL2 handshake. It wants a META sync word, not this "
                "handshake. Use mtkclient against 0e8d:2000, or reach the BROM (0e8d:0003).",
                flush=True,
            )
        else:
            print(
                f"{stamp(start)} no handshake reply to a0: not the MTK/BL2 download handshake "
                "(or the window expired before the port opened).",
                flush=True,
            )
        return False

    # Step 2: 0a/50/05 each sent once; scan until the reply ends with the complement.
    for tx in (b"\x0a", b"\x50", b"\x05"):
        remaining = window_end - time.monotonic()
        if remaining <= 0.02:
            print(f"{stamp(start)} window budget spent mid-handshake at {tx.hex()}.", flush=True)
            return False
        rx = bytes([tx[0] ^ 0xFF])
        send(port, start, tx)
        got = scan_until(port, rx, min(ECHO_WAIT, remaining))
        if not got.endswith(rx):
            print(
                f"{stamp(start)} rx {got.hex(' ') or '(nothing)'} (want {rx.hex()}): "
                f"handshake stopped at {tx.hex()}.",
                flush=True,
            )
            return False
        extra = got[:-1]
        note = f" (skipped stale {extra.hex(' ')})" if extra else ""
        print(f"{stamp(start)} rx {got.hex(' ')} -> OK{note}", flush=True)

    print(f"{stamp(start)} handshake OK: 0e8d:2000 speaks the MTK download protocol.", flush=True)
    return True


def xor_checksum(data: bytes) -> bytes:
    padded = data + b"\0" * (len(data) % 2)
    value = 0
    for (word,) in struct.iter_unpack("<H", padded):
        value ^= word
    return value.to_bytes(2, "big")


def offer(port, start, image: bytes, deadline: float) -> bool:
    """The firebreak.mediatek.bl2.upload sequence: D7 header, image, checksum, D5."""
    print(
        f"{stamp(start)} --offer: sending {len(image)} bytes through the D7 (send DA) sequence; "
        "this is an upload attempt, not a write to eMMC.",
        flush=True,
    )
    try:
        for value in (b"\xd7", *(struct.pack(">I", n) for n in (0x200000, len(image), 0))):
            send(port, start, value)
            if not expect(port, start, value):
                print(f"{stamp(start)} D7 header step failed; no image sent.", flush=True)
                return False
        if not expect(port, start, b"\0\0", seconds=1.0, label="ack after D7 args"):
            print(f"{stamp(start)} preloader did not ack the D7 header; no image sent.", flush=True)
            return False
        for offset in range(0, len(image), 8192):
            block = image[offset : offset + 8192]
            port.write(block)
        port.flush()
        print(f"{stamp(start)} tx image ({len(image)} B) done; waiting for checksum/ack", flush=True)
        want = xor_checksum(image)
        got = read_exact(port, start, 2, 3.0)
        print(
            f"{stamp(start)} rx {got.hex(' ') or '(nothing)'} (checksum {want.hex(' ')} "
            f"{'OK' if got == want else 'DIFFERS'})",
            flush=True,
        )
        if got != want:
            print(
                f"{stamp(start)} preloader refused/ignored the image. "
                "A refusal like 20 01 / 01 20 means a signed DA is required (as measured on donut).",
                flush=True,
            )
            return False
        if not expect(port, start, b"\0\0", seconds=1.0, label="ack after checksum"):
            return False
        for value in (b"\xd5", b"\xff\xff\xff\xff"):
            send(port, start, value)
            if not expect(port, start, value):
                return False
        if not expect(port, start, b"\0\0", seconds=1.0, label="ack after D5"):
            return False
        print(f"{stamp(start)} upload sequence accepted by the preloader (D5 sent).", flush=True)
        return True
    except (serial.SerialException, OSError) as error:
        print(f"{stamp(start)} port went away during offer: {error}", flush=True)
        return False


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seconds", type=float, default=30.0, help="how long to watch for 0e8d:2000 (default 30)")
    ap.add_argument("--handshake", action="store_true", help="send the MTK download handshake when the port appears")
    ap.add_argument("--offer", metavar="FILE", help="also send FILE through the D7/D5 sequence (implies --handshake)")
    ap.add_argument("--listen-only", action="store_true", help=argparse.SUPPRESS)
    args = ap.parse_args()

    image = None
    if args.offer:
        try:
            image = open(args.offer, "rb").read()
        except OSError as error:
            sys.exit(f"cannot read {args.offer}: {error}")
        if not 0 < len(image) <= 2 * 1024 * 1024:
            sys.exit("offer image must be 1..2 MiB (BL2/send_da limit in firebreak)")
        args.handshake = True

    start = time.monotonic()
    deadline = start + args.seconds
    print(
        f"{stamp(start)} watching for 8d0e:0020 (0e8d:2000) for {args.seconds:g}s; "
        f"handshake={'on' if args.handshake else 'off'} offer={'on' if image else 'off'}",
        flush=True,
    )
    print(f"{stamp(start)} power-cycle the Echo after this line appears.", flush=True)

    seen_any = False
    while time.monotonic() < deadline:
        p = wait_for_one(start, deadline, say_idle=False)
        if p is None:
            break
        seen_any = True
        appeared = time.monotonic()
        print(f"{stamp(start)} APPEARED {describe(p)}", flush=True)
        # Idle, the preloader window is short (donut ~2 s, octave measured ~2.54 s
        # on 2026-12-23). But ENGAGING it holds USB open much longer (octave stayed
        # 8.33 s once the handshake began), so give the handshake a generous budget.
        window_end = min(deadline, appeared + 8.0)

        if args.handshake and image is None:
            port = open_port(start, p, deadline)
            if port is not None:
                with port:
                    ok = handshake(port, start, window_end)
                    if ok:
                        # Read whatever else the preloader says (e.g. a ready byte) until it leaves.
                        while time.monotonic() < deadline:
                            try:
                                data = port.read(64)
                            except (serial.SerialException, OSError):
                                break
                            if data:
                                print(f"{stamp(start)} rx extra {data.hex(' ')}", flush=True)
                            if not find_ports():
                                break
                    else:
                        while time.monotonic() < deadline and find_ports() and time.monotonic() - appeared < 2.0:
                            time.sleep(POLL)
        elif args.handshake and image is not None:
            port = open_port(start, p, deadline)
            if port is not None:
                with port:
                    if handshake(port, start, window_end):
                        offer(port, start, image, min(deadline, time.monotonic() + 20.0))

        # Wait for the port to go away (preloader -> LK) and report its window length.
        while time.monotonic() < deadline and any(q.device == p.device for q in find_ports()):
            time.sleep(POLL)
        print(f"{stamp(start)} GONE {p.device} after {time.monotonic() - appeared:.2f}s on USB", flush=True)
        # Wait briefly for a re-appearance (e.g. loop) but don't re-handshake the same port object.
        time.sleep(0.2)

    if not seen_any:
        print(f"{stamp(start)} no 0e8d:2000 port appeared in {args.seconds:g}s.", flush=True)
    print(f"{stamp(start)} done.", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
