// PDF report of the aggregated KPIs, average positions and team heatmaps (export format "pdf_report", stores/export.js).
// Everything is built in the browser from the data the analysis view has loaded: pdfmake is
// imported only when a report is made, so it stays out of the main bundle.
import h337 from "heatmap.js";
import { convexHull, drawPlayAreaMask } from "@/plugins/play_area";
import { drawAveragePositions } from "@/plugins/average_positions";
import { drawMovementPaths } from "@/plugins/movement_paths";
import logoUrl from "@/assets/logo_dshs_marburg_light.png";

// The app's primary colour (plugins/vuetify.js, light theme), used sparingly: top band, overline,
// section rules and table header tint.
const ACCENT = "#1D3557";
const ACCENT_TINT = "#E8ECF2";
const ACCENT_LIGHT = "#4A6A93";
const MUTED = "#6B7280";
const PAGE_MARGIN_X = 40;
// Logo top right: as far from the top edge as from the right one, right edge flush with the content.
const LOGO_WIDTH = 96;
const LOGO_ASPECT = 1029 / 1838; // height / width of assets/logo_dshs_marburg_light.png
const LOGO_TOP = PAGE_MARGIN_X;
const LOGO_BOTTOM = LOGO_TOP + LOGO_WIDTH * LOGO_ASPECT;
// Content starts below the logo.
const PAGE_MARGIN_TOP = Math.ceil(LOGO_BOTTOM + 16);
// "SportVid" wordmark top left, its cap height centred on the logo (Roboto: baseline at 0.928,
// cap height 0.711 of the font size). Stands in until there is a SportVid logo.
const WORDMARK_SIZE = 24;
const WORDMARK_TOP =
  (LOGO_TOP + LOGO_BOTTOM) / 2 - WORDMARK_SIZE * (0.928 - 0.711 / 2);

// Same look as the heatmap tab (TabWindowHeatmap.vue); radius scaled from a ~600px wide pitch.
const HEATMAP_GRADIENT = { 0.2: "blue", 0.4: "cyan", 0.6: "lime", 0.8: "yellow", 1.0: "red" };
const HEATMAP_BASE_WIDTH = 600;
const HEATMAP_IMAGE_WIDTH = 1000;

async function loadPdfMake() {
  const pdfMakeModule = await import("pdfmake/build/pdfmake");
  const fontsModule = await import("pdfmake/build/vfs_fonts");
  const pdfMake = pdfMakeModule.default ?? pdfMakeModule;
  const fonts = fontsModule.default ?? fontsModule;
  // pdfmake < 0.2.7 wraps the font files in { pdfMake: { vfs } }; 0.3 wants addVirtualFileSystem.
  const vfs = fonts.pdfMake?.vfs ?? fonts;
  if (typeof pdfMake.addVirtualFileSystem === "function") pdfMake.addVirtualFileSystem(vfs);
  else pdfMake.vfs = vfs;
  return pdfMake;
}

function loadImage(url) {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => resolve(img);
    img.onerror = () => reject(new Error(`Could not load pitch image ${url}`));
    img.src = url;
  });
}

// An image file as a PNG data URL (pdfmake 0.2 takes no URLs), scaled down to maxWidth.
async function imageToDataUrl(url, maxWidth) {
  const img = await loadImage(url);
  const scale = Math.min(1, maxWidth / img.naturalWidth);
  const canvas = document.createElement("canvas");
  canvas.width = Math.round(img.naturalWidth * scale);
  canvas.height = Math.round(img.naturalHeight * scale);
  canvas.getContext("2d").drawImage(img, 0, 0, canvas.width, canvas.height);
  return canvas.toDataURL("image/png");
}

