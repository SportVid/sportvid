// Play area of the pitch filter (backend tasks/pitch_filter.py, `pitch_limiter`): points whose convex hull replaces
// the pitch. Edited in PlayAreaEditor.vue as { preset, points: [{x, y, space}], pitchPoints }:
// - `space` "pitch": relative pitch coordinates (compAreaCoordsRel: x along the length, y = 0 at the bottom of the
//   top view); "video": relative video coordinates (videoCoordsRel). Points of both kinds can be mixed.
// - `pitchPoints`: every point on the pitch ([x, y] or null where the calibration can't map it), kept up to date by
//   the editor; needed to submit mixed points, which the backend can't take in one pitch_limiter_space.

export const PLAY_AREA_FULL = "full"; // the whole pitch: no pitch_limiter, the backend uses the touch / goal lines
export const PLAY_AREA_CUSTOM = "custom";
export const MIN_PLAY_AREA_POINTS = 3;

// The whole pitch, as four editable corners; sent as no pitch_limiter while the preset is unchanged.
export const fullPitchPoints = () => [
  { x: 0, y: 0, space: "pitch" },
  { x: 1, y: 0, space: "pitch" },
  { x: 1, y: 1, space: "pitch" },
  { x: 0, y: 1, space: "pitch" },
];

export const defaultPlayArea = () => ({
  preset: PLAY_AREA_FULL,
  points: fullPitchPoints(),
  pitchPoints: [],
});

// Corners of a top-view area (stores/top_view.js `areas[...].templateCrop`, screen orientation) in pitch
// coordinates; the crops are symmetric in y, the flip only keeps the convention.
export function presetPoints(area) {
  const [x0, x1] = area.templateCrop.x;
  const [y0, y1] = area.templateCrop.y;
  return [
    { x: x0, y: 1 - y1, space: "pitch" },
    { x: x1, y: 1 - y1, space: "pitch" },
    { x: x1, y: 1 - y0, space: "pitch" },
    { x: x0, y: 1 - y0, space: "pitch" },
  ];
}

const cross = (o, a, b) => (a.x - o.x) * (b.y - o.y) - (a.y - o.y) * (b.x - o.x);

// Convex hull (Andrew's monotone chain), counter-clockwise; collinear points dropped.
export function convexHull(points) {
  const sorted = [...points].sort((a, b) => a.x - b.x || a.y - b.y);
  if (sorted.length < 3) return sorted;
  const lower = [];
  for (const p of sorted) {
    while (lower.length >= 2 && cross(lower[lower.length - 2], lower[lower.length - 1], p) <= 0) {
      lower.pop();
    }
    lower.push(p);
  }
  const upper = [];
  for (const p of [...sorted].reverse()) {
    while (upper.length >= 2 && cross(upper[upper.length - 2], upper[upper.length - 1], p) <= 0) {
      upper.pop();
    }
    upper.push(p);
  }
  return [...lower.slice(0, -1), ...upper.slice(0, -1)];
}

const spacesOf = (value) => new Set((value?.points ?? []).map((p) => p.space));

// Every point on the pitch, or null while one can't be mapped (or isn't projected yet).
function mappedPitchPoints(value) {
  const projected = value.pitchPoints ?? [];
  if (projected.length !== value.points.length || projected.some((p) => !p)) return null;
  return projected.map(([x, y]) => ({ x, y }));
}

// Whether the run can be started with this play area: the whole pitch, or >= 3 points that span an area. The
// backend rejects nearly collinear clicks (< 1 m^2, invalid_pitch_limiter); this only catches the obvious case.
export function isPlayAreaValid(value) {
  if (!value || value.preset === PLAY_AREA_FULL) return true;
  const points = value.points ?? [];
  if (points.length < MIN_PLAY_AREA_POINTS) return false;
  const spaces = spacesOf(value);
  if (spaces.size === 1 && spaces.has("pitch")) return convexHull(points).length >= MIN_PLAY_AREA_POINTS;
  if (spaces.size === 1) return true; // video clicks only: checked by the backend's own projection
  const pitch = mappedPitchPoints(value);
  return !!pitch && convexHull(pitch).length >= MIN_PLAY_AREA_POINTS;
}

