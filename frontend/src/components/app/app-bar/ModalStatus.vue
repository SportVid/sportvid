<template>
  <v-dialog v-model="dialog" width="1000px" max-width="95vw">
    <v-card>
      <v-toolbar color="primary">
        <v-toolbar-title class="text-h6">
          {{ $t("modal.status.title") }}
        </v-toolbar-title>

        <template #append>
          <v-btn icon="mdi-close" @click="dialog = false" variant="plain" color="grey" />
        </template>
      </v-toolbar>

      <v-card-text class="mt-2 scrollable-content">
        <div class="mb-4">
          <div class="status-area mb-3 d-flex align-center" :class="`state-${posdataOverallState}`">
            <v-icon :color="stateColor(posdataOverallState)" size="28" class="mr-5">
              {{ stateIcon(posdataOverallState) }}
              <v-tooltip activator="parent" location="top">{{
                stateText(posdataOverallState, posdataAllTypes)
              }}</v-tooltip>
            </v-icon>

            <div class="flex-grow-1">
              <div class="font-weight-medium mb-2">{{ $t("modal.status.area.posdata") }}</div>

              <div class="d-flex align-center flex-wrap mb-2">
                <span class="text-caption text-medium-emphasis mr-3">{{
                  $t("modal.status.variant.auto")
                }}</span>
                <div class="d-flex align-center mr-4">
                  <v-icon :color="stateColor(playerTrackingState)" size="18" class="mr-1">
                    {{ stateIcon(playerTrackingState) }}
                  </v-icon>
                  <span class="text-caption">{{ $t("modal.status.source.player_tracking") }}</span>
                </div>
                <div class="d-flex align-center mr-4">
                  <v-icon :color="stateColor(dltState)" size="18" class="mr-1">
                    {{ stateIcon(dltState) }}
                  </v-icon>
                  <span class="text-caption">{{ $t("modal.status.source.calibration") }}</span>
                </div>
                <div class="d-flex align-center">
                  <v-icon :color="stateColor(objectTrackingState)" size="18" class="mr-1">
                    {{ stateIcon(objectTrackingState) }}
                    <v-tooltip activator="parent" location="top">{{
                      $t("modal.status.optional")
                    }}</v-tooltip>
                  </v-icon>
                  <span class="text-caption text-medium-emphasis">{{
                    $t("modal.status.source.object_tracking")
                  }}</span>
                </div>
              </div>

              <div class="d-flex align-center mt-n2 mb-0">
                <v-divider class="flex-grow-1" />
                <span class="text-caption text-medium-emphasis mx-2">{{
                  $t("modal.status.variant.or")
                }}</span>
                <v-divider class="flex-grow-1" />
              </div>

              <div class="d-flex align-center">
                <span class="text-caption text-medium-emphasis mr-3">{{
                  $t("modal.status.variant.manual")
                }}</span>
                <div class="d-flex align-center">
                  <v-icon :color="stateColor(uploadState)" size="18" class="mr-1">
                    {{ stateIcon(uploadState) }}
                  </v-icon>
                  <span class="text-caption">{{ $t("modal.status.source.upload") }}</span>
                </div>
              </div>
            </div>
          </div>

          <div class="status-area d-flex align-center" :class="`state-${kpiState}`">
            <v-icon :color="stateColor(kpiState)" size="28" class="mr-5">
              {{ stateIcon(kpiState) }}
              <v-tooltip activator="parent" location="top">{{
                stateText(kpiState, kpiTypes)
              }}</v-tooltip>
            </v-icon>

            <div>
              <div class="font-weight-medium">{{ $t("modal.status.area.kpi") }}</div>
              <div v-if="!posdataAvailable" class="text-caption text-medium-emphasis mt-1">
                {{ $t("modal.status.kpi_requires_posdata") }}
              </div>
            </div>
          </div>
        </div>

        <v-divider class="mb-4" />

        <v-data-table
          data-tour="status-table"
          color="primary"
          hide-default-footer
          :headers="headers"
          :items="props.pluginRuns"
          item-value="id"
          v-model:expanded="expandedIds"
          :row-props="({ item }) => (expandedIds.includes(item.id) ? { class: 'row-expanded' } : {})"
          class="mb-3 status-table"
        >
          <template #item.type="{ item }">
            {{ item.type }}
          </template>
          <template #item.date="{ item }">
            <span class="text-no-wrap">{{ formatLocalDate(item.date) }}</span>
          </template>
          <template #item.progress="{ item, index }">
            <div class="d-flex align-center" style="gap: 8px; min-width: 120px">
              <v-progress-linear
                :model-value="progressComputed[index]"
                :indeterminate="runIndeterminate(item)"
                height="8"
                color="primary"
                rounded
                class="flex-grow-1"
              />
              <span
                v-if="runEtaText(item)"
                class="text-caption text-medium-emphasis text-no-wrap"
                >{{ runEtaText(item) }}</span
              >
            </div>
          </template>
          <template #item.status="{ item, value }">
            <v-chip
              :color="runDetail(item)?.kind === 'warning' ? 'warning' : progressColor(value)"
              variant="flat"
              :prepend-icon="runDetail(item)?.kind === 'warning' ? 'mdi-alert-outline' : undefined"
              @click="toggleExpanded(item.id)"
            >
              {{ getStatusText(value) }}
            </v-chip>
          </template>
          <template #item.actions="{ item }">
            <div class="d-flex align-center justify-end text-no-wrap">
              <template v-if="props.canWrite">
                <v-btn
                  icon="mdi-restart"
                  size="small"
                  variant="text"
                  color="primary"
                  :disabled="!canRestart(item)"
                  @click="openRestart(item)"
                />

                <v-menu location="bottom end" :close-on-content-click="false">
                  <template #activator="{ props: menuProps }">
                    <v-btn
                      v-bind="menuProps"
                      icon="mdi-delete-outline"
                      size="small"
                      variant="text"
                      color="error"
                    />
                  </template>
                  <template #default="{ isActive }">
                    <v-card width="480" class="pa-3">
                      <div class="text-body-2 mb-3">{{ $t("modal.status.run.delete_confirm") }}</div>
                      <div class="d-flex justify-end" style="gap: 8px">
                        <v-btn size="small" variant="text" @click="isActive.value = false">
                          {{ $t("button.cancel") }}
                        </v-btn>
                        <v-btn
                          size="small"
                          color="error"
                          variant="flat"
                          @click="
                            isActive.value = false;
                            deleteRun(item);
                          "
                        >
                          {{ $t("button.delete") }}
                        </v-btn>
                      </div>
                    </v-card>
                  </template>
                </v-menu>
              </template>

              <v-btn
                :icon="expandedIds.includes(item.id) ? 'mdi-chevron-up' : 'mdi-chevron-down'"
                size="small"
                variant="text"
                @click="toggleExpanded(item.id)"
              />
            </div>
          </template>
          <template #expanded-row="{ columns, item }">
            <tr class="detail-row">
              <td :colspan="columns.length">
                <div class="run-details">
                  <!-- what went wrong first: with many parameters it would otherwise end up far down -->
                  <template v-if="runDetail(item)">
                    <div
                      v-for="(line, i) in runDetail(item).lines"
                      :key="i"
                      class="run-detail text-body-2 d-flex align-start"
                    >
                      <v-icon v-if="i === 0" size="18" :color="runDetail(item).kind" class="mr-2">
                        {{
                          runDetail(item).kind === "warning"
                            ? "mdi-alert-outline"
                            : "mdi-alert-circle-outline"
                        }}
                      </v-icon>
                      <span :class="{ 'detail-indent': i > 0 }">{{ line }}</span>
                    </div>
                    <v-divider class="my-2" />
                  </template>

                  <div v-if="variantText(item)" class="text-body-2 mb-2">
                    <span class="text-medium-emphasis">{{ $t("modal.status.run.method") }}:</span>
                    {{ variantText(item) }}
                  </div>

                  <!-- What a calibration run computed: its calibration's camera pose and, for a solved
                       lens, the solver's stats (the asset list's calibrations, matched by run id) -->
                  <template v-if="runCalibration(item)">
                    <div class="text-caption text-medium-emphasis mb-1">
                      {{ $t("modal.status.run.result.title") }}
                    </div>
                    <div class="param-grid">
                      <div
                        v-for="entry in resultEntries(item)"
                        :key="entry.key"
                        class="param-entry"
                      >
                        <span class="text-medium-emphasis">{{ entry.label }}:</span>
                        <span class="param-value">{{ entry.value }}</span>
                      </div>
                    </div>
                    <div class="text-caption text-medium-emphasis mt-1">
                      {{
                        runCalibration(item).camera_pose
                          ? $t("modal.status.run.result.pose_hint")
                          : $t("modal.status.run.result.no_pose")
                      }}
                    </div>
                    <v-divider class="my-2" />
                  </template>

                  <div class="text-caption text-medium-emphasis mb-1">
                    {{ $t("modal.status.run.parameters") }}
                  </div>
                  <template v-if="parameterEntries(item).length">
                    <div class="param-grid">
                      <div
                        v-for="entry in visibleParameterEntries(item)"
                        :key="entry.key"
                        class="param-entry"
                      >
                        <span class="text-medium-emphasis">{{ entry.label }}:</span>
                        <span class="param-value">{{ entry.value }}</span>
                      </div>
                    </div>
                    <v-btn
                      v-if="parameterEntries(item).length > COLLAPSED_PARAMETERS"
                      variant="text"
                      size="small"
                      density="comfortable"
                      color="primary"
                      class="mt-1 px-1"
                      :append-icon="
                        allParamsIds.includes(item.id) ? 'mdi-chevron-up' : 'mdi-chevron-down'
                      "
                      @click="toggleAllParams(item.id)"
                    >
                      {{
                        allParamsIds.includes(item.id)
                          ? $t("modal.status.run.parameters_less")
                          : $t("modal.status.run.parameters_more", {
                              n: parameterEntries(item).length,
                            })
                      }}
                    </v-btn>
                  </template>
                  <div v-else class="text-body-2 text-medium-emphasis">
                    {{ $t("modal.status.run.no_parameters") }}
                  </div>
                </div>
              </td>
            </tr>
          </template>
        </v-data-table>

        <!-- Bulk deletion is a development tool; users delete single runs in the table above. -->
        <v-expansion-panels
          v-if="props.canWrite && userStore.role === 'admin'"
          data-tour="status-delete-panel"
        >
          <v-expansion-panel>
            <v-expansion-panel-title class="delete-panel-title">{{
              $t("modal.status.delete.title")
            }}</v-expansion-panel-title>
            <v-expansion-panel-text class="my-2">
              <v-row>
                <v-col cols="12" md="6">
                  <v-sheet class="pa-2 sheet-color" elevation="2" rounded>
                    <v-btn
                      block
                      color="error"
                      @click="
                        pluginRunStore.deletePlugins({ pluginRuns: props.pluginRuns, all: true })
                      "
                    >
                      {{ $t("modal.status.delete.all") }}
                    </v-btn>
                  </v-sheet>
                </v-col>

                <v-col cols="12" md="6">
                  <v-sheet class="pa-2 sheet-color" elevation="2" rounded>
                    <v-btn
                      block
                      color="error"
                      :disabled="!props.pluginRuns.length"
                      @click="
                        pluginRunStore.deletePlugins({
                          pluginRuns: props.pluginRuns,
                          videoId: playerStore.videoId,
                        })
                      "
                    >
                      {{ $t("modal.status.delete.video") }}
                    </v-btn>
                  </v-sheet>
                </v-col>

                <v-col cols="12" md="6">
                  <v-sheet class="pa-2 sheet-color" elevation="2" rounded>
                    <v-select
                      v-model="selectedPlugin"
                      :items="pluginTypes"
                      label="Select plugin"
                      item-title="type"
                      item-value="id"
                      variant="solo-filled"
                      density="comfortable"
                      :disabled="!props.pluginRuns.length"
                      chips
                    />
                    <v-btn
                      block
                      color="error"
                      class="mt-n2"
                      :disabled="!props.pluginRuns.length"
                      @click="
                        pluginRunStore.deletePlugins({
                          pluginRuns: props.pluginRuns,
                          plugin: selectedPlugin,
                        })
                      "
                    >
                      {{ $t("modal.status.delete.plugin") }}
                    </v-btn>
                  </v-sheet>
                </v-col>

                <v-col cols="12" md="6">
                  <v-sheet class="pa-2 sheet-color" elevation="2" rounded>
                    <v-select
                      v-model="selectedIds"
                      :items="props.pluginRuns"
                      label="Select individual plugin runs"
                      item-title="type"
                      item-value="id"
                      multiple
                      variant="solo-filled"
                      density="comfortable"
                      :disabled="!props.pluginRuns.length"
                    >
                      <template v-slot:selection="{ item, index }">
                        <v-chip v-if="index < 2" :text="item.title"></v-chip>

                        <span v-if="index === 2" class="text-grey text-caption align-self-center">
                          (+{{ selectedIds.length - 2 }} others)
                        </span>
                      </template>
                    </v-select>
                    <v-btn
                      class="mt-n2"
                      block
                      color="error"
                      :disabled="!props.pluginRuns.length"
                      @click="
                        pluginRunStore.deletePlugins({
                          pluginRuns: props.pluginRuns,
                          ids: selectedIds,
                        })
                      "
                    >
                      {{ $t("modal.status.delete.selected") }}
                    </v-btn>
                  </v-sheet>
                </v-col>
              </v-row>
            </v-expansion-panel-text>
          </v-expansion-panel>
        </v-expansion-panels>
      </v-card-text>
    </v-card>
  </v-dialog>

  <ModalPluginRun
    v-if="restartRun"
    v-model="showRestart"
    :plugin="restartRun.plugin"
    :name="$t(`modal.plugin.${restartForm.texts}.plugin_name`)"
    :description="$t(`modal.plugin.${restartForm.texts}.plugin_description`)"
    :paramsFactory="restartForm.factory"
    :videoId="playerStore.videoId"
    :restartRunId="restartRun.id"
    :restartFinished="restartRun.status === 'DONE'"
    :initialValues="restartRun.request_parameters ?? restartRun.parameters"
  />
