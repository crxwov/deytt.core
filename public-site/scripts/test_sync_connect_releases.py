import base64
import contextlib
import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import sync_connect_releases as sync


class AndroidMirrorTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.dest = Path(temporary.name)
        self.apk = b"new apk"
        self.sha256 = hashlib.sha256(self.apk).hexdigest()
        self.tag = "connect./0.11.165"
        self.asset = {
            "name": "app-universal-release.apk",
            "size": len(self.apk),
            "digest": f"sha256:{self.sha256}",
            "browser_download_url": "https://example.test/app.apk",
        }
        self.canonical = self.dest / self.asset["name"]
        self.versioned = self.dest / "deytt-connect-0.11.165.apk"
        self.manifest = self.dest / "update.json"
        self.enterContext(patch.object(sync, "fetch_github_release", return_value={
            "tag_name": self.tag, "assets": [self.asset],
        }))
        self.download = self.enterContext(patch.object(
            sync.urllib.request, "urlopen", side_effect=lambda *_args, **_kwargs: io.BytesIO(self.apk),
        ))
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))

    def test_replaces_same_size_old_apks_and_pins_versioned_url(self):
        self.canonical.write_bytes(b"old apk")
        self.versioned.write_bytes(b"old apk")

        sync.sync_from_github(str(self.dest), self.tag)
        sync.sync_from_github(str(self.dest), self.tag)

        manifest = json.loads(self.manifest.read_bytes())
        self.assertEqual(manifest["apk_sha256"], self.sha256)
        self.assertTrue(manifest["apk_url"].endswith(f"/{self.versioned.name}"))
        self.assertEqual(self.canonical.read_bytes(), self.apk)
        self.assertEqual(self.versioned.read_bytes(), self.apk)
        self.download.assert_called_once()

    def test_bad_download_preserves_existing_manifest(self):
        self.manifest.write_bytes(b'{"version":"0.11.164"}')
        self.asset["digest"] = "sha256:" + "0" * 64

        with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
            sync.sync_from_github(str(self.dest), self.tag)

        self.assertEqual(self.manifest.read_bytes(), b'{"version":"0.11.164"}')
        self.assertFalse(self.versioned.exists())
        self.assertFalse(self.canonical.exists())
        self.assertEqual(list(self.dest.glob("*.tmp")), [])

    def test_writes_windows_msi_signature_from_release_body_and_cli(self):
        msi_bytes = b"fake msi"
        sig_b64 = base64.b64encode(b"\x42" * 64).decode("ascii")
        msi_asset = {
            "name": "connect-windows-0.11.165.msi",
            "size": len(msi_bytes),
            "browser_download_url": "https://example.test/connect.msi",
        }
        with patch.object(sync, "fetch_github_release", return_value={
            "tag_name": self.tag,
            "body": f"обновление\n\nmsi-sig:{sig_b64}\n",
            "assets": [self.asset, msi_asset],
        }), patch.object(
            sync.urllib.request,
            "urlopen",
            side_effect=lambda req, *_args, **_kwargs: io.BytesIO(
                msi_bytes if req.full_url.endswith(".msi") else self.apk
            ),
        ):
            sync.sync_from_github(str(self.dest), self.tag)

        manifest = json.loads(self.manifest.read_bytes())
        self.assertEqual(manifest["windows_msi_signature"], sig_b64)

        override_sig = base64.b64encode(b"\x99" * 64).decode("ascii")
        sync.sync_from_github(str(self.dest), self.tag, msi_signature=override_sig)
        manifest = json.loads(self.manifest.read_bytes())
        self.assertEqual(manifest["windows_msi_signature"], override_sig)

    def test_preserves_existing_windows_msi_signature_on_android_only_sync(self):
        existing_sig = base64.b64encode(b"\x24" * 64).decode("ascii")
        self.manifest.write_text(json.dumps({
            "version": "0.11.164",
            "windows_msi_url": "https://deytt.space/connect/releases/connect-windows-0.11.164.msi",
            "windows_msi_size": 123,
            "windows_msi_sha256": "a" * 64,
            "windows_msi_signature": existing_sig,
        }), encoding="utf-8")

        sync.sync_from_github(str(self.dest), self.tag)
        manifest = json.loads(self.manifest.read_bytes())
        self.assertEqual(manifest["windows_msi_signature"], existing_sig)

        local_apk = self.dest / "local.apk"
        local_apk.write_bytes(b"local apk")
        sync.sync_local_apk(str(self.dest), str(local_apk), "0.11.166")
        manifest = json.loads(self.manifest.read_bytes())
        self.assertEqual(manifest["windows_msi_signature"], existing_sig)
