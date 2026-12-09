<template>
  <div style="height: 60vh" data-tour="calibration-asset-menu">
    <v-col>
      <v-row
        class="text-h6 text-grey font-weight-light mx-16 px-10 mt-8"
        style="
          align-items: center;
          justify-content: center;
          text-align: center;
          line-height: 1.5;
          height: 25vh;
        "
        v-html="$t('calibration_asset.not_selected')"
      />
      <!-- Unsaved work from an earlier visit (closed tab, reload, crash): offered, not applied
           silently, since the user may want to start over. -->
      <v-row v-if="draft" style="justify-content: center" class="mb-6">
        <v-alert
          type="info"
          variant="tonal"
          density="compact"
          max-width="560"
          data-tour="calibration-draft"
        >
          <div>
            {{
              $t(
                draft.assetName
                  ? "calibration_asset.draft.found_asset"
                  : "calibration_asset.draft.found_new",
                {
                  name: draft.assetName,
                  points: draft.pointCount,
                  frames: draft.frameCount,
                  time: new Date(draft.savedAt).toLocaleString(locale),
                }
              )
            }}
          </div>
          <div class="text-caption text-medium-emphasis">
            {{ $t("calibration_asset.draft.replace_hint") }}
          </div>
          <div class="d-flex justify-end mt-2" style="gap: 8px">
            <v-btn size="small" variant="text" @click="calibrationAssetStore.clearDraft()">
              {{ $t("calibration_asset.draft.discard") }}
            </v-btn>
            <v-btn size="small" color="primary" @click="calibrationAssetStore.restoreDraft()">
              {{ $t("calibration_asset.draft.restore") }}
            </v-btn>
          </div>
        </v-alert>
      </v-row>
      <v-row style="justify-content: center">
        <v-btn @click="showModalCalibrationAssetCreate = true">{{
          $t("calibration_asset.create")
        }}</v-btn>
      </v-row>
      <v-row style="justify-content: center" class="mt-8">
        <v-btn @click="showModalCalibrationAssetSelect = true">{{
          $t("calibration_asset.select")
        }}</v-btn>
        <ModalCalibrationAssetCreate
          v-if="showModalCalibrationAssetCreate"
          v-model="showModalCalibrationAssetCreate"
        />
        <ModalCalibrationAssetSelect
          v-if="showModalCalibrationAssetSelect"
          v-model="showModalCalibrationAssetSelect"
        />
      </v-row>
    </v-col>
  </div>
</template>

<script setup>
import { ref, computed } from "vue";
import { useI18n } from "vue-i18n";
import { useCalibrationAssetStore } from "@/stores/calibration_asset";
import ModalCalibrationAssetCreate from "@/components/calibration-asset/ModalCalibrationAssetCreate.vue";
import ModalCalibrationAssetSelect from "@/components/calibration-asset/ModalCalibrationAssetSelect.vue";

const showModalCalibrationAssetCreate = ref(false);
const showModalCalibrationAssetSelect = ref(false);

const { locale } = useI18n();
const calibrationAssetStore = useCalibrationAssetStore();
const draft = computed(() => calibrationAssetStore.storedDraft);
</script>
