<template>
  <div ref="root" class="play-area-editor">
    <div class="d-flex align-center flex-wrap ga-3 mb-2">
      <v-select
        :model-value="modelValue.preset"
        :items="presetItems"
        item-title="title"
        item-value="value"
        :label="$t('play_area.preset')"
        variant="underlined"
        hide-details
        class="play-area-preset"
        @update:model-value="selectPreset"
      />
      <v-btn-toggle
        v-model="viewMode"
        mandatory
        density="compact"
        variant="outlined"
        divided
        class="play-area-view-toggle"
      >
        <v-btn value="both" :title="$t('play_area.view_both')" icon="mdi-view-split-vertical" />
        <v-btn value="pitch" :title="$t('play_area.space_pitch')" icon="mdi-soccer-field" />
        <v-btn value="video" :title="$t('play_area.space_video')" icon="mdi-video" />
      </v-btn-toggle>
      <v-btn
        variant="text"
        size="small"
        prepend-icon="mdi-delete-outline"
        :disabled="modelValue.points.length === 0"
        @click="clearPoints"
      >
        {{ $t("play_area.clear") }}
      </v-btn>
    </div>

    <div class="text-caption text-grey mb-1">
      {{ $t("play_area.hint_edit", { min: MIN_PLAY_AREA_POINTS }) }}
    </div>
    <div v-if="viewMode !== 'pitch' && calibrated" class="text-caption text-warning mb-2 d-flex align-center">
      <v-icon size="small" class="mr-1">mdi-alert-outline</v-icon>
      <span>{{ $t("play_area.video_warning") }}</span>
    </div>

    <div class="d-flex ga-3 flex-wrap">
      <!-- Pitch model: points in compAreaCoordsRel; video points through the calibration; the hull -->
      <div v-if="viewMode !== 'video'" class="play-area-panel">
        <div class="play-area-stage" :style="stageStyle(pitchSize)">
          <img ref="pitchImg" :src="pitchImage" class="play-area-bg" @load="onPitchImageLoad" />
          <svg
            ref="pitchSvg"
            :viewBox="`0 0 ${pitchSize.w} ${pitchSize.h}`"
            class="play-area-svg"
            @pointerdown="(e) => onStagePointerDown(e, 'pitch')"
            @pointermove="(e) => onPointerMove(e, 'pitch')"
            @pointerup="onPointerUp"
            @pointercancel="onPointerUp"
            @pointerleave="hideLoupe"
          >
            <polygon
              v-if="pitchHull.length >= 3"
              :points="pitchHull.map((p) => toPitchPx(p).join(',')).join(' ')"
              class="hull"
              :style="{ strokeWidth: pitchSize.w * 0.003 }"
            />
            <template v-for="(p, i) in pitchDisplay" :key="i">
              <circle
                v-if="p"
                :cx="toPitchPx(p)[0]"
                :cy="toPitchPx(p)[1]"
                :r="pitchSize.w * 0.009"
                class="marker"
                :class="{ foreign: modelValue.points[i]?.space !== 'pitch' }"
                @pointerdown.stop="(e) => onMarkerPointerDown(e, i, 'pitch')"
                @contextmenu.prevent="removePoint(i)"
              />
            </template>
          </svg>
        </div>
      </div>

      <!-- Video frame: points in videoCoordsRel; pitch points and the hull brought back through the calibration
           (homography + lens); the hull clipped to the frame on the pitch first, so it reaches the frame's edge -->
      <div v-if="viewMode !== 'pitch'" class="play-area-panel">
        <div class="play-area-stage" :style="stageStyle(videoSize)">
          <canvas ref="frameCanvas" class="play-area-bg" />
          <svg
            ref="videoSvg"
            :viewBox="`0 0 ${videoSize.w} ${videoSize.h}`"
            class="play-area-svg"
            @pointerdown="(e) => onStagePointerDown(e, 'video')"
            @pointermove="(e) => onPointerMove(e, 'video')"
            @pointerup="onPointerUp"
            @pointercancel="onPointerUp"
            @pointerleave="hideLoupe"
          >
            <path v-if="videoFillPath" :d="videoFillPath" class="hull-fill" />
            <path
              v-if="videoStrokePath"
              :d="videoStrokePath"
              class="hull-stroke"
              :style="{ strokeWidth: videoSize.w * 0.003 }"
            />
            <template v-for="(p, i) in videoDisplay" :key="i">
              <circle
                v-if="p"
                :cx="p.x * videoSize.w"
                :cy="p.y * videoSize.h"
                :r="videoSize.w * 0.009"
                class="marker"
                :class="{ foreign: modelValue.points[i]?.space !== 'video' }"
                @pointerdown.stop="(e) => onMarkerPointerDown(e, i, 'video')"
                @contextmenu.prevent="removePoint(i)"
              />
            </template>
          </svg>
          <div v-if="!calibrated" class="play-area-overlay-note text-caption">
            {{ $t("play_area.no_calibration") }}
          </div>
        </div>
        <!-- Scrubs the player (and with it this frame): the calibration assumes a static camera, but the frame
             that shows the area's landmarks best can be picked. -->
        <v-slider
          :style="{
            maxWidth: stageStyle(videoSize).maxWidth,
            width: '100%',
            marginInline: 'auto',
            marginTop: '4px',
          }"
          :model-value="frameTime"
          :max="videoDurationMs"
          :step="1"
          hide-details
          density="compact"
          color="primary"
          @update:model-value="seek"
        />
      </div>
    </div>

    <div v-if="projectionError" class="text-caption text-error mt-1">
      {{ $t("play_area.projection_failed") }}
    </div>
    <div v-else-if="unmappedPoints" class="text-caption text-error mt-1">
      {{ $t("play_area.unmapped_points") }}
    </div>

    <!-- Magnifier as in ModalObjectOverlay.vue: the background under the cursor, enlarged, with a crosshair -->
    <canvas
      v-show="loupe.visible"
      ref="loupeCanvas"
      :width="LOUPE_SIZE"
      :height="LOUPE_SIZE"
      class="play-area-loupe"
      :style="{ left: loupe.left + 'px', top: loupe.top + 'px' }"
    />
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { useI18n } from "vue-i18n";
import { useTopViewStore } from "@/stores/top_view";
import { useCalibrationAssetStore } from "@/stores/calibration_asset";
import { usePlayerStore } from "@/stores/player";
import {
  PLAY_AREA_CUSTOM,
  PLAY_AREA_FULL,
  MIN_PLAY_AREA_POINTS,
  clipPolygonByConvex,
  convexHull,
  densifyPolygon,
  frameBorder,
  presetPoints,
  segmentCrossings,
} from "@/plugins/play_area";

