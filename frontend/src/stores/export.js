import { defineStore } from "pinia";
import { ref, computed, toRaw } from "vue";
import axios from "../plugins/axios";
import config from "../../app.config";
import { useI18n } from "vue-i18n";
import { useTopViewStore } from "@/stores/top_view";
import { usePositionDataStore } from "./position_data";
import { usePosdataWorkerStore } from "@/stores/posdata_worker";
import { usePlayerStore } from "@/stores/player";
import { useVisualizationStore } from "@/stores/visualization";
import {
  renderHeatmapImage,
  renderMovementImage,
  renderAveragePositionsImage,
  downloadReport,
} from "@/plugins/pdf_report";

export const useExportStore = defineStore("export", () => {
  const topViewStore = useTopViewStore();
  const positionDataStore = usePositionDataStore();

  const { t, te, locale } = useI18n();

  const isLoading = ref(false);

  const exportData = async (format, parameters = [], videoId) => {
    if (isLoading.value) return;
    isLoading.value = true;

    const formData = new FormData();
    if (
      format !== "positions_csv" &&
      format !== "kpi_csv" &&
      format !== "kpi_aggregated_csv" &&
      format !== "pdf_report"
    ) {
      formData.append("format", format);
      let jsonParameters = [];
      parameters.forEach((p) => {
        if ("file" in p) {
          formData.append(`file_${p.name}`, p.file);
        } else {
          jsonParameters.push(p);
        }
      });
      formData.append("parameters", JSON.stringify(jsonParameters));
      formData.append("video_id", videoId);
    }

    try {
      if (format === "positions_csv") {
        exportPositionData(parameters, videoId);
      } else if (format === "kpi_csv") {
        exportKpiData(parameters, videoId);
      } else if (format === "kpi_aggregated_csv") {
        exportKpiDataAggregated(parameters, videoId);
      } else if (format === "pdf_report") {
        await exportPdfReport(parameters, videoId);
      } else {
        const res = await axios.post(`${config.API_LOCATION}/video/export`, formData, {
          headers: { "Content-Type": "multipart/form-data" },
        });
        exportTimelineData(res.data, videoId);
      }
    } catch (error) {
      console.error("Failed to export:", error);
    } finally {
      isLoading.value = false;
    }
  };

  const allPositionDataAttributes = [
    {
      id: "timestamp_ms",
      name: t("modal.export.position_data.attributes.timestamp_ms"),
      csv: "timestamp_ms",
      alwaysIncluded: true,
      position: "first",
    },
    {
      id: "player_number",
      name: t("modal.export.position_data.attributes.player_id"),
      csv: "player_id",
      meta: true,
      alwaysIncluded: true,
      position: "first",
    },
    {
      id: "player_name",
      name: t("modal.export.position_data.attributes.player_name"),
      csv: "player_name",
      meta: true,
    },
    { id: 1, name: t("modal.export.position_data.attributes.team_id"), csv: "team_id" },
    {
      id: "team_name",
      name: t("modal.export.position_data.attributes.team_name"),
      csv: "team_name",
      meta: true,
    },
    { id: 2, name: t("modal.export.position_data.attributes.game_section"), csv: "game_section" },
    {
      id: 3,
      name: t("modal.export.position_data.attributes.x"),
      csv: "x",
      alwaysIncluded: true,
      position: "last",
    },
    {
      id: 4,
      name: t("modal.export.position_data.attributes.y"),
      csv: "y",
      alwaysIncluded: true,
      position: "last",
    },
    { id: 5, name: t("modal.export.position_data.attributes.bbox_left"), csv: "bbox_left" },
    { id: 6, name: t("modal.export.position_data.attributes.bbox_top"), csv: "bbox_top" },
    { id: 7, name: t("modal.export.position_data.attributes.bbox_width"), csv: "bbox_width" },
    { id: 8, name: t("modal.export.position_data.attributes.bbox_height"), csv: "bbox_height" },
    { id: 9, name: t("modal.export.position_data.attributes.det_score"), csv: "det_score" },
  ];
  const selectablePositionDataAttributes = computed(() => {
    // Determine which column indices are present by sampling one frame
    const keys = topViewStore.sortedFrameKeys;
    const presentIndices = new Set();
    if (keys.length > 0) {
      const sampleFrame = topViewStore.getFrameAt(keys[0]);
      if (sampleFrame.length > 0) {
        sampleFrame[0].forEach((_, idx) => presentIndices.add(idx));
      }
    }

    const meta = topViewStore.metaDataTopView;
    const hasPlayerMeta = meta?.player_ids && Object.keys(meta.player_ids).length > 0;
    const hasTeamMeta = meta?.team_ids && Object.keys(meta.team_ids).length > 0;

    return allPositionDataAttributes.filter((attr) => {
      if (attr.alwaysIncluded) return false;
      if (attr.meta) {
        if (attr.id === "player_name") return hasPlayerMeta;
        if (attr.id === "team_name") return hasTeamMeta;
        return false;
      }
      return presentIndices.has(attr.id);
    });
  });

  const allKpiAttributes = [
    {
      id: "player_name",
      name: t("modal.export.kpi.attributes.player_name"),
      csv: "player_name",
      meta: true,
    },
    { id: "team_id", name: t("modal.export.kpi.attributes.team_id"), csv: "team_id" },
    {
      id: "team_name",
      name: t("modal.export.kpi.attributes.team_name"),
      csv: "team_name",
      meta: true,
    },
  ];

  const selectableKpiAttributes = computed(() => {
    const meta = topViewStore.metaDataTopView;
    const hasPlayerMeta = meta?.player_ids && Object.keys(meta.player_ids).length > 0;
    const hasTeamMeta = meta?.team_ids && Object.keys(meta.team_ids).length > 0;

    return allKpiAttributes.filter((attr) => {
      if (attr.meta) {
        if (attr.id === "player_name") return hasPlayerMeta;
        if (attr.id === "team_name") return hasTeamMeta;
        return false;
      }
      return true;
    });
  });

  const resolveAttrValue = (pos, attr, frameKey) => {
    if (attr.id === "timestamp_ms") return frameKey;
    const meta = topViewStore.metaDataTopView;
    if (attr.meta) {
      const playerId = pos[0];
      const teamId = pos[1];
      switch (attr.id) {
        case "player_number": {
          const num = meta?.player_ids?.[playerId]?.number;
          return num != null ? num : playerId;
        }
        case "player_name": {
          return meta?.player_ids?.[playerId]?.name || "";
        }
        case "team_name": {
          return meta?.team_ids?.[teamId]?.name || "";
        }
        default:
          return "";
      }
    }
    if (attr.csv === "team_id") {
      const teamId = pos[1];
      return meta?.team_ids?.[teamId]?.id || teamId;
    }
    return pos[attr.id];
  };

  const exportPositionData = async (parameters = [], videoId) => {
    const selectedTeam = parameters.find((p) => p.name === "position_data_team")?.value;
    const selectedAttributes =
      parameters.find((p) => p.name === "position_data_attribute")?.value || [];
    const startFrame = parameters.find((p) => p.name === "kpi_start_frame")?.value ?? -Infinity;
    const endFrame = parameters.find((p) => p.name === "kpi_end_frame")?.value ?? Infinity;

    const alwaysFirstAttrs = allPositionDataAttributes.filter(
      (a) => a.alwaysIncluded && a.position === "first"
    );
    const alwaysLastAttrs = allPositionDataAttributes.filter(
      (a) => a.alwaysIncluded && a.position === "last"
    );
    const selectedOptionalAttrs = selectedAttributes
      .map((attrId) => allPositionDataAttributes.find((a) => a.id === attrId))
      .filter(Boolean);

    const attrDefs = [...alwaysFirstAttrs, ...selectedOptionalAttrs, ...alwaysLastAttrs];

    const filteredPosData = topViewStore.getSubsetObject(startFrame, endFrame);

    const posdataWorkerStore = usePosdataWorkerStore();
    const csvData = await posdataWorkerStore.exportPositionsCSV(
      filteredPosData,
      toRaw(topViewStore.metaDataTopView),
      attrDefs,
      selectedTeam
    );

    const meta = topViewStore.metaDataTopView;
    const teamNames = Array.isArray(selectedTeam)
      ? selectedTeam.map((id) => meta?.team_ids?.[id]?.name || id).join("-")
      : meta?.team_ids?.[selectedTeam]?.name || selectedTeam;
    const teamSuffix = teamNames.replace(/[\s/\\]+/g, "_");

    const blob = new Blob([csvData], { type: "text/csv" });
    const link = document.createElement("a");
    link.href = window.URL.createObjectURL(blob);
    link.download = `${t("modal.export.position_data.file_name")}_${videoId}_${teamSuffix}.csv`;
    link.click();
  };

  const exportKpiData = async (parameters, videoId) => {
    const visualizationStore = useVisualizationStore();
    const selectedTeam = parameters.find((p) => p.name === "kpi_team")?.value || [];
    const selectedKpiNames = parameters.find((p) => p.name === "kpi_names")?.value || [];
    const selectedAttributes = parameters.find((p) => p.name === "kpi_attribute")?.value || [];
    const startFrame = parameters.find((p) => p.name === "kpi_start_frame")?.value ?? 0;
    const endFrame = parameters.find((p) => p.name === "kpi_end_frame")?.value ?? Infinity;

    const kpiData = toRaw(visualizationStore.kpiData);
    const kpiNames = visualizationStore.kpiNames;
    const meta = topViewStore.metaDataTopView;

    const selectedOptionalAttrs = selectedAttributes
      .map((attrId) => allKpiAttributes.find((a) => a.id === attrId))
      .filter(Boolean);

    // KPI values start at index 2 in each player entry [player_id, team_id, kpi0, kpi1, ...]
    const kpiIndices = selectedKpiNames.map((name) => kpiNames.indexOf(name)).filter((i) => i >= 0);

    const kpiCsvNames = selectedKpiNames.map((name) => {
      const key = `modal.export.kpi.kpi_names.${name}`;
      return te(key) ? t(key) : name;
    });

    const headerRow = [
      "timestamp_ms",
      "player_id",
      ...selectedOptionalAttrs.map((a) => a.csv),
      ...kpiCsvNames,
    ];
    const rows = [headerRow.join(",")];

    const sortedFrames = Object.keys(kpiData)
      .map(Number)
      .sort((a, b) => a - b);
    for (const frameMs of sortedFrames) {
      if (frameMs < startFrame || frameMs > endFrame) continue;
      for (const entry of kpiData[frameMs]) {
        const playerId = entry[0];
        const teamId = entry[1];
        if (selectedTeam.length && !selectedTeam.includes(teamId)) continue;

        const playerNum = meta?.player_ids?.[playerId]?.number;
        const playerIdVal = playerNum != null ? playerNum : playerId;

        const optionalValues = selectedOptionalAttrs.map((attr) => {
          switch (attr.id) {
            case "player_name":
              return meta?.player_ids?.[playerId]?.name || "";
            case "team_id":
              return meta?.team_ids?.[teamId]?.id ?? teamId;
            case "team_name":
              return meta?.team_ids?.[teamId]?.name || "";
            default:
              return "";
          }
        });

        const kpiValues = kpiIndices.map((idx) => entry[2 + idx] ?? "");
        rows.push([frameMs, playerIdVal, ...optionalValues, ...kpiValues].join(","));
      }
    }

    const csvContent = rows.join("\n");
    const teamNames = Array.isArray(selectedTeam)
      ? selectedTeam.map((id) => meta?.team_ids?.[id]?.name || id).join("-")
      : meta?.team_ids?.[selectedTeam]?.name || selectedTeam;
    const teamSuffix = (teamNames || "all").replace(/[\s/\\]+/g, "_");

    const blob = new Blob([csvContent], { type: "text/csv" });
    const link = document.createElement("a");
    link.href = URL.createObjectURL(blob);
    link.download = `${t("modal.export.kpi.file_name")}_${videoId}_${teamSuffix}.csv`;
    link.click();
  };

  // Aggregation matching TabWindowKPI:
  // distance_covered: stored as cumulative → compute per-frame delta (dist - prevDist), sum positives
  // velocity:         instantaneous → max
  // metabolic_power:  instantaneous power → sum * dt (converts W to J, i.e. total metabolic work)
  //
  // CSV column names also match TabWindowKPI: distance, velocity_max, metabolic_work.
  const KPI_CSV_NAME = {
    distance_covered: "distance_cumulated",
    velocity: "velocity_max",
    metabolic_power: "metabolic_work_cumulated",
  };

  const exportKpiDataAggregated = async (parameters, videoId) => {
    const visualizationStore = useVisualizationStore();
    const playerStore = usePlayerStore();
    const selectedTeam = parameters.find((p) => p.name === "kpi_team")?.value || [];
    const selectedKpiNames = parameters.find((p) => p.name === "kpi_names")?.value || [];
    const selectedAttributes = parameters.find((p) => p.name === "kpi_attribute")?.value || [];
    const startFrame = parameters.find((p) => p.name === "kpi_start_frame")?.value ?? 0;
    const endFrame = parameters.find((p) => p.name === "kpi_end_frame")?.value ?? Infinity;

    const kpiData = toRaw(visualizationStore.kpiData);
    const kpiNames = visualizationStore.kpiNames;
    const meta = topViewStore.metaDataTopView;
    const dt = 1 / visualizationStore.kpiFramerate;

    const selectedOptionalAttrs = selectedAttributes
      .map((attrId) => allKpiAttributes.find((a) => a.id === attrId))
      .filter(Boolean);

    const kpiCsvNames = selectedKpiNames.map((name) => KPI_CSV_NAME[name] ?? name);

    // playerAgg: { playerId -> { teamId, dist, prevDist, velMax, metpowSum } }
    const playerAgg = {};

    const sortedFrames = Object.keys(kpiData)
      .map(Number)
      .sort((a, b) => a - b);

    for (const frameMs of sortedFrames) {
      if (frameMs < startFrame || frameMs > endFrame) continue;
      for (const entry of kpiData[frameMs]) {
        const playerId = entry[0];
        const teamId = entry[1];
        if (selectedTeam.length && !selectedTeam.includes(teamId)) continue;

        if (!playerAgg[playerId]) {
          playerAgg[playerId] = { teamId, dist: 0, prevDist: null, velMax: null, metpowSum: 0 };
        }
        const agg = playerAgg[playerId];

        for (const kpiName of selectedKpiNames) {
          const kpiIdx = kpiNames.indexOf(kpiName);
          if (kpiIdx < 0) continue;
          const val = entry[2 + kpiIdx];
          if (val == null) continue;

          if (kpiName === "distance_covered") {
            if (agg.prevDist !== null) {
              const inc = val - agg.prevDist;
              if (inc > 0) agg.dist += inc;
            }
            agg.prevDist = val;
          } else if (kpiName === "velocity") {
            agg.velMax = agg.velMax === null ? val : Math.max(agg.velMax, val);
          } else if (kpiName === "metabolic_power") {
            agg.metpowSum += val;
          }
        }
      }
    }

    const headerRow = ["player_id", ...selectedOptionalAttrs.map((a) => a.csv), ...kpiCsvNames];
    const rows = [headerRow.join(",")];

    for (const [playerId, agg] of Object.entries(playerAgg)) {
      const teamId = agg.teamId;
      const playerNum = meta?.player_ids?.[playerId]?.number;
      const playerIdVal = playerNum != null ? playerNum : playerId;

      const optionalValues = selectedOptionalAttrs.map((attr) => {
        switch (attr.id) {
          case "player_name":
            return meta?.player_ids?.[playerId]?.name || "";
          case "team_id":
            return meta?.team_ids?.[teamId]?.id ?? teamId;
          case "team_name":
            return meta?.team_ids?.[teamId]?.name || "";
          default:
            return "";
        }
      });

      const kpiValues = selectedKpiNames.map((name) => {
        if (name === "distance_covered") return agg.dist > 0 ? parseFloat(agg.dist.toFixed(1)) : "";
        if (name === "velocity")
          return agg.velMax !== null ? parseFloat(agg.velMax.toFixed(2)) : "";
        if (name === "metabolic_power")
          return agg.metpowSum > 0 ? parseFloat((agg.metpowSum * dt).toFixed(1)) : "";
        return "";
      });
      rows.push([playerIdVal, ...optionalValues, ...kpiValues].join(","));
    }

    const csvContent = rows.join("\n");
    const teamNames = Array.isArray(selectedTeam)
      ? selectedTeam.map((id) => meta?.team_ids?.[id]?.name || id).join("-")
      : meta?.team_ids?.[selectedTeam]?.name || selectedTeam;
    const teamSuffix = (teamNames || "all").replace(/[\s/\\]+/g, "_");

    const blob = new Blob([csvContent], { type: "text/csv" });
    const link = document.createElement("a");
    link.href = URL.createObjectURL(blob);
    link.download = `${t("modal.export.kpi_aggregated.file_name")}_${videoId}_${teamSuffix}.csv`;
    link.click();
  };

  // PDF report: the KPI tab's aggregation (whole pitch, cut to the pitch filter's play area when the view is
  // limited to it) per selected team, plus one heatmap per team. Layout in plugins/pdf_report.js.
  const FULL_PITCH_ZONE = { x0: 0, y0: 0, x1: 1, y1: 1 };

  const exportPdfReport = async (parameters, videoId) => {
    const visualizationStore = useVisualizationStore();
    const playerStore = usePlayerStore();
    const posdataWorkerStore = usePosdataWorkerStore();
    const param = (name, fallback) => parameters.find((p) => p.name === name)?.value ?? fallback;

    const selectedTeams = param("kpi_team", []);
    const frameKeys = topViewStore.sortedFrameKeys;
    const startMs = param("kpi_start_frame", frameKeys[0] ?? 0);
    const endMs = param("kpi_end_frame", frameKeys[frameKeys.length - 1] ?? 0);
    const sections = {
      teamSummary: param("include_team_summary", true),
      topLists: param("include_top_lists", true),
      playerTables: param("include_player_tables", true),
      averagePositions: param("include_average_positions", true),
      heatmaps: param("include_heatmaps", true),
      movement: param("include_movement", true),
    };

    const meta = topViewStore.metaDataTopView;
    const playArea = toRaw(topViewStore.limitedPlayArea);
    const players = topViewStore.precomputedPlayerList.filter((p) =>
      selectedTeams.includes(p.teamId)
    );
    const posData = topViewStore.getSubsetObject(startMs, endMs);

    const kpiData = toRaw(visualizationStore.kpiData);
    const aggregated =
      kpiData && Object.keys(kpiData).length
        ? await posdataWorkerStore.calcKpiAggregation(
            kpiData,
            posData,
            players.map((p) => p.playerId),
            startMs,
            endMs,
            [FULL_PITCH_ZONE],
            visualizationStore.kpiFramerate || 25,
            playArea
          )
        : [];
    const kpiByPlayer = Object.fromEntries(aggregated.map((item) => [item.player_id, item]));

    const velocityKmh = visualizationStore.kpiVelocityUnit === "kmh";
    const area = topViewStore.currentSport.areas?.[topViewStore.currentAreaSize] ?? {};
    const rawCrop = toRaw(area.templateCrop);
    const cropPct = rawCrop
      ? { x: [rawCrop.x[0], rawCrop.x[1]], y: [rawCrop.y[0], rawCrop.y[1]] }
      : { x: [0, 1], y: [0, 1] };

    // Average positions of every reported player at once, drawn per team below (without spread
    // ellipses: the report keeps to dots).
    const averageItems =
      sections.averagePositions && players.length
        ? await posdataWorkerStore.calcAveragePositions(
            posData,
            players.map((p) => p.playerId),
            startMs,
            endMs,
            cropPct,
            playArea
          )
        : [];

    const teams = [];
    for (const teamId of selectedTeams) {
      const teamPlayers = players.filter((p) => p.teamId === teamId);
      // Heatmap and movement draw the same positions.
      let heatmap = null;
      let movement = null;
      if ((sections.heatmaps || sections.movement) && teamPlayers.length) {
        const points = await posdataWorkerStore.calcHeatmapPoints(
          posData,
          teamPlayers.map((p) => p.playerId),
          startMs,
          endMs,
          cropPct,
          playArea
        );
        const pitch = {
          imageUrl: topViewStore.currentSport.areaImage,
          area,
          mirror: topViewStore.mirrorXY,
          points,
          playArea,
        };
        if (sections.heatmaps) heatmap = await renderHeatmapImage(pitch);
        if (sections.movement) {
          movement = await renderMovementImage({
            ...pitch,
            colorOf: (tid) => visualizationStore.getTeamColor(tid),
          });
        }
      }
      const teamAverageItems = averageItems.filter((it) => it.team_id === teamId);
      const averagePositions = teamAverageItems.length
        ? await renderAveragePositionsImage({
            imageUrl: topViewStore.currentSport.areaImage,
            area,
            mirror: topViewStore.mirrorXY,
            playArea,
            items: teamAverageItems,
            colorOf: (tid) => visualizationStore.getTeamColor(tid),
            labelOf: (it) => topViewStore.getEntityNumber(it.player_id, it.team_id),
            showSpread: false,
          })
        : null;
      teams.push({
        id: teamId,
        averagePositions,
        name: topViewStore.getTeamDisplayName(teamId),
        color: visualizationStore.getTeamColor(teamId),
        heatmap,
        movement,
        players: teamPlayers.map((p) => {
          const kpi = kpiByPlayer[p.playerId] ?? {};
          return {
            number: topViewStore.getEntityNumber(p.playerId, teamId),
            name: meta?.player_ids?.[p.playerId]?.name || "",
            distance: kpi.distance ?? null,
            velocity_max:
              kpi.velocity_max != null ? kpi.velocity_max * (velocityKmh ? 3.6 : 1) : null,
            equivalent_distance: kpi.equivalent_distance ?? null,
            metabolic_work: kpi.metabolic_work ?? null,
            centroid_distance_max: kpi.centroid_distance_max ?? null,
          };
        }),
      });
    }

    const report = {
      videoName: playerStore.videoName,
      createdAtText: t("modal.export.pdf_report.info.created", {
        date: new Date().toLocaleDateString(locale.value, {
          day: "2-digit",
          month: "long",
          year: "numeric",
        }),
      }),
      startMs,
      endMs,
      playAreaLimited: !!playArea,
      velocityUnitLabel: velocityKmh ? "km/h" : "m/s",
      teams,
      sections,
    };
    const fmt = (value, digits) =>
      value.toLocaleString(locale.value, {
        minimumFractionDigits: digits,
        maximumFractionDigits: digits,
      });
    const teamSuffix = teams.map((team) => team.name).join("-").replace(/[\s/\\]+/g, "_");
    await downloadReport(
      report,
      t,
      fmt,
      `${t("modal.export.pdf_report.file_name")}_${videoId}_${teamSuffix || "all"}.pdf`
    );
  };

  const exportTimelineData = (data, videoId) => {
    if (data.extension === "zip") {
      const filecontent = Buffer.from(data.file, "base64");
      let blob = new Blob([filecontent], { type: "application/zip" });
      let link = document.createElement("a");
      link.href = window.URL.createObjectURL(blob);
      link.download = `timelines.${data.extension}`;
      link.click();
    } else if (data.extension === "csv" || data.extension === "eaf") {
      let blob = new Blob([data.file], { type: `text/${data.extension}` });
      let link = document.createElement("a");
      link.href = window.URL.createObjectURL(blob);
      link.download = `${videoId}.${data.extension}`;
      link.click();
    }
  };

  return {
    isLoading,
    exportData,
    selectablePositionDataAttributes,
    selectableKpiAttributes,
  };
});
