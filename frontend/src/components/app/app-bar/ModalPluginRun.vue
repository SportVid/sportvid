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
          :type="restartFinished ? 'warning' : 'info'"
          variant="tonal"
          density="compact"
          class="mt-4 text-body-2"
        >
          {{
            restartFinished
              ? $t("modal.plugin.restart_hint_finished")
              : $t("modal.plugin.restart_hint")
          }}
        </v-alert>

        <v-alert
          v-if="restartError"
          type="error"
          variant="tonal"
          density="compact"
          class="mt-4 text-body-2"
        >
          {{ restartError }}
        </v-alert>

        <!-- A finished run: the button clicked decides between replacing it and a new run next to it; any
             other restarted run is replaced. -->
        <v-row class="mt-4">
          <v-spacer />
          <v-btn
            v-if="restartRunId && restartFinished"
            class="mr-2"
            color="warning"
            variant="outlined"
            prepend-icon="mdi-restart"
            :disabled="hasMissingRequired || running !== null"
            :loading="running === 'replace'"
            @click="run(true)"
          >
            {{ $t("button.replace_plugin_run") }}
          </v-btn>
          <v-btn
            :data-tour="runButtonDataTour"
            :disabled="hasMissingRequired || running !== null"
            :loading="running === 'run'"
            :prepend-icon="restartRunId && !restartFinished ? 'mdi-restart' : undefined"
            @click="run(!!restartRunId && !restartFinished)"
          >
            {{
              restartRunId && !restartFinished
                ? $t("button.restart_plugin")
                : $t("button.run_plugin")
            }}
          </v-btn>
        </v-row>
      </v-card-text>
    </v-card>
  </v-dialog>

  <ModalCalibrationAssetCreate v-if="showCalibrationCreate" v-model="showCalibrationCreate" />
</template>

<script setup>
import { computed, ref, watch } from "vue";
import { useI18n } from "vue-i18n";
import { useUserStore } from "@/stores/user";
import {
  applyLensProfileSelection,
  applySubmittedParameters,
  restartPlugin,
  submitPlugin,
} from "@/composables/usePluginParams";
import { useCalibrationCreateFlow } from "@/composables/useCalibrationCreateFlow";
import Parameters from "./Parameters.vue";
import ModalCalibrationAssetCreate from "@/components/calibration-asset/ModalCalibrationAssetCreate.vue";

const { t, te } = useI18n();
const userStore = useUserStore();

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
  // submitted with (`initialValues`, its request_parameters); plugin/run/restart queues the new run and
  // then deletes the old one -- with its results, like the status list's delete button.
  restartRunId: {
    type: String,
    default: null,
  },
  // The restarted run is DONE: its own button replaces it, the run button starts a new run next to it.
  restartFinished: {
    type: Boolean,
    default: false,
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

// Why the backend refused a restart (plugin/run/restart: run_finished, run_has_dependents, ...).
const restartError = ref(null);
const restartErrorText = (type) => {
  const key = `modal.plugin.restart_error.${type}`;
  return te(key) ? t(key) : t("modal.plugin.restart_error.other", { type });
};

// Which button's run is being started ("replace" | "run"), null while none is.
const running = ref(null);
// `replace`: the run replaces `restartRunId` (plugin/run/restart) instead of starting next to it (plugin/run/new).
const run = async (replace = false) => {
  running.value = replace && props.restartFinished ? "replace" : "run";
  restartError.value = null;
  try {
    // A lens profile picked in this dialog is a property of the video and has to be saved before
    // the run starts, since the backend task reads it from there (and it decides which calibration
    // plugin runs). If it can't be saved the run is not started.
    if (!(await applyLensProfileSelection(allParams.value, props.videoId))) return;
    // The backend replaces the run: queues the new one, then deletes the old one (a failed start leaves it).
    if (replace) {
      const res = await restartPlugin(
        activePlugin.value,
        allParams.value,
        props.videoId,
        props.restartRunId,
        props.restartFinished
      );
      if (res?.status !== "ok") {
        restartError.value = restartErrorText(res?.type);
        return;
      }
      dialog.value = false;
      return;
    }
    const results = await Promise.all(
      targetVideoIds.value.map((id) => submitPlugin(activePlugin.value, allParams.value, id))
    );
    // A run that couldn't be started keeps the dialog open (the store has logged why).
    if (results.some((r) => r?.status !== "ok")) return;
    dialog.value = false;
  } catch (err) {
    console.error("Failed to start plugin run:", err);
  } finally {
    running.value = null;
  }
};
</script>
