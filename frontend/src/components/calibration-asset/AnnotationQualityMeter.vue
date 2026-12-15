<template>
  <!-- How well the clicks so far can pin down a calibration, like a password-strength meter: one
       segment per level, the label, and on hover what the level is short of. Graded by the backend
       (calibration_assets/annotation_quality) on every change, unsaved ones included. -->
  <v-tooltip v-if="quality" location="top" max-width="320">
    <template #activator="{ props }">
      <div v-bind="props" class="quality-meter" data-tour="calibration-quality-meter">
        <div class="segments">
          <div
            v-for="i in quality.max_level"
            :key="i"
            class="segment"
            :style="{
              background:
                i <= quality.level ? `rgb(var(--v-theme-${color}))` : 'rgba(128, 128, 128, 0.3)',
            }"
          />
        </div>
        <div class="text-caption" :class="`text-${color}`">
          {{ $t(`calibration_asset.quality.levels.${quality.label}`) }}
        </div>
      </div>
    </template>

    <div class="text-caption">
      <div class="font-weight-bold mb-1">{{ $t("calibration_asset.quality.title") }}</div>
      <div>
        {{
          $t("calibration_asset.quality.measures", {
            count: quality.measures.count,
            off_line: quality.measures.off_line,
            spread: Math.round(quality.measures.spread * 100),
          })
        }}
      </div>
      <template v-if="quality.next">
        <div class="mt-1">{{ $t("calibration_asset.quality.next") }}</div>
        <ul class="ml-4">
          <li v-for="hint in quality.hints" :key="hint">
            {{
              $t(`calibration_asset.quality.hints.${hint}`, {
                count: quality.next.count,
                off_line: quality.next.off_line,
                spread: Math.round(quality.next.spread * 100),
              })
            }}
          </li>
        </ul>
      </template>
      <div v-else class="mt-1">{{ $t("calibration_asset.quality.top") }}</div>
    </div>
  </v-tooltip>
</template>

<script setup>
import { computed } from "vue";
import { useCalibrationAssetStore } from "@/stores/calibration_asset";

const calibrationAssetStore = useCalibrationAssetStore();
const quality = computed(() => calibrationAssetStore.annotationQuality);
const COLORS = ["error", "error", "warning", "success", "success"];
const color = computed(() => COLORS[quality.value?.level ?? 0]);
</script>

<style scoped>
.quality-meter {
  display: flex;
  flex-direction: column;
  align-items: center;
  margin: 0 8px;
  /* level with the marker buttons next to it */
  position: relative;
  top: 2px;
  cursor: default;
}
.segments {
  display: flex;
  gap: 3px;
}
.segment {
  width: 18px;
  height: 6px;
  border-radius: 3px;
}
</style>
