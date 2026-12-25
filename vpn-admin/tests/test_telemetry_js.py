"""Behavior checks for telemetry's shared browser API helper."""

import shutil
import subprocess
from pathlib import Path

import pytest


NODE = shutil.which("node")
SCRIPT = Path(__file__).parents[1] / "static" / "js" / "telemetry.js"


@pytest.mark.skipif(NODE is None, reason="Node.js is unavailable")
def test_sensitive_api_step_up_redirect_is_not_reported_as_source_failure():
    check = r"""
const assert = require('node:assert/strict');
const fs = require('node:fs');
const source = fs.readFileSync(process.argv[1], 'utf8');
const start = source.indexOf('    async function fetchJson(path, query) {');
const end = source.indexOf('\n    function renderSources', start);
assert.ok(start >= 0 && end > start, 'telemetry API helper was not found');
const assigned = [];
const fetchJson = new Function('fetch', 'window', source.slice(start, end) + '\nreturn fetchJson;')(
  async () => ({
    status: 428,
    headers: {get: () => 'application/json'},
    json: async () => ({error: 'reauth_required', step_up_url: '/admin/security/step-up?next=%2Fadmin%2Ftelemetry'})
  }),
  {location: {origin: 'https://deytt.space', assign: url => assigned.push(url)}}
);
(async () => {
  await assert.rejects(fetchJson('/admin/api/telemetry/traffic', {}), error => error.message === 'reauth');
  assert.deepEqual(assigned, ['/admin/security/step-up?next=%2Fadmin%2Ftelemetry']);
})().catch(error => { console.error(error); process.exitCode = 1; });
"""
    result = subprocess.run(
        [NODE, "-e", check, str(SCRIPT)],
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
