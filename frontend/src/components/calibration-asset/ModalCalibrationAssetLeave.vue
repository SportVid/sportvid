<template>
  <!-- Asked when the editor is left with unsaved edits (store: requestLeave / pendingLeave). -->
  <v-dialog v-model="dialog" width="600px">
    <v-card>
      <v-toolbar color="primary">
        <v-toolbar-title class="text-h6">
          {{ $t("modal.calibration_asset.leave.title") }}
        </v-toolbar-title>

        <template #append>
          <v-btn icon="mdi-close" @click="dialog = false" variant="plain" color="grey" />
        </template>
      </v-toolbar>

      <v-card-text>
        {{ $t("modal.calibration_asset.leave.text") }}
      </v-card-text>

      <v-card-actions class="justify-end">
        <v-btn size="small" @click="dialog = false">
          {{ $t("button.cancel") }}
        </v-btn>
        <v-btn size="small" color="error" @click="leave">
          {{ $t("modal.calibration_asset.leave.discard") }}
        </v-btn>
        <v-btn size="small" color="primary" variant="flat" @click="save">
          {{ $t("button.save") }}
        </v-btn>
      </v-card-actions>
    </v-card>
  </v-dialog>
</template>

<script setup>
import { computed } from "vue";
import { useCalibrationAssetStore } from "@/stores/calibration_asset";

const calibrationAssetStore = useCalibrationAssetStore();
const emit = defineEmits(["save"]);

// open while a leave is parked; closing it any other way stays in the editor
const dialog = computed({
  get: () => calibrationAssetStore.pendingLeave !== null,
  set: (value) => {
    if (!value) calibrationAssetStore.cancelLeave();
  },
});

const leave = () => calibrationAssetStore.confirmLeave();
// stays in the editor and opens the save (or update) dialog; leaving afterwards no longer asks
const save = () => {
  calibrationAssetStore.cancelLeave();
  emit("save");
};
</script>
