"""Run the real shell hook with disposable certificates and stub services."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

HOOK = Path(__file__).resolve().parents[1] / 'server-configs/hysteria/deploy-auto-pick-certificate.sh'


class CertificateHookTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.lineage = self.root / 'auto.deytt.space'
        self.lineage.mkdir()
        self.actions = self.root / 'actions'
        bin_dir = self.root / 'bin'
        bin_dir.mkdir()
        for name in ('install', 'systemctl', 'nginx'):
            stub = bin_dir / name
            stub.write_text('#!/bin/sh\nprintf "%s\\n" "$0 $*" >> "$ACTIONS"\n')
            stub.chmod(0o755)
        self.env = dict(os.environ, PATH=str(bin_dir) + os.pathsep + os.environ['PATH'],
                        ACTIONS=str(self.actions), RENEWED_LINEAGE=str(self.lineage),
                        AUTO_PICK_LINEAGE=str(self.lineage),
                        AUTO_PICK_EDGES_CONF=str(self.root / 'no-edges'))

    def issue(self, directory, hostname):
        subprocess.run(['openssl', 'req', '-x509', '-newkey', 'ec',
                        '-pkeyopt', 'ec_paramgen_curve:P-256', '-nodes', '-days', '3',
                        '-subj', f'/CN={hostname}', '-addext', f'subjectAltName=DNS:{hostname}',
                        '-keyout', str(directory / 'privkey.pem'),
                        '-out', str(directory / 'fullchain.pem')],
                       check=True, capture_output=True)

    def run_hook(self):
        return subprocess.run(['sh', str(HOOK)], env=self.env, capture_output=True, text=True)

    def test_unrelated_renewal_does_not_write_or_restart(self):
        other = self.root / 'other.example'
        other.mkdir()
        self.issue(other, 'other.example')
        self.env['RENEWED_LINEAGE'] = str(other)
        self.assertEqual(self.run_hook().returncode, 0)
        self.assertFalse(self.actions.exists())

    def test_wrong_hostname_rejected_before_install(self):
        self.issue(self.lineage, 'other.example')
        self.assertNotEqual(self.run_hook().returncode, 0)
        self.assertFalse(self.actions.exists())

    def test_mismatched_key_rejected_before_install(self):
        self.issue(self.lineage, 'auto.deytt.space')
        other = self.root / 'other'
        other.mkdir()
        self.issue(other, 'auto.deytt.space')
        (self.lineage / 'privkey.pem').write_bytes((other / 'privkey.pem').read_bytes())
        self.assertNotEqual(self.run_hook().returncode, 0)
        self.assertFalse(self.actions.exists())

    def test_valid_pair_installed_and_reloaded(self):
        self.issue(self.lineage, 'auto.deytt.space')
        result = self.run_hook()
        self.assertEqual(result.returncode, 0, result.stderr)
        recorded = self.actions.read_text()
        self.assertEqual(recorded.count('install -o root -g hysteria -m 0640'), 2)
        self.assertIn('nginx -t', recorded)
        self.assertIn('systemctl reload nginx', recorded)

    def test_malformed_certificate_rejected_before_install(self):
        (self.lineage / 'fullchain.pem').write_text('invalid\n')
        self.assertNotEqual(self.run_hook().returncode, 0)
        self.assertFalse(self.actions.exists())

    def test_expiring_certificate_rejected_before_install(self):
        self.issue(self.lineage, 'auto.deytt.space')
        expired = self.lineage / 'expired.pem'
        subprocess.run(['openssl', 'x509', '-in', str(self.lineage / 'fullchain.pem'),
                        '-signkey', str(self.lineage / 'privkey.pem'), '-days', '0',
                        '-out', str(expired)], check=True, capture_output=True)
        (self.lineage / 'fullchain.pem').write_bytes(expired.read_bytes())
        self.assertNotEqual(self.run_hook().returncode, 0)
        self.assertFalse(self.actions.exists())


if __name__ == '__main__':
    unittest.main(verbosity=2)