</template>

<script setup>
import { ref, computed, watch, onMounted } from "vue";
import { useI18n } from "vue-i18n";
import { getEtaDisplay } from "@/plugins/time";
import { usePluginRunStore } from "@/stores/plugin_run";
import { usePlayerStore } from "@/stores/player";
import { usePluginRunResultStore } from "@/stores/plugin_run_result";
import { usePositionDataStatus } from "@/composables/usePositionDataStatus";
import { PLUGIN_FORMS } from "@/composables/usePluginParams";
import { useUserStore } from "@/stores/user";
import { useCalibrationAssetStore } from "@/stores/calibration_asset";
import { usePositionDataStore } from "@/stores/position_data";
import ModalPluginRun from "@/components/app/app-bar/ModalPluginRun.vue";

const pluginRunStore = usePluginRunStore();
const playerStore = usePlayerStore();
const pluginRunResultStore = usePluginRunResultStore();
const userStore = useUserStore();
const calibrationAssetStore = useCalibrationAssetStore();
const positionDataStore = usePositionDataStore();

const props = defineProps({
  modelValue: {
    type: Boolean,
    default: false,
  },
  pluginRuns: {
    type: Array,
    default: () => [],
  },
  canWrite: {
    type: Boolean,
    default: true,
  },
});

const emit = defineEmits(["update:modelValue"]);

