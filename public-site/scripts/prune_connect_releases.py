#!/usr/bin/env python3
"""Keep the two newest mirrored versions per platform."""

import argparse
import hashlib
import json
import re
import shutil
import time
from contextlib import ExitStack
from pathlib import Path
from urllib.parse import unquote, urlsplit

MIRROR = Path("/var/www/html/connect/releases")
ALTERNATE_MIRROR = Path("/var/www/deytt-nl/connect/releases")
BACKUPS = Path("/var/backups")
VERSION = r"[0-9]+\.[0-9]+\.[0-9]+"
INSTALLERS = {
    "android": re.compile(rf"deytt-connect-({VERSION})\.apk", re.I),
    "windows": re.compile(rf"(?:deyttconnect-windows-|deytt-connect-)({VERSION})(?:-portable)?\.(?:msi|zip)", re.I),
    "linux": re.compile(rf"deytt-connect[-_]({VERSION})(?:-\d+[-.]x86_64\.(?:pkg\.tar\.zst|rpm)|_amd64\.deb|-linux-x64\.tar\.gz)", re.I),
}
LEGACY = re.compile(rf"v({VERSION})")
WORK_DIR = re.compile(rf"\.(?:stage(?:-connect)?|rollback)-{VERSION}(?:-\d{{8}})?")
WORK_FILE = re.compile(r"\.(?:before-.*\.apk|update-before-.*\.json)|tmp[a-z0-9_]{8}\.tmp")
BACKUP_DIR = re.compile(rf"connect-release-(?:android-|win-)?{VERSION}(?:-win-{VERSION})?-\d{{8}}")
APK_ALIAS = "app-universal-release.apk"
ZIP_ALIAS = "deytt-connect-windows-x64.zip"
GRACE_SECONDS = 3600


def installer(name):
    for platform, pattern in INSTALLERS.items():
        match = pattern.fullmatch(name.removesuffix(".sha256"))
        if match:
            return platform, match[1]
    return None


def digest(path):
    with path.open("rb") as payload:
        return hashlib.file_digest(payload, "sha256").hexdigest()


def advertised_files(root, manifest):
    version = manifest["version"]
    if not re.fullmatch(VERSION, version):
        raise ValueError("Invalid update manifest version")

    advertised = {f"deytt-connect-{version}.apk": "apk"} if "apk_url" in manifest else {}
    for field in ("apk", "windows_msi", "windows_zip", "arch", "deb", "rpm"):
        if f"{field}_url" not in manifest:
            continue
        path = unquote(urlsplit(manifest[f"{field}_url"]).path)
        name = path.removeprefix("/connect/releases/")
        if "/" in name or "\\" in name or not (installer(name) or name in {APK_ALIAS, ZIP_ALIAS}):
            raise ValueError(f"Unexpected {field} URL in update manifest")
        if field == "apk" and name not in {APK_ALIAS, f"deytt-connect-{version}.apk"}:
            raise ValueError("Android update URL disagrees with the manifest version")
        advertised[name] = field

    if not advertised:
        raise ValueError("Update manifest has no supported installer URLs")
    for name, field in advertised.items():
        path = root / name
        size = manifest.get(f"{field}_size")
        if (path.is_symlink() or not path.is_file() or (size is not None and path.stat().st_size != size)
                or digest(path) != manifest[f"{field}_sha256"].lower()):
            raise ValueError(f"Mirrored file does not match the manifest: {name}")
    return set(advertised)


