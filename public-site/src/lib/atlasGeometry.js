const DEG_TO_RAD = Math.PI / 180;
const HUNDREDTH_TO_RAD = DEG_TO_RAD / 100;

function encodeRings(rawLand, minDistSq) {
  const rings = [];
  for (const ring of rawLand) {
    const n = ring.length;
    if (n < 6) continue;
    let kept;
    if (minDistSq <= 0) {
      kept = ring;
    } else {
      kept = [ring[0], ring[1]];
      let lastLon = ring[0];
      let lastLat = ring[1];
      for (let i = 2; i < n; i += 2) {
        const lon = ring[i];
        const lat = ring[i + 1];
        const dl = lon - lastLon;
        const da = lat - lastLat;
        if (dl * dl + da * da >= minDistSq) {
          kept.push(lon, lat);
          lastLon = lon;
          lastLat = lat;
        }
      }
      if (kept.length < 6) continue;
    }

    const out = new Float32Array((kept.length / 2) * 3);
    for (let i = 0, j = 0; i < kept.length; i += 2, j += 3) {
      const latRad = kept[i + 1] * HUNDREDTH_TO_RAD;
      out[j] = Math.cos(latRad);
      out[j + 1] = Math.sin(latRad);
      out[j + 2] = kept[i] * HUNDREDTH_TO_RAD;
    }
    rings.push(out);
  }
  return rings;
}

function buildRingBounds(rawLand) {
  const boxes = [];
  for (const ring of rawLand) {
    if (ring.length < 6) continue;
    let minLon = Infinity;
    let maxLon = -Infinity;
    let minLat = Infinity;
    let maxLat = -Infinity;
    for (let i = 0; i < ring.length; i += 2) {
      const lon = ring[i];
      const lat = ring[i + 1];
      if (lon < minLon) minLon = lon;
      if (lon > maxLon) maxLon = lon;
      if (lat < minLat) minLat = lat;
      if (lat > maxLat) maxLat = lat;
    }
    boxes.push({ ring, minLon, maxLon, minLat, maxLat });
  }
  return boxes;
}

function isPointInLand(lon100, lat100, boxes) {
  let inside = false;
  for (const { ring, minLon, maxLon, minLat, maxLat } of boxes) {
    if (lon100 < minLon || lon100 > maxLon || lat100 < minLat || lat100 > maxLat) continue;
    const len = ring.length;
    let xj = ring[len - 2];
    let yj = ring[len - 1];
    for (let i = 0; i < len; i += 2) {
      const xi = ring[i];
      const yi = ring[i + 1];
      if ((yi > lat100) !== (yj > lat100)) {
        const intersectX = ((xj - xi) * (lat100 - yi)) / (yj - yi) + xi;
        if (lon100 < intersectX) inside = !inside;
      }
      xj = xi;
      yj = yi;
    }
  }
  return inside;
}

function buildLandDots(rawLand, maxSmall = 450) {
  const boxes = buildRingBounds(rawLand);
  const candidates = [];
  for (let i = 1; i < 2200; i++) {
    const lon = 19 + 55 * Math.sin(i * 13.45);
    const lat = 48 + 28 * Math.cos(i * 7.59);
    if (isPointInLand(lon * 100, lat * 100, boxes)) {
      const latRad = lat * DEG_TO_RAD;
      candidates.push(Math.cos(latRad), Math.sin(latRad), lon * DEG_TO_RAD);
    }
  }

  const fullDots = new Float32Array(candidates);
  const total = candidates.length / 3;
  const count = Math.min(maxSmall, total);
  const smallDots = new Float32Array(count * 3);
  for (let k = 0; k < count; k++) {
    const idx = Math.floor((k * total) / count) * 3;
    const j = k * 3;
    smallDots[j] = candidates[idx];
    smallDots[j + 1] = candidates[idx + 1];
    smallDots[j + 2] = candidates[idx + 2];
  }

  return { fullDots, smallDots };
}

/** Precomputes spherical trig coordinates for all original fine graticule meridians and parallels. */
export function buildGraticule() {
  const meridians = [];
  for (let i = -75; i <= 105; i += 10) {
    const lonRad = i * DEG_TO_RAD;
    const pts = [];
    for (let j = 0; j <= 90; j += 3) {
      const latRad = j * DEG_TO_RAD;
      pts.push(Math.cos(latRad), Math.sin(latRad), lonRad);
    }
    meridians.push(new Float32Array(pts));
  }

  const parallels = [];
  for (let j = 10; j < 90; j += 10) {
    const latRad = j * DEG_TO_RAD;
    const cosLat = Math.cos(latRad);
    const sinLat = Math.sin(latRad);
    const pts = [];
    for (let i = -80; i <= 110; i += 2) {
      pts.push(cosLat, sinLat, i * DEG_TO_RAD);
    }
    parallels.push(new Float32Array(pts));
  }

  return { meridians, parallels };
}

/** Precomputes full-detail continent rings, land dots, and graticule for 2K SignalArt rendering. */
export function buildAtlasGeometry(rawLand) {
  const { fullDots, smallDots } = buildLandDots(rawLand, 450);
  return {
    full: {
      rings: encodeRings(rawLand, 0),
      dots: fullDots,
    },
    small: {
      rings: encodeRings(rawLand, 35 * 35),
      dots: smallDots,
    },
    graticule: buildGraticule(),
  };
}