const { t, te } = useI18n();

const pluginTypes = computed(() => [...new Set(props.pluginRuns.map((p) => p.type))]);
const selectedPlugin = ref(null);
const selectedIds = ref([]);
// The list changes with every progress event of a running plugin, so only what no longer exists is dropped
// from the selection -- clearing it on every change made a pick vanish again right away.
watch(
  () => props.pluginRuns,
  (runs) => {
    const ids = new Set(runs.map((r) => r.id));
    const kept = selectedIds.value.filter((id) => ids.has(id));
    if (kept.length !== selectedIds.value.length) selectedIds.value = kept;
    if (selectedPlugin.value && !runs.some((r) => r.type === selectedPlugin.value)) {
      selectedPlugin.value = null;
    }
  }
);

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

const headers = [
  { title: t("modal.status.plugin_name"), align: "start", key: "type", width: "32%" },
  { title: t("modal.status.date"), align: "start", key: "date", width: "19%" },
  { title: t("modal.status.progress"), align: "start", key: "progress", width: "24%" },
  { title: t("modal.status.status"), align: "start", key: "status", width: "13%" },
  // as narrow as its three buttons, so they sit right next to the status
  { title: "", align: "end", key: "actions", width: "1%", sortable: false },
];

const progressColor = (status) => {
  if (status === "ERROR") return "red";
  if (status === "RUNNING") return "blue";
  if (status === "DONE") return "green";
  return "yellow";
};