const props = defineProps({
  // { preset, points: [{x, y, space}], pitchPoints }, see plugins/play_area.js
  modelValue: { type: Object, required: true },
  calibrationId: { type: String, default: null },
});
const emit = defineEmits(["update:modelValue"]);

const { t } = useI18n();
const topViewStore = useTopViewStore();
const calibrationAssetStore = useCalibrationAssetStore();
const playerStore = usePlayerStore();

const viewMode = ref("both");
const root = ref(null);

const update = (patch) => emit("update:modelValue", { ...props.modelValue, ...patch });
// A change of the points: their pitch positions are projected again (refreshProjection).
const setPoints = (points, preset = PLAY_AREA_CUSTOM) =>
  update({ preset, points, pitchPoints: [] });

// --- presets: the top view's areas (full pitch, halves, box to box, double boxes), each as editable corners ---
const areas = computed(() => topViewStore.currentSport.areas ?? {});
const presetItems = computed(() => [
  ...Object.entries(areas.value).map(([key, area]) => ({ title: area.title, value: key })),
  { title: t("play_area.custom"), value: PLAY_AREA_CUSTOM },
]);

const selectPreset = (preset) => {
  if (preset === PLAY_AREA_CUSTOM) update({ preset });
  else setPoints(presetPoints(areas.value[preset]), preset);
};

const clearPoints = () => setPoints([]);

