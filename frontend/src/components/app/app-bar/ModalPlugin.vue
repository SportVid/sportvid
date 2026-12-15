<template>
  <!-- Batch dialog of the video gallery: picks a plugin for the selected videos and opens its form in
       ModalPluginRun, which starts one run per video. Which plugins it lists comes from PLUGINS (`batch`)
       and the backend (plugin/available); it holds no forms of its own. -->
  <v-dialog v-model="listOpen" width="600px" max-width="95vw">
    <v-card>
      <v-toolbar color="primary">
        <v-toolbar-title class="text-h6">
          {{ $t("modal.plugin.title") }}
        </v-toolbar-title>

        <template #append>
          <v-btn icon="mdi-close" @click="listOpen = false" variant="plain" color="grey" />
        </template>
      </v-toolbar>

      <v-card-text>
        <div class="text-body-2 text-medium-emphasis mb-3">
          {{ $t("modal.plugin.batch_hint", { n: props.videoIds?.length ?? 0 }) }}
        </div>

        <v-progress-linear v-if="availablePlugins === undefined" indeterminate color="primary" />
        <div v-else-if="!plugins.length" class="text-body-2 text-medium-emphasis">
          {{ $t("modal.plugin.batch_none") }}
        </div>
        <v-list v-else density="comfortable">
          <v-list-item
            v-for="plugin in plugins"
            :key="plugin.type"
            :prepend-icon="plugin.icon"
            :title="$t(`modal.plugin.${plugin.texts}.plugin_name`)"
            @click="pick(plugin)"
          />
        </v-list>
      </v-card-text>
    </v-card>
  </v-dialog>

  <ModalPluginRun
    v-if="selected"
    v-model="showRun"
    :plugin="selected.type"
    :name="$t(`modal.plugin.${selected.texts}.plugin_name`)"
    :description="$t(`modal.plugin.${selected.texts}.plugin_description`)"
    :paramsFactory="selected.factory"
    :videoIds="props.videoIds"
  />
</template>

<script setup>
import { ref, computed, watch, onMounted } from "vue";
import { usePluginRunStore } from "@/stores/plugin_run";
import { BATCH_PLUGINS } from "@/composables/usePluginParams";
import ModalPluginRun from "./ModalPluginRun.vue";

const pluginRunStore = usePluginRunStore();

const props = defineProps({
  modelValue: {
    type: Boolean,
    default: false,
  },
  videoIds: Array,
});

const emit = defineEmits(["update:modelValue"]);

// The list and the picked plugin's form are shown one after the other; the host (AppBar, which mounts this
// with v-if) only hears "closed" once neither is open, or the form would be unmounted with it.
const listOpen = ref(props.modelValue);
const selected = ref(null);
watch(
  () => props.modelValue,
  (value) => {
    if (value) listOpen.value = true;
  }
);
watch(
  () => listOpen.value || !!selected.value,
  (open) => emit("update:modelValue", open)
);

// Plugins the backend can run now (deployed Ray plugins): undefined while asking, null when it can't
// tell (then all are offered).
const availablePlugins = ref(undefined);
onMounted(async () => {
  availablePlugins.value = await pluginRunStore.fetchAvailable();
});

const plugins = computed(() =>
  BATCH_PLUGINS.filter(([type]) => !availablePlugins.value || availablePlugins.value.includes(type)).map(
    ([type, entry]) => ({ type, ...entry })
  )
);

// The picked plugin's form replaces the list; closing the form closes the batch dialog.
const pick = (plugin) => {
  selected.value = plugin;
  listOpen.value = false;
};
const showRun = computed({
  get: () => !!selected.value,
  set: (open) => {
    if (!open) selected.value = null;
  },
});
</script>