const getStatusText = (status) => {
  return t(`modal.plugin.status.${status.toLowerCase()}`);
};

// Rows whose details (method, parameters, failure reason / notices) are unfolded below them (toggled by the
// chevron or the status chip).
const expandedIds = ref([]);
const toggleExpanded = (id) => {
  expandedIds.value = expandedIds.value.includes(id)
    ? expandedIds.value.filter((e) => e !== id)
    : [...expandedIds.value, id];
};

// A {type, message, details} reason (a run's failure_reason or one of its outcome.notices) as
// text: the translated type (details fill its placeholders), else the backend's English message.
// A solver's own explanation (details.reason) is only available in English and is appended.
const reasonText = (reason) => {
  const key = `modal.plugin.failure.${reason.type}`;
  const text = te(key) ? t(key, reason.details || {}) : reason.message;
  if (!text) return null;
  const extra = reason.details?.reason;
  return extra && te(key) ? `${text} (${extra})` : text;
};

// Plugin types that share their outcome texts (modal.plugin.outcome.<group>.*).
const OUTCOME_GROUPS = {
  calibration_static_dlt: "calibration",
  calibration_lens_solve: "calibration",
};
const outcomeKey = (run, suffix) => `modal.plugin.outcome.${OUTCOME_GROUPS[run.plugin] ?? run.plugin}.${suffix}`;

