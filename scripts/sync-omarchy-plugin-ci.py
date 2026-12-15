#!/usr/bin/env python3
"""Vendor or verify the shared Omarchy plugin CI files.

omarchy-plugin/ holds one canonical copy of the CI and test-infrastructure
files every Omarchy plugin repository carries at the same relative paths.
Plugin repositories vendor byte-identical copies, so their tests run without
fetching this repository, and their native repository pipeline runs `check`
from the pinned tooling revision to fail on drift.

  sync-omarchy-plugin-ci.py apply REPOSITORY   copy the shared files in
  sync-omarchy-plugin-ci.py check REPOSITORY   fail if any copy differs
"""

import argparse
import os
import shutil
import sys
from pathlib import Path

SHARED = Path(__file__).resolve().parent.parent / "omarchy-plugin"
SKIP = {"README.md"}


def shared_files():
    files = []
    for path in sorted(SHARED.rglob("*")):
        relative = path.relative_to(SHARED)
        if path.is_symlink():
            raise ValueError(f"shared file must not be a link: {relative}")
        if path.is_file() and str(relative) not in SKIP and "__pycache__" not in relative.parts:
            files.append(relative)
    if not files:
        raise ValueError("no shared files found")
    return files


def executable(path):
    return bool(path.stat().st_mode & 0o111)


def target_path(repository, relative):
    """The vendored path; its directories must stay inside the repository."""
    target = repository / relative
    parent, root = target.parent.resolve(), repository.resolve()
    if parent != root and root not in parent.parents:
        raise ValueError(f"shared path escapes the repository: {relative}")
    return target


def check(repository):
    drift = []
    for relative in shared_files():
        source, target = SHARED / relative, target_path(repository, relative)
        if target.is_symlink() or not target.is_file():
            drift.append(f"missing: {relative}")
        elif target.read_bytes() != source.read_bytes():
            drift.append(f"differs: {relative}")
        elif executable(target) != executable(source):
            drift.append(f"executable bit differs: {relative}")
    return drift


def apply(repository):
    changed = []
    for relative in shared_files():
        source, target = SHARED / relative, target_path(repository, relative)
        if target.is_symlink():
            raise ValueError(f"refusing to replace a link: {relative}")
        if (
            target.is_file()
            and target.read_bytes() == source.read_bytes()
            and executable(target) == executable(source)
        ):
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        os.chmod(target, 0o755 if executable(source) else 0o644)
        changed.append(str(relative))
    return changed


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("action", choices=("apply", "check"))
    parser.add_argument("repository", type=Path)
    args = parser.parse_args(argv)
    repository = args.repository
    if not (repository / ".woodpecker").is_dir():
        parser.error(f"{repository} is not an Omarchy plugin repository (.woodpecker/ missing)")
    try:
        if args.action == "apply":
            for relative in apply(repository):
                print(f"updated {relative}")
            return 0
        drift = check(repository)
    except (OSError, ValueError) as error:
        print(f"sync-omarchy-plugin-ci: {error}", file=sys.stderr)
        return 1
    if drift:
        print("Shared Omarchy plugin CI files drifted from bolens/.github:", file=sys.stderr)
        for line in drift:
            print(f"  {line}", file=sys.stderr)
        print(
            "Edit them in bolens/.github omarchy-plugin/, then run "
            "sync-omarchy-plugin-ci.py apply from that revision.",
            file=sys.stderr,
        )
        return 1
    print(f"Shared Omarchy plugin CI files match ({len(shared_files())} files).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
