#!/usr/bin/env python3
"""
Sync deytt.connect releases to local server storage for reliable high-speed in-app updates.
Bypasses GitHub release download blocks and rate limits for Russian end-users.

Usage:
    python3 sync_connect_releases.py [--dest-dir /var/www/html/connect/releases] [--tag connect./0.11.83]
    python3 sync_connect_releases.py --apk-file /path/to/app-universal-release.apk --version 0.11.83
"""

import argparse
import base64
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import urllib.request

GITHUB_REPO = "crxwov/deytt.connect"
DEFAULT_DEST_DIR = "/var/www/html/connect/releases"
PRESERVED_WINDOWS_KEYS = (
    "windows_msi_url",
    "windows_msi_size",
    "windows_msi_sha256",
    "windows_msi_signature",
    "windows_zip_url",
    "windows_zip_size",
    "windows_zip_sha256",
)
_INLINE_MSI_SIG_RE = re.compile(r"\bmsi-sig:([A-Za-z0-9+/=]{86,92})(?![A-Za-z0-9+/=])")


def validate_ed25519_signature(raw_sig: str) -> str:
    """Validate and normalize a base64-encoded 64-byte Ed25519 signature."""
    cleaned = raw_sig.strip()
    decoded = base64.b64decode(cleaned, validate=True)
    if len(decoded) != 64:
        raise ValueError(f"Expected 64-byte Ed25519 signature, got {len(decoded)} bytes")
    return base64.b64encode(decoded).decode("ascii")


def extract_msi_signature(release: dict, msi_name: str | None, assets: list) -> str | None:
    if msi_name:
        sig_asset_name = f"{msi_name}.sig"
        sig_asset = next((a for a in assets if a.get("name") == sig_asset_name), None)
        if sig_asset and sig_asset.get("browser_download_url"):
            req = urllib.request.Request(
                sig_asset["browser_download_url"],
                headers={"User-Agent": "deytt-release-syncer/1.0"},
            )
            with urllib.request.urlopen(req, timeout=30) as resp:
                raw = resp.read(1025)
            if len(raw) > 1024:
                raise ValueError(f"Signature asset {sig_asset_name} exceeds 1 KB limit")
            return validate_ed25519_signature(raw.decode("ascii"))
    body = release.get("body") or ""
    match = _INLINE_MSI_SIG_RE.search(body)
    if match:
        return validate_ed25519_signature(match.group(1))
    return None


def calculate_sha256(file_path: str) -> str:
    h = hashlib.sha256()
    with open(file_path, "rb") as f:
        while True:
            chunk = f.read(64 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest().lower()


def list_github_releases() -> list:
    # Note: GitHub's /releases/latest endpoint deliberately excludes all prereleases.
    # Query ordered releases to find the newest non-draft release (including prereleases).
    url = f"https://api.github.com/repos/{GITHUB_REPO}/releases?per_page=10"
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "deytt-release-syncer/1.0",
        },
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_github_release(tag: str = None) -> dict:
    if tag:
        url = f"https://api.github.com/repos/{GITHUB_REPO}/releases/tags/{tag}"
        req = urllib.request.Request(
            url,
            headers={
                "Accept": "application/vnd.github+json",
                "User-Agent": "deytt-release-syncer/1.0",
            },
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode("utf-8"))

    for r in list_github_releases():
        if not r.get("draft", True):
            return r
    raise ValueError("No published release found in repository")


def match_apk_asset(assets: list):
    apk_asset = None
    for a in assets:
        name = a.get("name", "")
        if name == "app-universal-release.apk" or (name.startswith("app-") and name.endswith("-release.apk")):
            apk_asset = a
            if "universal" in name:
                break
    return apk_asset


def copy_apk_atomically(source: str, destination: str):
    if os.path.exists(destination) and os.path.samefile(source, destination):
        return
    with tempfile.NamedTemporaryFile(delete=False, dir=os.path.dirname(destination), suffix=".tmp") as tmp:
        tmp_path = tmp.name
    try:
        shutil.copyfile(source, tmp_path)
        os.chmod(tmp_path, 0o644)
        os.replace(tmp_path, destination)
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)


