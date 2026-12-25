import { buildAtlasGeometry } from './atlasGeometry';

const { sin, cos, PI } = Math;
const tau = PI * 2;
const radians = PI / 180;

const hubs = [
  [4.9, 52.37], [37.6, 55.75], [24.94, 60.17], [9.19, 45.46],
  [-21.94, 64.15], [55.27, 25.2], [-9.14, 38.72], [69.24, 41.3], [28.97, 41.01],
];
const flights = [
  [4, 0, 75], [0, 6, 69], [2, 7, 116], [3, 5, 107], [8, 1, 58],
  [6, 8, 94], [1, 5, 92], [0, 2, 58], [3, 1, 85], [0, 1, 245],
];

const STARS_FULL = Array.from({ length: 144 }, (_, idx) => {
  const i = idx + 1;
  return [340 * sin(i * 726.1), 185 * cos(i * 829.6), 0.35 + (i % 5) * 0.13];
});

const DIAG_COLORS = Array.from({ length: 64 }, (_, idx) => {
  const peak = idx / 63;
  return `rgb(${Math.round(85 + 101 * peak)},${Math.round(150 + 73 * peak)},${Math.round(204 + 51 * peak)})`;
});

let atlasGeomPromise = null;
let atlasGeomCache = null;

/** Lazily loads and precomputes the full-detail world geometry for atlas scenes. */
export function loadAtlasGeometry() {
  if (atlasGeomCache) return Promise.resolve(atlasGeomCache);
  if (!atlasGeomPromise) {
    atlasGeomPromise = import('../assets/atlas-land.json')
      .then((m) => {
        atlasGeomCache = buildAtlasGeometry(m.default);
        return atlasGeomCache;
      })
      .catch(() => null);
  }
  return atlasGeomPromise;
}

export function getCachedAtlasGeometry() {
  return atlasGeomCache;
}

function createSpriteCanvas(size) {
  if (typeof OffscreenCanvas !== 'undefined') {
    return new OffscreenCanvas(size, size);
  }
  const c = document.createElement('canvas');
  c.width = size;
  c.height = size;
  return c;
}

const glowSprites = new Map();
function getGlowSprite(color) {
  let sprite = glowSprites.get(color);
  if (sprite) return sprite;
  sprite = createSpriteCanvas(256);
  const sctx = sprite.getContext('2d');
  const g = sctx.createRadialGradient(128, 128, 0, 128, 128, 128);
  g.addColorStop(0, color);
  g.addColorStop(1, 'transparent');
  sctx.fillStyle = g;
  sctx.fillRect(0, 0, 256, 256);
  glowSprites.set(color, sprite);
  return sprite;
}

function drawGlowSprite(ctx, x, y, r, color) {
  ctx.drawImage(getGlowSprite(color), x - r, y - r, r * 2, r * 2);
}

const makePath = (d) => (typeof Path2D !== 'undefined' ? new Path2D(d) : null);
const prismFace = makePath('M835 212L1016 290L987 455L834 382Z');
const prismTop = makePath('M835 211L1113 108L1016 288Z');
const barrel = makePath('M1124 317Q1192 159 1376 254V631Q1254 585 1129 519Q1082 445 1124 317Z');
const guideFace = makePath('M666 357L771 312L881 329L982 286L956 235L1131 160L1252 296L1075 375L1045 332L1024 328L914 376L884 487L773 505Z');
const guideGlass = makePath('M870 268L943 235L979 277L898 312Z M947 377L1026 341L1067 385L981 426Z');
const screen = makePath('M804 274L1376 12V414L1188 498Z');
const cover = makePath('M750 253L1292 0H1376V447L1224 536L1172 535L750 279Z');
const rim = makePath('M1090 175C1257 188 1243 578 1066 594C898 586 919 190 1090 175Z M1109 214C1244 223 1221 549 1084 557C958 557 969 221 1109 214Z');
const band = makePath('M1084 175C919 196 898 586 1066 594L986 584C805 558 839 215 995 177Z');
const inside = makePath('M1109 214C1244 223 1221 549 1084 557Q1058 555 1036 527C1098 469 1110 323 1053 248Q1077 217 1109 214Z');

