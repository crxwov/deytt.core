"""Behavior checks for the dashboard's plain JavaScript."""

import shutil
import subprocess
from pathlib import Path

import pytest


NODE = shutil.which("node")
SCRIPT = Path(__file__).parents[1] / "static" / "js" / "dashboard.js"


@pytest.mark.skipif(NODE is None, reason="Node.js is unavailable")
def test_system_stats_error_does_not_refresh_stale_values():
    check = r"""
const assert = require('node:assert/strict');
const fs = require('node:fs');
const source = fs.readFileSync(process.argv[1], 'utf8');
const start = source.indexOf('    async function loadSystemStats() {');
const end = source.indexOf("\n    document.getElementById('refreshSystem')", start);
assert.ok(start >= 0 && end > start, 'system stats loader was not found');
const updates = {};
const loader = new Function(
  'fetch', 'setText', 'updateMeter', 'localizeDuration', 'console',
  source.slice(start, end) + '\nreturn loadSystemStats;'
)(
  async () => ({
    ok: true,
    json: async () => ({
      cpu_percent: 12,
      ram_percent: 34,
      disk_percent: 56,
      error: 'uptime command failed'
    })
  }),
  (id, value) => { updates[id] = value; },
  () => {},
  value => value,
  { error: () => {} }
);
loader().then(() => {
  assert.match(updates.systemSource, /^источник недоступен/);
  assert.equal(updates.sysCpu, '—');
  assert.equal(updates.sysUptime, '—');
}).catch(error => {
  console.error(error);
  process.exitCode = 1;
});
"""
    result = subprocess.run(
        [NODE, "-e", check, str(SCRIPT)],
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