// The method a run actually used, shown in its unfolded details: from the backend's outcome.variant once it
// is through (calibration_lens_solve may have fallen back to no lens correction), before that what
// its type plans to do. Plugins without outcome texts show nothing.
const variantText = (run) => {
  const variant = run.outcome?.variant;
  let key = null;
  if (variant) key = outcomeKey(run, variant);
  else if (run.status !== "DONE" && run.status !== "ERROR") key = outcomeKey(run, `planned_${run.plugin}`);
  return key && te(key) ? t(key, run.outcome?.details || {}) : null;
};

// What unfolds below a row: why it ended in ERROR (runs from before failure_reason existed get a
// generic internal error), or for a DONE run the hints of its outcome.notices -- led by what the
// variant means for the result when there is a text for it. Null when there is nothing to say,
// which is the normal case for a successful run.
const runDetail = (run) => {
  if (run.status === "ERROR") {
    const text = run.failure_reason && reasonText(run.failure_reason);
    return { kind: "error", lines: [text || t("modal.plugin.failure.internal_error")] };
  }
  // UNKNOWN: interrupted by a worker restart and not started again, with why not (backend/plugin_runs.py);
  // the restart button starts it again by hand.
  if (run.status === "UNKNOWN") {
    const text = run.failure_reason && reasonText(run.failure_reason);
    if (!text) return null;
    const lines = [text];
    const blockerKey = `modal.plugin.failure.not_requeued.${run.failure_reason.details?.not_requeued}`;
    if (te(blockerKey)) lines.push(t("modal.plugin.outcome.reason", { reason: t(blockerKey) }));
    return { kind: "warning", lines };
  }
  const notices = run.status === "DONE" ? run.outcome?.notices ?? [] : [];
  if (!notices.length) return null;
  const lines = [];
  const hintKey = run.outcome.variant && outcomeKey(run, `${run.outcome.variant}_hint`);
  if (hintKey && te(hintKey)) lines.push(t(hintKey));
  for (const notice of notices) {
    const text = reasonText(notice);
    if (text) lines.push(lines.length ? t("modal.plugin.outcome.reason", { reason: text }) : text);
  }
  return lines.length ? { kind: "warning", lines } : null;
};

// Status overview (read-only), derived from raw plugin runs / position data -- shared with
// PositionDataMenu's disabled-Select tooltip, see usePositionDataStatus.
const {
  playerTrackingState,
  objectTrackingState,
  dltState,
  uploadState,
  kpiState,
  posdataOverallState,
  posdataAvailable,
  maxProgress,
} = usePositionDataStatus();

const stateColor = (state) => {
  if (state === "done") return progressColor("DONE");
  if (state === "running") return progressColor("RUNNING");
  if (state === "error") return progressColor("ERROR");
  return "grey";
};

const stateIcon = (state) => {
  const icons = {
    done: "mdi-checkbox-marked-circle-outline",
    running: "mdi-progress-clock",
    error: "mdi-alert-circle-outline",
    none: "mdi-checkbox-blank-circle-outline",
  };
  return icons[state] || icons.none;
};

