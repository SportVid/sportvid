<template>
  <v-dialog v-model="dialog" width="700">
    <v-card>
      <v-toolbar color="primary">
        <v-toolbar-title class="text-h6">{{ $t("lens_profile.title") }}</v-toolbar-title>

        <template #append>
          <v-btn icon="mdi-close" @click="dialog = false" variant="plain" color="grey" />
        </template>
      </v-toolbar>

      <!-- Step 1: pick and save the video's lens profile -->
      <v-card-text v-if="!rerunAssets" class="pt-4">
        <LensProfileSelect v-model="selection" :video="videoData" />

        <v-alert
          v-if="error"
          type="error"
          density="compact"
          variant="tonal"
          border="start"
          class="mt-3"
          style="font-size: 0.8rem"
        >
          {{ error }}
        </v-alert>

        <v-row class="mt-4">
          <v-spacer />
          <v-btn :loading="saving" :disabled="!selection" @click="submit">{{
            $t("button.save")
          }}</v-btn>
        </v-row>
      </v-card-text>

      <!-- Step 2, after the profile changed: existing calibrations keep the lens they were computed with, so
           offer to calibrate one asset again. That adds a calibration to it (and makes it the active one);
           the earlier ones stay and can be picked again in the asset selection. -->
      <v-card-text v-else class="pt-4">
        <div class="text-body-2 mb-3">{{ $t("lens_profile.rerun.text") }}</div>

        <!-- One panel per asset, as in the asset selection, listing its calibrations; picking one picks its
             asset (the run starts from the asset's clicks). -->
        <v-expansion-panels
          v-model="openAssetId"
          variant="accordion"
          style="max-height: 400px; overflow-y: auto"
        >
          <v-expansion-panel v-for="asset in rerunAssets" :key="asset.id" :value="asset.id">
            <v-expansion-panel-title>
              <div class="d-flex align-center w-100">
                <span :class="{ 'text-primary': rerunAssetId === asset.id }">{{ asset.name }}</span>
                <v-spacer />
                <span class="text-caption text-medium-emphasis mr-2">
                  {{ $t("lens_profile.rerun.calibration_count", asset.calibrations.length) }}
                </span>
              </div>
            </v-expansion-panel-title>

            <v-expansion-panel-text>
              <CalibrationList
                :asset="asset"
                pick-mode
                :selected-id="selectedCalibrationId"
                @select="pickCalibration(asset, $event)"
              />
            </v-expansion-panel-text>
          </v-expansion-panel>
        </v-expansion-panels>

        <v-alert
          v-if="error"
          type="error"
          density="compact"
          variant="tonal"
          border="start"
          class="mt-3"
          style="font-size: 0.8rem"
        >
          {{ error }}
        </v-alert>

        <v-row class="mt-4">
          <v-spacer />
          <v-btn variant="text" class="mr-2" @click="dialog = false">
            {{ $t("lens_profile.rerun.skip") }}
          </v-btn>
          <v-btn :loading="saving" :disabled="!rerunAssetId" prepend-icon="mdi-restart" @click="rerun">
            {{ $t("lens_profile.rerun.run") }}
          </v-btn>
        </v-row>
      </v-card-text>
    </v-card>
  </v-dialog>
</template>

<script setup>
import { ref, computed } from "vue";
import { useI18n } from "vue-i18n";
import { usePlayerStore } from "@/stores/player";
import { useVideoStore } from "@/stores/video";
import { useLensProfileStore } from "@/stores/lens_profile";
import { useCalibrationAssetStore } from "@/stores/calibration_asset";
import { usePluginRunStore } from "@/stores/plugin_run";
import { submitPlugin } from "@/composables/usePluginParams";
import LensProfileSelect from "@/components/video/LensProfileSelect.vue";
import CalibrationList from "@/components/calibration-asset/CalibrationList.vue";

const { t } = useI18n();
const playerStore = usePlayerStore();
const videoStore = useVideoStore();
const lensProfileStore = useLensProfileStore();
const calibrationAssetStore = useCalibrationAssetStore();
const pluginRunStore = usePluginRunStore();

const props = defineProps({
  video: {
    type: [String, Number],
    required: true,
  },
  modelValue: {
    type: Boolean,
    default: false,
  },
});

const emit = defineEmits(["update:modelValue"]);

const dialog = computed({
  get: () => props.modelValue,
  set: (value) => emit("update:modelValue", value),
});

const videoData = computed(() => videoStore.get(props.video) ?? null);

const saving = ref(false);
const error = ref(null);
// The picker's report; not re-synced from the video entry, which every gallery refresh replaces. Null until mounted.
const selection = ref(null);

// Step 2: the video's assets that have a calibration (null while step 1 is shown), and the one to calibrate again.
const rerunAssets = ref(null);
const rerunAssetId = ref(null);
// The open panel, and the picked calibration (its asset is the one calibrated again).
const openAssetId = ref(null);
const selectedCalibrationId = ref(null);
const pickCalibration = (asset, calibration) => {
  selectedCalibrationId.value = calibration?.id ?? null;
  rerunAssetId.value = calibration ? asset.id : null;
};

const submit = async () => {
  if (saving.value || !selection.value) return;
  saving.value = true;
  error.value = null;
  // what the video carried before, to tell whether the lens actually changed
  const before = {
    lensProfileId: videoData.value?.lens_profile_id ?? null,
    lensCrop: videoData.value?.lens_crop ?? 1.0,
  };
  try {
    const res = await lensProfileStore.setForVideo({
      videoId: props.video,
      lensProfileId: selection.value.lensProfileId,
      lensCrop: selection.value.lensCrop,
    });
    if (res.status !== "ok") {
      const key = `lens_profile.error_${res.type ?? "generic"}`;
      error.value = t(key) === key ? (res.reason ?? t("lens_profile.error_generic")) : t(key);
      return;
    }
    // the response is the updated video entry -- patch it into the gallery's map so it and a
    // later reopen show the assignment without refetching the whole list, and into the player's
    // single open video if it happens to be this one (the calibration rule reads it from there)
    videoStore.upsert(res.entry);
    if (playerStore.video?.id === res.entry.id) {
      await playerStore.fetchVideo({ videoId: res.entry.id });
    }

    const changed =
      before.lensProfileId !== (selection.value.lensProfileId ?? null) ||
      (selection.value.lensProfileId && before.lensCrop !== selection.value.lensCrop);
    if (changed) {
      const assets = (await calibrationAssetStore.fetchCalibrationAssetsForVideo(props.video)).filter(
        (asset) => asset.calibrations?.length
      );
      if (assets.length) {
        rerunAssets.value = assets;
        rerunAssetId.value = null;
        selectedCalibrationId.value = null;
        openAssetId.value = assets.length === 1 ? assets[0].id : null;
        return;
      }
    }
    dialog.value = false;
  } finally {
    saving.value = false;
  }
};

// One calibration run over the picked asset, with the form's defaults. Which plugin runs follows from the profile,
// as in the calibration dialog (calibrationParams): with one its DLT, without one the lens solved from the video.
const rerun = async () => {
  if (saving.value || !rerunAssetId.value) return;
  saving.value = true;
  error.value = null;
  try {
    const available = await pluginRunStore.fetchAvailable();
    const canSolve = available === null || available.includes("calibration_lens_solve");
    const plugin =
      !selection.value?.lensProfileId && canSolve ? "calibration_lens_solve" : "calibration_static_dlt";
    const res = await submitPlugin(
      plugin,
      [{ name: "calibration_id", value: rerunAssetId.value }],
      props.video
    );
    if (res?.status !== "ok") {
      error.value = t("lens_profile.rerun.failed");
      return;
    }
    dialog.value = false;
  } catch (err) {
    console.error("Failed to start the calibration run:", err);
    error.value = t("lens_profile.rerun.failed");
  } finally {
    saving.value = false;
  }
};
</script>