function drawAtlas(ctx, time, tilt, geom, small) {
  const transit = (time * 0.24 + 0.24) % 1;
  const phase = time * 0.53;
  const radius = 356 + 36 * sin(phase) + 18 * sin(PI * transit) ** 2;
  const longitude = 17 + 13 * sin(phase - 0.7) + tilt * 42 - 5 * sin(tau * transit);
  const lonRad0 = longitude * radians;
  const pitch = 0.18 + 0.07 * cos(phase);
  const yaw = -0.29 + 0.1 * sin(phase) + tilt * 0.32;
  const cp = cos(pitch);
  const sp = sin(pitch);

  ctx.save();
  ctx.translate(78, radius - 127);
  ctx.rotate(yaw);

  function disk(x, y, r, color) {
    ctx.beginPath();
    ctx.arc(x, y, r, 0, tau);
    ctx.fillStyle = color;
    ctx.fill();
  }

  ctx.beginPath();
  for (let i = 0; i < STARS_FULL.length; i++) {
    const [sx, syOff, sr] = STARS_FULL[i];
    const sy = -radius + syOff;
    ctx.moveTo(sx + sr, sy);
    ctx.arc(sx, sy, sr, 0, tau);
  }
  ctx.fillStyle = '#93bbdd70';
  ctx.fill();

  const halo = ctx.createRadialGradient(0, 0, radius - 1, 0, 0, radius + 64);
  halo.addColorStop(0, '#b8e4ff');
  halo.addColorStop(0.055, '#529cdcb0');
  halo.addColorStop(0.28, '#25578950');
  halo.addColorStop(1, 'transparent');
  disk(0, 0, radius + 64, halo);
  disk(0, 0, radius, '#070e18');

  ctx.save();
  ctx.clip();

  if (geom) {
    const tier = small ? geom.small : geom.full;
    const continents = new Path2D();
    for (const ring of tier.rings) {
      for (let i = 0; i < ring.length; i += 3) {
        const cosLat = ring[i];
        const sinLat = ring[i + 1];
        const a = ring[i + 2] - lonRad0;
        const x = radius * cosLat * sin(a);
        const y = radius * (sp * cosLat * cos(a) - cp * sinLat);
        if (i === 0) continents.moveTo(x, y);
        else continents.lineTo(x, y);
      }
      continents.closePath();
    }
    ctx.fillStyle = '#1e303f';
    ctx.fill(continents);
    ctx.lineWidth = 0.68;
    ctx.strokeStyle = '#7793a67a';
    ctx.stroke(continents);

    ctx.beginPath();
    const { meridians, parallels } = geom.graticule;
    for (const line of meridians) {
      for (let i = 0; i < line.length; i += 3) {
        const cosLat = line[i];
        const sinLat = line[i + 1];
        const a = line[i + 2] - lonRad0;
        const x = radius * cosLat * sin(a);
        const y = radius * (sp * cosLat * cos(a) - cp * sinLat);
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      }
    }
    for (const line of parallels) {
      for (let i = 0; i < line.length; i += 3) {
        const cosLat = line[i];
        const sinLat = line[i + 1];
        const a = line[i + 2] - lonRad0;
        const x = radius * cosLat * sin(a);
        const y = radius * (sp * cosLat * cos(a) - cp * sinLat);
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      }
    }
    ctx.strokeStyle = '#78acd13d';
    ctx.stroke();

    const dots = tier.dots;
    ctx.fillStyle = '#bcdfff65';
    for (let i = 0; i < dots.length; i += 3) {
      const cosLat = dots[i];
      const sinLat = dots[i + 1];
      const a = dots[i + 2] - lonRad0;
      const cosA = cos(a);
      if (cp * cosLat * cosA + sp * sinLat <= 0) continue;
      const x = radius * cosLat * sin(a);
      const y = radius * (sp * cosLat * cosA - cp * sinLat);
      ctx.fillRect(x, y, 1.2, 1.2);
    }
  }

  const shade = ctx.createRadialGradient(0, 0, 0, 0, 0, radius);
  shade.addColorStop(0, '#060a10');
  shade.addColorStop(0.56, '#080d16b0');
  shade.addColorStop(0.85, '#0f263900');
  shade.addColorStop(0.98, '#65bafa54');
  shade.addColorStop(1, '#cceeff');
  disk(0, 0, radius, shade);
  ctx.restore();

  ctx.globalCompositeOperation = 'lighter';
  const lightAngle = -PI / 2 - 0.29 + 0.22 * sin(tau * transit - 1.5);
  drawGlowSprite(ctx, radius * cos(lightAngle), radius * sin(lightAngle), 74, '#63bbff70');

  for (const [i, [from, to, altitude]] of flights.entries()) {
    const [a, b] = hubs[from];
    const [c, d] = hubs[to];
    const main = i === flights.length - 1;
    const color = main ? '#ffb65f' : '#64bbfe';
    const progress = main ? transit : (time * (0.32 + (i % 3) * 0.06) + i * 0.27) % 1;

    ctx.beginPath();
    for (let j = 0; j <= 48; j++) {
      const t = j / 48;
      const lonRad = (a + (c - a) * t - longitude) * radians;
      const latRad = (b + (d - b) * t) * radians;
      const r = radius + altitude * sin(PI * t);
      const cb = cos(latRad);
      const px = r * cb * sin(lonRad);
      const py = r * (sp * cb * cos(lonRad) - cp * sin(latRad));
      if (j === 0) ctx.moveTo(px, py);
      else ctx.lineTo(px, py);
    }
    ctx.lineWidth = main ? 1.5 : 0.9;
    ctx.strokeStyle = color + (main ? '94' : '67');
    ctx.stroke();

    const start = Math.max(0, progress - 0.26);
    const sLonRad = (a + (c - a) * start - longitude) * radians;
    const sLatRad = (b + (d - b) * start) * radians;
    const sr = radius + altitude * sin(PI * start);
    const scb = cos(sLatRad);
    const sx = sr * scb * sin(sLonRad);
    const sy = sr * (sp * scb * cos(sLonRad) - cp * sin(sLatRad));

    const eLonRad = (a + (c - a) * progress - longitude) * radians;
    const eLatRad = (b + (d - b) * progress) * radians;
    const er = radius + altitude * sin(PI * progress);
    const ecb = cos(eLatRad);
    const ex = er * ecb * sin(eLonRad);
    const ey = er * (sp * ecb * cos(eLonRad) - cp * sin(eLatRad));

    const tail = ctx.createLinearGradient(sx, sy, ex, ey);
    tail.addColorStop(0, 'transparent');
    tail.addColorStop(0.8, color);
    tail.addColorStop(1, '#ffffff');
    ctx.beginPath();
    for (let j = 0; j <= 24; j++) {
      const t = start + ((progress - start) * j) / 24;
      const lonRad = (a + (c - a) * t - longitude) * radians;
      const latRad = (b + (d - b) * t) * radians;
      const r = radius + altitude * sin(PI * t);
      const cb = cos(latRad);
      const px = r * cb * sin(lonRad);
      const py = r * (sp * cb * cos(lonRad) - cp * sin(latRad));
      if (j === 0) ctx.moveTo(px, py);
      else ctx.lineTo(px, py);
    }
    ctx.globalAlpha = Math.min(1, progress * 12, (1 - progress) * 12);
    ctx.lineWidth = main ? 3 : 1.8;
    ctx.strokeStyle = tail;
    ctx.stroke();
    drawGlowSprite(ctx, ex, ey, main ? 32 : 10, color + 'b0');
    disk(ex, ey, main ? 2.8 : 1.8, '#effaff');
    ctx.globalAlpha = 1;
  }

  for (const [i, [lon, lat]] of hubs.entries()) {
    const a = (lon - longitude) * radians;
    const b = lat * radians;
    const cb = cos(b);
    const x = radius * cb * sin(a);
    const y = radius * (sp * cb * cos(a) - cp * sin(b));
    const pulsePhase = (time * 0.7 + i * 0.42) % 1;
    const color = i < 2 ? '#ffae56' : '#72c7ff';
    drawGlowSprite(ctx, x, y, 22, color + '90');
    disk(x, y, 3, '#eefaff');
    ctx.beginPath();
    ctx.ellipse(x, y, 5 + pulsePhase * 17, 3 + pulsePhase * 9, 0, 0, tau);
    ctx.strokeStyle = color;
    ctx.globalAlpha = 1 - pulsePhase;
    ctx.lineWidth = 1.3;
    ctx.stroke();
    ctx.globalAlpha = 1;
  }
  ctx.restore();
}