const stateText = (state, types = null) => {
  const key = state === "done" ? "available" : state;
  let text = t(`modal.status.state.${key}`);
  if (state === "running" && types) {
    const progress = maxProgress(types);
    if (progress !== null) {
      text += ` (${progress}%)`;
    }
  }
  return text;
};

// Just the type lists the template needs for stateText()'s progress lookup -- the actual
// state derivation lives in usePositionDataStatus now.
const posdataAllTypes = ["object_tracker", "calibration_static_dlt", "calibration_lens_solve", "posdata_convert"];
const kpiTypes = ["kpi_computation"];

// Cheap call (no add_results) so tracker runs can be classified as player- vs.
// object(ball)-tracking via their result name (see usePositionDataStatus's isBallTrackerRun).
// The calibration assets and position data lists name the IDs among the parameters (parameterEntries).
onMounted(() => {
  pluginRunResultStore.fetchForVideo({ videoId: playerStore.videoId });
  calibrationAssetStore.loadCalibrationAssetsList();
  positionDataStore.loadPositionDataList();
});

// --- restart / delete a single run ---

// Restart opens the plugin's own form, filled with what the run was submitted with; the new run replaces it
// (plugin/run/restart queues it, then deletes the old one). For a DONE run the dialog asks whether to replace it
// or start a new run next to it. Only for types with a form there and runs whose parameters were recorded; runs
// others still depend on are refused by the backend, shown in the dialog.
const canRestart = (run) => !!PLUGIN_FORMS[run.plugin] && run.request_parameters != null;
const restartRun = ref(null);
const restartForm = computed(() => (restartRun.value ? PLUGIN_FORMS[restartRun.value.plugin] : null));
const showRestart = computed({
  get: () => !!restartRun.value,
  set: (open) => {
    if (!open) restartRun.value = null;
  },
});
const openRestart = (run) => {
  if (canRestart(run)) restartRun.value = run;
};

// One run with its results (and what was computed from them), like the bulk delete below; a run that is
// still queued or running is cancelled by the backend.
const deleteRun = (run) => pluginRunStore.deletePlugins({ ids: [run.id] });

// --- the parameters a run was started with, for its unfolded details ---

// Where a parameter's label is looked up: the run type's own form texts first.
const LABEL_SCOPES = {
  calibration_static_dlt: ["calibration_static_dlt", "calibration_lens_solve"],
  calibration_lens_solve: ["calibration_lens_solve", "calibration_static_dlt"],
};
// Parameters whose form field has another name.
const LABEL_ALIASES = { pitch_limiter: "play_area" };

const translated = (key) => (te(key) && typeof t(key) === "string" && t(key) !== key ? t(key) : null);

const paramLabel = (run, path) => {
  const name = path[path.length - 1];
  // a nested group's field is named <subgroup>_<name> in the form (tracker_params.gta_link.enabled)
  const names = path.length > 2 ? [`${path[path.length - 2]}_${name}`, name] : [name];
  const scopes = LABEL_SCOPES[run.plugin] ?? [run.plugin];
  for (const n of names.map((n) => LABEL_ALIASES[n] ?? n)) {
    for (const scope of scopes) {
      const text = translated(`modal.plugin.${scope}.${n}`);
      if (text) return text;
    }
    const generic = translated(`modal.plugin.${n}`);
    if (generic) return generic;
  }
  return names[0].replace(/_/g, " ");
};

const normalizeId = (id) => String(id).replace(/-/g, "").toLowerCase();
const isId = (value) => typeof value === "string" && /^[0-9a-f]{32}$/.test(normalizeId(value));

// An ID among the parameters by the name of what it refers to, if that is loaded: another run of this video,
// a calibration asset, a position data set.
const referenceName = (value) => {
  const id = normalizeId(value);
  const run = props.pluginRuns.find((r) => normalizeId(r.id) === id);
  if (run) return `${run.type} (${formatLocalDate(run.date)})`;
  const asset = Object.values(calibrationAssetStore.calibrationAssetsList || {}).find(
    (a) => normalizeId(a.id) === id
  );
  if (asset) return asset.name;
  const data = (positionDataStore.positionDataList || []).find((d) => normalizeId(d.id) === id);
  if (data) return data.name;
  return null;
};

const formatNumber = (value) => (Number.isInteger(value) ? String(value) : String(+value.toFixed(4)));

// --- what a calibration run computed ---

const CALIBRATION_PLUGINS = ["calibration_static_dlt", "calibration_lens_solve"];

