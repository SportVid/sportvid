<template>
  <!-- Where the active calibration puts the camera: the bare pitch, zoomed out far enough to show a camera in
       the stands, with the camera and its horizontal field of view on the ground. A plausibility check of the
       calibration; the numbers are in the status list's run details. -->
  <v-dialog v-model="dialog" width="1100px" max-width="95vw">
    <v-card>
      <v-toolbar color="primary">
        <v-toolbar-title class="text-h6">
          {{ $t("calibration_asset.camera_view.title") }}
        </v-toolbar-title>

        <template #append>
          <v-btn icon="mdi-close" @click="dialog = false" variant="plain" color="grey" />
        </template>
      </v-toolbar>

      <v-card-text>
        <svg v-if="scene" :viewBox="scene.viewBox" class="camera-view">
          <rect v-bind="scene.background" class="surroundings" />
          <image :href="image" x="0" y="0" :width="scene.width" :height="scene.height" />
          <template v-if="scene.camera">
            <path :d="scene.wedge" class="fov-area" />
            <line v-bind="scene.leftEdge" class="fov-edge" :stroke-width="scene.stroke" />
            <line v-bind="scene.rightEdge" class="fov-edge" :stroke-width="scene.stroke" />
            <circle
              :cx="scene.camera.x"
              :cy="scene.camera.y"
              :r="scene.stroke * 3"
              class="camera"
              :stroke-width="scene.stroke"
            />
          </template>
        </svg>
        <v-progress-linear v-else indeterminate color="primary" />

        <div v-if="poseText" class="text-body-2 mt-3">{{ poseText }}</div>
        <div class="text-caption text-medium-emphasis mt-1">
          {{ $t("calibration_asset.camera_view.hint") }}
        </div>
      </v-card-text>
    </v-card>
  </v-dialog>
</template>

<script setup>
import { ref, computed, watch } from "vue";
import { useI18n } from "vue-i18n";
import { useCalibrationAssetStore } from "@/stores/calibration_asset";
import { useTopViewStore } from "@/stores/top_view";
import { usePlayerStore } from "@/stores/player";

const { t } = useI18n();
const calibrationAssetStore = useCalibrationAssetStore();
const topViewStore = useTopViewStore();
const playerStore = usePlayerStore();

const props = defineProps({
  modelValue: {
    type: Boolean,
    default: false,
  },
});
const emit = defineEmits(["update:modelValue"]);

const dialog = ref(props.modelValue);
watch(dialog, (value) => emit("update:modelValue", value));
watch(
  () => props.modelValue,
  (value) => {
    if (value) dialog.value = true;
  }
);

// The pitch template, in its own pixels: the scene is laid out in them, like the calibration card's markers.
const area = computed(() => topViewStore.currentSport.areas.full);
const image = computed(() => area.value.image);
const imageSize = ref(null);
watch(
  image,
  (src) => {
    imageSize.value = null;
    const img = new Image();
    img.onload = () => {
      imageSize.value = { width: img.naturalWidth, height: img.naturalHeight };
    };
    img.src = src;
  },
  { immediate: true }
);

const fieldLength = computed(() => playerStore.video?.field_length ?? 105);
const fieldWidth = computed(() => playerStore.video?.field_width ?? 68);

// Room around everything that is drawn, as a share of the template's width.
const MARGIN = 0.06;

const scene = computed(() => {
  if (!imageSize.value) return null;
  const { width, height } = imageSize.value;
  const { widthRel, heightRel } = area.value;
  // relative pitch coordinates (y = 0 at the bottom) and camera_pose metres (from the relative (0, 0) corner,
  // x along the length, y along the width) to template pixels
  const relToSvg = (x, y) => ({
    x: x * width * widthRel + ((1 - widthRel) / 2) * width,
    y: (1 - y) * height * heightRel + ((1 - heightRel) / 2) * height,
  });
  const metersToSvg = (x, y) => relToSvg(x / fieldLength.value, y / fieldWidth.value);

  const stroke = width / 300;
  const result = { width, height, stroke };
  let minX = 0;
  let minY = 0;
  let maxX = width;
  let maxY = height;

  const pose = calibrationAssetStore.cameraPose;
  if (pose?.position && pose.heading_deg != null && pose.horizontal_fov_deg != null) {
    const { x, y } = pose.position;
    const heading = (pose.heading_deg * Math.PI) / 180;
    const half = (pose.horizontal_fov_deg * Math.PI) / 360;
    // far enough to leave the picture; the view box cuts the edges off
    const reach = 10 * Math.hypot(fieldLength.value, fieldWidth.value);
    const ray = (angle) => metersToSvg(x + reach * Math.cos(angle), y + reach * Math.sin(angle));
    const camera = metersToSvg(x, y);
    const left = ray(heading - half);
    const right = ray(heading + half);
    result.camera = camera;
    result.wedge = `M ${camera.x} ${camera.y} L ${left.x} ${left.y} L ${right.x} ${right.y} Z`;
    result.leftEdge = { x1: camera.x, y1: camera.y, x2: left.x, y2: left.y };
    result.rightEdge = { x1: camera.x, y1: camera.y, x2: right.x, y2: right.y };
    minX = Math.min(minX, camera.x);
    minY = Math.min(minY, camera.y);
    maxX = Math.max(maxX, camera.x);
    maxY = Math.max(maxY, camera.y);
  }

  const margin = MARGIN * width;
  const box = {
    x: minX - margin,
    y: minY - margin,
    width: maxX - minX + 2 * margin,
    height: maxY - minY + 2 * margin,
  };
  result.viewBox = `${box.x} ${box.y} ${box.width} ${box.height}`;
  result.background = box;
  return result;
});

const poseText = computed(() => {
  const pose = calibrationAssetStore.cameraPose;
  if (!pose) return null;
  return t("calibration_asset.calibration.pose", {
    height: pose.height?.toFixed(1) ?? "–",
    tilt: pose.tilt_deg?.toFixed(1) ?? "–",
    fov: pose.horizontal_fov_deg?.toFixed(1) ?? "–",
  });
});
</script>

<style scoped>
.camera-view {
  display: block;
  width: 100%;
  /* what is left of the dialog's maximum height (90vh) after the toolbar, the padding and the two lines of
     text below, so the dialog never needs a scrollbar */
  max-height: calc(90vh - 230px);
}

.surroundings {
  fill: rgba(var(--v-theme-on-surface), 0.06);
}

.fov-area {
  fill: rgb(var(--v-theme-primary));
  fill-opacity: 0.15;
}

.fov-edge {
  stroke: rgb(var(--v-theme-primary));
}

.camera {
  fill: rgb(var(--v-theme-primary));
  stroke: white;
}
</style>
