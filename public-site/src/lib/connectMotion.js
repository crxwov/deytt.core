// Timing, phase and direction follow Connect's single-hop traffic streams.
// The midpoints register each lane to the 1240 x 800 Windows capture.
export const streams = [
  { duration: 3400, phase: 0, reverse: false, midpoint: 346, color: '#ff7798', bright: '#ffe2ea' },
  { duration: 3000, phase: .34, reverse: true, midpoint: 316, color: '#ffce55', bright: '#fff4cb' },
  { duration: 3800, phase: .68, reverse: false, midpoint: 286, color: '#af8cff', bright: '#efe5ff' },
];

export function packetPoint(stream, time, index, behind = 0) {
  const phase = (time / stream.duration + index / 5 + stream.phase) % 1 - behind;
  if (phase < 0) return null;
  const t = stream.reverse ? 1 - phase : phase;
  return {
    x: 275 + 298 * t,
    y: 377 - 13 * t - (370.5 - stream.midpoint) * Math.sin(Math.PI * t),
  };
}

export function paintTraffic(ctx, time, reduced) {
  ctx.clearRect(0, 0, 332, 128);
  ctx.save();
  ctx.translate(-258, -268);
  ctx.lineCap = 'round';
  for (const stream of streams) {
    for (let i = 0; i < (reduced ? 1 : 5); i++) {
      const point = packetPoint(stream, time, i);
      if (!reduced && i === 0) {
        let prev = point;
        for (let j = 1; j <= 10; j++) {
          const next = packetPoint(stream, time, i, j * .013);
          if (!next) break;
          ctx.beginPath();
          ctx.moveTo(prev.x, prev.y);
          ctx.lineTo(next.x, next.y);
          ctx.globalAlpha = (11 - j) * .072;
          ctx.strokeStyle = stream.bright;
          ctx.lineWidth = 2.2 - j * .14;
          ctx.stroke();
          prev = next;
        }
      }
      ctx.globalAlpha = 1;
      ctx.fillStyle = stream.bright;
      ctx.shadowColor = stream.color;
      ctx.shadowBlur = 6;
      ctx.beginPath();
      ctx.arc(point.x, point.y, (i % 4 === 0 ? 3.6 : 2.8) * (.86 + (i % 3) * .14), 0, Math.PI * 2);
      ctx.fill();
      ctx.shadowBlur = 0;
    }
  }
  ctx.restore();
}

export function daytiPose(time, distance) {
  const duration = distance * 10;
  const leg = duration + 1250;
  const direction = Math.floor(time / leg) % 2 ? -1 : 1;
  const elapsed = time % leg;
  const x = Math.min(distance, elapsed / 10);
  return {
    x: direction === 1 ? x : distance - x,
    direction,
    frame: elapsed < duration ? 1 + Math.floor(elapsed / 130) % 2 : 0,
  };
}