// --- calibration (needed for everything video) ---
const IDENTITY = JSON.stringify([
  [1, 0, 0],
  [0, 1, 0],
  [0, 0, 1],
]);
const calibrated = computed(() => {
  const asset = props.calibrationId
    ? Object.values(calibrationAssetStore.calibrationAssetsList ?? {}).find(
        (a) => a.id === props.calibrationId
      )
    : null;
  return !!asset?.homography_matrix && JSON.stringify(asset.homography_matrix) !== IDENTITY;
});

const project = (points, direction) =>
  calibrationAssetStore.projectPoints(
    points.map((p) => [p.x, p.y]),
    direction,
    props.calibrationId
  );

// --- geometry ---
const pitchImg = ref(null);
const pitchImage = computed(() => areas.value.full?.image);
const pitchSize = ref({ w: 2260, h: 1519 });
const onPitchImageLoad = (e) => {
  pitchSize.value = { w: e.target.naturalWidth || 2260, h: e.target.naturalHeight || 1519 };
};
const pitchRel = computed(() => ({
  w: areas.value.full?.widthRel ?? 1,
  h: areas.value.full?.heightRel ?? 1,
}));
const toPitchPx = (p) => [
  (p.x * pitchRel.value.w + (1 - pitchRel.value.w) / 2) * pitchSize.value.w,
  ((1 - p.y) * pitchRel.value.h + (1 - pitchRel.value.h) / 2) * pitchSize.value.h,
];
const fromPitchPx = (px, py) => ({
  x: (px / pitchSize.value.w - (1 - pitchRel.value.w) / 2) / pitchRel.value.w,
  y: 1 - (py / pitchSize.value.h - (1 - pitchRel.value.h) / 2) / pitchRel.value.h,
});

// Each stage at most half of the screen's height, so a view alone still fits the dialog.
const stageStyle = (size) => ({
  aspectRatio: `${size.w} / ${size.h}`,
  maxWidth: `calc(50vh * ${size.w / size.h})`,
});

// --- video frame: the player's current frame, scrubbed with the slider below it ---
const frameCanvas = ref(null);
const videoSize = ref({ w: 1920, h: 1080 });
const frameTime = ref(0); // ms
const videoDurationMs = ref(0);
const drawCurrentFrame = () => {
  const canvas = frameCanvas.value;
  const source = playerStore.videoElement;
  if (!source) return;
  frameTime.value = Math.round(source.currentTime * 1000);
  videoDurationMs.value = Number.isFinite(source.duration) ? Math.round(source.duration * 1000) : 0;
  if (!canvas || !source.videoWidth) return;
  canvas.width = source.videoWidth;
  canvas.height = source.videoHeight;
  videoSize.value = { w: source.videoWidth, h: source.videoHeight };
  canvas.getContext("2d").drawImage(source, 0, 0, canvas.width, canvas.height);
};
const seek = (ms) => {
  frameTime.value = ms;
  playerStore.setTargetTime(ms); // VideoPlayer moves the <video>; its "seeked" redraws the frame
};
let observedVideo = null;
onMounted(() => {
  drawCurrentFrame();
  observedVideo = playerStore.videoElement;
  observedVideo?.addEventListener("seeked", drawCurrentFrame);
});
onBeforeUnmount(() => observedVideo?.removeEventListener("seeked", drawCurrentFrame));
// the canvas is created anew when the video panel is shown again
watch(viewMode, () => setTimeout(drawCurrentFrame));

// --- every point in both spaces: its own coordinates in its space, the projection in the other ---
const projectedToPitch = ref([]); // by point index: [x, y] | null, for video points
const projectedToVideo = ref([]); // by point index: [x, y] | null, for pitch points
const videoFill = ref([]); // the hull clipped to the frame, in the video
const videoStroke = ref([]); // the hull's edges in the video, null where not visible
const projectionError = ref(false);

const asPoint = (xy) => (xy ? { x: xy[0], y: xy[1] } : null);
const pitchDisplay = computed(() =>
  props.modelValue.points.map((p, i) =>
    p.space === "pitch" ? p : asPoint(projectedToPitch.value[i])
  )
);
const videoDisplay = computed(() =>
  props.modelValue.points.map((p, i) =>
    p.space === "video" ? p : asPoint(projectedToVideo.value[i])
  )
);
const pitchHull = computed(() => convexHull(pitchDisplay.value.filter(Boolean)));
// a video point the calibration can't put on the pitch (above the horizon, beyond the lens range)
const unmappedPoints = computed(
  () =>
    !projectionError.value &&
    props.modelValue.points.some((p, i) => p.space === "video" && projectedToPitch.value[i] === null)
);