def cleanup_plan(root, backups, manifests):
    advertised = set().union(*(advertised_files(root, manifest) for manifest in manifests))
    entries = sorted(root.iterdir())
    versions = {platform: set() for platform in INSTALLERS}
    for path in entries:
        asset = installer(path.name)
        if asset and not path.name.endswith(".sha256") and path.is_file() and not path.is_symlink():
            versions[asset[0]].add(asset[1])
        legacy = LEGACY.fullmatch(path.name)
        if legacy and not path.is_symlink() and (path / APK_ALIAS).is_file():
            versions["android"].add(legacy[1])
    keep = {
        platform: set(sorted(values, key=lambda version: tuple(map(int, version.split("."))), reverse=True)[:2])
        for platform, values in versions.items()
    }
    for name in advertised:
        asset = installer(name)
        if asset and asset[1] not in keep[asset[0]]:
            raise ValueError(f"Promote a newer installer before pruning the advertised release: {name}")

    remove = []
    cutoff = time.time() - GRACE_SECONDS
    zip_alias = root / ZIP_ALIAS
    keep_zip_alias = ZIP_ALIAS in advertised or (
        zip_alias.is_file() and not zip_alias.is_symlink() and any(
            path.is_file() and not path.is_symlink() and path.suffix.lower() == ".zip"
            and (asset := installer(path.name)) and asset[1] in keep["windows"]
            and path.stat().st_size == zip_alias.stat().st_size and digest(path) == digest(zip_alias)
            for path in entries
        )
    )
    for path in entries:
        name = path.name.removesuffix(".sha256")
        if name in advertised or name == APK_ALIAS:
            continue
        asset = installer(name)
        legacy = LEGACY.fullmatch(name)
        if (asset and asset[1] not in keep[asset[0]]
                or legacy and legacy[1] not in keep["android"] | keep["windows"]
                or name == ZIP_ALIAS and not keep_zip_alias
                or (WORK_DIR.fullmatch(name) or WORK_FILE.fullmatch(name)) and path.lstat().st_mtime < cutoff):
            remove.append(path)

    # Manual releases also leave installer copies beside their deployment metadata.
    for backup in sorted(backups.glob("connect-release-*")):
        if backup.is_symlink() or not backup.is_dir() or not BACKUP_DIR.fullmatch(backup.name):
            continue
        for directory in (backup / "backup", backup / "staging"):
            if directory.is_symlink() or not directory.is_dir() or directory.stat().st_mtime >= cutoff:
                continue
            remove.extend(path for path in sorted(directory.iterdir()) if not path.is_dir() and (
                installer(path.name) or path.name.removesuffix(".sha256") in {APK_ALIAS, ZIP_ALIAS}
            ))
    return keep, remove


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Delete candidates. The default prints the plan.")
    args = parser.parse_args()
    roots = [root for root in (MIRROR, ALTERNATE_MIRROR) if root.exists() or root.is_symlink()]
    if not roots:
        print("No Connect release mirrors on this node")
        return
    with ExitStack() as locks:
        for root in roots:
            if root.resolve(strict=True) != root:
                raise ValueError(f"Unexpected mirror directory: {root}")
            if args.apply:
                lock_mirror(locks, root)
        prune(roots, args.apply)


def lock_mirror(locks, root):
    import os
    if os.name == "posix":
        import fcntl
        path = root / ".connect-release.lock"
        lock = locks.enter_context(os.fdopen(os.open(path, os.O_CREAT | os.O_WRONLY | os.O_NOFOLLOW, 0o644), "w"))
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)


def prune(roots, apply):
    if BACKUPS.resolve(strict=True) != BACKUPS:
        raise ValueError("Unexpected backup directory")
    snapshots = {}
    remove = set()
    for root in roots:
        paths = [root / "update.json"]
        if (root / "update-linux.json").exists():
            paths.append(root / "update-linux.json")
        snapshots.update((path, path.read_bytes()) for path in paths)
        keep, retired = cleanup_plan(root, BACKUPS, [json.loads(snapshots[path]) for path in paths])
        remove.update(retired)
        print(f"Keeping at {root}: " + "; ".join(f"{platform} {', '.join(sorted(values))}" for platform, values in keep.items() if values))
    for path in remove:
        if not path.is_symlink() and path.is_dir():
            if path.is_mount() or any(child.is_mount() for child in path.rglob("*") if not child.is_symlink()):
                raise ValueError(f"Unexpected mount in retired release: {path}")
    if any(snapshot != path.read_bytes() for path, snapshot in snapshots.items()):
        raise ValueError("Update manifest changed during retention planning")

    for path in sorted(remove):
        if not apply:
            print(f"Would remove {path}")
        elif not path.is_symlink() and path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink()
    print(f"{'Removed' if apply else 'Planned'} {len(remove)} obsolete release paths")


if __name__ == "__main__":
    main()