// The calibration a run produced, from the calibration assets list loaded on mount (each calibration names
// its run); null for other runs, and for a calibration run that failed or whose asset is gone.
const runCalibration = (run) => {
  if (!CALIBRATION_PLUGINS.includes(run.plugin)) return null;
  const id = normalizeId(run.id);
  for (const asset of Object.values(calibrationAssetStore.calibrationAssetsList || {})) {
    const calibration = (asset.calibrations || []).find(
      (c) => c.plugin_run_id && normalizeId(c.plugin_run_id) === id
    );
    if (calibration) return calibration;
  }
  return null;
};

const fixed = (value, digits) => (value === null || value === undefined ? "–" : (+value).toFixed(digits));

// The calibration's numbers as { key, label, value }: its error on the clicked points, the camera pose
// (only with a lens: profile or solved) and, for a solved lens, what the solver fitted it to.
const resultEntries = (run) => {
  const calibration = runCalibration(run);
  if (!calibration) return [];
  const entries = [];
  const add = (key, value) => entries.push({ key, label: t(`modal.status.run.result.${key}`), value });

  if (calibration.reprojection_error != null) {
    add("reprojection_error", `${fixed(calibration.reprojection_error, 2)} m`);
  }
  const pose = calibration.camera_pose;
  if (pose) {
    add("position", `${fixed(pose.position?.x, 1)} m / ${fixed(pose.position?.y, 1)} m`);
    add("height", `${fixed(pose.height, 1)} m`);
    add("tilt", `${fixed(pose.tilt_deg, 1)}°`);
    add("heading", `${fixed(pose.heading_deg, 0)}°`);
    add("fov", `${fixed(pose.horizontal_fov_deg, 1)}°`);
  }
  const solver = calibration.solver;
  if (solver) {
    add("markings", String(solver.markings.length));
    add(
      "dropped_markings",
      solver.dropped_markings.length
        ? solver.dropped_markings.map((name) => name.replace(/_/g, " ")).join(", ")
        : t("modal.status.run.result.none")
    );
    add("line_rms", `${fixed(solver.line_rms_px, 2)} px`);
    if (solver.arc_rms_px != null) add("arc_rms", `${fixed(solver.arc_rms_px, 2)} px`);
    add("pose_rmse", `${fixed(solver.pose_rmse_px, 2)} px`);
    if (solver.valid_fraction != null) {
      add("valid_fraction", `${Math.round(solver.valid_fraction * 100)} %`);
    }
  }
  return entries;
};

const paramValue = (run, path, value, params) => {
  const name = path[path.length - 1];
  if (value === null || value === undefined || value === "") return "–";
  if (typeof value === "boolean") return value ? t("modal.status.run.yes") : t("modal.status.run.no");
  if (typeof value === "number") return formatNumber(value);
  if (name === "pitch_limiter" && Array.isArray(value)) {
    const space = params.pitch_limiter_space;
    return t("modal.status.run.points", {
      n: value.length,
      space: translated(`play_area.space_${space}`) ?? space ?? "",
    });
  }
  if (Array.isArray(value)) {
    return value.every((v) => v === null || typeof v !== "object")
      ? value.map((v) => (typeof v === "number" ? formatNumber(v) : String(v))).join(", ")
      : t("modal.status.run.entries", { n: value.length });
  }
  if (typeof value === "object") return JSON.stringify(value);
  if (isId(value)) return referenceName(value) ?? value;
  // an option of a select: its title in the form (modal.plugin.<plugin>.<name>_<value>)
  const scopes = LABEL_SCOPES[run.plugin] ?? [run.plugin];
  for (const scope of scopes) {
    const text = translated(`modal.plugin.${scope}.${name}_${value}`);
    if (text) return text;
  }
  return value;
};

// Folded, the details show the first three rows of the parameter grid (3 columns); "show all" unfolds the rest.
const COLLAPSED_PARAMETERS = 9;
const allParamsIds = ref([]);
const toggleAllParams = (id) => {
  allParamsIds.value = allParamsIds.value.includes(id)
    ? allParamsIds.value.filter((e) => e !== id)
    : [...allParamsIds.value, id];
};
const visibleParameterEntries = (run) => {
  const entries = parameterEntries(run);
  return allParamsIds.value.includes(run.id) ? entries : entries.slice(0, COLLAPSED_PARAMETERS);
};

