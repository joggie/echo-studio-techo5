#!/usr/bin/env python3
"""Small SSH transport for the host-side octave tools.

The Echo runs dropbear with keys-only root login; the same host key and authorized keys are used in
the rescue ramdisk, so a power cycle into rescue keeps the SSH identity. This module only shells out
to the system ssh client, so it needs no third-party Python packages.
"""
from __future__ import annotations

import pathlib
import subprocess


class Ssh:
    def __init__(self, host: str, *, user: str = "root", port: int = 22,
                 key: pathlib.Path | str | None = None,
                 known_hosts: pathlib.Path | str | None = None,
                 connect_timeout: int = 10, command_timeout: int = 20):
        self.host = host
        self.user = user
        self.port = port
        self.connect_timeout = connect_timeout
        self.command_timeout = command_timeout
        self.key = str(key) if key is not None else None
        self.known_hosts = str(known_hosts) if known_hosts is not None else None

    def base(self) -> list[str]:
        args = [
            "ssh", "-T", "-p", str(self.port),
            "-o", "BatchMode=yes",
            "-o", "StrictHostKeyChecking=accept-new",
            "-o", f"ConnectTimeout={self.connect_timeout}",
            "-o", "ServerAliveInterval=15",
        ]
        if self.key:
            args += ["-i", self.key]
        if self.known_hosts:
            args += ["-o", f"UserKnownHostsFile={self.known_hosts}"]
        args.append(f"{self.user}@{self.host}")
        return args

    def run(self, cmd: str, timeout: int | None = None) -> str:
        t = self.command_timeout if timeout is None else timeout
        argv = self.base() + ["--", cmd]
        try:
            p = subprocess.run(argv, capture_output=True, text=True, timeout=t)
        except subprocess.TimeoutExpired as e:
            raise TimeoutError(f"ssh to {self.host} timed out after {t}s") from e
        out = p.stdout
        if p.returncode != 0 and p.stderr:
            out += p.stderr
        return out

    def close(self) -> None:
        return None