function reflection(ctx, path, x, slope, spread, opacity) {
  ctx.save();
  ctx.clip(path);
  const gradient = ctx.createLinearGradient(
    x - spread, 320 - slope * spread,
    x + spread, 320 + slope * spread,
  );
  gradient.addColorStop(0, 'transparent');
  gradient.addColorStop(0.35, '#a7d6ff41');
  gradient.addColorStop(0.48, '#dbedff96');
  gradient.addColorStop(0.53, '#edf8ff9f');
  gradient.addColorStop(0.56, '#a7d6ff20');
  gradient.addColorStop(0.62, '#c6e7ff50');
  gradient.addColorStop(0.67, '#93bbdf19');
  gradient.addColorStop(1, 'transparent');
  ctx.globalAlpha = opacity;
  ctx.fillStyle = gradient;
  ctx.fillRect(600, 0, 776, 768);
  ctx.restore();
}

function pulse(ctx, x, y, u, v, t, color, size) {
  if (t <= 0 || t >= 1) return;
  const px = x + (u - x) * t;
  const py = y + (v - y) * t;
  const light = ctx.createLinearGradient(x, y, u, v);
  light.addColorStop(Math.max(0, t - 0.32), 'transparent');
  light.addColorStop(t, color);
  light.addColorStop(Math.min(1, t + 0.08), 'transparent');
  ctx.save();
  ctx.globalAlpha = sin(PI * Math.min(0.5, t * 3, (1 - t) * 3)) ** 2;
  ctx.beginPath();
  ctx.moveTo(x, y);
  ctx.lineTo(u, v);
  ctx.strokeStyle = light;
  ctx.lineWidth = 2.4;
  ctx.stroke();
  drawGlowSprite(ctx, px, py, size, color + '72');
  ctx.translate(px, py);
  ctx.rotate(Math.atan2(v - y, u - x));
  ctx.scale(1, 0.13);
  drawGlowSprite(ctx, 0, 0, size * 0.78, '#eafaff');
  ctx.restore();
}

