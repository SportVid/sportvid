# Plugin in the frontend

Use it when a plugin needs a form, a dialog or texts in the Vue app, or before any other frontend change.

## Rules

- **Frontend changes are restricted (since 2026-11-17).** Only trivial edits: deleting an entry, a string, a one-line fix. Everything else that backend or inference work needs in the frontend goes into [docs/todos/FRONTEND.md](../todos/FRONTEND.md) as future work. Agree on exceptions with the maintainers.
- **T19:** HTTP only through the Pinia stores and the shared axios instance (`src/plugins/axios.js`), never from components.
- **Every text in both** `src/locales/en.json` and `de.json`, under `modal.plugin.<name>.*` for plugins.
- **One registry:** every plugin the user sees is one entry in `PLUGINS` (`src/composables/usePluginParams.js`): its texts, its form factory, its icon, and whether the batch dialog offers it. The status list, the app bar, the restart button and the batch dialog (`ModalPlugin.vue`, a plain list that opens `ModalPluginRun.vue` for several videos) all read it; there is no other plugin list or name map in the frontend.
- Defaults in the form match the serializer's defaults.

## Steps

1. **Form factory** in `src/composables/usePluginParams.js`:
   ```js
   export function scalarMovingAverageParams() {
     const { t } = useI18n();
     const parameters = ref([
       { field: "select_scalar_timeline", name: "scalar_timeline_id", text: t("modal.plugin.scalar_moving_average.input") },
       { field: "text_field", name: "timeline", value: t("modal.plugin.scalar_moving_average.timeline_name"),
         text: t("modal.plugin.scalar_moving_average.timeline") },
       { field: "slider", name: "window", min: 1, max: 101, step: 2, value: 5,
         text: t("modal.plugin.scalar_moving_average.window") },
     ]);
     return { parameters, optionalParameters: ref([]) };
   }
   ```
   Field types are rendered by `components/app/app-bar/Parameters.vue` (`slider`, `checkbox`, `text_field`, `select_options`, `select_timeline`, `select_scalar_timeline(s)`, `select_tracking_data`, `select_object_tracker_run`, `select_calibration`, `select_lens_profile`, …). Flags: `hidden: true` leaves the value out of the submission, `simpleHidden` hides it only in "simple" mode, `group: "<name>"` nests values into one dict.
2. **Register it** in `PLUGINS` (same file): `{ texts: "<name>", factory: <name>Params, icon: "mdi-…" }`. Add `batch: true` only if the form picks nothing of one particular video (no tracker run, calibration asset or position data select): those selects read the video open in the analysis view, which the gallery's batch dialog doesn't have. Plugins without a form (started by an upload) get only `texts`, so their runs still have a name.
3. **Mount the dialog** where the feature belongs:
   ```vue
   <ModalPluginRun v-if="show" v-model="show" plugin="scalar_moving_average"
     :name="$t('modal.plugin.scalar_moving_average.plugin_name')"
     :description="$t('modal.plugin.scalar_moving_average.plugin_description')"
     :paramsFactory="scalarMovingAverageParams" :videoId="playerStore.videoId" />
   ```
   Position-data plugins are mounted in `components/position-data/PositionDataMenu.vue`; there is no generic single-video menu for timeline plugins yet.
4. **Texts** `modal.plugin.<name>.{plugin_name, plugin_description, …}` in both locale files.
5. **Results:** when the run reaches `DONE`, the stores refetch results and timelines, so a plugin that creates a scalar `Timeline` appears without more work. Other result types (boxes, positions, KPIs) need their own store and component, which is beyond a trivial edit; record it in FRONTEND.md.
6. Check with `npm run serve` and `npm run build` (no frontend tests or linter exist).

## Done when

The bundle builds, the dialog submits the parameters the serializer expects, and both locale files have every new key.

## Related

[plugin-backend-task.md](plugin-backend-task.md), [api-endpoint.md](api-endpoint.md).