// The pitch image with an overlay drawn by draw(ctx, { w, h, toPixel, sx, sy, scale }) and the pitch
// filter's play area mask, as a JPEG data URL. toPixel maps 0..1 of the shown area to pixels, like the
// positions tab (TabWindowHeatmap.vue) does; area: the sport's area preset (widthRel, heightRel,
// templateCrop); playArea: polygon in full-pitch coordinates or null.
async function renderPitchImage({ imageUrl, area, mirror, playArea, draw }) {
  const img = await loadImage(imageUrl);
  const w = HEATMAP_IMAGE_WIDTH;
  const h = Math.round((w * img.naturalHeight) / img.naturalWidth);
  const scale = w / HEATMAP_BASE_WIDTH;

  const canvas = document.createElement("canvas");
  canvas.width = w;
  canvas.height = h;
  const ctx = canvas.getContext("2d");
  // JPEG has no alpha: give transparent pitch images a white background.
  ctx.fillStyle = "#ffffff";
  ctx.fillRect(0, 0, w, h);
  ctx.drawImage(img, 0, 0, w, h);

  const widthRel = area?.widthRel ?? 1;
  const heightRel = area?.heightRel ?? 1;
  const sx = w * widthRel;
  const sy = h * heightRel;
  const toPixel = (nx, ny) => ({
    x: (mirror ? 1 - nx : nx) * sx + ((1 - widthRel) / 2) * w,
    y: (mirror ? 1 - ny : ny) * sy + ((1 - heightRel) / 2) * h,
  });

  draw(ctx, { w, h, toPixel, sx, sy, scale });

  if (playArea) {
    const crop = area?.templateCrop ?? { x: [0, 1], y: [0, 1] };
    const pixels = convexHull(
      playArea.map((p) =>
        toPixel(
          (p.x - crop.x[0]) / (crop.x[1] - crop.x[0]),
          (p.y - crop.y[0]) / (crop.y[1] - crop.y[0])
        )
      )
    );
    drawPlayAreaMask(ctx, pixels, w, h, { lineWidth: 2 * scale });
  }

  return canvas.toDataURL("image/jpeg", 0.85);
}

/**
 * Heatmap like the positions tab's. points: worker output of calcHeatmapPoints (already cropped to
 * the area), pos[3]/pos[4] in 0..1.
 */
export function renderHeatmapImage({ imageUrl, area, mirror, points, playArea }) {
  return renderPitchImage({
    imageUrl,
    area,
    mirror,
    playArea,
    draw: (ctx, { w, h, toPixel, scale }) => {
      if (!points.length) return;
      // heatmap.js draws into a canvas it creates in a DOM container: keep that off screen.
      const container = document.createElement("div");
      container.style.cssText = `position:fixed;left:${-(w + 10)}px;top:0;width:${w}px;height:${h}px;overflow:hidden;`;
      document.body.appendChild(container);
      try {
        const heatmap = h337.create({
          container,
          radius: 18 * scale,
          maxOpacity: 0.7,
          minOpacity: 0,
          blur: 0.7,
          gradient: HEATMAP_GRADIENT,
        });
        heatmap.setData({
          max: 10,
          data: points.map((pos) => {
            const p = toPixel(pos[3], pos[4]);
            return { x: Math.round(p.x), y: Math.round(p.y), value: 1 };
          }),
        });
        const heatmapCanvas = container.querySelector("canvas");
        if (heatmapCanvas) ctx.drawImage(heatmapCanvas, 0, 0);
      } finally {
        document.body.removeChild(container);
      }
    },
  });
}

/**
 * Movement like the heatmap tab's 'movement' mode (plugins/movement_paths.js). points as for
 * renderHeatmapImage.
 */
export function renderMovementImage({ imageUrl, area, mirror, points, playArea, colorOf }) {
  return renderPitchImage({
    imageUrl,
    area,
    mirror,
    playArea,
    draw: (ctx, { toPixel, scale }) =>
      drawMovementPaths(ctx, points, { toPixel, colorOf, lineWidth: 1.2 * scale }),
  });
}

/**
 * Average positions like the positions tab's 'average' mode. items: worker output of
 * calcAveragePositions; colorOf/labelOf/showSpread as in plugins/average_positions.js.
 */
