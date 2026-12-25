import { strict as assert } from 'node:assert';
import test from 'node:test';
import { streams, packetPoint, daytiPose } from '../src/lib/connectMotion.js';

test('five packets per stream follow the recorded arcs, with download reversed', () => {
  for (const stream of streams) {
    const points = Array.from({ length: 5 }, (_, i) => packetPoint(stream, 0, i));
    assert.equal(new Set(points.map(p => p.x)).size, 5);
    const start = stream.duration * (1 - stream.phase);
    const a = packetPoint(stream, start + 1, 0);
    const b = packetPoint(stream, start + stream.duration / 2, 0);
    assert.equal(a.x > b.x, stream.reverse);
    assert.ok(Math.abs(b.x - 424) < 1);
    assert.ok(Math.abs(b.y - stream.midpoint) < 1);
    assert.ok(a.y > b.y);
  }
});

test('Dayti alternates walk frames and rests before reversing', () => {
  assert.notEqual(daytiPose(130, 800).frame, daytiPose(260, 800).frame);
  assert.equal(daytiPose(8200, 800).frame, 0);
  assert.equal(daytiPose(9800, 800).direction, -1);
  for (let t = 0; t < 20000; t += 61) {
    const { x } = daytiPose(t, 800);
    assert.ok(x >= 0 && x <= 800);
  }
});