function drawRing(ctx, time, tilt) {
  const phase = time * 0.62 + tilt;
  reflection(ctx, band, 939 + 84 * sin(phase), 0.24, 76, 0.38);
  reflection(ctx, inside, 1112 - 107 * sin(phase), 0.36, 104, 0.25);
  ctx.save();
  ctx.clip(rim, 'evenodd');
  const angle = -1.2 + 0.94 * sin(phase);
  const specular = ctx.createConicGradient(angle, 1082, 384);
  for (const k of [0, 0.5]) {
    specular.addColorStop(k, 'transparent');
    specular.addColorStop(k + 0.048, '#accde65c');
    specular.addColorStop(k + 0.064, '#e4faffce');
    specular.addColorStop(k + 0.076, '#acd6f062');
    specular.addColorStop(k + 0.16, 'transparent');
  }
  ctx.fillStyle = specular;
  ctx.fillRect(930, 169, 290, 430);
  ctx.restore();
  const a = time * 0.77 + tilt;
  ctx.save();
  ctx.translate(1097, 386);
  ctx.rotate(0.067);
  ctx.scale(0.6, 1);
  const light = ctx.createConicGradient(a, 0, 0);
  light.addColorStop(0, 'transparent');
  light.addColorStop(0.08, '#70cfff77');
  light.addColorStop(0.12, '#def7ff');
  light.addColorStop(0.16, 'transparent');
  light.addColorStop(1, 'transparent');
  ctx.beginPath();
  ctx.arc(0, 0, 173, 0, tau);
  ctx.strokeStyle = light;
  ctx.lineWidth = 3;
  ctx.stroke();
  drawGlowSprite(ctx, 173 * cos(a + tau * 0.12), 173 * sin(a + tau * 0.12), 44, '#80dfff91');
  ctx.restore();
}

function drawScreen(ctx, scene, time, tilt, geom, small) {
  ctx.save();
  ctx.clip(screen);
  if (scene === 'atlas') {
    ctx.globalCompositeOperation = 'source-over';
    ctx.fillStyle = '#08131f';
    ctx.fill(screen);
    ctx.transform(1.05, -0.48, 0.82, 0.49, 1146, 273);
    drawAtlas(ctx, time * 0.8, tilt, geom, small);
  } else {
    ctx.transform(1, -0.46, 0.75, 0.45, 1146, 274);
    const scan = 0.5 + 0.48 * sin(time * 1.16 - 0.9);
    for (let i = 0; i < 92; i++) {
      const t = i / 91;
      const peak = Math.exp(-((t - scan) ** 2) * 51);
      const amplitude = (8 + 100 * peak) * (0.25 + 0.75 * cos(i * 0.64 - time * 2.3) ** 2);
      ctx.globalAlpha = sin(t * PI) ** 0.6;
      ctx.fillStyle = DIAG_COLORS[Math.min(63, (peak * 63) | 0)];
      ctx.fillRect(t * 512 - 256, -amplitude, 2.4, amplitude * 2);
    }
  }
  ctx.restore();
  pulse(ctx, 745, 285, 1167, 538, (time * 0.23 + 0.12) % 1, '#7ccfff', 51);
  reflection(ctx, cover, 1088 + 302 * sin(time * 0.56 + tilt), 0.68, 128, 0.21);
  pulse(ctx, 749, 252, 1293, 0, (time * 0.18 + 0.44) % 1, '#e8f4ff', 30);
}

