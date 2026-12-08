# Frontend TODOs

Vue 3 app (`frontend/`). Paths below are relative to the repo root. See [README.md](README.md) for the conventions.

Rule since 2026-11-17: the frontend is changed only for trivial edits (deleting an entry, a string, a one-line fix). Everything else that backend or inference work would need in the frontend is collected here as future work.

## Plugin forms

- [ ] **One definition per plugin form, catalogue from the backend (T11, T19, ADR 0003).** `ModalPlugin.vue` still hard-codes a catalogue (10 plugins since the plugin cleanup); since `322c6acb` it shows only those that `plugin/available` reports as runnable. `usePluginParams.js` calls `ModalPlugin.vue` "retired", but `AppBar.vue` still mounts it for batch runs. Move the remaining forms into `usePluginParams.js` and build the batch dialog on `ModalPluginRun.vue`, listing plugins from `plugin/available`. Both files are still edited for one change (e.g. `5971dc15`, and `9bb11357` for the `half` default). (audit V11, B6 · [AppBar.vue:160](../../frontend/src/components/app/app-bar/AppBar.vue#L160), [ModalPlugin.vue:182](../../frontend/src/components/app/app-bar/ModalPlugin.vue#L182))
- [ ] `team_clustering` form: the colour defaults (`use_green_mask` … `use_central_band`, `min_pixels`, `min_crop_w/_h`) differ from the serializer's; they only matter with `embedding_only: false`. (code · [usePluginParams.js](../../frontend/src/composables/usePluginParams.js))
- [ ] Add a dedicated view for all calibration plugins. (code · `ModalPlugin.vue` → [frontend/plugin-forms.md](../components/frontend/plugin-forms.md))

## Plugin runs

Nothing open.

## Calibration

Done so far: lens profile picker (`LensProfileSelect.vue`, `ModalVideoLensProfile.vue`, `stores/lens_profile.js`) with aspect warnings, lens self-calibration (`calibration_lens_solve`, chosen by `calibrationParams()` when the video has no profile), the pitch-lines toggle (`showPitchOverlay`), and `failure_reason` texts in `ModalStatus.vue` (en/de). Open:

- [ ] **Calibration details.** Each calibration row shows only its lens, the reprojection error and the `lens_notice` ([CalibrationList.vue:104](../../frontend/src/components/calibration-asset/CalibrationList.vue#L104)). Show the camera pose (position, height, tilt, FOV; `camera_pose` is already in every calibration of `calibration_assets/list`). For lens-solve runs, also show the solver stats (markings used and dropped, line RMS, pose RMSE, horizontal FOV). These are in `lens_intrinsics.solver`, which the asset returns only for its active calibration, so `Calibration.to_dict` has to return them as well ([models.py:952](../../backend/src/backend/backend/models.py#L933)). Label the reprojection error as measured on the clicked points, so it is optimistic. Link to the pitch overlay from there.
- [ ] **Show the camera motion.** `Video.camera_motion` (`static`/`pan`/`zoom`/`pan_zoom`/`unknown`) is set after every upload by `camera_motion_classification` and is in `video/list`, but the UI never shows it. Show it as a chip next to the calibration choice, with keys under `modal.plugin.camera_motion.*` in `en.json` and `de.json`. The lens solver accepts only `static` and otherwise falls back to a fit without lens correction (`lens_notice`). The chip should say so before the run, not only after it.
- [ ] **Offer a re-run after the lens profile changes.** `video/lens_profile/set` leaves existing calibrations as they are (they keep their `lens_intrinsics`). After saving a new profile, offer to re-run the calibration of the video's assets. ([ModalVideoLensProfile.vue:85](../../frontend/src/components/video/ModalVideoLensProfile.vue#L81))
- [ ] **Point placement hints.** Tell the user to place at least 6 points that are not on one line and spread over the image, and that more points make the calibration more accurate. Today only the lens solver's plugin description says this; the DLT description and the point editor don't (en/de).
- [ ] **Line annotation.** Let the user trace visible pitch lines (touchlines, halfway line, box lines) as polylines, with a hint which lines suit best. Uses: guidance for the lens solver, which today finds the markings around the clicked landmarks itself, and a starting point for automatic correspondence detection. Needs backend support.
- [ ] **Camera prior card.** A separate card that narrows the calibration search before the run. It has the stand segments around a top-down pitch (camera position within one segment), a view cone for pan, tilt and horizontal FOV, the visible ground footprint, a Tight/Medium/Loose tolerance, and the resulting search-space bounds. It also offers a static mode or a per-keyframe mode for auto-follow exports, and resolves the pitch symmetry from the camera side. A design prototype exists outside the repo. Needs a solver that takes a prior; `calibration_lens_solve` takes none today.

## Video player

- [ ] When a browser can neither use hls.js (`Hls.isSupported()` false) nor play HLS natively, `VideoPlayer.vue` silently sets no source, and pressing play fails with "The element has no supported sources". Show a message instead ("this browser can't play H.264/HLS"). Seen in VS Code's built-in browser, whose Electron build has no H.264/AAC codecs; Firefox and Chrome are fine. ([VideoPlayer.vue:1359](../../frontend/src/components/analysis-view/cards/VideoPlayer.vue#L1287))

## Timelines

- [ ] Offer visualization options for timeline types other than `SCALAR`. Only line and color charts exist today. (code · `ModalTimelineVisualization.vue` → [frontend/plugin-forms.md](../components/frontend/plugin-forms.md))
- [ ] Unspecified follow-up after annotating segments. The empty `// TODO` sits after `annotateSegments` and before the dialog closes, which suggests a refresh or user feedback. Clarify it or remove it. (code · `ModalTimelineSegmentAnnotate.vue` → [frontend/plugin-forms.md](../components/frontend/plugin-forms.md))

## App setup and config

- [ ] **Move the stores to real API status codes (T13, ADR 0005).** Since 2026-10-30 the backend answers errors with real status codes. Errors that used to be HTTP 200 carry `X-Legacy-Error-Status`, and the interceptor in `plugins/axios.js` resolves them so stores keep reading `res.data.status`. Migrate store by store to handling rejections (`error.response.data.type`), then remove the interceptor and the header (`backend/utils/api.py` `LEGACY_ERROR_HEADER`). Stores that already relied on 4xx/5xx (upload, `plugin/run/new`, `user/get`) are unchanged. (audit V5)

## Routing

- [ ] Re-test: opening `/admin` directly (reload, bookmark) redirected admins to the video list, because the first navigation ran before `bootstrap()` had loaded the user. The guard now fetches the user itself when `loggedIn` is set but `role` is not; whether `loggedIn` is already set at that point needs a check in the browser. ([router/index.js:52](../../frontend/src/router/index.js#L52))

- [ ] Texts (en/de) for the `analyser_*` failure reasons from `1b038fa1` (`analyser_plugin_failed`, `analyser_input_not_found`, `analyser_plugin_not_deployed`, `analyser_inference_unreachable`, `analyser_inference_timeout`, `analyser_invalid_response`, `analyser_job_lost`, `analyser_missing_output`). Until they exist, the frontend shows the backend's English message. Left out of PR #50, added 2026-12-03.

## Translations

- [ ] `de.json` lacks about 250 keys that `en.json` has (e.g. `modal.admin.*`, `modal.bounding_box.*`, `guidelines.*`, `calibration_asset.marker.*`), and `en.json` lacks some that `de.json` has (e.g. `data.options.*`, `analysis_view.sports.*`). They fall back to English since `8b856055`; translate them. Counted 2026-11-13.
- [ ] Other dialogs still show raw error codes: only `ModalError.vue` translates (`modal.error.messages.<code>`), and only the video upload uses it. Tracking data upload (`quota_exceeded`, `file_too_large`, the new `validation_error`) and plugin uploads report errors their own way. Found 2026-11-13.

## Result data

- [ ] Check in the browser that result data arrives where it is drawn, now that listings without `add_results` really come without data (BACKEND.md): scalar timelines ([timeline.js](../../frontend/src/stores/timeline.js) loads the data per run before the timelines reach the store), and results of a run that finishes while the view is open (`loadResultsForRun`). The bundle builds; this was not clicked through. Added 2026-11-13.
- [ ] `ModalTimelineExport.vue` and `Timeline.vue` read `result.data` straight from the store. They are covered by the timeline store's load, but would break for a timeline whose result is fetched some other way; move them to `forPluginRunWithData`.

## Cleanup

- [ ] Remove the orphan components `timeline/ModalAnnotation.vue` and `calibration-asset/ModalReferenceObjectDelete.vue`. Nothing imports them. (audit D4)
- [ ] Build the bundle with `npm ci` instead of `npm install` so it follows `package-lock.json` (T6). (audit V8)

## Done (delete after the next release note)

`f143b373` (PR #51) is on `develop` since 2026-12-03 (`e6532fbb`), not deployed. `75fc36ec` (merged into `develop` on 2026-11-19) and `8b856055` are deployed on dev (`deploy-dev` @ `121bb325`, 2026-11-19), not on prod. All other hashes are deployed on both servers with `0635f1f1` (2026-11-06).

- [x] Status list (`ModalStatus.vue`) per run: restart, delete, details; branch `feature/advanced-pitch-filter`, not yet committed. Exception to the trivial-edits rule, agreed with the maintainer. Restart opens the plugin's own form (`PLUGIN_FORMS`, `applySubmittedParameters` in `usePluginParams.js`) filled from the run's `request_parameters` (now in `PluginRun.to_dict`) and replaces the run: the old one is deleted once the new one is queued. This covers the former "Restart button for UNKNOWN runs" item without a `plugin/run/restart` endpoint; uploads (`posdata_convert`) and batch-dialog plugins can't be restarted there. Every row unfolds to its failure reason or notices and, below them, its method and its validated parameters (IDs resolved to names; first three rows, the rest on "show all"); UNKNOWN runs show `failure.interrupted` and why they were not re-queued (`failure.not_requeued.*`). Texts for the `analyser_*` failure types and `analyser_missing_output` added (en/de). The bulk delete panel is admin-only now; the running-runs badge in the app bar is `info` instead of the red `accent`, and no longer counts UNKNOWN runs. Fixed: the delete snackbar flags were reset on the wrong store (`AnalysisView.vue`), so only the first delete was announced. Not built or clicked through.
- [x] `pitch_filter` in the UI; branch `feature/advanced-pitch-filter`, not yet committed. Play area editor (`PlayAreaEditor.vue`, `plugins/play_area.js`: top-view presets, points on the pitch or the video frame, hull previewed in both through `calibration_assets/project`), a "Pitch Filter" button with its form in `PositionDataMenu.vue`, a step of the simple flow before Team Assignment / Re-ID, an optional layer in `ModalPositionDataSelect.vue` (`mergePitchFilter`), filter runs as input of Team Assignment / Re-ID. Backend: runs with a `calibration_id` wait for an unfinished calibration run over it. Not built or clicked through.
- [x] TIB-AV-A leftovers removed from the frontend, following the backend cleanup (`75fc36ec`, `6d0ecf7d`); branch `feature/advanced-pitch-filter`, not yet committed. Deleted: `components/tibava/` (cluster, shot, transcript and wordcloud views, the `cluster_to_scalar` button), the unused person/constellation graphs and `VideoVisualization.vue`/`VisualizationMenu.vue`/`VisualizationGraph.vue`, `stores/shot.js` and `stores/cluster_timeline_item.js` with their loads in `video.js`, `plugin_run.js` and `AnalysisView.vue`, the empty post-upload analyser list, the `image_input`/`csv_input` fields, the thumbnail entry of the batch dialog, the TIB-AV-A demo video on the welcome page, and the translation keys of the removed plugins and groups. Kept for `feature/transcript-wordcloud`, which builds on them: `transcriptSegments`, `nonTranscripts`, the `modal.plugin.whisper` keys, and the npm packages `d3-cloud`/`stopword` (`vis`/`vis-network` are unused and can go). `bytetrack` is no longer read as a plugin type (old standalone bytetrack runs no longer show up as tracking source); ByteTrack stays as a tracker of `object_tracker`, and the tutorial ids/texts say Object Tracker. Not built or clicked through.
- [x] `object_tracker` player runs can add `yolox_sn_ball` as ball detector (`ballDetectorField`, both dialogs; default none; the low-fps hint also shows for it). Exception to the trivial-edits rule, agreed with the maintainer (branch `feature/ui-ball-detector`).
- [x] The commented-out bootstrap block in `main.js`, with its stale-auth TODO, is deleted (`f143b373`, PR #51).
- [x] The batch dialog (`ModalPlugin.vue`) lists only plugins the backend has: the entries of the removed plugins, of ten plugins that never had a backend task, and of `bytetrack` are gone (the audio, face, colour and identification groups with them), as is the disabled shot-detection option in `ModalVideoUpload.vue`. The `n_fft` slider item went with the audio entry. Deletions only; the bundle builds (`75fc36ec`).
- [x] German `admin_panel` section, English as the fallback locale (`fallbackLocale` default `en`), translated upload errors in `ModalError.vue` (`quota_exceeded`, `file_too_large`, `wrong_file_extension`), and a video upload that fails without a response opens the error dialog (`8b856055`).

- [x] 🔴 B6 the batch-plugin dialog offers only plugins whose Ray plugins are running (`plugin/available`), and `plugin/run/new` rejects the rest (`322c6acb`).
- [x] B5 `app.config.js` uses the same-origin `/api` and `/thumbnails` on every branch; `npm run serve` proxies them (`d8cafef8`, `8bfcb555`).
- [x] B7 axios sends the CSRF token (`withXSRFToken: true`) (`e7834d1f`).
- [x] Detector checkpoints: no change needed. The frontend sends no detector checkpoint, and the backend accepts only each detector's preset (`c98278c1`, ADR 0004).
- [x] The upload dialog accepts the same video formats as the backend (`VIDEO_EXTENSIONS` in `ModalVideoUpload.vue`, file picker `accept`, en/de texts), not only `.mp4` (branch `fix/video-upload-formats`).
