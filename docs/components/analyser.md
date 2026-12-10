# Analyser (`analyser/`)

The gRPC server between the backend and Ray Serve: it runs plugin calls, caches their results and reports status and progress. Code: `analyser/src/analyser/server.py`.

## Cancellation

`abort_plugin` sets the run's `cancel_event` and, for a job still queued, cancels its future (status `ERROR`). For a running job it sets the job's cancel flag in Valkey (`utils.progress_channel.request_cancel`, key `analyser:cancel:<job_id>`, 24 h TTL):

1. the Ray deployment stops the plugin at its next progress report and answers `cancelled` (HTTP 409; see [inference/serving.md](inference/serving.md#cancellation));
2. the worker's blocked HTTP call returns, `read_plugin_response` raises `PluginJobError("cancelled")`, and the worker thread is free again;
3. the job's status is `ERROR` with `error_type` `cancelled`; the backend, whose polling loop already ended on its own cancel, does not read it.

`abort_plugin` also closes the job's HTTP session, but that does not interrupt the call in flight: `requests` only closes idle pooled connections (checked 2026-12-03). Without Valkey the flag is not set; the plugin then runs to its end and the worker stays busy until it does (logged as a warning).

`cancel_events` / `sessions` and the worker's `process_args` hold the *same* objects (no deepcopy), so `abort_plugin` reaches what the worker thread sees.

## Open TODOs

- `AnalyserCacheWrapper._cache_key`: the result-cache key ignores the plugin config (`config={}` where the plugin's config belongs). Include it, or document that config changes need a `version` bump.
- `run_plugin`: clean up the `cancel_events` and `sessions` dicts periodically; they grow without bound in a long-running analyser.
- `client.py` › `download_data`: on a result-cache hit the output ID is unchanged, yet the full result is streamed again and discarded by `DataManager.load_data_from_stream`. Check `DataManager.exists(data_id)` first and load the local copy.
