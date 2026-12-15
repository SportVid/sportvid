<template>
  <div
    class="overlay-reference-object"
    @click="setVideoObject"
    @mousemove="onMouseMove"
    @mouseleave="hideZoom"
  >
    <div style="position: relative; display: inline-block; transform: scale(1.15)">
      <canvas
        class="video-overlay"
        ref="videoOverlayElement"
        :style="{
          width: videoStore.videoSize.width + 'px',
          height: videoStore.videoSize.height + 'px',
        }"
      />

      <!-- <div
        v-for="m in calibrationAssetStore.filteredVideoObject"
        v-show="calibrationAssetStore.showVideoAsset"
        :key="m.id"
        :style="{
          position: 'absolute',
          width: '12px',
          height: '12px',
          backgroundColor: 'red',
          borderRadius: '50%',
          transform: 'translate(-50%, -50%)',
          top: m.videoCoordsRel.y * videoStore.videoSize.height + 'px',
          left: m.videoCoordsRel.x * videoStore.videoSize.width + 'px',
        }"
        @mouseenter="calibrationAssetStore.hoveredVideoObject = m.id"
        @mouseleave="calibrationAssetStore.hoveredVideoObject = null"
      /> -->
      <svg
        :width="videoStore.videoSize.width"
        :height="videoStore.videoSize.height"
        style="position: absolute; top: 0; left: 0; pointer-events: none"
      >
        <template v-for="m in calibrationAssetStore.filteredVideoObject">
          <circle
            v-if="m.videoCoordsRel.length === 1"
            :key="m.id"
            :cx="m.videoCoordsRel[0].x * videoStore.videoSize.width"
            :cy="m.videoCoordsRel[0].y * videoStore.videoSize.height"
            r="8"
            :fill="calibrationAssetStore.objectColorMap[m.id] ?? 'red'"
            fill-opacity="0.8"
          />

          <line
            v-if="m.videoCoordsRel.length === 2"
            :key="m.id"
            :x1="m.videoCoordsRel[0].x * videoStore.videoSize.width"
            :y1="m.videoCoordsRel[0].y * videoStore.videoSize.height"
            :x2="m.videoCoordsRel[1].x * videoStore.videoSize.width"
            :y2="m.videoCoordsRel[1].y * videoStore.videoSize.height"
            stroke-width="8"
            :stroke="calibrationAssetStore.objectColorMap[m.id] ?? 'red'"
            stroke-opacity="0.8"
          />

          <path
            v-if="m.videoCoordsRel.length > 2"
            :key="m.id"
            :d="
              (() => {
                const points = m.videoCoordsRel.map((p) => ({
                  x: p.x * videoStore.videoSize.width,
                  y: p.y * videoStore.videoSize.height,
                }));
                let d = `M ${points[0].x} ${points[0].y}`;
                for (let i = 1; i < points.length; i++) {
                  d += ` L ${points[i].x} ${points[i].y}`;
                }
                return d;
              })()
            "
            :stroke="calibrationAssetStore.objectColorMap[m.id] ?? 'red'"
            stroke-width="8"
            stroke-opacity="0.8"
            fill="none"
          />
        </template>

        <template v-for="(point, index) in currentSegmentPoints" :key="index">
          <circle
            :cx="point.x * videoStore.videoSize.width"
            :cy="point.y * videoStore.videoSize.height"
            r="8"
            fill="red"
          />
        </template>
      </svg>
    </div>

    <v-btn
      icon="mdi-close"
      variant="plain"
      color="grey-darken-3"
      :title="$t('button.cancel') + ' (Esc)'"
      style="position: absolute; top: 12px; right: 12px; z-index: 1"
      @click.stop="cancelPlacement"
      @mousemove.stop="hideZoom"
    />

    <v-btn
      v-if="calibrationAssetStore.calibrationAssetType === 'segment'"
      @click="finishSegment"
      :disabled="currentSegmentPoints.length < 2"
      style="position: absolute; bottom: 25px; right: 25px"
    >
      {{ $t("button.save") }}
    </v-btn>

    <canvas
      v-show="showZoom"
      :width="zoomSize"
      :height="zoomSize"
      ref="zoomCanvas"
      :style="{
        position: 'fixed',
        left: zoomCanvasLeft + 'px',
        top: zoomCanvasTop + 'px',
        border: '2px solid black',
        borderRadius: '4px',
        pointerEvents: 'none',
        background: '#fff',
      }"
    />
  </div>
