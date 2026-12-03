# Ray Serve plugin runtime (`inference_ray/main.py`, `plugin.py`)

How a plugin call runs inside Ray Serve and how progress and cancellation reach it. Code: `inference_ray/src/inference_ray/`.

## Cancellation

`main.py`: the Ray deployment runs the blocking plugin call in the default executor. A running plugin is stopped cooperatively, at its progress reports:

- `Deployment.__call__` adds a `CancelCheck` (`plugin.py`) in front of the plugin's callbacks. Every `self.update_callbacks(callbacks, progress=…)` runs it; once the job is cancelled it raises `PluginCancelled`, and the deployment answers `{"error": {"type": "cancelled"}}` with HTTP 409.
- Cancelled means: the analyser set the job's Valkey cancel flag (`abort_plugin`, see [analyser.md](../analyser.md#cancellation)), or Ray Serve cancelled the request (the client disconnected; the `CancelledError` handler sets the check's event, because cancelling the request does not stop the executor thread). Valkey is asked at most once a second.
- A job cancelled while its request waited in Ray Serve's queue is answered `cancelled` before the plugin starts.
- `PluginCancelled` is a `BaseException`, so `except Exception` in plugin code does not swallow it; `with` blocks and `finally` still run. Outputs a plugin had opened are closed as on any other failure, so a cancelled run can leave a partial data package in `/data`; it is never put into the result cache.
- Limits: a plugin stops only at a progress report. The frame loops of `object_tracker`, `osnet_reid`, `team_clustering` and `camera_motion_classification` report at least once a second; the phases after a loop (e.g. the tracker's post-processing) and plugins that report only at the end run on until they return.

`plugin.py`, the HTTP call to Ray uses an injected `session` (a `requests.Session`) when given; the analyser passes one per job. Callers that don't need it (e.g. the CLI client) fall back to the plain `requests` module, which behaves the same for a single call.

## Progress

`plugin.py`, `ValkeyProgressCallback`: publishes plugin progress to the shared valkey channel keyed by `job_id`, so the analyser's `GetPluginStatus` can report it back to the backend (`utils.progress_channel`). Throttled on the value delta so a per-frame callback on a long video doesn't hammer valkey; 1.0 is always flushed.

## Open TODOs

- `plugin.py` › `AnalyserPluginManager.plugin_status`: it polls Ray's application API and may not belong in `AnalyserPluginManager`. Decide where it lives and give the request a timeout.
