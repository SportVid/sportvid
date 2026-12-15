import { computed } from "vue";
import { useI18n } from "vue-i18n";
import { usePlayerStore } from "@/stores/player";
import { usePluginRunStore } from "@/stores/plugin_run";
import { usePluginRunResultStore } from "@/stores/plugin_run_result";

// Finished player-tracking object_tracker runs of the current video, no "bboxes_ball" runs.
// Same check as usePositionDataStatus.js's isBallTrackerRun; keep them in sync.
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

export function useObjectTrackerPlayerRuns() {
  const { t } = useI18n({ useScope: "global" });
  const playerStore = usePlayerStore();
  const pluginRunStore = usePluginRunStore();
  const pluginRunResultStore = usePluginRunResultStore();

  const isBallTrackerRun = (pluginRunId) =>
    pluginRunResultStore.forPluginRun(pluginRunId).some((r) => r.name === "bboxes_ball");

  const objectTrackerPlayerRuns = computed(() => {
    return pluginRunStore
      .forVideo(playerStore.videoId)
      .filter((e) => e.type === "object_tracker" && e.status === "DONE")
      .map((e) => ({ id: e.id, name: formatLocalDate(e.date) }))
      .filter((e) => !isBallTrackerRun(e.id));
  });

  // Finished pitch_filter runs: tracklets in the object_tracker format (same track ids), so plugins reading an
  // object_tracker_id (team_clustering, osnet_reid) can take them as input instead.
  const pitchFilterRuns = computed(() =>
    pluginRunStore
      .forVideo(playerStore.videoId)
      .filter((e) => e.type === "pitch_filter" && e.status === "DONE")
      .map((e) => ({ id: e.id, name: `${formatLocalDate(e.date)} (${t("play_area.filtered")})` }))
  );
  const objectTrackerAndPitchFilterRuns = computed(() => [
    ...objectTrackerPlayerRuns.value,
    ...pitchFilterRuns.value,
  ]);

  return {
    objectTrackerPlayerRuns,
    pitchFilterRuns,
    objectTrackerAndPitchFilterRuns,
    formatLocalDate,
  };
}