</template>

<script setup>
import { ref, nextTick, watch, onBeforeUnmount } from "vue";
import { useCalibrationAssetStore } from "@/stores/calibration_asset";
import { usePlayerStore } from "@/stores/player";
import { useVideoStore } from "@/stores/video";

const calibrationAssetStore = useCalibrationAssetStore();
const playerStore = usePlayerStore();
const videoStore = useVideoStore();

const videoOverlayElement = ref(null);

const drawCurrentFrame = () => {
  const canvas = videoOverlayElement.value;
  const source = playerStore.videoElement;
  if (!canvas || !source || !source.videoWidth) return;

  canvas.width = source.videoWidth;
  canvas.height = source.videoHeight;
  canvas.getContext("2d").drawImage(source, 0, 0, canvas.width, canvas.height);
};

const currentSegmentPoints = ref([]);
const setVideoObject = (event) => {
  const rect = videoOverlayElement.value?.getBoundingClientRect();
  if (!rect) return;

  // Clicks land on the frame the player is on (the store keeps one set of clicks per annotated
  // frame), so there is nothing to clear here when the frame changed.
  const normX = (event.clientX - rect.left) / rect.width;
  const normY = (event.clientY - rect.top) / rect.height;

  if (calibrationAssetStore.calibrationAssetType === "marker") {
    calibrationAssetStore.setVideoObject([{ x: normX, y: normY }]);
  } else if (calibrationAssetStore.calibrationAssetType === "segment") {
    currentSegmentPoints.value.push({ x: normX, y: normY });
  }
};
// Leaves placement mode without touching the object: deactivating it unmounts this overlay
// (AnalysisView renders it only while an object is active).
const cancelPlacement = () => {
  currentSegmentPoints.value = [];
  calibrationAssetStore.calibrationAssetObjects.forEach((object) => {
    object.active = false;
  });
};
const onKeydown = (event) => {
  if (event.key === "Escape") cancelPlacement();
};
window.addEventListener("keydown", onKeydown);

const finishSegment = () => {
  if (currentSegmentPoints.value.length > 1) {
    calibrationAssetStore.setVideoObject(currentSegmentPoints.value);
    currentSegmentPoints.value = [];
  }
};

const updateVideoSize = () => {
  nextTick(() => {
    if (videoOverlayElement.value) {
      const rect = videoOverlayElement.value.getBoundingClientRect();
      const size = {
        width: rect.width,
        height: rect.height,
        top: rect.top,
        left: rect.left,
      };
      videoStore.setVideoSize(size);
    }
  });
};
watch(
  () => calibrationAssetStore.isAnyReferenceObjectActive,
  (active) => {
    if (active) {
      updateVideoSize();
      nextTick(drawCurrentFrame);
    }
  },
  { immediate: true }
);

const zoomCanvas = ref(null);
const zoomCanvasLeft = ref(0);
const zoomCanvasTop = ref(0);

const showZoom = ref(false);
const zoomSize = 120;
const zoomScale = ref(2.5);
const zoomPos = ref({ x: 0, y: 0 });
// Half the loupe's source window, in video pixels.
const srcHalf = zoomSize / zoomScale.value / 2;