const toVideoPx = (p) => `${p[0] * videoSize.value.w} ${p[1] * videoSize.value.h}`;
const videoFillPath = computed(() => {
  const points = videoFill.value.filter(Boolean);
  return points.length >= 3 ? `M ${points.map(toVideoPx).join(" L ")} Z` : null;
});
const videoStrokePath = computed(() => {
  let d = "";
  let pen = false;
  for (const p of videoStroke.value) {
    if (!p) {
      pen = false;
      continue;
    }
    d += `${pen ? "L" : "M"} ${toVideoPx(p)} `;
    pen = true;
  }
  return d || null;
});

// The part of the pitch the frame shows: its border projected onto the pitch, keeping only the points that come
// back to where they were (the others lie on or above the horizon, behind the camera). One per calibration.
const frameRegionCache = new Map(); // by asset and homography
const calibrationAsset = computed(() =>
  Object.values(calibrationAssetStore.calibrationAssetsList ?? {}).find(
    (a) => a.id === props.calibrationId
  )
);
const frameRegion = async () => {
  const key = JSON.stringify([props.calibrationId, calibrationAsset.value?.homography_matrix]);
  if (frameRegionCache.has(key)) return frameRegionCache.get(key);
  const border = frameBorder();
  const onPitch = await project(border, "video_to_pitch");
  const mapped = border.flatMap((b, i) => (onPitch[i] ? [{ b, p: asPoint(onPitch[i]) }] : []));
  const back = await project(
    mapped.map(({ p }) => p),
    "pitch_to_video"
  );
  const region = mapped
    .filter(({ b }, i) => back[i] && Math.hypot(back[i][0] - b.x, back[i][1] - b.y) < 0.01)
    .map(({ p }) => p);
  frameRegionCache.set(key, region);
  return region;
};

const EDGE_STEPS = 24;
// The hull in the video: the fill is the hull clipped to the frame region (so it runs along the frame's edge
// instead of stopping short of it), the stroke each edge with extra points where it leaves the frame.
const projectHull = async (hull) => {
  if (hull.length < 3) return { fill: [], stroke: [] };
  const region = await frameRegion();
  const fill = region.length >= 3 ? clipPolygonByConvex(region, hull) : hull;
  const stroke = [];
  hull.forEach((a, i) => {
    const b = hull[(i + 1) % hull.length];
    const ts = [...Array(EDGE_STEPS + 1).keys()].map((s) => s / EDGE_STEPS);
    if (region.length >= 3) ts.push(...segmentCrossings(a, b, region));
    ts.sort((x, y) => x - y);
    ts.forEach((tt) => stroke.push({ x: a.x + (b.x - a.x) * tt, y: a.y + (b.y - a.y) * tt }));
  });
  const fillDense = fill.length >= 3 ? densifyPolygon(fill, 12) : [];
  const projected = await project([...fillDense, ...stroke], "pitch_to_video");
  return { fill: projected.slice(0, fillDense.length), stroke: projected.slice(fillDense.length) };
};

let projectionRequest = 0;
const refreshProjection = async () => {
  const request = ++projectionRequest;
  const points = props.modelValue.points;
  const toPitch = [];
  const toVideo = [];
  try {
    if (calibrated.value) {
      const pitchIdx = points.flatMap((p, i) => (p.space === "pitch" ? [i] : []));
      const videoIdx = points.flatMap((p, i) => (p.space === "video" ? [i] : []));
      const [inVideo, onPitch] = await Promise.all([
        project(
          pitchIdx.map((i) => points[i]),
          "pitch_to_video"
        ),
        project(
          videoIdx.map((i) => points[i]),
          "video_to_pitch"
        ),
      ]);
      pitchIdx.forEach((i, k) => (toVideo[i] = inVideo[k]));
      videoIdx.forEach((i, k) => (toPitch[i] = onPitch[k]));
    }
    if (request !== projectionRequest) return;
    projectedToPitch.value = toPitch;
    projectedToVideo.value = toVideo;
    update({
      pitchPoints: points.map((p, i) => (p.space === "pitch" ? [p.x, p.y] : toPitch[i] ?? null)),
    });

    const { fill, stroke } = calibrated.value
      ? await projectHull(pitchHull.value)
      : { fill: [], stroke: [] };
    if (request !== projectionRequest) return;
    videoFill.value = fill;
    videoStroke.value = stroke;
    projectionError.value = false;
  } catch (e) {
    if (request !== projectionRequest) return;
    console.error("Failed to project the play area", e);
    projectionError.value = true;
  }
};