export function renderAveragePositionsImage({ imageUrl, area, mirror, playArea, items, ...opts }) {
  return renderPitchImage({
    imageUrl,
    area,
    mirror,
    playArea,
    draw: (ctx, { toPixel, sx, sy, scale }) =>
      drawAveragePositions(ctx, items, { toPixel, sx, sy, scale, ...opts }),
  });
}

// --- document ------------------------------------------------------------------------------

const PLAYER_COLUMNS = [
  { key: "distance", label: "distance", digits: 1 },
  { key: "velocity_max", label: "velocity_max", digits: 2 },
  { key: "equivalent_distance", label: "equivalent_distance", digits: 1 },
  { key: "metabolic_work", label: "metabolic_work", digits: 1 },
  { key: "centroid_distance_max", label: "centroid_distance_max", digits: 2 },
];
// Team summary: sum and mean, or (for maxima) max and mean, as in the KPI tab.
const SUMMARY_MODE = {
  distance: "sum",
  velocity_max: "max",
  equivalent_distance: "sum",
  metabolic_work: "sum",
  centroid_distance_max: "max",
};
const TOP_N = 5;
// Pitch images two per row, together exactly the content width (A4 595pt minus the side margins).
const CONTENT_WIDTH = 595.28 - 2 * PAGE_MARGIN_X;
const PITCH_GAP = 8;
const PITCH_WIDTH = (CONTENT_WIDTH - PITCH_GAP) / 2;

export function formatTimestamp(ms) {
  const total = Math.max(0, Math.round(ms / 1000));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  const pad = (v) => String(v).padStart(2, "0");
  return h > 0 ? `${h}:${pad(m)}:${pad(s)}` : `${pad(m)}:${pad(s)}`;
}

// Team colour swatch centred on the cap height of a line of the given font size
// (Roboto: baseline at 0.928, cap height 0.711 of the font size).
function teamSwatch(color, fontSize) {
  const size = Math.round(fontSize * 0.8 * 10) / 10;
  return {
    width: size + 5,
    canvas: [
      {
        type: "rect",
        x: 0,
        y: fontSize * (0.928 - 0.711 / 2) - size / 2,
        w: size,
        h: size,
        r: size / 5,
        color,
        lineColor: "#999999",
      },
    ],
  };
}

function teamHeading(team, fontSize, margin = [0, 10, 0, 6]) {
  return {
    columns: [
      teamSwatch(team.color, fontSize),
      { width: "*", text: team.name, fontSize, bold: true },
    ],
    margin,
  };
}

// Section title with a thin accent rule underneath.
function sectionHeading(text, pageBreak = false) {
  return {
    stack: [
      { text, style: "h1" },
      {
        canvas: [{ type: "line", x1: 0, y1: 0, x2: CONTENT_WIDTH, y2: 0, lineWidth: 0.8, lineColor: ACCENT }],
      },
    ],
    margin: [0, 10, 0, 6],
    ...(pageBreak ? { pageBreak: "before" } : {}),
  };
}

// Header rows tinted, body rows separated by hairlines only.
const tableLayout = {
  // No rule above, below, or between the header rows (a two-row header reads as one block).
  hLineWidth: (i, node) =>
    i === 0 || i === node.table.body.length || i < (node.table.headerRows || 0) ? 0 : 0.4,
  vLineWidth: () => 0,
  hLineColor: () => "#D9DEE5",
  paddingTop: () => 3.5,
  paddingBottom: () => 3.5,
  paddingLeft: () => 5,
  paddingRight: () => 5,
  fillColor: (rowIndex, node) => (rowIndex < (node.table.headerRows || 0) ? ACCENT_TINT : null),
};