// The serializer's parameters for a play area: none for the whole pitch; the clicks as they are when they all lie in
// one space, else all of them on the pitch.
export function playAreaParameters(value) {
  if (!value || value.preset === PLAY_AREA_FULL || (value.points ?? []).length < MIN_PLAY_AREA_POINTS) {
    return [];
  }
  const spaces = [...spacesOf(value)];
  if (spaces.length === 1) {
    return [
      { name: "pitch_limiter", value: value.points.map((p) => ({ x: p.x, y: p.y })) },
      { name: "pitch_limiter_space", value: spaces[0] },
    ];
  }
  const pitch = mappedPitchPoints(value) ?? [];
  return [
    { name: "pitch_limiter", value: pitch },
    { name: "pitch_limiter_space", value: "pitch" },
  ];
}

// Points along the closed polygon, `steps` per edge: a straight edge on the pitch is curved in a distorted video.
export function densifyPolygon(polygon, steps = 24) {
  const out = [];
  for (let i = 0; i < polygon.length; i++) {
    const a = polygon[i];
    const b = polygon[(i + 1) % polygon.length];
    for (let s = 0; s < steps; s++) {
      const f = s / steps;
      out.push({ x: a.x + (b.x - a.x) * f, y: a.y + (b.y - a.y) * f });
    }
  }
  if (out.length) out.push(out[0]);
  return out;
}

// Sutherland-Hodgman: `subject` (any simple polygon) clipped by the convex, counter-clockwise `clip`.
export function clipPolygonByConvex(subject, clip) {
  let output = subject;
  for (let i = 0; i < clip.length && output.length; i++) {
    const a = clip[i];
    const b = clip[(i + 1) % clip.length];
    const inside = (p) => cross(a, b, p) >= 0;
    const input = output;
    output = [];
    for (let j = 0; j < input.length; j++) {
      const p = input[j];
      const q = input[(j + 1) % input.length];
      const pIn = inside(p);
      const qIn = inside(q);
      if (pIn) output.push(p);
      if (pIn !== qIn) {
        const cp = cross(a, b, p);
        const cq = cross(a, b, q);
        const f = cp / (cp - cq);
        output.push({ x: p.x + (q.x - p.x) * f, y: p.y + (q.y - p.y) * f });
      }
    }
  }
  return output;
}

// Parameters t in (0, 1) where the segment a -> b crosses an edge of the closed `polygon`.
export function segmentCrossings(a, b, polygon) {
  const ts = [];
  const rx = b.x - a.x;
  const ry = b.y - a.y;
  for (let i = 0; i < polygon.length; i++) {
    const c = polygon[i];
    const d = polygon[(i + 1) % polygon.length];
    const sx = d.x - c.x;
    const sy = d.y - c.y;
    const denom = rx * sy - ry * sx;
    if (Math.abs(denom) < 1e-12) continue;
    const t = ((c.x - a.x) * sy - (c.y - a.y) * sx) / denom;
    const u = ((c.x - a.x) * ry - (c.y - a.y) * rx) / denom;
    if (t > 0 && t < 1 && u >= 0 && u <= 1) ts.push(t);
  }
  return ts;
}

// Points along the frame's border (relative video coordinates, slightly inset), clockwise from the top left.
export function frameBorder(steps = 32, inset = 0.0015) {
  const lo = inset;
  const hi = 1 - inset;
  const out = [];
  const edge = (x0, y0, x1, y1) => {
    for (let s = 0; s < steps; s++) {
      const f = s / steps;
      out.push({ x: x0 + (x1 - x0) * f, y: y0 + (y1 - y0) * f });
    }
  };
  edge(lo, lo, hi, lo);
  edge(hi, lo, hi, hi);
  edge(hi, hi, lo, hi);
  edge(lo, hi, lo, lo);
  return out;
}
