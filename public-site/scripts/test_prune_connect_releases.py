import hashlib
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

import prune_connect_releases as retention


class RetentionTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.mirror = self.root / "mirror"
        self.mirror.mkdir()
        self.backups = self.root / "backups"
        self.backups.mkdir()
        self.enterContext(patch.multiple(retention, MIRROR=self.mirror, ALTERNATE_MIRROR=self.root / "other", BACKUPS=self.backups))

    def create(self, name, payload=b"installer", old=False):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload)
        if old:
            os.utime(path, (0, 0))
            os.utime(path.parent, (0, 0))
        return path

    def manifest(self, android="0.11.100", windows="DEYTTConnect-Windows-0.11.101.msi"):
        data = {"version": android}
        for field, name in (("apk", retention.APK_ALIAS), ("windows_msi", windows)):
            data[f"{field}_url"] = f"https://deytt.space/connect/releases/{name}"
            data[f"{field}_size"] = len(b"installer")
            data[f"{field}_sha256"] = hashlib.sha256(b"installer").hexdigest()
            self.create(f"mirror/{name}")
        self.create(f"mirror/deytt-connect-{android}.apk")
        self.create("mirror/update.json", json.dumps(data).encode())

    def run_prune(self, apply=False):
        arguments = ["prune"] + (["--apply"] if apply else [])
        with patch("sys.argv", arguments), redirect_stdout(StringIO()):
            retention.main()

    def test_keeps_current_and_two_newest_for_each_platform(self):
        self.manifest()
        keep = [self.create(f"mirror/{name}") for name in (
            "deytt-connect-0.11.100.apk", "deytt-connect-0.11.101.apk",
            "DEYTTConnect-Windows-0.11.100.msi", "DEYTTConnect-Windows-0.11.101.msi.sha256",
            "notes.txt", ".connect-release.lock", ".stage-connect-0.11.102/build.apk",
        )]
        remove = [self.create(f"mirror/{name}", old=True) for name in (
            "deytt-connect-0.11.98.apk", "deytt-connect-0.11.98.apk.sha256",
            "DEYTTConnect-Windows-0.11.99.msi", "deytt-connect-0.11.83-portable.zip",
            retention.ZIP_ALIAS, "v0.11.73/app-universal-release.apk", ".stage-connect-0.11.98/build.apk",
        )]
        remove.append(self.create("backups/connect-release-android-0.11.99-20261203/backup/app-universal-release.apk", old=True))
        metadata = self.create("backups/connect-release-android-0.11.99-20261203/prepared.json")
        self.run_prune()
        self.assertTrue(all(path.exists() for path in remove))
        self.run_prune(apply=True)
        self.assertTrue(all(path.exists() for path in keep + [metadata]))
        self.assertFalse(any(path.exists() for path in remove))
        self.run_prune(apply=True)

    def test_mismatched_current_asset_aborts_before_any_deletion(self):
        self.manifest()
        self.create("mirror/app-universal-release.apk", b"wrong payload")
        previous = self.create("mirror/deytt-connect-0.11.97.apk")
        self.create("mirror/deytt-connect-0.11.98.apk")
        with self.assertRaisesRegex(ValueError, "does not match the manifest"):
            self.run_prune(apply=True)
        self.assertTrue(previous.exists())

    def test_requires_promotion_before_removing_an_advertised_old_release(self):
        self.manifest(android="0.11.98")
        retired = self.create("mirror/deytt-connect-0.11.97.apk")
        self.create("mirror/deytt-connect-0.11.99.apk")
        self.create("mirror/deytt-connect-0.11.100.apk")
        with self.assertRaisesRegex(ValueError, "Promote a newer installer"):
            self.run_prune(apply=True)
        self.assertTrue(retired.exists())

    def test_linux_manifest_keeps_current_packages_without_android(self):
        latest = self.create("mirror/deytt-connect_0.11.101_amd64.deb")
        previous = self.create("mirror/deytt-connect-0.11.100-1.x86_64.rpm")
        older = self.create("mirror/deytt-connect-0.11.99-1-x86_64.pkg.tar.zst")
        self.create("mirror/update.json", json.dumps({
            "version": "0.11.101", "deb_url": f"https://deytt.space/connect/releases/{latest.name}",
            "deb_sha256": hashlib.sha256(b"installer").hexdigest(),
        }).encode())
        self.run_prune(apply=True)
        self.assertTrue(latest.exists() and previous.exists())
        self.assertFalse(older.exists())
