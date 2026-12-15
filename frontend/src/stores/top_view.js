import { defineStore } from "pinia";
import { nextTick, ref, shallowRef, computed } from "vue";
import { useI18n } from "vue-i18n";
import { useBboxesStore } from "@/stores/bboxes";
import { useCalibrationAssetStore } from "@/stores/calibration_asset";
import { usePlayerStore } from "@/stores/player";
import { usePluginRunResultStore } from "@/stores/plugin_run_result";
import { usePluginRunStore } from "@/stores/plugin_run";
import { fromPosDataObject } from "../plugins/compact_posdata";
import { playAreaFromPitchPoints, smallestAreaHolding } from "@/plugins/play_area";

// Index of the plugin run a merged tracklet was loaded from (team_id can't tell once edited); in-memory only.
export const BBOX_SOURCE_RUN_IDX = 10;

export const useTopViewStore = defineStore(
  "top_view",
  () => {
    const bboxesStore = useBboxesStore();
    const calibrationAssetStore = useCalibrationAssetStore();
    const playerStore = usePlayerStore();
    const pluginRunResultStore = usePluginRunResultStore();
    const pluginRunStore = usePluginRunStore();

    const { t } = useI18n();

    const showItems = ref(false);

    const topViewSize = ref({ width: 0, height: 0, top: 0, left: 0 });
    const setTopViewSize = (size) => {
      topViewSize.value = size;
    };

    // Kept here, not in visualizationStore: set with currentSport in onSportChange(); proxying caused a circular import.
    const currentAreaSize = ref("full");

    const currentSport = ref({
      key: "soccer",
      title: t("sports.soccer.title"),
      areaImage: require("../assets/top-view/pitch_soccer_full.png"),
      areas: {
        full: {
          title: t("sports.soccer.areas.full"),
          image: require("../assets/top-view/pitch_soccer_full.png"),
          templateCrop: { x: [0, 1], y: [0, 1] },
          widthRel: 2100 / 2260,
          heightRel: 1360 / 1519,
        },
        halfLeft: {
          title: t("sports.soccer.areas.half_left"),
          image: require("../assets/top-view/pitch_soccer_half.png"),
          templateCrop: { x: [0, 0.5], y: [0, 1] },
          widthRel: 1050 / 1210,
          heightRel: 1360 / 1519,
        },
        halfRight: {
          title: t("sports.soccer.areas.half_right"),
          image: require("../assets/top-view/pitch_soccer_half.png"),
          templateCrop: { x: [0.5, 1], y: [0, 1] },
          widthRel: 1050 / 1210,
          heightRel: 1360 / 1519,
        },
        boxToBox: {
          title: t("sports.soccer.areas.box_to_box"),
          image: require("../assets/top-view/pitch_soccer_box_to_box.png"),
          templateCrop: { x: [0.1575, 0.8425], y: [0, 1] },
          widthRel: 1440 / 1600,
          heightRel: 1360 / 1519,
        },
        doubleBoxLeft: {
          title: t("sports.soccer.areas.double_box_left"),
          image: require("../assets/top-view/pitch_soccer_double_box.png"),
          templateCrop: { x: [0, 0.315], y: [0.2025, 0.7975] },
          widthRel: 660 / 820,
          heightRel: 806 / 966,
        },
        doubleBoxRight: {
          title: t("sports.soccer.areas.double_box_right"),
          image: require("../assets/top-view/pitch_soccer_double_box.png"),
          templateCrop: { x: [0.685, 1], y: [0.2025, 0.7975] },
          widthRel: 660 / 820,
          heightRel: 806 / 966,
        },
      },
    });
    const sports = ref([
      {
        key: "soccer",
        title: t("sports.soccer.title"),
        areaImage: require("../assets/top-view/pitch_soccer_full.png"),
        areas: {
          full: {
            title: t("sports.soccer.areas.full"),
            image: require("../assets/top-view/pitch_soccer_full.png"),
            templateCrop: { x: [0, 1], y: [0, 1] },
            widthRel: 2100 / 2260,
            heightRel: 1360 / 1519,
          },
          halfLeft: {
            title: t("sports.soccer.areas.half_left"),
            image: require("../assets/top-view/pitch_soccer_half.png"),
            templateCrop: { x: [0, 0.5], y: [0, 1] },
            widthRel: 1050 / 1210,
            heightRel: 1360 / 1519,
          },
          halfRight: {
            title: t("sports.soccer.areas.half_right"),
            image: require("../assets/top-view/pitch_soccer_half.png"),
            templateCrop: { x: [0.5, 1], y: [0, 1] },
            widthRel: 1050 / 1210,
            heightRel: 1360 / 1519,
          },
          boxToBox: {
            title: t("sports.soccer.areas.box_to_box"),
            image: require("../assets/top-view/pitch_soccer_box_to_box.png"),
            templateCrop: { x: [0.1575, 0.8425], y: [0, 1] },
            widthRel: 1440 / 1600,
            heightRel: 1360 / 1519,
          },
          doubleBoxLeft: {
            title: t("sports.soccer.areas.double_box_left"),
            image: require("../assets/top-view/pitch_soccer_double_box.png"),
            templateCrop: { x: [0, 0.315], y: [0.2025, 0.7975] },
            widthRel: 660 / 820,
            heightRel: 806 / 966,
          },
          doubleBoxRight: {
            title: t("sports.soccer.areas.double_box_right"),
            image: require("../assets/top-view/pitch_soccer_double_box.png"),
            templateCrop: { x: [0.685, 1], y: [0.2025, 0.7975] },
            widthRel: 660 / 820,
            heightRel: 806 / 966,
          },
        },
      },
      {
        key: "handball",
        title: t("sports.handball.title"),
        areaImage: require("../assets/top-view/court_handball_full.png"),
        areas: {
          full: {
            title: t("sports.handball.areas.full"),
            image: require("../assets/top-view/court_handball_full.png"),
            templateCrop: { x: [0, 1], y: [0, 1] },
            widthRel: 2400 / 2879,
            heightRel: 1200 / 1680,
          },
          halfLeft: {
            title: t("sports.handball.areas.half_left"),
            image: require("../assets/top-view/court_handball_half_left.png"),
            templateCrop: { x: [0, 0.5], y: [0, 1] },
            widthRel: 1200 / 1680,
            heightRel: 1200 / 1680,
          },
          halfRight: {
            title: t("sports.handball.areas.half_right"),
            image: require("../assets/top-view/court_handball_half_right.png"),
            templateCrop: { x: [0.5, 1], y: [0, 1] },
            widthRel: 1200 / 1680,
            heightRel: 1200 / 1680,
          },
        },
      },
      {
        key: "basketball",
        title: t("sports.basketball.title"),
        areaImage: require("../assets/top-view/court_basketball_full.png"),
        areas: {
          full: {
            title: t("sports.basketball.areas.full"),
            image: require("../assets/top-view/court_basketball_full.png"),
            templateCrop: { x: [0, 1], y: [0, 1] },
            widthRel: 1719 / 2199,
            heightRel: 915 / 1395,
          },
          halfLeft: {
            title: t("sports.basketball.areas.half_left"),
            image: require("../assets/top-view/court_basketball_half_left.png"),
            templateCrop: { x: [0, 0.5], y: [0, 1] },
            widthRel: 861 / 1340,
            heightRel: 915 / 1395,
          },
          halfRight: {
            title: t("sports.basketball.areas.half_right"),
            image: require("../assets/top-view/court_basketball_half_right.png"),
            templateCrop: { x: [0.5, 1], y: [0, 1] },
            widthRel: 861 / 1340,
            heightRel: 915 / 1395,
          },
        },
      },
      {
        key: "climbing",
        title: t("sports.climbing.title"),
        areaImage: require("../assets/top-view/area_climbing_full.png"),
        areas: {
          full: {
            title: t("sports.climbing.areas.full"),
            image: require("../assets/top-view/area_climbing_full.png"),
            templateCrop: { x: [0, 1], y: [0, 1] },
            widthRel: 1600 / 1760,
            heightRel: 2000 / 2160,
          },
        },
      },
    ]);
    const onSportChange = (title, areaSize = "full") => {
      showItems.value = false;
      const sport = sports.value.find((s) => s.title === title);
      if (!sport) return;
      currentSport.value.key = sport.key;
      currentSport.value.title = sport.title;
      currentSport.value.areas = sport.areas;
      currentSport.value.areaImage =
        currentSport.value.areas[areaSize]?.image || sport.areas.full.image;
      currentAreaSize.value = areaSize;

      // Set widthRel and heightRel based on selected area size
      if (sport.areas && sport.areas[areaSize]) {
        currentSport.value.widthRel = sport.areas[areaSize].widthRel;
        currentSport.value.heightRel = sport.areas[areaSize].heightRel;
      } else {
        currentSport.value.widthRel = sport.widthRel;
        currentSport.value.heightRel = sport.heightRel;
      }

      nextTick(() => {
        showItems.value = true;
      });
    };

    // Area size picked in the display settings or the position data dialog.
    const selectAreaSize = (areaSize) => onSportChange(currentSport.value.title, areaSize);

    const setSportFromVideo = (sportKey, areaSize) => {
      const sport = sports.value.find((s) => s.key === sportKey);
      if (!sport) return;
      // Keep the persisted area size if this sport defines it.
      const effectiveAreaSize =
        areaSize ?? (sport.areas?.[currentAreaSize.value] ? currentAreaSize.value : "full");
      onSportChange(sport.title, effectiveAreaSize);
    };

    const showSpaceControl = ref(false);
    const viewSpaceControl = () => {
      showSpaceControl.value = !showSpaceControl.value;
      showEffectivePlayingSpace.value = false;
    };

    const showEffectivePlayingSpace = ref(false);
    const viewEffectivePlayingSpace = () => {
      showEffectivePlayingSpace.value = !showEffectivePlayingSpace.value;
      showSpaceControl.value = false;
    };

    const showHeatmap = ref(true);
    const viewHeatmap = () => {
      showHeatmap.value = !showHeatmap.value;
      showMovement.value = false;
    };

    const showMovement = ref(false);
    const viewMovement = () => {
      showMovement.value = !showMovement.value;
      showHeatmap.value = false;
    };

    const showPlayerId = ref(false);
    const viewPlayerId = () => {
      showPlayerId.value = !showPlayerId.value;
    };

    const mirrorXY = ref(false);
    const viewMirrorXY = () => {
      mirrorXY.value = !mirrorXY.value;
    };

    // positionDataTopView holds EITHER a CompactPositionData instance (tracking data path)
    // or a plain object (bbox path). Use currentFramePlayers for single-frame access.
    const positionDataTopView = shallowRef(null);
    const metaDataTopView = shallowRef({});

    // Precomputed metadata - populated once in setPositionData() to avoid
    // multiple components independently scanning all 135k+ frames.
    // Kinds split by team_id: 0=ball, 1=inactive, 2=ref, ≥3=active player.
    const precomputedPlayerList = shallowRef([]); // active players only (team_id ≥ 3)
    const precomputedRefList = shallowRef([]);
    const precomputedBallList = shallowRef([]);
    const precomputedInactiveList = shallowRef([]);
    const precomputedPlayerIdSet = shallowRef(new Set()); // active players only
    const precomputedGameSections = shallowRef(new Set()); // Set of game_section values (1, 2, ...)
    const precomputedHalftimeBoundaries = shallowRef({}); // {section: {first, last}} timestamps per section

    // Toggle for entity kinds in the top-view overlay (refs/inactive default off).
    const visibleEntityKinds = ref({ player: true, ref: false, ball: true, rest: false });
    const toggleEntityKind = (kind) => {
      visibleEntityKinds.value = {
        ...visibleEntityKinds.value,
        [kind]: !visibleEntityKinds.value[kind],
      };
    };

    // Lookup helpers: pick the right meta dict based on team_id semantics.
    const _kindFromTeamId = (tid) => {
      const n = Number(tid);
      if (n === 0) return "ball";
      if (n === 2) return "ref";
      if (n === 1) return "rest";
      return "player";
    };
    const getEntityName = (entityId, teamId) => {
      const meta = metaDataTopView.value;
      if (!meta) return String(entityId);
      const kind = _kindFromTeamId(teamId);
      const dictKey = kind === "ref" ? "ref_ids" : kind === "ball" ? "ball_ids" : "player_ids";
      return meta?.[dictKey]?.[entityId]?.name ?? String(entityId);
    };
    const getEntityNumber = (entityId, teamId) => {
      const meta = metaDataTopView.value;
      if (!meta) return entityId;
      const kind = _kindFromTeamId(teamId);
      const dictKey = kind === "ref" ? "ref_ids" : kind === "ball" ? "ball_ids" : "player_ids";
      const num = meta?.[dictKey]?.[entityId]?.number;
      return num != null ? num : entityId;
    };

    // Team name from meta, else "Team A", "Team B", … by ascending team_id (>= 3), shared by all views.
    const getTeamDisplayName = (teamId) => {
      const meta = metaDataTopView.value;
      const tid = Number(teamId);
      const customName = meta?.team_ids?.[tid]?.name;
      if (customName) return customName;
      if (tid < 3) return String(teamId);
      const realTeamIds = Object.keys(meta?.team_ids ?? {})
        .map(Number)
        .filter((id) => id >= 3)
        .sort((a, b) => a - b);
      const index = realTeamIds.indexOf(tid);
      if (index === -1) return String(teamId);
      return t("position_data.team_fallback_name", { letter: String.fromCharCode(65 + index) });
    };

    // Whether the current positionDataTopView is a CompactPositionData instance
    const _isCompact = ref(false);

    // Plugin run ids of the last team_clustering/osnet_reid merges applied on top of the
    // active tracker run (see mergeTeamAssignment/mergeReid below) — persisted (see this
    // store's `persist` option) purely so a page reload can redo the same merges; they play
    // no role in the merge logic itself.
    const teamClusteringRunId = ref(null);
    const reidRunId = ref(null);
    // pitch_filter run applied on top (mergePitchFilter); browser-only like the ReID merge, so redone on reload.
    const pitchFilterRunId = ref(null);

    // Play area of the applied pitch_filter run (plugins/play_area.js, position-data coordinates); null without a
    // filter or for one on the whole pitch. Tied to pitchFilterRunId, so every reset of that clears it too.
    const _playArea = shallowRef({ runId: null, polygon: null });
    const activePlayArea = computed(() =>
      pitchFilterRunId.value && _playArea.value.runId === pitchFilterRunId.value
        ? _playArea.value.polygon
        : null
    );
    // On by default: with such a filter applied, the analysis view counts and shows only its play area, on every
    // area size (outside dimmed, space control and effective playing space cut to it, KPI zones and heatmap points
    // limited to it). Switched off in the display settings or the KPI zone picker; without a play area it does
    // nothing. Persisted.
    const limitToPlayArea = ref(true);
    // The filter run limitToPlayArea was last set for: another one switches it back on, the same one merged again
    // after a reload keeps the user's choice. Persisted.
    const limitToPlayAreaRunId = ref(null);
    const limitedPlayArea = computed(() => (limitToPlayArea.value ? activePlayArea.value : null));

    // Area size "play area": zooms to the smallest preset that holds it.
    const selectPlayArea = () => {
      if (!activePlayArea.value) return;
      onSportChange(
        currentSport.value.title,
        smallestAreaHolding(currentSport.value.areas, activePlayArea.value)
      );
    };

    // The run's play area: from its result's meta_data (tasks/pitch_filter.py), else (runs from before that) from
    // pitch_limiter clicked on the pitch model; video clicks of such runs can't be mapped here, so no play area.
    function _playAreaOf(metaData, parameters) {
      let meta = {};
      try {
        meta = metaData ? JSON.parse(metaData) : {};
      } catch {
        meta = {};
      }
      if ("play_area" in meta) return playAreaFromPitchPoints(meta.play_area);
      if ((parameters?.pitch_limiter_space ?? "pitch") !== "pitch") return null;
      return playAreaFromPitchPoints(parameters?.pitch_limiter);
    }

    // Foot points projected onto the pitch by the backend (calibration_assets/project: homography + lens), by
    // "x,y" of the video point. Box positions never change client-side (edits and merges only touch ids/teams,
    // deletes drop boxes), so after the first load only new points are requested. Cleared when the calibration
    // changes.
    const _pitchProjectionCache = new Map();
    let _pitchProjectionKey = null;

    async function _projectToPitch(points) {
      const key = calibrationAssetStore.calibrationKey;
      if (key !== _pitchProjectionKey) {
        _pitchProjectionCache.clear();
        _pitchProjectionKey = key;
      }
      const missing = [...new Set(points.map(([x, y]) => `${x},${y}`))].filter(
        (k) => !_pitchProjectionCache.has(k)
      );
      if (missing.length) {
        const projected = await calibrationAssetStore.projectPoints(
          missing.map((k) => k.split(",").map(Number))
        );
        if (key !== _pitchProjectionKey) return null; // the calibration changed meanwhile
        missing.forEach((k, i) => _pitchProjectionCache.set(k, projected[i]));
      }
      return points.map(([x, y]) => _pitchProjectionCache.get(`${x},${y}`));
    }

    // Projects a plain-object bbox dataset (time -> [tracklet, ...]) onto the pitch, matching the tracklet
    // layout produced by object_tracker (b[3]/b[4] = foot x/y); boxes the calibration can't map
    // (beyond its lens's range) are dropped. Null without a calibration.
    async function _projectBboxDataToPitch(bboxData) {
      if (!calibrationAssetStore.calibrationMatrix) return null;
      const entries = Object.entries(bboxData);
      const projected = await _projectToPitch(
        entries.flatMap(([, boxes]) => boxes.map((b) => [b[3], b[4]]))
      );
      if (!projected) return null;
      let i = 0;
      const transformed = {};
      for (const [time, boxes] of entries) {
        transformed[time] = boxes.filter((b) => {
          const p = projected[i++];
          if (!p) return false;
          b[3] = p[0];
          b[4] = 1 - p[1];
          return true;
        });
      }
      return transformed;
    }

    // Player + ball raw bboxes (video space, b[5..8] = x,y,w,h) by frame time, freshly parsed (the projection mutates its input).
    function _mergeRawBboxSources() {
      const tagSource = (boxes, runId) =>
        boxes.map((b) => {
          b[BBOX_SOURCE_RUN_IDX] = runId;
          return b;
        });

      const playerRaw = bboxesStore.bboxDataActive ? JSON.parse(bboxesStore.bboxDataActive) : {};
      const ballRaw = bboxesStore.bboxBallDataActive
        ? JSON.parse(bboxesStore.bboxBallDataActive)
        : {};

      const merged = {};
      for (const [time, boxes] of Object.entries(playerRaw)) {
        merged[time] = tagSource(boxes, bboxesStore.bboxPluginRunId);
      }
      for (const [time, boxes] of Object.entries(ballRaw)) {
        const tagged = tagSource(boxes, bboxesStore.bboxBallPluginRunId);
        merged[time] = merged[time] ? [...merged[time], ...tagged] : tagged;
      }
      return merged;
    }

    // Combines player + ball meta_data (team_ids/player_ids/ref_ids/ball_ids), so neither
    // run's entity names/numbers get dropped when the other run is (re)loaded or edited.
    function _combinedStoredMeta() {
      const playerMeta = bboxesStore.bboxMetaData ? JSON.parse(bboxesStore.bboxMetaData) : {};
      const ballMeta = bboxesStore.bboxBallMetaData ? JSON.parse(bboxesStore.bboxBallMetaData) : {};
      return {
        team_ids: { ...(playerMeta.team_ids ?? {}), ...(ballMeta.team_ids ?? {}) },
        player_ids: { ...(playerMeta.player_ids ?? {}), ...(ballMeta.player_ids ?? {}) },
        ref_ids: { ...(playerMeta.ref_ids ?? {}), ...(ballMeta.ref_ids ?? {}) },
        ball_ids: { ...(playerMeta.ball_ids ?? {}), ...(ballMeta.ball_ids ?? {}) },
      };
    }

    // Rebuilds the video overlay and the pitch view from the raw player + ball sources; a superseded rebuild is dropped.
    let _mergeRequest = 0;
    async function _applyMergedBboxData() {
      bboxesStore.bboxDataInterpolated = _mergeRawBboxSources();

      const request = ++_mergeRequest;
      let newPosData = null;
      try {
        newPosData = await _projectBboxDataToPitch(_mergeRawBboxSources());
      } catch (e) {
        console.error("Failed to project the bounding boxes onto the pitch", e);
      }
      if (request !== _mergeRequest) return;
      if (newPosData) {
        positionDataTopView.value = newPosData;
        _isCompact.value = false;
      }
      _recomputeAggregates(_combinedStoredMeta());
    }

    // Rebuilds metaDataTopView and the four precomputed*List aggregates from the current
    // positionDataTopView.value (plain-object path only). Shared by the initial bbox load
    // and by mergeBallTracking, so both end up with consistent aggregates.
    function _recomputeAggregates(storedMeta) {
      const playerMap = new Map();
      const refMap = new Map();
      const ballMap = new Map();
      const inactiveMap = new Map();
      const sections = new Set();
      const boundaries = {};
      for (const [timeKey, boxes] of Object.entries(positionDataTopView.value ?? {})) {
        const t = Number(timeKey);
        for (const b of boxes) {
          const tid = b[1];
          if (tid === 0) {
            ballMap.set(b[0], tid);
            refMap.delete(b[0]);
            inactiveMap.delete(b[0]);
            playerMap.delete(b[0]);
          } else if (tid === 2) {
            refMap.set(b[0], tid);
            ballMap.delete(b[0]);
            inactiveMap.delete(b[0]);
            playerMap.delete(b[0]);
          } else if (tid === 1) {
            if (!ballMap.has(b[0]) && !refMap.has(b[0]) && !playerMap.has(b[0]))
              inactiveMap.set(b[0], tid);
          } else {
            playerMap.set(b[0], tid);
            ballMap.delete(b[0]);
            refMap.delete(b[0]);
            inactiveMap.delete(b[0]);
          }
          const gs = b[2];
          sections.add(gs);
          if (!boundaries[gs]) {
            boundaries[gs] = { first: t, last: t };
          } else {
            if (t < boundaries[gs].first) boundaries[gs].first = t;
            if (t > boundaries[gs].last) boundaries[gs].last = t;
          }
        }
      }
      metaDataTopView.value = {
        team_ids: storedMeta.team_ids ?? {},
        player_ids: storedMeta.player_ids ?? {},
        ref_ids: storedMeta.ref_ids ?? {},
        ball_ids: storedMeta.ball_ids ?? {},
      };
      const _toList = (m) =>
        Array.from(m, ([pid, tid]) => ({ playerId: pid, teamId: tid })).sort(
          (a, b) => a.playerId - b.playerId
        );
      precomputedPlayerList.value = _toList(playerMap);
      precomputedRefList.value = _toList(refMap);
      precomputedBallList.value = _toList(ballMap);
      precomputedInactiveList.value = _toList(inactiveMap);
      precomputedPlayerIdSet.value = new Set(playerMap.keys());
      precomputedGameSections.value = sections;
      precomputedHalftimeBoundaries.value = boundaries;
    }

    async function transformBBoxToPositionDataTopView(
      calibrationAssetId,
      objectTrackerPluginId,
      updatedBboxes = null
    ) {
      calibrationAssetStore.loadCalibrationAsset(calibrationAssetId);

      if (updatedBboxes !== null) {
        bboxesStore.bboxDataActive = updatedBboxes;
        bboxesStore.bboxDataLoaded = true;
      } else {
        // Fresh tracker run (not just a re-apply after a bbox edit) — any
        // team_clustering/reid merge tracked below belonged to whichever run
        // was active before, so it no longer applies here.
        teamClusteringRunId.value = null;
        reidRunId.value = null;
        pitchFilterRunId.value = null;
        await bboxesStore.loadBboxData(objectTrackerPluginId);
      }

      if (bboxesStore.bboxDataActive && bboxesStore.bboxDataActive.length > 0) {
        await _applyMergedBboxData();
      }
    }

    // Merges a separate ball-tracking run into the pitch view and video overlay; its state stays apart from the player run.
    async function mergeBallTracking(calibrationAssetId, ballPluginRunId) {
      if (!ballPluginRunId) return;

      calibrationAssetStore.loadCalibrationAsset(calibrationAssetId);

      const results = await pluginRunResultStore.forPluginRunWithData(
        ballPluginRunId,
        playerStore.videoId
      );
      const ballResult = results.find((r) => r.data?.bboxes !== undefined);
      if (!ballResult) return;

      bboxesStore.bboxBallPluginRunId = ballPluginRunId;
      bboxesStore.bboxBallDataActive = ballResult.data.bboxes;
      bboxesStore.bboxBallMetaData = ballResult.data.meta_data ?? null;

      await _applyMergedBboxData();
    }

    // Refreshes the ball run's raw bboxes/meta after an edit or delete targeting the ball
    // plugin run (see bboxesStore.updateBboxData/deleteBboxData), then rebuilds the merged
    // view so the change shows up immediately without dropping the player run's data.
    async function refreshBallBboxData(updatedBboxes, updatedMeta) {
      bboxesStore.bboxBallDataActive = updatedBboxes;
      bboxesStore.bboxBallMetaData = updatedMeta ?? null;

      await _applyMergedBboxData();
    }

    // Cluster labels -> TeamId: clusters offset into the team range (3+), noise (-1) -> bystander.
    const TEAM_CLUSTER_LABEL_OFFSET = 3;
    const TEAM_CLUSTER_NOISE_TEAM_ID = 1;

    // Applies a team_clustering result to the player run's team ids and bakes it into the tracker run (docs/components/frontend/data-stores.md, Merges).
    async function mergeTeamAssignment(teamClusteringPluginRunId) {
      if (!teamClusteringPluginRunId) return;

      const results = await pluginRunResultStore.forPluginRunWithData(
        teamClusteringPluginRunId,
        playerStore.videoId
      );
      const teamsResult = results.find((r) => r.data?.teams_data !== undefined);
      if (!teamsResult) return;

      const teamsMapping = teamsResult.data.teams_data;

      const playerRaw = bboxesStore.bboxDataActive ? JSON.parse(bboxesStore.bboxDataActive) : {};
      for (const [frameTime, boxes] of Object.entries(playerRaw)) {
        const frameAssignments = teamsMapping[frameTime];
        if (!frameAssignments) continue;

        for (const b of boxes) {
          const label = frameAssignments[b[0]];
          if (label === undefined || label === null) continue;

          b[1] = label < 0 ? TEAM_CLUSTER_NOISE_TEAM_ID : label + TEAM_CLUSTER_LABEL_OFFSET;
        }
      }
      const bakedBboxes = JSON.stringify(playerRaw);
      bboxesStore.bboxDataActive = bakedBboxes;
      teamClusteringRunId.value = teamClusteringPluginRunId;

      await _applyMergedBboxData();

      // Baked into the tracker run: clear the flag so it is treated as a plain tracker run from now on.
      try {
        const res = await bboxesStore.replaceBboxData(bboxesStore.bboxPluginRunId, bakedBboxes);
        bboxesStore.bboxMetaData = res.entry.meta_data ?? bboxesStore.bboxMetaData;
        teamClusteringRunId.value = null;
        _recomputeAggregates(_combinedStoredMeta());
      } catch (e) {
        // Persist failed (e.g. offline or a server error) -- leave teamClusteringRunId set so the merge is
        // retried client-side (and baking re-attempted) on the next reload/edit instead of
        // being silently lost.
        console.error("Failed to persist team assignment merge", e);
      }
    }

    const BYSTANDER_TEAM_ID = 1;
    const UNTRACKED_ID = 0; // ball and untracked detections, never judged by the pitch filter

    // Applies a pitch_filter run to the player run: the tracks it labelled bystander become bystanders, the ones it
    // removed are dropped (docs/components/frontend/data-stores.md, Merges). The filter keeps the tracker's track
    // ids, so this runs after mergeTeamAssignment (a team mapping from the unfiltered run would otherwise give the
    // off-pitch tracks a team again) and before mergeReid (which replaces the ids). Not baked into the tracker run:
    // a filter with action "remove" would delete its tracks for good.
    async function mergePitchFilter(pitchFilterPluginRunId) {
      if (!pitchFilterPluginRunId) return;

      const results = await pluginRunResultStore.forPluginRunWithData(
        pitchFilterPluginRunId,
        playerStore.videoId
      );
      const filterResult = results.find((r) => r.data?.bboxes !== undefined);
      if (!filterResult) return;

      const filterRaw = JSON.parse(filterResult.data.bboxes || "{}");
      const kept = new Set();
      const bystanders = new Set();
      for (const boxes of Object.values(filterRaw)) {
        for (const b of boxes) {
          kept.add(b[0]);
          if (b[1] === BYSTANDER_TEAM_ID) bystanders.add(b[0]);
        }
      }

      // Only a "remove" filter drops tracks: missing from its result may also mean renamed in the tracker run
      // since (a bbox edit), and such a track must not vanish under a "bystander" filter. Unknown run (list not
      // loaded yet after a reload): treated as "bystander", which drops nothing.
      const filterRun = pluginRunStore.state.pluginRuns?.[pitchFilterPluginRunId];
      const removes = filterRun?.parameters?.action === "remove";
      _playArea.value = {
        runId: pitchFilterPluginRunId,
        polygon: _playAreaOf(filterResult.data.meta_data, filterRun?.parameters),
      };
      if (limitToPlayAreaRunId.value !== pitchFilterPluginRunId) {
        limitToPlayAreaRunId.value = pitchFilterPluginRunId;
        limitToPlayArea.value = true;
      }

      const playerRaw = bboxesStore.bboxDataActive ? JSON.parse(bboxesStore.bboxDataActive) : {};
      for (const [frameTime, boxes] of Object.entries(playerRaw)) {
        playerRaw[frameTime] = boxes
          .filter((b) => !removes || b[0] === UNTRACKED_ID || kept.has(b[0]))
          .map((b) => {
            if (b[0] !== UNTRACKED_ID && bystanders.has(b[0])) b[1] = BYSTANDER_TEAM_ID;
            return b;
          });
      }
      bboxesStore.bboxDataActive = JSON.stringify(playerRaw);
      pitchFilterRunId.value = pitchFilterPluginRunId;

      await _applyMergedBboxData();
    }

    // Applies an osnet_reid result to the player ids, after mergeTeamAssignment (docs/components/frontend/data-stores.md, Merges).
    async function mergeReid(reidPluginRunId) {
      if (!reidPluginRunId) return;

      const results = await pluginRunResultStore.forPluginRunWithData(
        reidPluginRunId,
        playerStore.videoId
      );
      const reidResult = results.find((r) => r.data?.mapping !== undefined);
      if (!reidResult) return;

      const reidMapping = reidResult.data.mapping;
      bboxesStore.bboxReidMapping = reidMapping;

      const playerRaw = bboxesStore.bboxDataActive ? JSON.parse(bboxesStore.bboxDataActive) : {};
      const newPlayerIds = new Set();
      for (const [frameTime, boxes] of Object.entries(playerRaw)) {
        const frameMapping = reidMapping[frameTime];
        if (!frameMapping) continue;

        for (const b of boxes) {
          const newId = frameMapping[b[0]];
          if (newId === undefined || newId === null) continue;

          b[0] = newId;
          newPlayerIds.add(newId);
        }
      }
      bboxesStore.bboxDataActive = JSON.stringify(playerRaw);

      // player_ids meta is keyed by track_id -- entries under the old ids are now orphaned.
      // Rebuild entries for the new (reid) ids using the same default naming convention as
      // the backend (object_tracker.py: name=str(pid), number=pid). team_id is intentionally
      // left alone here; team assignment already ran (and wrote b[1]) before this merge.
      const playerMeta = bboxesStore.bboxMetaData ? JSON.parse(bboxesStore.bboxMetaData) : {};
      const rebuiltPlayerIds = {};
      for (const pid of newPlayerIds) {
        rebuiltPlayerIds[pid] = playerMeta.player_ids?.[pid] ?? {
          id: pid,
          name: String(pid),
          number: pid,
        };
      }
      playerMeta.player_ids = { ...(playerMeta.player_ids ?? {}), ...rebuiltPlayerIds };
      bboxesStore.bboxMetaData = JSON.stringify(playerMeta);
      reidRunId.value = reidPluginRunId;

      await _applyMergedBboxData();
    }

    // Applies a BoundingBoxesChange edit to the merged data while a merge is browser-only (docs/components/frontend/data-stores.md, Merges).
    // `bboxData` is the as-displayed (untranslated) request.
    async function applyLocalBboxEdit(bboxData) {
      const playerRaw = bboxesStore.bboxDataActive ? JSON.parse(bboxesStore.bboxDataActive) : {};

      if (!bboxData.applyAllPlayerId && !bboxData.applyAllTeamId) {
        const [frameId] = String(bboxData.bboxId).split("-");
        for (const bbx of playerRaw[frameId] ?? []) {
          if (`${frameId}-${bbx[0]}` === bboxData.bboxId) {
            bbx[0] = bboxData.newPlayerId;
            bbx[1] = bboxData.newTeamId;
            break;
          }
        }
      } else if (bboxData.applyAllPlayerId) {
        for (const boxes of Object.values(playerRaw)) {
          for (const bbx of boxes) {
            if (bbx[0] === bboxData.playerId) {
              bbx[0] = bboxData.newPlayerId;
              bbx[1] = bboxData.newTeamId;
            }
          }
        }
      } else if (bboxData.applyAllTeamId) {
        const teamId = bboxData.teamId?.id ?? bboxData.teamId;
        for (const boxes of Object.values(playerRaw)) {
          for (const bbx of boxes) {
            if (bbx[1] === teamId) bbx[1] = bboxData.newTeamId;
          }
        }
      }

      bboxesStore.bboxDataActive = JSON.stringify(playerRaw);
      await _applyMergedBboxData();
    }

    // Delete counterpart of applyLocalBboxEdit above -- see that function's comment for why
    // this local mirror is needed instead of trusting BoundingBoxesDelete's response.
    async function applyLocalBboxDelete(bboxData) {
      const playerRaw = bboxesStore.bboxDataActive ? JSON.parse(bboxesStore.bboxDataActive) : {};

      if (!bboxData.applyAllPlayerId && !bboxData.applyAllTeamId) {
        const [frameId] = String(bboxData.bboxId).split("-");
        playerRaw[frameId] = (playerRaw[frameId] ?? []).filter(
          (bbx) => `${frameId}-${bbx[0]}` !== bboxData.bboxId
        );
      } else if (bboxData.applyAllPlayerId) {
        for (const frameId of Object.keys(playerRaw)) {
          playerRaw[frameId] = playerRaw[frameId].filter((bbx) => bbx[0] !== bboxData.playerId);
        }
      } else if (bboxData.applyAllTeamId) {
        const teamId = bboxData.teamId?.id ?? bboxData.teamId;
        for (const frameId of Object.keys(playerRaw)) {
          playerRaw[frameId] = playerRaw[frameId].filter((bbx) => bbx[1] !== teamId);
        }
      }

      bboxesStore.bboxDataActive = JSON.stringify(playerRaw);
      await _applyMergedBboxData();
    }

    const showSportZones = ref(false);
    const toggleSportZones = () => {
      showSportZones.value = !showSportZones.value;
    };

    const gridConfig = {
      longitudinal: {
        options: [0, 3, 5],
        positions: {
          3: [0.2025, 0.7955],
          5: [0.2025, 0.365, 0.635, 0.7955],
        },
      },
      transverse: {
        options: [0, 3, 5],
        positions: {
          3: [0.33, 0.67],
          5: [0.1575, 0.33, 0.67, 0.8425],
        },
      },
    };
    const gridLongitudinal = ref(0);
    const gridTransverse = ref(0);
    const gridLines = computed(() => ({
      horizontal: gridConfig.longitudinal.positions[gridLongitudinal.value] ?? [],
      vertical: gridConfig.transverse.positions[gridTransverse.value] ?? [],
    }));

    const currentTime = ref(0);
    const currentTimeOffset = ref(0);

    // Pre-sorted key list, recomputed only when positionDataTopView changes
    const sortedFrameKeys = computed(() => {
      const data = positionDataTopView.value;
      if (!data) return [];
      if (_isCompact.value) {
        return data.getTimestampArray();
      }
      return Object.keys(data)
        .map(Number)
        .sort((a, b) => a - b);
    });

    // Unrounded playback time (ms) while a playback runs, set every animation frame by TopView.vue, so the pitch
    // view moves between the data frames instead of stepping from one to the next; null when nothing plays (the
    // frame-rounded time is used then). Not persisted.
    const renderTimeMs = ref(null);

    // Positions are blended between two consecutive data frames at most this far apart; a longer step is a gap
    // in the data and is not bridged (the earlier frame is shown until the next one).
    const MAX_BLEND_GAP_MS = 250;

    const _frameTime = () =>
      Number(playerStore.isSynced ? playerStore.currentTime : currentTime.value) +
      Number(currentTimeOffset.value);

    // Index of the last data frame at or before `target`: -1 before the first frame of compact data, 0 for plain
    // data (whose first frame is shown from the start).
    function _frameIndexAt(target) {
      if (_isCompact.value) return positionDataTopView.value.getFrameIndex(target);
      const keys = sortedFrameKeys.value;
      if (!keys.length) return -1;
      let lo = 0;
      let hi = keys.length - 1;
      if (target >= keys[hi]) return hi;
      while (lo < hi) {
        const mid = (lo + hi + 1) >>> 1;
        if (keys[mid] <= target) {
          lo = mid;
        } else {
          hi = mid - 1;
        }
      }
      return lo;
    }

    const _frameTimestamp = (i) =>
      _isCompact.value ? positionDataTopView.value.getTimestamp(i) : sortedFrameKeys.value[i];

    const _frameByIndex = (i) =>
      _isCompact.value
        ? positionDataTopView.value.getFrameByIndex(i)
        : positionDataTopView.value[sortedFrameKeys.value[i]] || [];

    const currentFrameKey = computed(() => {
      if (!positionDataTopView.value) return undefined;
      const i = _frameIndexAt(_frameTime());
      return i >= 0 ? _frameTimestamp(i) : undefined;
    });

    // Materialized players at the current time. Components should use this instead of positionDataTopView[frameKey]
    // for single-frame access. Between two data frames an entity present in both (same id and team) is placed
    // linearly between its two positions, by time; the rows are copies, the data itself is never changed.
    const currentFramePlayers = computed(() => {
      if (!positionDataTopView.value) return [];
      const target =
        renderTimeMs.value === null
          ? _frameTime()
          : renderTimeMs.value + Number(currentTimeOffset.value);
      const i = _frameIndexAt(target);
      if (i < 0) return [];
      const frame = _frameByIndex(i);
      const t0 = _frameTimestamp(i);
      const t1 = _frameTimestamp(i + 1);
      if (t1 === undefined || target <= t0 || t1 - t0 > MAX_BLEND_GAP_MS) return frame;

      // Only entities that occur once in both frames are blended: untracked boxes (id 0, e.g. untracked ball
      // candidates or a detection-only run) share their key and can't be paired.
      const byKey = (rows) => {
        const map = new Map();
        for (const p of rows) {
          const key = `${p[1]}_${p[0]}`;
          map.set(key, map.has(key) ? null : p);
        }
        return map;
      };
      const alpha = (target - t0) / (t1 - t0);
      const current = byKey(frame);
      const next = byKey(_frameByIndex(i + 1));
      return frame.map((p) => {
        const key = `${p[1]}_${p[0]}`;
        const q = current.get(key) && next.get(key);
        if (!q) return p;
        const blended = p.slice();
        blended[3] = p[3] + (q[3] - p[3]) * alpha;
        blended[4] = p[4] + (q[4] - p[4]) * alpha;
        return blended;
      });
    });

    /**
     * Get a plain-object subset of position data for a time range.
     * Used by workers that need bulk data (heatmap, running distance).
     */
    function getSubsetObject(startMs, endMs) {
      const data = positionDataTopView.value;
      if (!data) return {};
      if (_isCompact.value) {
        return data.toSubsetObject(startMs, endMs);
      }
      // Plain-object fallback
      const result = {};
      for (const key of Object.keys(data)) {
        const t = Number(key);
        if (t >= startMs && t <= endMs) result[key] = data[key];
      }
      return result;
    }

    /**
     * Get a frame's players by timestamp. Use for indexed access
     * when currentFrameKey isn't what you need.
     */
    function getFrameAt(timestampMs) {
      const data = positionDataTopView.value;
      if (!data) return [];
      if (_isCompact.value) {
        return data.getFrame(timestampMs);
      }
      return data[timestampMs] || [];
    }

    function setPositionData(posDataOrCompact, metaData, precomputed = null) {
      metaDataTopView.value = metaData;

      if (precomputed) {
        // Compact path: data is a CompactPositionData instance with precomputed metadata
        positionDataTopView.value = posDataOrCompact;
        _isCompact.value = true;
        precomputedPlayerList.value = precomputed.playerList;
        precomputedRefList.value = precomputed.refList ?? [];
        precomputedBallList.value = precomputed.ballList ?? [];
        precomputedInactiveList.value = precomputed.inactiveList ?? [];
        precomputedPlayerIdSet.value = precomputed.playerIdSet;
        precomputedGameSections.value = precomputed.gameSections;
        precomputedHalftimeBoundaries.value = precomputed.halftimeBoundaries;
      } else {
        // Plain-object path (bbox data or legacy)
        positionDataTopView.value = posDataOrCompact || null;
        _isCompact.value = false;

        if (
          posDataOrCompact &&
          typeof posDataOrCompact === "object" &&
          Object.keys(posDataOrCompact).length
        ) {
          // Single-pass scan to precompute metadata (reuses fromPosDataObject but
          // we only keep the metadata, not the compact instance, to avoid double storage)
          const result = fromPosDataObject(posDataOrCompact);
          precomputedPlayerList.value = result.playerList;
          precomputedRefList.value = result.refList;
          precomputedBallList.value = result.ballList;
          precomputedInactiveList.value = result.inactiveList;
          precomputedPlayerIdSet.value = result.playerIdSet;
          precomputedGameSections.value = result.gameSections;
          precomputedHalftimeBoundaries.value = result.halftimeBoundaries;
        } else {
          precomputedPlayerList.value = [];
          precomputedRefList.value = [];
          precomputedBallList.value = [];
          precomputedInactiveList.value = [];
          precomputedPlayerIdSet.value = new Set();
          precomputedGameSections.value = new Set();
          precomputedHalftimeBoundaries.value = {};
        }
      }
    }

    return {
      topViewSize,
      setTopViewSize,
      currentSport,
      sports,
      onSportChange,
      setSportFromVideo,
      currentAreaSize,
      selectAreaSize,
      activePlayArea,
      limitToPlayArea,
      limitToPlayAreaRunId,
      limitedPlayArea,
      selectPlayArea,
      showItems,
      showSpaceControl,
      viewSpaceControl,
      showEffectivePlayingSpace,
      viewEffectivePlayingSpace,
      showHeatmap,
      viewHeatmap,
      showMovement,
      viewMovement,
      positionDataTopView,
      metaDataTopView,
      setPositionData,
      transformBBoxToPositionDataTopView,
      mergeBallTracking,
      mergeTeamAssignment,
      mergeReid,
      teamClusteringRunId,
      reidRunId,
      pitchFilterRunId,
      mergePitchFilter,
      refreshBallBboxData,
      applyLocalBboxEdit,
      applyLocalBboxDelete,
      showPlayerId,
      viewPlayerId,
      mirrorXY,
      viewMirrorXY,
      precomputedPlayerList,
      precomputedRefList,
      precomputedBallList,
      precomputedInactiveList,
      precomputedPlayerIdSet,
      precomputedGameSections,
      precomputedHalftimeBoundaries,
      visibleEntityKinds,
      toggleEntityKind,
      getEntityName,
      getEntityNumber,
      getTeamDisplayName,
      currentFramePlayers,
      getSubsetObject,
      getFrameAt,
      showSportZones,
      toggleSportZones,
      gridConfig,
      gridLongitudinal,
      gridTransverse,
      gridLines,
      currentTime,
      currentFrameKey,
      sortedFrameKeys,
      currentTimeOffset,
      renderTimeMs,
    };
  },
  {
    persist: {
      pick: [
        "currentSport",
        "currentAreaSize",
        "limitToPlayArea",
        "limitToPlayAreaRunId",
        "showSportZones",
        "gridLongitudinal",
        "gridTransverse",
        "teamClusteringRunId",
        "reidRunId",
        "pitchFilterRunId",
      ],
      storage: sessionStorage,
    },
  }
);
