// Drawing of average positions (worker CALC_AVERAGE_POSITIONS) on a pitch canvas, shared by the
// positions tab (TabWindowHeatmap.vue) and the PDF report (plugins/pdf_report.js).
import { getContrastColor } from "@/plugins/helpers";

// Opacity of a player's dot by the share of the time range they were on the pitch, so substitutes
// stand out from players who played throughout.
const MIN_ALPHA = 0.3;

/**
 * items: worker result [{ player_id, team_id, x, y, cov_xx, cov_yy, cov_xy, share }], x/y in 0..1 of the
 * shown area. toPixel(nx, ny) maps those to canvas pixels (area offset and view mirroring included);
 * sx/sy are the pixel sizes of one unit in x/y, for the spread ellipses. scale: 1 at on-screen size.
 * colorOf(teamId) and labelOf(item) give the team colour and the text in the dot.
 */
export function drawAveragePositions(
  ctx,
  items,
  { toPixel, sx, sy, scale = 1, colorOf, labelOf, showSpread = false }
) {
  const radius = 11 * scale;
  const maxShare = Math.max(0, ...items.map((it) => it.share));

  if (showSpread) {
    for (const it of items) {
      // 1-SD ellipse of the position covariance, in pixels (mirroring x and y keeps cov_xy).
      const cxx = it.cov_xx * sx * sx;
      const cyy = it.cov_yy * sy * sy;
      const cxy = it.cov_xy * sx * sy;
      const mid = (cxx + cyy) / 2;
      const diff = Math.sqrt(((cxx - cyy) / 2) ** 2 + cxy ** 2);
      const r1 = Math.sqrt(Math.max(0, mid + diff));
      const r2 = Math.sqrt(Math.max(0, mid - diff));
      if (!r1) continue;
      const angle = 0.5 * Math.atan2(2 * cxy, cxx - cyy);
      const p = toPixel(it.x, it.y);
      const color = colorOf(it.team_id);
      ctx.beginPath();
      ctx.ellipse(p.x, p.y, r1, r2, angle, 0, Math.PI * 2);
      ctx.globalAlpha = 0.12;
      ctx.fillStyle = color;
      ctx.fill();
      ctx.globalAlpha = 0.6;
      ctx.lineWidth = 1 * scale;
      ctx.strokeStyle = color;
      ctx.stroke();
    }
  }

  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.font = `bold ${Math.round(10 * scale)}px Roboto, sans-serif`;
  // Fully present players last, so they are drawn on top.
  const ordered = [...items].sort((a, b) => a.share - b.share);
  for (const it of ordered) {
    const p = toPixel(it.x, it.y);
    const color = colorOf(it.team_id);
    const rel = maxShare > 0 ? it.share / maxShare : 1;
    ctx.globalAlpha = MIN_ALPHA + (1 - MIN_ALPHA) * rel;
    ctx.beginPath();
    ctx.arc(p.x, p.y, radius, 0, Math.PI * 2);
    ctx.fillStyle = color;
    ctx.fill();
    ctx.lineWidth = 1.5 * scale;
    ctx.strokeStyle = "rgba(0, 0, 0, 0.55)";
    ctx.stroke();
    ctx.fillStyle = getContrastColor(color);
    ctx.fillText(String(labelOf(it)), p.x, p.y + 0.5 * scale);
  }
  ctx.globalAlpha = 1;
}
