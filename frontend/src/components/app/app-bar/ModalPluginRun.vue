<template>
  <v-dialog v-model="dialog" width="60%">
    <v-card>
      <v-toolbar color="primary">
        <v-toolbar-title class="text-h6">{{ name }}</v-toolbar-title>

        <template #append>
          <v-btn icon="mdi-close" @click="dialog = false" variant="plain" color="grey" />
        </template>
      </v-toolbar>

      <v-card-text style="max-height: 70vh; overflow-y: auto">
        <div style="padding-bottom: 2em" v-html="description" />

        <Parameters
          :parameters="parameters"
          :videoIds="targetVideoIds"
          @create-calibration="onCreateCalibration"
          @select-calibration="onSelectCalibration"
        />

        <!-- Counts only the parameters that would actually render -- a plugin whose optional
             parameters are all inapplicable to the current selection (e.g. the lens solver's
             ones while DLT+RANSAC is the picked calibration method) would otherwise offer an
             empty "Advanced options" panel. -->
        <v-expansion-panels
          v-if="visibleOptionalParameters.length > 0 && userStore.experienceMode !== 'simple'"
          class="mt-4"
          data-tour="kpi-advanced-options"
        >
          <v-expansion-panel>
            <v-expansion-panel-title expand-icon="mdi-menu-down">
              {{ $t("modal.plugin.advanced_options") }}
            </v-expansion-panel-title>

            <v-expansion-panel-text>
              <Parameters :parameters="optionalParameters" :videoIds="targetVideoIds" />
            </v-expansion-panel-text>
          </v-expansion-panel>
        </v-expansion-panels>

        <v-alert
          v-if="restartRunId"
          type="info"
          variant="tonal"
          density="compact"
          class="mt-4 text-body-2"
        >
          {{ $t("modal.plugin.restart_hint") }}
        </v-alert>

        <v-row class="mt-4">
          <v-spacer />
          <v-btn
            :data-tour="runButtonDataTour"
            :disabled="hasMissingRequired || running"
            :loading="running"
            :prepend-icon="restartRunId ? 'mdi-restart' : undefined"
            @click="run"
          >
            {{ restartRunId ? $t("button.restart_plugin") : $t("button.run_plugin") }}
          </v-btn>
        </v-row>
      </v-card-text>
    </v-card>
  </v-dialog>

  <ModalCalibrationAssetCreate v-if="showCalibrationCreate" v-model="showCalibrationCreate" />
</template>

<script setup>
import { computed, ref, watch } from "vue";
import { useUserStore } from "@/stores/user";
import {
  applyLensProfileSelection,
  applySubmittedParameters,
  submitPlugin,
} from "@/composables/usePluginParams";
import { usePluginRunStore } from "@/stores/plugin_run";
import { useCalibrationCreateFlow } from "@/composables/useCalibrationCreateFlow";
import Parameters from "./Parameters.vue";
import ModalCalibrationAssetCreate from "@/components/calibration-asset/ModalCalibrationAssetCreate.vue";

const userStore = useUserStore();
const pluginRunStore = usePluginRunStore();

const props = defineProps({
  modelValue: {
    type: Boolean,
    default: false,
  },
  plugin: String,
  name: String,
  description: String,
  paramsFactory: Function,
  videoId: [String, Number],
  // Batch (ModalPlugin): the run is started once per video. Only for forms that pick nothing of one
  // particular video (PLUGINS' `batch`); without it the run is for `videoId`.
  videoIds: {
    type: Array,
    default: null,
  },
  runButtonDataTour: {
    type: String,
    default: undefined,
  },
  // Restart (ModalStatus): the run being started again. The form opens with the parameters it was
  // submitted with (`initialValues`, its request_parameters), and once the new run is queued the
  // old one is deleted -- with its results, like the status list's delete button.
  restartRunId: {
    type: String,
    default: null,
  },
  initialValues: {
    type: Object,
    default: null,
  },
});

const emit = defineEmits(["update:modelValue"]);

const dialog = ref(props.modelValue);
watch(
  () => dialog.value,
  (value) => {
    emit("update:modelValue", value);
  }
);
watch(
  () => props.modelValue,
  (value) => {
    if (value) {
      dialog.value = true;
    }
  }
);

const { parameters, optionalParameters, plugin: derivedPlugin } = props.paramsFactory();
if (props.initialValues) {
  applySubmittedParameters({ parameters, optionalParameters }, props.initialValues, props.plugin);
}

const { showCalibrationCreate, onCreateCalibration, onSelectCalibration } =
  useCalibrationCreateFlow(dialog);

// A params factory can derive the plugin to run itself (calibrationParams does, from the video's
// lens profile) and hand it back as a computed; for every other factory the `plugin` prop says
// what runs.
const allParams = computed(() => [...parameters.value, ...optionalParameters.value]);
const visibleOptionalParameters = computed(
  () => optionalParameters.value?.filter((p) => !p.hidden && !p.simpleHidden) ?? []
);
const activePlugin = computed(() => derivedPlugin?.value ?? props.plugin);
const targetVideoIds = computed(() => (props.videoIds?.length ? props.videoIds : [props.videoId]));

// `required` parameters (the calibration asset) need a value before the run can start, a `validate`d one a
// valid value (the pitch filter's play area); hidden ones are skipped.
const hasMissingRequired = computed(() =>
  allParams.value.some(
    (p) =>
      !p.hidden &&
      ((p.required && (p.value === null || p.value === undefined || p.value === "")) ||
        (p.validate && !p.validate(p.value)))
  )
);

const running = ref(false);
const run = async () => {
  running.value = true;
  try {
    // A lens profile picked in this dialog is a property of the video and has to be saved before
    // the run starts, since the backend task reads it from there (and it decides which calibration
    // plugin runs). If it can't be saved the run is not started.
    if (!(await applyLensProfileSelection(allParams.value, props.videoId))) return;
    const results = await Promise.all(
      targetVideoIds.value.map((id) => submitPlugin(activePlugin.value, allParams.value, id))
    );
    // A run that couldn't be started keeps the dialog open (the store has logged why).
    if (results.some((r) => r?.status !== "ok")) return;
    const res = results[0];
    // The old run only goes once its replacement is queued; a restart that failed to start
    // leaves it in place.
    if (props.restartRunId) {
      await pluginRunStore.deletePlugins({ ids: [props.restartRunId], quiet: true });
    }
    dialog.value = false;
  } catch (err) {
    console.error("Failed to start plugin run:", err);
  } finally {
    running.value = false;
  }
};
</script>