function drawOptics(ctx, scene, time, tilt) {
  const sweep = sin(time * 0.68 + tilt);
  if (scene === 'ring') return drawRing(ctx, time, tilt);
  if (scene === 'prism') {
    const t = (time * 0.235 + 0.34) % 1;
    const energy = Math.exp(-((t - 0.53) ** 2) * 42);
    pulse(ctx, 430, 0, 861, 201, t / 0.4, '#85ceff', 46);
    pulse(ctx, 861, 201, 990, 272, (t - 0.34) / 0.2, '#85ceff', 42);
    ctx.save();
    ctx.globalAlpha *= 0.17 + energy * 0.38;
    drawGlowSprite(ctx, 988, 312, 102, '#2e9cec');
    ctx.restore();
    ctx.save();
    ctx.clip(prismFace);
    const focus = 298 + 40 * sin(time * 0.86) + tilt * 125;
    const beam = ctx.createLinearGradient(838, 0, 1006, 0);
    beam.addColorStop(0, 'transparent');
    beam.addColorStop(1, '#579dde31');
    ctx.beginPath();
    for (let i = 0; i < 32; i++) {
      ctx.moveTo(1007, 306 + i * 0.55);
      ctx.lineTo(825, focus + (i - 16) * 5);
    }
    ctx.strokeStyle = beam;
    ctx.lineWidth = 2.5;
    ctx.stroke();
    ctx.restore();
    const reflected = (t - 0.46) / 0.54;
    pulse(ctx, 1006, 339, 834, 382, reflected, '#78cdff', 38);
    pulse(ctx, 1015, 288, 1112, 109, reflected, '#b8deff', 31);
    pulse(ctx, 989, 454, 836, 382, (time * 0.19 + 0.7) % 1, '#82bded', 20);
    reflection(ctx, prismFace, 926 + 105 * sweep, 0.2, 46, 0.24);
    reflection(ctx, prismTop, 925 + 104 * sweep, -0.44, 75, 0.32);
    reflection(ctx, barrel, 1260 + 74 * sweep, 0.55, 134, 0.105);
  } else {
    for (let i = 0; i < 2; i++) {
      const t = (time * 0.34 + i / 2) % 1;
      pulse(ctx, 1376, 151, 1092, 273, t / 0.47, '#76d3ff', 35);
      const split = Math.max(0, (t - 0.37) / 0.63);
      pulse(ctx, 1092, 273, 718, 431, split, '#69ccff', 39);
      pulse(ctx, 1092, 273, 726, 446, split ** 1.28, '#ffc07a', 24);
    }
    ctx.save();
    ctx.globalAlpha *= 0.22 + 0.09 * sin(time * 4.27);
    drawGlowSprite(ctx, 1092, 273, 72, '#39a0ee');
    ctx.restore();
    pulse(ctx, 956, 235, 1131, 160, (time * 0.22) % 1, '#8dcfff', 23);
    pulse(ctx, 885, 490, 773, 538, (time * 0.22 + 0.4) % 1, '#8dcfff', 23);
    reflection(ctx, guideFace, 945 + 296 * sweep, -0.53, 105, 0.26);
    reflection(ctx, guideGlass, 953 + 160 * sweep, 0.66, 54, 0.55);
  }
}

/** Paints a single full-resolution frame for the active SignalArt scene. */
export function paintScene(ctx, width, height, scene, time, tilt, geom, small) {
  if (!width || !height) return;
  ctx.save();
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.clearRect(0, 0, width, height);
  ctx.restore();
  ctx.save();
  ctx.globalCompositeOperation = 'lighter';
  if (scene === 'atlas' || scene === 'diagnostics') {
    drawScreen(ctx, scene, time, tilt, geom, small);
  } else {
    drawOptics(ctx, scene, time, tilt);
  }
  ctx.restore();
}
