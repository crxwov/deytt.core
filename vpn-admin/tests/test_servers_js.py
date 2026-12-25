"""Behavior checks for the server provisioning JavaScript."""

import shutil
import subprocess
from pathlib import Path

import pytest


NODE = shutil.which("node")
SCRIPT = Path(__file__).parents[1] / "static" / "js" / "servers.js"


@pytest.mark.skipif(NODE is None, reason="Node.js is unavailable")
@pytest.mark.parametrize(
    "status", ["failed", "interrupted", "verification_required", "unknown"]
)
def test_terminal_job_status_stops_polling(status):
    check = r"""
const assert = require('node:assert/strict');
const fs = require('node:fs');
const source = fs.readFileSync(process.argv[1], 'utf8');
const start = source.indexOf('    async function poll(jobId) {');
const end = source.indexOf('\n    if (form) form.addEventListener', start);
assert.ok(start >= 0 && end > start, 'server job poller was not found');
const status = process.argv[2];
const job = {status, step: 'done', progress: 100, messages: [], error: 'verify node'};
const elements = {
  jobBox: {classList: {add() {}}},
  jobStep: {},
  jobProgress: {style: {}},
  jobPercent: {},
  jobLog: {}
};
const document = {getElementById(id) { return elements[id]; }};
const button = {disabled: true, textContent: ''};
let calls = 0;
let notice;
const poll = new Function(
  'fetch', 'document', 'showToast', 'setTimeout', 'button',
  source.slice(start, end) + '\nreturn poll;'
)(
  async () => {
    calls++;
    if (calls > 1) throw new Error('poller did not stop');
    return {json: async () => job};
  },
  document,
  (message, type) => { notice = {message, type}; },
  callback => callback(),
  button
);
(async () => {
  await poll('job-1');
  assert.equal(calls, 1);
  assert.equal(button.disabled, false);
  assert.equal(notice.message, job.error);
  assert.equal(notice.type, 'error');
})().catch(error => { console.error(error); process.exitCode = 1; });
"""
    result = subprocess.run(
        [NODE, "-e", check, str(SCRIPT), status],
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr


@pytest.mark.skipif(NODE is None, reason="Node.js is unavailable")
def test_server_services_initialize_without_owner_provision_form():
    check = r"""
const assert = require('node:assert/strict');
const fs = require('node:fs');
const source = fs.readFileSync(process.argv[1], 'utf8');
let requested = '';
const card = {
  dataset: {serverId: '42'},
  querySelector() { return {textContent: '', className: '', title: ''}; },
  querySelectorAll() { return []; }
};
const document = {
  getElementById() { return null; },
  querySelectorAll(selector) {
    assert.equal(selector, '[data-server-id]');
    return [card];
  }
};
const fetch = async url => {
  requested = url;
  return {ok: true, json: async () => ({mode: 'ssh', services: []})};
};
new Function('document', 'fetch', 'getCsrfToken', 'showToast', 'confirm', source)(
  document, fetch, () => 'csrf', () => {}, () => true
);
setImmediate(() => {
  assert.equal(requested, '/admin/api/servers/42/services');
});
"""
    result = subprocess.run(
        [NODE, "-e", check, str(SCRIPT)],
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr


@pytest.mark.skipif(NODE is None, reason="Node.js is unavailable")
def test_service_restart_redirects_network_operator_to_fresh_mfa():
    check = r"""
const assert = require('node:assert/strict');
const fs = require('node:fs');
const source = fs.readFileSync(process.argv[1], 'utf8');
const start = source.indexOf('    async function restart(card, button) {');
const end = source.indexOf('\n    async function poll(jobId)', start);
assert.ok(start >= 0 && end > start, 'service restart action was not found');
const assigned = [];
const card = {dataset: {serverId: '42'}};
const row = {dataset: {serviceId: 'xray'}};
const button = {disabled: false, closest: () => row};
const restart = new Function(
  'fetch', 'getCsrfToken', 'showToast', 'confirm', 'refreshServices', 'window',
  source.slice(start, end) + '\nreturn restart;'
)(
  async () => ({ok: false, status: 428, json: async () => ({
    error: 'reauth_required', step_up_url: '/admin/security/step-up?next=%2Fadmin%2Fservers'
  })}),
  () => 'csrf', () => {}, () => true, async () => {},
  {location: {assign: url => assigned.push(url)}}
);
(async () => {
  await restart(card, button);
  assert.deepEqual(assigned, ['/admin/security/step-up?next=%2Fadmin%2Fservers']);
})().catch(error => { console.error(error); process.exitCode = 1; });
"""
    result = subprocess.run(
        [NODE, "-e", check, str(SCRIPT)],
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr

@pytest.mark.skipif(NODE is None, reason="Node.js is unavailable")
def test_dns_update_redirects_to_fresh_mfa_and_keeps_ambiguous_jobs_locked():
    check = r"""
const assert = require('node:assert/strict');
const fs = require('node:fs');
const source = fs.readFileSync(process.argv[1], 'utf8');
const start = source.indexOf('    async function updateDns(panel) {');
const end = source.indexOf('\n    async function poll(jobId)', start);
assert.ok(start >= 0 && end > start, 'DNS update action was not found');
const assigned = [];
const button = {disabled: false};
const status = {textContent: ''};
const form = {elements: {address: {value: '2.3.4.5'}}};
const card = {dataset: {serverId: '42'}};
const panel = {
  dataset: {edgeName: 'fi.edge.deytt.space', trojanName: 'tr-fi.deytt.space', revision: 'a'.repeat(64), valid: 'true', jobActive: 'false'},
  closest: () => card,
  querySelector: selector => selector === '[data-dns-form]' ? form : selector === '[data-dns-submit]' ? button : status
};
const updateDns = new Function(
  'fetch', 'getCsrfToken', 'showToast', 'confirm', 'window', 'refreshDns', 'pollDnsJob',
  source.slice(start, end) + '\nreturn updateDns;'
)(
  async () => ({ok: false, status: 428, json: async () => ({step_up_url: '/admin/security/step-up?next=%2Fadmin%2Fservers'})}),
  () => 'csrf', () => {}, () => true, {location: {assign: url => assigned.push(url)}},
  async () => {}, async () => {}
);
(async () => {
  await updateDns(panel);
  assert.deepEqual(assigned, ['/admin/security/step-up?next=%2Fadmin%2Fservers']);
  assert.equal(button.disabled, true);
})().catch(error => { console.error(error); process.exitCode = 1; });
"""
    result = subprocess.run(
        [NODE, "-e", check, str(SCRIPT)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