def download_asset(
    asset_url: str, dest_path: str, expected_size: int = None, expected_sha256: str = None
) -> tuple[int, str]:
    dest_dir = os.path.dirname(dest_path)
    os.makedirs(dest_dir, exist_ok=True)
    with tempfile.NamedTemporaryFile(delete=False, dir=dest_dir, suffix=".tmp") as tmp_file:
        tmp_path = tmp_file.name
    try:
        req = urllib.request.Request(asset_url, headers={"User-Agent": "deytt-release-syncer/1.0"})
        with urllib.request.urlopen(req, timeout=180) as stream, open(tmp_path, "wb") as tmp_file:
            shutil.copyfileobj(stream, tmp_file)

        actual_size = os.path.getsize(tmp_path)
        if expected_size and actual_size != expected_size:
            raise ValueError(f"Size mismatch: expected {expected_size}, got {actual_size}")
        sha256 = calculate_sha256(tmp_path)
        if expected_sha256 and sha256 != expected_sha256:
            raise ValueError(f"SHA-256 mismatch for {os.path.basename(dest_path)}")

        os.chmod(tmp_path, 0o644)
        os.replace(tmp_path, dest_path)
        return actual_size, sha256
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)


def sync_from_github(
    dest_dir: str,
    tag: str = None,
    msi_signature: str = None,
    msi_sig_file: str = None,
):
    print(f"Fetching release metadata from GitHub ({tag or 'latest'})...")
    release = fetch_github_release(tag)
    tag_name = release.get("tag_name", "")
    version = tag_name.replace("connect./", "").replace("connect/", "").replace("v", "")
    print(f"Found release: {tag_name} (version {version})")

    os.makedirs(dest_dir, exist_ok=True)
    assets = release.get("assets", [])

    # 1. Android Universal APK
    # Android and Windows releases are cut separately (connect./x vs vX), so the
    # newest release may be Windows-only. Take the APK from the newest release
    # that still ships a compatible one and keep update.json on the Android channel.
    apk_asset = match_apk_asset(assets)
    apk_release = release
    if not apk_asset:
        for r in list_github_releases():
            if r.get("draft", True) or r.get("tag_name", "") == tag_name:
                continue
            candidate = match_apk_asset(r.get("assets", []))
            if candidate:
                apk_release = r
                apk_asset = candidate
                break

    if not apk_asset:
        print("❌ No compatible release APK found in GitHub assets!")
        sys.exit(1)

    apk_tag = apk_release.get("tag_name", "")
    apk_version = apk_tag.replace("connect./", "").replace("connect/", "").replace("v", "")
    if apk_tag != tag_name:
        print(f"Android APK source release: {apk_tag} (version {apk_version})")

    apk_url = apk_asset.get("browser_download_url")
    apk_size = apk_asset.get("size")
    expected_apk_sha256 = (apk_asset.get("digest") or "").removeprefix("sha256:").lower()
    canonical_apk = os.path.join(dest_dir, "app-universal-release.apk")
    versioned_apk = os.path.join(dest_dir, f"deytt-connect-{apk_version}.apk")

    if (expected_apk_sha256 and os.path.isfile(versioned_apk)
            and (not apk_size or os.path.getsize(versioned_apk) == apk_size)
            and calculate_sha256(versioned_apk) == expected_apk_sha256):
        actual_apk_size = os.path.getsize(versioned_apk)
        apk_sha256 = expected_apk_sha256
        print(f"APK already verified ({actual_apk_size} bytes), skipping download.")
    else:
        print(f"Downloading Android APK from {apk_url} ({apk_size} bytes)...")
        actual_apk_size, apk_sha256 = download_asset(apk_url, versioned_apk, apk_size, expected_apk_sha256)

    if not os.path.isfile(canonical_apk) or calculate_sha256(canonical_apk) != apk_sha256:
        copy_apk_atomically(versioned_apk, canonical_apk)
    print(f"✅ Saved APK: {canonical_apk} & {versioned_apk} (SHA-256: {apk_sha256})")

    # 2. Windows MSI (optional)
    msi_asset = None
    for a in assets:
        name = a.get("name", "")
        if name.endswith(".msi"):
            msi_asset = a
            break

    msi_size, msi_sha256, msi_name = None, None, None
    if msi_asset:
        msi_name = msi_asset.get("name")
        msi_url = msi_asset.get("browser_download_url")
        dest_msi = os.path.join(dest_dir, msi_name)
        msi_expected = msi_asset.get("size")
        if msi_expected and os.path.isfile(dest_msi) and os.path.getsize(dest_msi) == msi_expected:
            msi_size = msi_expected
            msi_sha256 = calculate_sha256(dest_msi)
            print(f"Windows MSI already current: {dest_msi}, skipping download.")
        else:
            print(f"Downloading Windows MSI {msi_name} ({msi_expected} bytes)...")
            try:
                msi_size, msi_sha256 = download_asset(msi_url, dest_msi, msi_expected)
                print(f"✅ Saved Windows MSI: {dest_msi} (SHA-256: {msi_sha256})")
            except Exception as e:
                print(f"⚠️ Failed to download Windows MSI: {e}")

    # 3. Windows ZIP (optional)
    zip_asset = None
    for a in assets:
        name = a.get("name", "")
        if name.endswith(".zip") and ("portable" in name or "windows" in name):
            zip_asset = a
            break

    zip_size, zip_sha256, zip_name = None, None, None
    if zip_asset:
        zip_name = zip_asset.get("name")
        zip_url = zip_asset.get("browser_download_url")
        dest_zip = os.path.join(dest_dir, zip_name)
        zip_expected = zip_asset.get("size")
        if zip_expected and os.path.isfile(dest_zip) and os.path.getsize(dest_zip) == zip_expected:
            zip_size = zip_expected
            zip_sha256 = calculate_sha256(dest_zip)
            print(f"Windows ZIP already current: {dest_zip}, skipping download.")
        else:
            print(f"Downloading Windows ZIP {zip_name} ({zip_expected} bytes)...")
            try:
                zip_size, zip_sha256 = download_asset(zip_url, dest_zip, zip_expected)
                # Also create standard alias deytt-connect-windows-x64.zip
                standard_zip = os.path.join(dest_dir, "deytt-connect-windows-x64.zip")
                shutil.copy2(dest_zip, standard_zip)
                os.chmod(standard_zip, 0o644)
                print(f"✅ Saved Windows ZIP: {dest_zip} & {standard_zip} (SHA-256: {zip_sha256})")
            except Exception as e:
                print(f"⚠️ Failed to download Windows ZIP: {e}")

    # 4. Atomic update.json
    resolved_msi_sig = None
    if msi_signature:
        resolved_msi_sig = validate_ed25519_signature(msi_signature)
    elif msi_sig_file:
        with open(msi_sig_file, "r", encoding="ascii") as sig_f:
            resolved_msi_sig = validate_ed25519_signature(sig_f.read())
    elif msi_name and msi_sha256:
        try:
            resolved_msi_sig = extract_msi_signature(release, msi_name, assets)
        except Exception as e:
            print(f"⚠️ Failed to extract Windows MSI signature: {e}")

    update_data = {
        "version": apk_version,
        "tag": apk_tag,
        "page_url": "https://deytt.space/download/",
        "apk_url": f"https://deytt.space/connect/releases/{os.path.basename(versioned_apk)}",
        "apk_size": actual_apk_size,
        "apk_sha256": apk_sha256,
    }
    if msi_name and msi_sha256:
        update_data["windows_msi_url"] = f"https://deytt.space/connect/releases/{msi_name}"
        update_data["windows_msi_size"] = msi_size
        update_data["windows_msi_sha256"] = msi_sha256
    if resolved_msi_sig:
        update_data["windows_msi_signature"] = resolved_msi_sig
    if zip_name and zip_sha256:
        update_data["windows_zip_url"] = f"https://deytt.space/connect/releases/{zip_name}"
        update_data["windows_zip_size"] = zip_size
        update_data["windows_zip_sha256"] = zip_sha256

    update_json_path = os.path.join(dest_dir, "update.json")
    if os.path.isfile(update_json_path):
        try:
            with open(update_json_path, "r", encoding="utf-8") as f:
                existing_update = json.load(f)
            for key in PRESERVED_WINDOWS_KEYS:
                if key not in update_data and key in existing_update:
                    update_data[key] = existing_update[key]
        except Exception as e:
            print(f"⚠️ Failed to preserve existing Windows fields: {e}")

    with tempfile.NamedTemporaryFile("w", delete=False, dir=dest_dir, suffix=".tmp") as tmp_json:
        json.dump(update_data, tmp_json, indent=2)
        tmp_json_path = tmp_json.name

    os.chmod(tmp_json_path, 0o644)
    os.replace(tmp_json_path, update_json_path)
    print(f"✅ Updated {update_json_path} successfully!")