const onMouseMove = (event) => {
  const rect = videoOverlayElement.value?.getBoundingClientRect();
  if (!rect || !videoOverlayElement.value) {
    hideZoom();
    return;
  }

  const localX = event.clientX - rect.left;
  const localY = event.clientY - rect.top;

  // Keep the loupe a little past the frame edge: as long as part of its source window still
  // overlaps the frame there is something to see. Only once it shows no image at all, hide it.
  const marginX = rect.width ? srcHalf / (videoOverlayElement.value.width / rect.width || 1) : 0;
  const marginY = rect.height ? srcHalf / (videoOverlayElement.value.height / rect.height || 1) : 0;
  if (
    localX <= -marginX ||
    localY <= -marginY ||
    localX >= rect.width + marginX ||
    localY >= rect.height + marginY
  ) {
    hideZoom();
    return;
  }

  showZoom.value = true;
  zoomPos.value = { x: localX, y: localY };

  zoomCanvasLeft.value = event.clientX - 60;

  const margin = -86 + 150;
  if (event.clientY - 150 < margin) {
    zoomCanvasTop.value = event.clientY + 30;
  } else {
    zoomCanvasTop.value = event.clientY - 150;
  }

  drawZoom();
};

const drawZoom = () => {
  const cv = zoomCanvas.value;
  const vid = videoOverlayElement.value;
  if (!cv || !vid) return;
  const ctx = cv.getContext("2d");
  if (!ctx) return;

  const rect = vid.getBoundingClientRect();

  const videoW = vid.width || rect.width;
  const videoH = vid.height || rect.height;
  const scaleFactorX = videoW / rect.width;
  const scaleFactorY = videoH / rect.height;

  const srcHalfW = srcHalf;
  const srcHalfH = srcHalf;

  const centerX = zoomPos.value.x * scaleFactorX;
  const centerY = zoomPos.value.y * scaleFactorY;

  // Keep the source window centred on the cursor even at the frame edge, so the crosshair always
  // marks the exact point that gets placed. Only the part inside the frame is drawn; the rest of
  // the loupe shows the overlay's white background.
  const sx = centerX - srcHalfW;
  const sy = centerY - srcHalfH;
  const zoom = zoomSize / (srcHalfW * 2);

  const cx0 = Math.max(sx, 0);
  const cy0 = Math.max(sy, 0);
  const cx1 = Math.min(sx + srcHalfW * 2, videoW);
  const cy1 = Math.min(sy + srcHalfH * 2, videoH);

  ctx.clearRect(0, 0, zoomSize, zoomSize);
  try {
    if (cx1 > cx0 && cy1 > cy0) {
      ctx.drawImage(
        vid,
        cx0,
        cy0,
        cx1 - cx0,
        cy1 - cy0,
        (cx0 - sx) * zoom,
        (cy0 - sy) * zoom,
        (cx1 - cx0) * zoom,
        (cy1 - cy0) * zoom
      );
    }
    // Dark line under a light one, so the crosshair stays visible on image and white background.
    ctx.beginPath();
    ctx.moveTo(zoomSize / 2, 0);
    ctx.lineTo(zoomSize / 2, zoomSize);
    ctx.moveTo(0, zoomSize / 2);
    ctx.lineTo(zoomSize, zoomSize / 2);
    ctx.strokeStyle = "rgba(0,0,0,0.6)";
    ctx.lineWidth = 3;
    ctx.stroke();
    ctx.strokeStyle = "rgba(255,255,255,0.9)";
    ctx.lineWidth = 1;
    ctx.stroke();
  } catch (e) {}
};

const hideZoom = () => {
  showZoom.value = false;
};

onBeforeUnmount(() => {
  window.removeEventListener("keydown", onKeydown);
  hideZoom();
});
</script>

<style scoped>
.overlay-reference-object {
  position: fixed;
  top: 64px;
  left: 0;
  width: 100%;
  height: calc(100vh - 64px);
  background: rgba(255, 255, 255);
  z-index: 5;
  pointer-events: auto;
  border: 4px solid red;
  cursor: crosshair;
  display: flex;
  align-items: center;
  justify-content: center;
}

.video-overlay {
  object-fit: cover;
}
</style>