/**
 * Build the pdfmake document definition.
 * report: {
 *   videoName, createdAtText, startMs, endMs, playAreaLimited, velocityUnitLabel,
 *   teams: [{ id, name, color, players: [{ number, name, distance, velocity_max, ... }], averagePositions, heatmap, movement }]
 *     (the last three: pitch images or null),
 *   sections: { teamSummary, playerTables, topLists, averagePositions, heatmaps, movement }
 * }
 * t: vue-i18n translate; fmt(value, digits): number formatter for the user's locale;
 * logo: PNG data URL for the top right of every page.
 */
export function buildReportDefinition(report, t, fmt, logo) {
  const tr = (key, params) => t(`modal.export.pdf_report.${key}`, params ?? {});
  // Rich text: maxima as "<name>_max [unit]" with a real subscript, like the KPI tab.
  const columnLabel = (key) => {
    if (key === "velocity_max")
      return [tr("kpi.velocity_max"), { text: "max", sub: true }, ` [${report.velocityUnitLabel}]`];
    if (key === "centroid_distance_max")
      return [tr("kpi.centroid_distance_max"), { text: "max", sub: true }, " [m]"];
    return [tr(`kpi.${key}`)];
  };
  const cell = (value, digits) => (value == null ? "–" : fmt(value, digits));

  // Only the KPIs some player of a reported team has a value for (the KPI run may lack some).
  const allPlayers = report.teams.flatMap((team) => team.players);
  const columns = PLAYER_COLUMNS.filter((c) => allPlayers.some((p) => p[c.key] != null));

  const content = [];

  // Page 1 has no letterhead wordmark: the title block sits up beside the logo instead, its overline
  // carrying the brand ("SportVid · ANALYSIS REPORT"). The empty right column keeps long titles clear
  // of the logo.
  content.push({
    columns: [
      {
        width: "*",
        stack: [
          {
            text: [
              { text: "Sport", bold: true, fontSize: 13, characterSpacing: 0.2 },
              { text: "Vid", fontSize: 13, color: ACCENT_LIGHT, characterSpacing: 0.2 },
              { text: "   ·   ", color: "#B0B7C3" },
              tr("title").toUpperCase(),
            ],
            style: "overline",
          },
          { text: report.videoName || "", style: "title" },
          { text: report.createdAtText, style: "date" },
        ],
      },
      { width: LOGO_WIDTH + 24, text: "" },
    ],
    columnGap: 0,
    margin: [0, LOGO_TOP - PAGE_MARGIN_TOP, 0, 0],
  });
  content.push({
    text: [
      { text: `${tr("info.time_range")}: `, bold: true },
      `${formatTimestamp(report.startMs)} – ${formatTimestamp(report.endMs)} (${formatTimestamp(
        report.endMs - report.startMs
      )})`,
      { text: "   ·   ", color: "#B0B7C3" },
      { text: `${tr("info.play_area")}: `, bold: true },
      report.playAreaLimited ? tr("info.play_area_limited") : tr("info.play_area_full"),
    ],
    style: "meta",
  });

  if (!columns.length) {
    content.push({ text: tr("no_data"), italics: true, margin: [0, 10, 0, 0] });
  }

  // Team summary: one row per KPI, per team "sum or max" and "mean".
  if (report.sections.teamSummary && columns.length) {
    content.push(sectionHeading(tr("sections.team_summary")));
    // "Metric" spans both header rows; pdfmake 0.2 has no vertical alignment, so a top margin
    // centres it on the two rows.
    const header = [{ text: tr("summary.kpi"), style: "th", rowSpan: 2, margin: [0, 6, 0, 0] }];
    const sub = [{}];
    for (const team of report.teams) {
      header.push(
        {
          // Roboto has no square glyph: draw the team colour swatch.
          columns: [
            { width: "*", text: "" },
            teamSwatch(team.color, 8),
            { width: "auto", text: team.name, style: "th" },
            { width: "*", text: "" },
          ],
          colSpan: 2,
        },
        {}
      );
      sub.push(
        { text: tr("summary.total_or_max"), style: "th", alignment: "right" },
        { text: tr("summary.average"), style: "th", alignment: "right" }
      );
    }
    const body = [header, sub];
    body.push([
      tr("summary.player_count"),
      ...report.teams.flatMap((team) => [
        { text: String(team.players.length), alignment: "right" },
        { text: "", alignment: "right" },
      ]),
    ]);
    for (const col of columns) {
      const row = [{ text: columnLabel(col.key) }];
      for (const team of report.teams) {
        const vals = team.players.map((p) => p[col.key]).filter((v) => v != null);
        const totalOrMax = !vals.length
          ? null
          : SUMMARY_MODE[col.key] === "max"
            ? Math.max(...vals)
            : vals.reduce((a, b) => a + b, 0);
        const mean = vals.length ? vals.reduce((a, b) => a + b, 0) / vals.length : null;
        row.push(
          { text: cell(totalOrMax, col.digits), alignment: "right" },
          { text: cell(mean, col.digits), alignment: "right" }
        );
      }
      body.push(row);
    }
    content.push({
      table: {
        headerRows: 2,
        widths: ["*", ...report.teams.flatMap(() => ["auto", "auto"])],
        body,
      },
      layout: tableLayout,
      margin: [0, 4, 0, 12],
    });
  }

  // Top lists per team: distance on the left, vmax on the right, the teams underneath each other.
  if (report.sections.topLists && columns.length) {
    const topCols = columns.filter((c) => c.key === "distance" || c.key === "velocity_max");
    if (topCols.length) {
      content.push(sectionHeading(tr("sections.top_lists", { n: TOP_N })));
      const topTable = (team, col) => {
        const ranked = team.players
          .filter((p) => p[col.key] != null)
          .sort((a, b) => b[col.key] - a[col.key])
          .slice(0, TOP_N);
        return {
          table: {
            headerRows: 1,
            widths: [14, "*", "auto"],
            body: [
              [
                { text: "#", style: "th" },
                { text: tr("player.player"), style: "th" },
                { text: columnLabel(col.key), style: "th", alignment: "right" },
              ],
              ...ranked.map((p, i) => [
                String(i + 1),
                p.name ? `${p.number}  ${p.name}` : String(p.number),
                { text: cell(p[col.key], col.digits), alignment: "right" },
              ]),
            ],
          },
          layout: tableLayout,
          margin: [0, 0, 0, 4],
        };
      };
      content.push({
        columns: topCols.map((col) => ({
          width: "*",
          stack: report.teams.flatMap((team, i) => [
            teamHeading(team, 9.5, [0, i === 0 ? 0 : 8, 0, 4]),
            topTable(team, col),
          ]),
        })),
        columnGap: 16,
        margin: [0, 0, 0, 12],
      });
    }
  }

  // Player table per team, sorted by distance (or the first KPI there is).
  if (report.sections.playerTables && columns.length) {
    content.push(sectionHeading(tr("sections.player_tables"), true));
    const sortKey = columns[0].key;
    for (const team of report.teams) {
      content.push(teamHeading(team, 11));
      const players = [...team.players].sort((a, b) => (b[sortKey] ?? -1) - (a[sortKey] ?? -1));
      content.push({
        table: {
          headerRows: 1,
          widths: ["auto", "*", ...columns.map(() => "auto")],
          body: [
            [
              { text: tr("player.number"), style: "th" },
              { text: tr("player.name"), style: "th" },
              ...columns.map((c) => ({ text: columnLabel(c.key), style: "th", alignment: "right" })),
            ],
            ...players.map((p) => [
              String(p.number),
              p.name || "",
              ...columns.map((c) => ({ text: cell(p[c.key], c.digits), alignment: "right" })),
            ]),
          ],
        },
        layout: tableLayout,
        fontSize: 8.5,
        margin: [0, 0, 0, 8],
      });
    }
  }

  // Pitch images: every view a block of its own (never split over pages), the first one starting a
  // new page; with two teams all three share it.
  const pitchSection = (title, imageKey, caption) => {
    const teams = report.teams.filter((team) => team[imageKey]);
    if (!teams.length) return null;
    const stack = [sectionHeading(title)];
    for (let i = 0; i < teams.length; i += 2) {
      stack.push({
        columns: teams.slice(i, i + 2).map((team) => ({
          width: PITCH_WIDTH,
          stack: [
            teamHeading(team, 9.5, [0, 0, 0, 3]),
            { image: team[imageKey], width: PITCH_WIDTH },
          ],
        })),
        columnGap: PITCH_GAP,
        margin: [0, 0, 0, 4],
      });
    }
    if (caption) stack.push({ text: caption, style: "caption", margin: [0, 0, 0, 2] });
    return { stack, unbreakable: true };
  };
  const pitchSections = [
    report.sections.averagePositions &&
      pitchSection(tr("sections.average_positions"), "averagePositions", tr("average_hint")),
    report.sections.heatmaps && pitchSection(tr("sections.heatmaps"), "heatmap"),
    report.sections.movement && pitchSection(tr("sections.movement"), "movement"),
  ].filter(Boolean);
  if (pitchSections.length) pitchSections[0].pageBreak = "before";
  content.push(...pitchSections);

  return {
    pageSize: "A4",
    pageMargins: [PAGE_MARGIN_X, PAGE_MARGIN_TOP, PAGE_MARGIN_X, 40],
    info: {
      title: `${tr("title")} – ${report.videoName || ""}`,
      creator: "SportVid",
      producer: "SportVid",
    },
    content,
    // Every page: a thin accent band along the top edge and the logo top right.
    header: (currentPage, pageCount, pageSize) => ({
      stack: [
        { canvas: [{ type: "rect", x: 0, y: 0, w: pageSize.width, h: 4, color: ACCENT }] },
        // Page 1 carries the brand in its title block instead (see there).
        ...(currentPage === 1
          ? []
          : [
              {
                text: [
                  { text: "Sport", bold: true },
                  { text: "Vid", color: ACCENT_LIGHT },
                ],
                fontSize: WORDMARK_SIZE,
                color: ACCENT,
                characterSpacing: 0.3,
                absolutePosition: { x: PAGE_MARGIN_X, y: WORDMARK_TOP },
              },
            ]),
        {
          image: logo,
          width: LOGO_WIDTH,
          absolutePosition: { x: pageSize.width - PAGE_MARGIN_X - LOGO_WIDTH, y: LOGO_TOP },
        },
      ],
    }),
    // Page number only, small and centred.
    footer: (currentPage, pageCount) => ({
      text: `${currentPage} / ${pageCount}`,
      alignment: "center",
      fontSize: 7.5,
      color: MUTED,
      margin: [0, 14, 0, 0],
    }),
    styles: {
      overline: { fontSize: 10.5, bold: true, color: ACCENT, characterSpacing: 1.5 },
      title: { fontSize: 22, bold: true, color: "#111827", margin: [0, 3, 0, 0] },
      date: { fontSize: 9.5, color: MUTED, margin: [0, 3, 0, 0] },
      meta: { fontSize: 8.5, color: "#374151", margin: [0, 10, 0, 4] },
      h1: { fontSize: 13, bold: true, color: ACCENT, margin: [0, 0, 0, 4] },
      th: { bold: true, fontSize: 8, color: ACCENT },
      caption: { fontSize: 7.5, color: MUTED, italics: true, margin: [0, 4, 0, 0] },
    },
    defaultStyle: { fontSize: 9, color: "#1F2937" },
  };
}

export async function downloadReport(report, t, fmt, fileName) {
  const [pdfMake, logo] = await Promise.all([loadPdfMake(), imageToDataUrl(logoUrl, 400)]);
  const definition = buildReportDefinition(report, t, fmt, logo);
  await pdfMake.createPdf(definition).download(fileName);
}