def sync_local_apk(dest_dir: str, apk_path: str, version: str):
    if not os.path.isfile(apk_path):
        print(f"❌ File not found: {apk_path}")
        sys.exit(1)

    os.makedirs(dest_dir, exist_ok=True)
    canonical_apk = os.path.join(dest_dir, "app-universal-release.apk")
    versioned_apk = os.path.join(dest_dir, f"deytt-connect-{version}.apk")

    print(f"Copying {apk_path} to {canonical_apk} and {versioned_apk}...")
    copy_apk_atomically(apk_path, versioned_apk)
    copy_apk_atomically(versioned_apk, canonical_apk)

    size = os.path.getsize(versioned_apk)
    sha256 = calculate_sha256(versioned_apk)
    tag = f"connect./{version}"

    update_data = {
        "version": version,
        "tag": tag,
        "page_url": "https://deytt.space/download/",
        "apk_url": f"https://deytt.space/connect/releases/{os.path.basename(versioned_apk)}",
        "apk_size": size,
        "apk_sha256": sha256,
    }

    update_json_path = os.path.join(dest_dir, "update.json")
    if os.path.isfile(update_json_path):
        try:
            with open(update_json_path, "r", encoding="utf-8") as f:
                existing_update = json.load(f)
            for key in PRESERVED_WINDOWS_KEYS:
                if key not in update_data and key in existing_update:
                    update_data[key] = existing_update[key]
        except Exception as e:
            print(f"⚠️ Failed to preserve existing Windows fields: {e}")

    with tempfile.NamedTemporaryFile("w", delete=False, dir=dest_dir, suffix=".tmp") as tmp_json:
        json.dump(update_data, tmp_json, indent=2)
        tmp_json_path = tmp_json.name

    os.chmod(tmp_json_path, 0o644)
    os.replace(tmp_json_path, update_json_path)
    print(f"✅ Local sync complete: {update_json_path} (version {version}, size {size}, sha256 {sha256})")


def main():
    parser = argparse.ArgumentParser(description="Sync deytt.connect releases to local server storage")
    parser.add_argument("--dest-dir", default=DEFAULT_DEST_DIR, help="Destination directory (default: /var/www/html/connect/releases)")
    parser.add_argument("--tag", default=None, help="GitHub release tag (e.g. connect./0.11.83)")
    parser.add_argument("--apk-file", default=None, help="Path to local APK file to sync")
    parser.add_argument("--version", default=None, help="Version string when syncing local APK (e.g. 0.11.83)")
    parser.add_argument("--msi-signature", default=None, help="Base64 Ed25519 signature for the Windows MSI")
    parser.add_argument("--msi-sig-file", default=None, help="Path to detached .sig file for the Windows MSI")

    args = parser.parse_args()

    if args.apk_file:
        if not args.version:
            print("❌ --version is required when using --apk-file")
            sys.exit(1)
        sync_local_apk(args.dest_dir, args.apk_file, args.version)
    else:
        sync_from_github(
            args.dest_dir,
            args.tag,
            msi_signature=args.msi_signature,
            msi_sig_file=args.msi_sig_file,
        )


if __name__ == "__main__":
    main()
