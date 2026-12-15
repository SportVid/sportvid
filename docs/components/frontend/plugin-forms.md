# Plugin forms (`frontend/src/composables/usePluginParams.js`, dialogs)

How the plugin dialogs build, show and submit parameters. Code: `frontend/src/composables/usePluginParams.js`, `components/app/app-bar/ModalPluginRun.vue`, `ModalPlugin.vue`, `components/position-data/ModalPositionDataCreate.vue`, `components/video/`.

## Submission flags

- `hidden` means "not applicable to the current selection" (e.g. `kpi_computation`'s format-dependent `tracking_data_id` / `object_tracker_run_id` / `calibration_id`, or `object_tracker`'s detector-dependent params). Such entries are dropped from the submission instead of being sent with a stale or empty value, so the backend falls back to its own defaults and conditional logic. `ModalPluginRun`'s required-value check skips them for the same reason.
- `group` (e.g. `object_tracker`'s `detector_params` / `tracker_params`) bundles parameters into one nested object under that name.
- `required`: the parameter must have a value before the run can start. The calibration asset is that case: a calibration run without one fails in the backend, while every other field has a usable default.
- `validate(value)`: the run can't start while it returns false (`ModalPluginRun`), for values that can't be judged by being empty. `pitchFilterParams`' play area uses it (whole pitch, or at least 3 points spanning an area).
- `expand(value)`: the field stands for other serializer parameters; `submitPlugin` replaces it by what this returns (a list of `{name, value}`, possibly empty). The pitch filter's `play_area` field (`PlayAreaEditor.vue`, `plugins/play_area.js`) becomes `pitch_limiter` + `pitch_limiter_space`, or nothing for the whole pitch.

## Registry and batch dialog

`PLUGINS` (`usePluginParams.js`) has one entry per backend plugin type: its texts (`modal.plugin.<texts>.*`), form factory, icon and the `batch` flag. Everything that names or offers plugins reads it: the run names in the app bar and the status list (`pluginNameKey`), the status list's restart (`PLUGIN_FORMS`, the entries with a form and without `restart: false`), and the gallery's batch dialog (`BATCH_PLUGINS`).

The batch dialog (`ModalPlugin.vue`) lists the `batch` plugins the backend can run (`plugin/available`) and opens `ModalPluginRun.vue` with `videoIds`, which submits one run per video. Only forms that select nothing of one particular video are `batch`: `object_tracker` and the timeline plugins `aggregate_scalar` / `invert_scalar`. Their timeline selects offer the timelines all selected videos have by name (`{ timeline_ids, video_ids }`), and `submitPlugin` narrows that to each video's own ID; for the same reason they can't be pre-filled from a run and have `restart: false`. Forms with a tracker run, calibration asset or position data select read the video open in the analysis view and are started from its cards.

## Experience modes

`simpleHidden` hides parameters in "simple" mode and shows them in "complex" mode; their values (the defaults) are untouched either way. It is separate from `hidden` because `hidden` also drops a parameter from the submission, which is only safe for inapplicable fields. These fields are still required by the backend, just defaulted, so they must keep being submitted. Used by `objectTrackerParams`, `teamClusteringParams` and `osnetReidParams`; `kpi_computation` and `calibrationParams` are minimal enough without it. The mode is `User.experience_mode` (default "complex" for accounts that predate it).

## object_tracker

`object_tracker` replaced `bytetrack` as the generic detector + tracker plugin. It adds a `tracking_target` (player vs. ball), which restricts the available detectors and, for ball runs, drops the tracker and `tracker_params` entirely, so player and ball always run as two separate `object_tracker` runs (backend results `bboxes` vs. `bboxes_ball`). A player run can also track the ball with a second detector (`ball_detector`: none or `yolox_sn_ball`, `ballDetectorField`), hidden for ball runs. The batch dialog uses the same form (`objectTrackerParams`).

The presets (backend `serializers/object_tracker.py`): the YOLOX person detectors and the COCO models are generic; the `*_sn_*` models are SoccerNet fine-tunes with one class each (player or ball, the ball ones partly tiled with SAHI), so each is offered only for its own `tracking_target`.

`watchObjectTrackerSelection` keeps the fields consistent with `tracking_target` + detector:

- restricts the detector choices to the target's (falling back to a valid one);
- shows only the selected detector's `detector_params`, with its defaults;
- hides the tracker and all `tracker_params` fields for ball runs. Because `hidden` drops the field from the submission, a missing `tracker` is the signal the backend uses to tell ball runs from player runs (`tasks/object_tracker.py`: `"bboxes" if parameters.get("tracker") else "bboxes_ball"`), so this must follow `tracking_target` alone, never the experience mode.

`composables/useObjectTrackerPlayerRuns.js` lists the finished player-tracking runs (`object_tracker` or legacy `bytetrack`, excluding ball-only runs with result `bboxes_ball`) for `Parameters.vue`'s `select_object_tracker_run` field and `ModalPositionDataCreate.vue`'s "reuse an existing run" picker. It uses the same check as `usePositionDataStatus.js`'s `isBallTrackerRun`; the two are kept in sync by hand.

## Calibration

There is no method picker between the two calibration plugins: which one runs follows from whether a lens profile is picked for the video. With one, the clicked points are undistorted with it (`calibration_static_dlt`); without one, the lens is solved from the video (`calibration_lens_solve`). Everything the solver needs (a static camera, enough landmarks, a pitch model for the sport) is the backend's business: it falls back to the plain DLT on the raw landmarks when it can't solve a lens and flags the calibration with a `lens_notice` ([backend/calibration.md](../backend/calibration.md#lens-solve)), so the choice isn't second-guessed here.

`composables/useCalibrationCreateFlow.js`: the shared "create calibration" wiring for any host of `Parameters.vue`'s `select_calibration` field (`calibration_static_dlt`, `ModalPositionDataCreate.vue`'s calibration section). It opens `ModalCalibrationAssetCreate` and, once a new asset comes out of it, closes the host dialog and opens the calibration editor (`calibrationAssetStore.calibrationMode`).

### Lens profile picker

`components/video/LensProfileSelect.vue` reports the picked `{ lensProfileId, lensCrop }` through a write-only v-model and never reads it back: the selection is the component's own state, so a host that replaces its copy (or a video entry arriving again over the live event stream) can't overwrite the user's pick. The host persists the reported selection when its own action runs (saving the video's settings, starting the calibration; `applyLensProfileSelection` in `usePluginParams.js`). `ModalVideoLensProfile.vue` likewise doesn't re-sync from the video entry, which every gallery refresh replaces while a plugin run is going; that used to throw the user's pick away and make saving appear to do nothing.

## Position data from a video

`components/position-data/ModalPositionDataCreate.vue`:

- The flow exposes no per-plugin parameters: every run is submitted with the defaults each plugin's own (complex-mode) dialog starts with. The parameter sets are destructured so `<script setup>`'s template compiler auto-unwraps them; a nested `dlt.parameters` access stays a Ref, which crashed `Parameters.vue` ("$props.parameters.filter is not a function").
- The `paramsFactory` functions call `useI18n()`, which only works while `setup()` runs. Calling them lazily from a click handler crashed ("Must be called at the top of a `setup` function"), so every run is built once at setup and only *submitted* on click.
- Team Assignment / Re-ID need a finished player-tracking run as input. The backend's `run_plugin` task reschedules them until their `object_tracker_id` run is `DONE` ([backend/plugin-runs.md](../backend/plugin-runs.md#dependencies-between-runs)), so they are submitted right alongside a freshly started Object Tracker run.

## Open TODOs

- `ModalTimelineVisualization.vue`: visualization options for timeline types other than `SCALAR` (only line and colour charts exist).
