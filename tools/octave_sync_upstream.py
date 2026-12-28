#!/usr/bin/env python3
"""Fetch and rebase the octave techo5 branch onto latest upstream, validate it and refresh the patch.

Typical use:

  python3 tools/octave_sync_upstream.py --techo5 ~/work/techo5 --update-docs

It requires a clean techo5 checkout, fetches origin (unless --skip-fetch), rebases the local commits
onto --ref, runs the full octave tests/vet, compiles the supported build-tag matrix and a 32-bit ARM
echod, writes build/echod-octave.patch, and checks that the patch applies to a clean worktree at the
new upstream commit. With --update-docs it also replaces the previously tested commit in the release
docs. If the rebase conflicts it stops with the conflict files listed and leaves the rebase in place
for manual resolution.
"""
from __future__ import annotations

import argparse
import pathlib
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
RELEASE = HERE.parent
BUILD_TAGS = ["dot octave", "dot", "dot cannoli", "dot donut", "spot", "panel", ""]
DOC_FILES = ["build/README.md", "docs/00-handbook-0-to-techo5.md", "docs/troubleshooting.md"]


def git(cwd: pathlib.Path, *args: str, check: bool = True, capture: bool = True):
    p = subprocess.run(["git", *args], cwd=cwd, text=True,
                       capture_output=capture)
    if check and p.returncode != 0:
        if capture:
            sys.stderr.write(p.stdout + p.stderr)
        raise SystemExit(f"git {' '.join(args)} failed")
    return p


def run(cmd: list[str], cwd: pathlib.Path, env: dict[str, str] | None = None) -> None:
    print("+", " ".join(cmd), flush=True)
    subprocess.run(cmd, cwd=cwd, env=env, check=True)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--techo5", type=pathlib.Path, default=None,
                    help="path to the techo5 checkout (default: $TECHO5)")
    ap.add_argument("--ref", default="origin/main", help="upstream ref to rebase onto")
    ap.add_argument("--patch", type=pathlib.Path, default=RELEASE / "build/echod-octave.patch")
    ap.add_argument("--release-repo", type=pathlib.Path, default=RELEASE)
    ap.add_argument("--skip-fetch", action="store_true")
    ap.add_argument("--skip-tests", action="store_true", help="skip go vet/test and build matrix")
    ap.add_argument("--update-docs", action="store_true",
                    help="replace the old tested upstream commit in release docs")
    args = ap.parse_args()

    techo5 = (args.techo5 or pathlib.Path(__import__("os").environ.get("TECHO5", ""))).resolve()
    if not techo5 or not (techo5 / ".git").exists():
        sys.exit("pass --techo5 PATH or set TECHO5 to the techo5 checkout")
    if git(techo5, "status", "--porcelain").stdout.strip():
        sys.exit("techo5 checkout is not clean; commit or stash changes first")

    if not args.skip_fetch:
        run(["git", "fetch", "origin"], techo5)

    base = git(techo5, "rev-parse", args.ref).stdout.strip()
    old_head = git(techo5, "rev-parse", "HEAD").stdout.strip()
    local_count = int(git(techo5, "rev-list", "--count", f"{args.ref}..HEAD").stdout.strip())
    old_base = git(techo5, "rev-parse", "--short", f"HEAD~{local_count}").stdout.strip() if local_count else ""
    new_short = git(techo5, "rev-parse", "--short", base).stdout.strip()
    print(f"upstream {args.ref}: {new_short}; local commits: {local_count}; old base: {old_base or '?'}")

    # Rebase locally committed port commits onto the new upstream base.
    p = git(techo5, "rebase", base, check=False)
    if p.returncode != 0:
        sys.stderr.write(p.stdout + p.stderr)
        conflicted = git(techo5, "diff", "--name-only", "--diff-filter=U", check=False).stdout.split()
        print("rebase stopped; resolve conflicts in:", ", ".join(conflicted) or "(see git status)", file=sys.stderr)
        return 2
    new_head = git(techo5, "rev-parse", "HEAD").stdout.strip()
    if new_head == old_head:
        print("already at the requested upstream base")
    else:
        print("rebased to", git(techo5, "log", "-1", "--oneline").stdout.strip())

    echod = techo5 / "echod"
    if not args.skip_tests:
        env = dict(__import__("os").environ)
        env.update({"GOOS": "linux", "GOARCH": "arm", "GOARM": "7", "CGO_ENABLED": "0"})
        run(["go", "vet", "-tags", "dot octave", "./..."], echod)
        run(["go", "test", "-tags", "dot octave", "./..."], echod)
        for tags in BUILD_TAGS:
            cmd = ["go", "build"]
            if tags:
                cmd += ["-tags", tags]
            cmd += ["./..."]
            run(cmd, echod)
        with tempfile.NamedTemporaryFile(prefix="echod-octave-", suffix="-arm", delete=True) as tmp:
            run(["go", "build", "-tags", "dot octave",
                 "-ldflags", "-s -w -X github.com/HuskerMinion/techo5/echod/internal/layout.Version=v0.1.0-octave",
                 "-o", tmp.name, "./cmd/echod"], echod, env)

    patch = git(techo5, "diff", "--no-color", f"{base}..HEAD").stdout
    if not patch.strip():
        sys.exit("no local octave changes relative to upstream")
    args.patch.parent.mkdir(parents=True, exist_ok=True)
    tmp_patch = args.patch.with_suffix(args.patch.suffix + ".tmp")
    tmp_patch.write_text(patch)
    tmp_patch.replace(args.patch)
    print(f"patch written: {args.patch} ({len(patch)} bytes)")

    # Verify that the regenerated patch applies to a fresh worktree at the new upstream commit.
    wt = pathlib.Path(tempfile.mkdtemp(prefix="octave-patch-check-"))
    try:
        git(techo5, "worktree", "add", "--detach", str(wt), base)
        git(wt, "apply", "--check", str(args.patch))
        print("patch applies cleanly to", new_short)
    finally:
        git(techo5, "worktree", "remove", "--force", str(wt), check=False)

    if args.update_docs and old_base and old_base != new_short:
        changed = []
        for rel in DOC_FILES:
            path = args.release_repo / rel
            if not path.is_file():
                continue
            s = path.read_text()
            if old_base in s:
                path.write_text(s.replace(old_base, new_short))
                changed.append(rel)
        print("docs updated:", ", ".join(changed) if changed else "no old revision references")
    print("OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