// Not while a point is dragged (one projection when it is dropped); pitchPoints, which refreshProjection writes
// itself, don't count as a change.
const dragging = ref(null); // { index, space }
watch(
  () =>
    JSON.stringify([
      props.modelValue.preset,
      props.modelValue.points,
      props.calibrationId,
      calibrated.value,
    ]),
  () => {
    if (!dragging.value) refreshProjection();
  },
  { immediate: true }
);

// --- editing, in either view: click adds a point there, dragging moves one (a point shown through the
// calibration becomes one of the view it is dragged in), right click removes one ---
const pitchSvg = ref(null);
const videoSvg = ref(null);
const eventToRel = (event, space) => {
  const svg = space === "pitch" ? pitchSvg.value : videoSvg.value;
  const rect = svg?.getBoundingClientRect();
  if (!rect?.width) return null;
  const size = space === "pitch" ? pitchSize.value : videoSize.value;
  const px = ((event.clientX - rect.left) / rect.width) * size.w;
  const py = ((event.clientY - rect.top) / rect.height) * size.h;
  if (space === "pitch") return { ...fromPitchPx(px, py), space };
  return {
    x: Math.min(1, Math.max(0, px / size.w)),
    y: Math.min(1, Math.max(0, py / size.h)),
    space,
  };
};
const canEdit = (space) => space === "pitch" || calibrated.value;

const onStagePointerDown = (event, space) => {
  if (event.button !== 0 || !canEdit(space)) return;
  const p = eventToRel(event, space);
  if (!p) return;
  setPoints([...props.modelValue.points, p]);
};

const onMarkerPointerDown = (event, index, space) => {
  if (event.button !== 0 || !canEdit(space)) return;
  const point = props.modelValue.points[index];
  if (point.space !== space) {
    const shown = (space === "pitch" ? pitchDisplay : videoDisplay).value[index];
    if (!shown) return;
    const points = [...props.modelValue.points];
    points[index] = { x: shown.x, y: shown.y, space };
    setPoints(points);
  }
  event.currentTarget.ownerSVGElement?.setPointerCapture?.(event.pointerId);
  dragging.value = { index, space };
};

const onPointerMove = (event, space) => {
  showLoupe(event, space);
  if (!dragging.value || dragging.value.space !== space) return;
  const p = eventToRel(event, space);
  if (!p) return;
  const points = [...props.modelValue.points];
  points[dragging.value.index] = p;
  setPoints(points);
};

const onPointerUp = () => {
  if (!dragging.value) return;
  dragging.value = null;
  refreshProjection();
};

const removePoint = (index) => {
  const drop = (list) => list.filter((_, i) => i !== index);
  projectedToPitch.value = drop(projectedToPitch.value);
  projectedToVideo.value = drop(projectedToVideo.value);
  setPoints(drop(props.modelValue.points));
};

