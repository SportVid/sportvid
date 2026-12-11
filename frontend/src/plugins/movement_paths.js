// Movement as one connected path per player in the team colour, shared by the heatmap tab's
// 'movement' mode (TabWindowHeatmap.vue) and the PDF report (plugins/pdf_report.js).

// Points drawn per player at most; longer paths are thinned evenly.
const MAX_POINTS_PER_PLAYER = 3000;
// Largest step drawn as a line, in units of the shown area: a fixed allowance plus what a sprint
// covers between two kept frames (~0.004 per frame of a football pitch at 25 fps). Larger jumps
// (tracking gap, left the play area, substitution) start a new line.
const maxJump = (step) => 0.05 + 0.004 * step;

/**
 * points: worker output of calcHeatmapPoints, [player_id, team_id, section, x, y] in time order
 * (the worker walks the frames by ascending timestamp), x/y in 0..1 of the shown area.
 * toPixel(nx, ny) maps those to canvas pixels; colorOf(teamId) gives the team colour.
 */
export function drawMovementPaths(ctx, points, { toPixel, colorOf, lineWidth = 1.5 }) {
  const byPlayer = new Map();
  for (const pos of points) {
    if (!byPlayer.has(pos[0])) byPlayer.set(pos[0], []);
    byPlayer.get(pos[0]).push(pos);
  }
  ctx.lineWidth = lineWidth;
  ctx.lineJoin = "round";
  ctx.lineCap = "round";
  ctx.globalAlpha = 0.55;
  for (const path of byPlayer.values()) {
    const step = Math.max(1, Math.ceil(path.length / MAX_POINTS_PER_PLAYER));
    const limit = maxJump(step);
    ctx.strokeStyle = colorOf(path[0][1]);
    ctx.beginPath();
    let prev = null;
    for (let i = 0; i < path.length; i += step) {
      const pos = path[i];
      const p = toPixel(pos[3], pos[4]);
      const jump =
        !prev || Math.abs(pos[3] - prev[3]) > limit || Math.abs(pos[4] - prev[4]) > limit;
      if (jump) ctx.moveTo(p.x, p.y);
      else ctx.lineTo(p.x, p.y);
      prev = pos;
    }
    ctx.stroke();
  }
  ctx.globalAlpha = 1;
}
