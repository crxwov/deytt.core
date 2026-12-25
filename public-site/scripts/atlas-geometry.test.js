import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import { buildAtlasGeometry } from '../src/lib/atlasGeometry.js';

const here = path.dirname(fileURLToPath(import.meta.url));
const rawLand = JSON.parse(readFileSync(path.join(here, '../src/assets/atlas-land.json'), 'utf8'));

test('buildAtlasGeometry preserves full 6517-vert continent rings and crisp small tier', () => {
  const rawVerts = rawLand.reduce((acc, ring) => acc + ring.length / 2, 0);
  const geom = buildAtlasGeometry(rawLand);

  let fullVerts = 0;
  for (const ring of geom.full.rings) {
    assert.ok(ring instanceof Float32Array);
    assert.equal(ring.length % 3, 0);
    fullVerts += ring.length / 3;
  }

  let smallVerts = 0;
  for (const ring of geom.small.rings) {
    assert.ok(ring instanceof Float32Array);
    assert.equal(ring.length % 3, 0);
    smallVerts += ring.length / 3;
  }

  assert.equal(fullVerts, rawVerts);
  assert.ok(fullVerts >= 6000);
  assert.ok(smallVerts >= 2000 && smallVerts <= 5500, `unexpected smallVerts: ${smallVerts}`);
});

test('buildAtlasGeometry preserves all verified land dots and fine graticule', () => {
  const geom = buildAtlasGeometry(rawLand);

  assert.ok(geom.full.dots instanceof Float32Array);
  assert.equal(geom.full.dots.length % 3, 0);
  assert.ok(geom.full.dots.length >= 1000 * 3, `expected >= 3000 floats, got ${geom.full.dots.length}`);

  assert.ok(geom.small.dots instanceof Float32Array);
  assert.equal(geom.small.dots.length % 3, 0);
  assert.ok(geom.small.dots.length > 0 && geom.small.dots.length <= 450 * 3);

  for (const dots of [geom.full.dots, geom.small.dots]) {
    for (let i = 0; i < dots.length; i += 3) {
      assert.ok(dots[i] >= -1 && dots[i] <= 1, `cosLat out of range: ${dots[i]}`);
      assert.ok(dots[i + 1] >= -1 && dots[i + 1] <= 1, `sinLat out of range: ${dots[i + 1]}`);
    }
  }

  assert.ok(geom.graticule.meridians.length > 0);
  assert.ok(geom.graticule.parallels.length > 0);
  for (const line of [...geom.graticule.meridians, ...geom.graticule.parallels]) {
    assert.ok(line instanceof Float32Array);
    assert.equal(line.length % 3, 0);
    for (let i = 0; i < line.length; i += 3) {
      assert.ok(line[i] >= -1 && line[i] <= 1);
      assert.ok(line[i + 1] >= -1 && line[i + 1] <= 1);
    }
  }
});