// --- magnifier ---
const LOUPE_SIZE = 120;
const LOUPE_ZOOM = 3; // relative to the displayed stage
const loupeCanvas = ref(null);
const loupe = ref({ visible: false, left: 0, top: 0 });
const hideLoupe = () => {
  loupe.value.visible = false;
};
const showLoupe = (event, space) => {
  const svg = space === "pitch" ? pitchSvg.value : videoSvg.value;
  const source = space === "pitch" ? pitchImg.value : frameCanvas.value;
  const rect = svg?.getBoundingClientRect();
  const rootRect = root.value?.getBoundingClientRect();
  const cv = loupeCanvas.value;
  if (!rect?.width || !rootRect || !source || !cv || !canEdit(space)) return hideLoupe();
  const srcW = space === "pitch" ? source.naturalWidth : source.width;
  const srcH = space === "pitch" ? source.naturalHeight : source.height;
  if (!srcW || !srcH) return hideLoupe();

  // above the cursor, below it near the top
  const localX = event.clientX - rootRect.left;
  const localY = event.clientY - rootRect.top;
  loupe.value = {
    visible: true,
    left: localX - LOUPE_SIZE / 2,
    top: event.clientY - rect.top < LOUPE_SIZE + 30 ? localY + 30 : localY - LOUPE_SIZE - 30,
  };

  const scale = srcW / rect.width; // source pixels per screen pixel
  const half = (LOUPE_SIZE / LOUPE_ZOOM / 2) * scale;
  const cx = (event.clientX - rect.left) * scale;
  const cy = (event.clientY - rect.top) * (srcH / rect.height);
  const zoom = LOUPE_SIZE / (half * 2);
  const ctx = cv.getContext("2d");
  ctx.fillStyle = "#fff";
  ctx.fillRect(0, 0, LOUPE_SIZE, LOUPE_SIZE);
  const sx = cx - half;
  const sy = cy - half;
  const x0 = Math.max(sx, 0);
  const y0 = Math.max(sy, 0);
  const x1 = Math.min(sx + half * 2, srcW);
  const y1 = Math.min(sy + half * 2, srcH);
  try {
    if (x1 > x0 && y1 > y0) {
      ctx.drawImage(
        source,
        x0,
        y0,
        x1 - x0,
        y1 - y0,
        (x0 - sx) * zoom,
        (y0 - sy) * zoom,
        (x1 - x0) * zoom,
        (y1 - y0) * zoom
      );
    }
  } catch (e) {
    // a frame that can't be read (cross-origin) only leaves the loupe blank
  }
  ctx.beginPath();
  ctx.moveTo(LOUPE_SIZE / 2, 0);
  ctx.lineTo(LOUPE_SIZE / 2, LOUPE_SIZE);
  ctx.moveTo(0, LOUPE_SIZE / 2);
  ctx.lineTo(LOUPE_SIZE, LOUPE_SIZE / 2);
  ctx.strokeStyle = "rgba(0,0,0,0.6)";
  ctx.lineWidth = 3;
  ctx.stroke();
  ctx.strokeStyle = "rgba(255,255,255,0.9)";
  ctx.lineWidth = 1;
  ctx.stroke();
};
</script>

<style scoped>
.play-area-editor {
  position: relative;
}
.play-area-preset {
  flex: 1 1 220px;
  max-width: 320px;
}
.play-area-view-toggle :deep(.v-btn) {
  min-width: 64px;
}
.play-area-panel {
  flex: 1 1 280px;
  min-width: 0;
}
.play-area-stage {
  position: relative;
  width: 100%;
  margin: 0 auto;
  background: #222;
  border-radius: 4px;
  overflow: hidden;
}
.play-area-bg {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  object-fit: fill;
}
.play-area-svg {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  touch-action: none;
  cursor: crosshair;
}
.hull,
.hull-fill {
  fill: rgba(255, 193, 7, 0.25);
}
.hull,
.hull-stroke {
  stroke: rgb(255, 193, 7);
}
.hull-fill {
  stroke: none;
}
.hull-stroke {
  fill: none;
}
.marker {
  fill: rgb(244, 67, 54);
  stroke: white;
  stroke-width: 2;
  vector-effect: non-scaling-stroke;
  cursor: grab;
}
/* a point set in the other view, shown through the calibration */
.marker.foreign {
  fill: rgba(244, 67, 54, 0.35);
  stroke-dasharray: 3 2;
}
.play-area-overlay-note {
  position: absolute;
  inset: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  text-align: center;
  padding: 1em;
  color: white;
  background: rgba(0, 0, 0, 0.55);
}
.play-area-loupe {
  position: absolute;
  z-index: 2;
  pointer-events: none;
  border: 2px solid black;
  border-radius: 4px;
  background: #fff;
}
</style>