// Every parameter of the run as { key, label, value }, nested groups (detector_params, ...) flattened. The
// validated parameters, so defaults the form didn't send are listed too; uploaded files by their name.
const parameterEntries = (run) => {
  const params = run.parameters || run.request_parameters;
  if (!params || typeof params !== "object") return [];
  const entries = [];
  const walk = (obj, path) => {
    for (const [name, value] of Object.entries(obj)) {
      const p = [...path, name];
      if (path.length === 0 && name === "_files") {
        for (const [fileParam, fileName] of Object.entries(value || {})) {
          entries.push({
            key: `_files.${fileParam}`,
            label: `${t("modal.status.run.file")} (${fileParam.replace(/_/g, " ")})`,
            value: fileName || "–",
          });
        }
        continue;
      }
      if (name.startsWith("_") || name === "pitch_limiter_space") continue;
      if (value && typeof value === "object" && !Array.isArray(value)) {
        walk(value, p);
        continue;
      }
      entries.push({ key: p.join("."), label: paramLabel(run, p), value: paramValue(run, p, value, params) });
    }
  };
  walk(params, []);
  return entries;
};

// Fed straight from the live event stream now -- the analyser's own progress is carried
// all the way through instead of only landing on 0 and 1 (see utils/analyser_client.py).
const progressComputed = computed(() => props.pluginRuns.map((run) => run.progress * 100));

// The sweeping bar is shown in exactly one case: the run is actually RUNNING but has
// no number to show yet (no progress, no ETA). QUEUED / WAITING / ERROR / DONE all get
// a plain static bar -- a sweeping bar on a queued or failed row is just noise.
const runIndeterminate = (run) =>
  run.status === "RUNNING" && !(run.progress > 0) && run.eta_seconds == null;

// "time remaining" next to the bar, from the backend's eta_seconds; only while RUNNING.
const runEtaText = (run) => {
  if (run.status !== "RUNNING") return "";
  const display = getEtaDisplay(run.eta_seconds);
  return display ? t("progress.eta", { time: display }) : "";
};

const formatLocalDate = (dateString) => {
  if (!dateString) return "";

  let isoString = dateString.replace(" ", "T");
  if (!isoString.endsWith("Z")) {
    isoString += "Z";
  }
  const date = new Date(isoString);
  const isoDate = date.toISOString().slice(0, 10);
  const localTime = date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

  return `${isoDate} ${localTime}`;
};
</script>

<style scoped>
.scrollable-content {
  max-height: 500px;
  overflow-y: auto;
}

.sheet-color {
  background-color: rgba(var(--v-theme-error), 0.3);
}

.status-area {
  padding: 12px 16px;
  border-radius: 8px;
  border: 1px solid rgba(var(--v-theme-on-surface), 0.12);
  background-color: rgba(var(--v-theme-on-surface), 0.035);
}

.status-table {
  border-radius: 8px;
  border: 1px solid rgba(var(--v-theme-on-surface), 0.12);
  background-color: rgba(var(--v-theme-on-surface), 0.035) !important;
}

.status-area.state-done {
  border-color: rgba(76, 175, 80, 0.4);
  background-color: rgba(76, 175, 80, 0.12);
}

.status-area.state-running {
  border-color: rgba(33, 150, 243, 0.4);
  background-color: rgba(33, 150, 243, 0.12);
}

.status-area.state-error {
  border-color: rgba(244, 67, 54, 0.4);
  background-color: rgba(244, 67, 54, 0.12);
}

/* An unfolded row and its details read as one block: no divider between them. */
.status-table :deep(tr.row-expanded > td) {
  border-bottom: none !important;
}

.run-details {
  padding: 4px 0 12px;
}

.run-detail {
  padding: 0 0 4px;
  line-height: 1.4;
}

.param-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  column-gap: 24px;
  row-gap: 2px;
}

.param-entry {
  font-size: 0.8125rem;
  line-height: 1.5;
  overflow-wrap: anywhere;
}

.param-value {
  margin-left: 4px;
  font-weight: 500;
}

/* follow-up lines align with the text of the first one, past its icon */
.detail-indent {
  padding-left: 26px;
}

.delete-panel-title {
  background-color: rgba(var(--v-theme-error), 0.1);
}

.delete-panel {
  border: 2px solid rgba(var(--v-theme-error), 0.5);
  border-radius: 8px;
}
</style>
