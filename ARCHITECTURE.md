# SportVid architecture

SportVid lets users upload sports videos and run analysis plugins on them (object tracking,
pitch calibration, position data and so on). This document explains how the platform is
built and which rules it is meant to follow.

It has two parts:
- **Section A — How it works today.** A description of the code on `develop`. If this
  section and the code disagree, the code is right and this section must be fixed.
- **Section B — Target rules.** The rules the code should follow (T1–T19). The reasoning
  behind them is recorded as ADRs in `docs/adr/`; a rule changes only through a new ADR.
  The `/platform-align` audit checks the code against these rules.

Paths are relative to the repo root. `backend/.../` is short for `backend/src/backend/`.

---

## Section A — How it works today

### A.1 The big picture

The platform is a web app with a separate machine-learning stack behind it:

```
browser ──► nginx ──► Django API ──► Postgres
                          │
                          ▼
                   Celery workers ──gRPC──► Analyser ──HTTP──► Ray Serve (ML models)
                          ▲                                        │
                          └──────── results via shared files ◄─────┘
```

- The **frontend** is a Vue single-page app. It talks only to the Django **backend API**.
- Anything slow (video conversion, running a plugin) is handed to **Celery workers**, so
  API requests stay fast.
- For ML work, a worker calls the **analyser**, a gRPC service that caches results and
  forwards each job to **Ray Serve**, where the actual models run on the GPU.
- **Valkey** (a Redis fork) carries the messages between these parts: Celery's queue,
  progress reports, cancel signals and live updates to the browser.

The components in detail:

| Component            | What it is                                                                                                                                         | Where it starts                                                                                                                                  | Talks to                                                                                                                         |
| -------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------ | -------------------------------------------------------------------------------------------------------------------------------- |
| Frontend             | Vue 3, Vuetify 3, Pinia; served by nginx                                                                                                           | `frontend/src/main.js`, `frontend/Dockerfile`                                                                                                    | The backend, only through the same-origin `/api` path (`frontend/app.config.js`, `frontend/src/plugins/axios.js`). Video files are fetched from `/media` and `/thumbnails`, served directly by nginx. |
| Backend API          | Django 5 on gunicorn (`gthread`). Views are plain `django.views.View` classes wrapped by `ApiView` (`backend/.../backend/utils/api.py`). DRF is used only to validate plugin parameters. | `backend/.../sportvid/urls.py`, `backend/.../backend/urls.py`                                                                                    | Postgres, memcached (Django cache), Valkey (live events), the Celery broker                                                      |
| Workers              | Celery with two queues: `io` (16 threads) and `gpu` (4 threads locally, 8 on the servers). `celery-beat` runs scheduled jobs.                      | `backend/.../sportvid/celery.py`; plugin runs start in `run_plugin` (`backend/.../backend/plugin_manager.py`), video conversion in `convert_video_to_hls` (`backend/.../backend/tasks/convert_video.py`) | The analyser (gRPC); the filesystem under `/predictions` and `/media`                                                            |
| Analyser             | gRPC server with a thread pool                                                                                                                     | `analyser/src/analyser/server.py`; its interface is defined in `packages/interface/src/interface/proto/analyser.proto`                          | Ray Serve over HTTP (port 8010, `analyser/config.yml`); Valkey (result cache in db 1, progress, cancel flags)                    |
| Inference            | Ray Serve, with one application per plugin                                                                                                         | `app_builder` in `inference_ray/src/inference_ray/main.py`; deployments in `inference_ray/deploy{,.cuda,.dev,.prod}.yml`                        | The filesystem under `/data` and `/models`; Valkey (progress, cancel flags)                                                      |
| Shared libraries     | `packages/data` (DataManager and typed plugin data), `packages/utils` (video, cache, plugin base class, progress, model paths), `packages/interface` (generated gRPC code) | —                                                                                                                                                | —                                                                                                                                |
| Data stores          | Postgres 14, Valkey 8.1 (append-only on the servers), memcached 1.6                                                                               | `docker-compose.yml`                                                                                                                             | —                                                                                                                                |
| Proxy (servers only) | nginx with TLS and HTTP basic auth for the whole site                                                                                              | `proxy/nginx.conf`, `docker-compose.proxy.yml`                                                                                                   | The prod and dev backends, the Ray dashboard                                                                                     |

### A.2 How an API request is handled

This is the path of an ordinary request, such as loading a video list or renaming a
timeline.

**1. The browser sends it.** Every API URL has the form `/api/<resource>/<verb>` (the
full list is in `backend/.../backend/urls.py`). Components don't call the API
themselves: each resource has a Pinia store in `frontend/src/stores/*.js` that makes the
call and handles failures, using `errorBody()` from `plugins/axios.js` to read the error.

**2. nginx passes it on.** On the servers, the proxy first asks for the site-wide basic-auth
password (except on `/api/login`), then forwards the request to gunicorn. Gunicorn runs
with `SCRIPT_NAME=/api`, so Django sees the path without the `/api` prefix.

**3. A shared wrapper checks it.** Every view runs inside the same wrapper: `ApiView` for
class-based views, `api_function` for the user views. The wrapper:

- rejects users who aren't logged in with 401. The only public endpoints are login,
  registration, the CSRF-token endpoint and `healthy`;
- parses the JSON body into `request.data`;
- turns any uncaught exception into a 500 response.

Django's CSRF protection (`CsrfViewMiddleware`) is active for all requests.

**4. The view checks access to the objects.** When a request names an object by ID (a
video, a run, a timeline), the view looks it up through `readable()` or `writable()` in
`backend/.../backend/permissions.py`. These functions contain all role rules (ADR 0001).
If the user may not see the object, the answer is 404, exactly as if it didn't exist, so
other users' IDs can't be probed. There is no separate DRF permission layer.

**5. The view does the work.** Views read and write the database through the Django ORM
directly; there is no service layer yet. Business logic is split between the views, the
model methods in `models.py`, `plugin_manager.py` (starting plugin runs),
`plugin_runs.py` (recovery after crashes) and `plugin_run_actions.py` (deleting and
restarting runs).

**6. The response goes back.** Errors look like `{"status": "error", "type": ...}`. The
HTTP status code follows from the error type through the `ERROR_STATUS` table in
`utils/api.py`.

**Live updates.** Changes that happen later, such as plugin progress, reach the browser
without polling: the backend publishes them per user on Valkey (`utils/events.py`), and the
browser listens on the server-sent-events endpoint `/api/events/stream`
(`views/events.py`).

**Logging.** Every log line carries the request ID (`X-Request-ID` header) and, where they
apply, `video_id`, `plugin_run_id`, `job_id` and `task_id`, so one request or run can be
followed across services.

### A.3 How videos are processed

#### Two kinds of plugin

A *plugin* takes input data (a video, earlier results) and produces output data, using
an ML model, an optimization method or plain python code. There are two levels:
- A **backend plugin** is what the user picks in the UI. It is a Celery task class in
  `tasks/<name>.py`.
- A **Ray plugin** is a piece of computation deployed on Ray Serve.

A backend plugin can call several Ray plugins; it lists them in `Task.ray_plugins`. For
example, the backend plugin `calibration_lens_solve` needs the Ray plugins
`calibration_lens_solve` and `calibration_static_dlt`. Some backend plugins, such as
`pitch_filter`, need no Ray plugin and run entirely in the backend.

#### Uploading a video

1. `views/video.py` accepts the upload if the file extension is a common video container
   and the user's quota allows it (`max_video_size`, `max_storage_size`).
2. The file is saved as `MEDIA_ROOT/xx/yy/<id><ext>`, and a `Video` row is created with
   status `PROCESSING`.
3. The task `convert_video_to_hls` is queued on the `gpu` queue. It reads the video with
   `ffprobe` and runs `ffmpeg` (NVENC on the GPU or `libx264`, depending on
   `HLS_ENCODER`) to write HLS streaming files next to the original.
4. A `ConversionWatchdog` kills `ffmpeg` if the conversion exceeds
   `HLS_CONVERSION_TIMEOUT` or stops making progress for `HLS_STALL_TIMEOUT`.

#### Running a plugin

1. **Request** (`views/plugin_run.py`). The request is rejected unless all Ray plugins the
   backend plugin needs are deployed and running (`plugin_catalogue.py`). The parameters
   are validated by `PluginRequestSerializer` plus a DRF serializer for that plugin.
2. **Queueing** (`plugin_manager.py`). A `PluginRun` row is created with status `QUEUED`,
   storing both the raw and the validated parameters, and `run_plugin` is queued in Celery.
3. **Waiting.** The run is `WAITING` while the video is still converting or a run it
   depends on hasn't finished.
4. **Sending the job.** The task (`tasks/<name>.py`) connects to the analyser through
   `TaskAnalyserClient` (gRPC; retried if the analyser is unavailable). It uploads the
   inputs, which are addressed by content hash so each file is sent only once, and calls
   `RunPlugin` with the Ray plugin's name.
5. **Analyser cache.** `AnalyserCacheWrapper` looks for an earlier identical job in Valkey.
   The cache key covers the plugin, its inputs, its parameters, its version and the hashes of
   its model files. On a miss, the analyser sends an HTTP POST to the plugin's Ray route,
   with a timeout.
6. **Computation on Ray.** The Ray deployment calls `AnalyserPlugin.call`, which saves its
   outputs with `DataManager.save` and returns their IDs.
7. **Waiting for the result.** Meanwhile the task polls the analyser for the status, for at
   most `PLUGIN_RUN_TIMEOUT`. When the job is done, the task records the Ray plugin versions
   and model hashes in `PluginRun.provenance`.
8. **Storing the results.** The task downloads the outputs and stores them as
   `PluginRunResult` rows and domain objects such as timelines and segments.

What happens alongside:

- **Progress.** The Ray plugin reports progress through `ValkeyProgressCallback`. The
  backend reads it via the analyser's `GetPluginStatus`, writes it to
  `PluginRun.progress`, and pushes it to the browser over SSE.
- **Failure.** A failed run gets status `ERROR` and a `failure_reason` such as
  `analyser_<cause>` or a timeout.
- **Cancellation** (when a run is deleted or restarted). The row is deleted first, then the
  Celery task is revoked and the analyser is told to abort. The analyser sets a cancel flag
  in Valkey; the Ray plugin's `CancelCheck` sees it at its next progress report and stops,
  freeing its GPU memory.
- **Crash recovery.** If a worker crashes or restarts mid-run, `recover_plugin_runs` (run
  before gunicorn starts and whenever a worker becomes ready) marks the affected runs
  `UNKNOWN` and re-queues each once when that is safe.

### A.4 Where data is stored

| Data                                                                        | Location                                                      | How it is found                                                                                                                                                                                             |
| --------------------------------------------------------------------------- | ------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Relational data (users, videos, runs, timelines, annotations, calibration)  | Postgres                                                      | Django models in `backend/.../backend/models.py`; migrations `0001` (squashed) up to `0046`                                                                                                                 |
| Original videos and their HLS files                                         | `${DATA_PATH}/media/xx/yy/<uuid>`                             | Helpers in `utils/urls.py`                                                                                                                                                                                  |
| Plugin outputs, as stored by the backend                                    | `${DATA_PATH}/predictions`, through `DataManager`             | `PluginRunResult.data_id`                                                                                                                                                                                   |
| Files uploaded for a plugin run                                             | `DATA_CACHE_ROOT/plugin_uploads`                              | Deleted when the run ends                                                                                                                                                                                   |
| Plugin inputs and outputs on the analyser/Ray side                          | `${DATA_PATH}/analyser`, mounted as `/data`                   | Data ID (the content hash, for uploads)                                                                                                                                                                     |
| Model weights                                                               | `${DATA_PATH}/models`, mounted as `/models` (read-only in the analyser) | Chosen only from a server-side allowlist (`DETECTOR_DEFAULTS` in `serializers/object_tracker.py`, ReID presets). Ray loads only paths under `/models` (`packages/utils/.../model_paths.py`). Checksums are in `config/models.sha256`. |
| Analyser result cache                                                       | Valkey db 1                                                   | Hash of plugin, inputs, parameters, version and model file hashes (`analyser/src/analyser/server.py`)                                                                                                       |

Files that no database row points to (under `MEDIA_ROOT`, `/predictions` and the upload
folder) are reported daily by the scheduled task `cleanup_orphans`. They are deleted only
when `ORPHAN_CLEANUP_DELETE` is set.

### A.5 Configuration

- **One settings file.** `settings.py` serves every environment. `ENVIRONMENT` (`local`,
  `dev` or `prod`) selects the defaults; if it is unset, the backend assumes a server.
  Values that differ per machine come from environment variables: database credentials, the
  Valkey host and password (used by Django, the Celery broker, live events, the progress
  channel and the analyser cache), timeouts such as `PLUGIN_RUN_TIMEOUT`, and switches
  such as `ORPHAN_CLEANUP_DELETE`.
- **The settings secret.** Django also reads a JSON file mounted as the Docker secret
  `/run/secrets/django_settings`; `config_lut` in `settings.py` maps its keys to settings.
  Locally the file is the tracked `config/backend.json`. Its `public_base_url` is the base
  of all media URLs.
- **Fail closed on servers.** Outside `local`, the backend refuses to start with a
  placeholder or too-short `secret_key`, `debug: true`, missing database or Valkey
  credentials, or a `public_base_url` that isn't https (ADR 0002, ADR 0009). An unreadable
  secret file stops it in every environment.
- **Compose variables.** Docker Compose reads the tracked root `.env`, which holds only
  development defaults (ADR 0009). The servers use `/opt/deploy/.env.*` instead.

### A.6 Build, deploy and CI

- **Dependencies.** The Python code is one `uv` workspace (`pyproject.toml`). The lockfiles
  `uv.lock` and `frontend/package-lock.json` are tracked. Images install with
  `uv sync --frozen` and containers start with `uv run --no-sync`, so nothing is resolved at
  runtime; the server frontend builds with `npm ci`.
- **Local stack.** `docker-compose.yml` (CPU) or `docker-compose.cuda.yml` (GPU), with the
  source folders mounted into the containers. All published ports are bound to 127.0.0.1.
- **Servers.** `develop` holds every compose file, `manage.sh` and the deploy workflows.
  Pushing to `deploy-dev` or `deploy-prod` runs `.github/workflows/deploy-{dev,prod}.yml` on
  that server's self-hosted runner, which calls `manage.sh <env> build`. The deploy
  branches carry a few server-only commits (restart policies, Prometheus). Migrations are
  run by hand with `manage.sh <env> migrate`. The proxy and the shared database form the
  `shared` stack, built from `deploy-prod`.
- **Startup.** Before gunicorn starts, the backend runs `manage.py reconcile_plugin_runs`
  once; locally it also runs `ensure_dev_admin` to create the local admin account.
- **CI** (`.github/workflows/tests.yml`, on GitHub-hosted runners, for pushes and pull
  requests to `develop`) runs Ruff (rules in `pyproject.toml`) and the pytest-django suite in
  `tests/`. The suite covers the authorization matrix, accounts, settings, quotas, recovery
  and re-queueing, timeouts, the plugin catalogue, the deploy files, Ray plugin version pins,
  provenance, uploads, the plugin run lifecycle and cleanup. An end-to-end test against the
  dev server (`tests/e2e/`, `e2e-dev.yml`) is started by hand. The frontend has no tests.

### A.7 Which plugins exist and when they can run

A plugin has to be registered in three places:

- **Ray:** a class decorated with `@AnalyserPluginManager.export`.
- **Backend:** a task decorated with `@PluginManager.export_plugin`.
- **Frontend:** an entry in the `PLUGINS` registry (`composables/usePluginParams.js`), which
  holds the plugin's texts, form, icon and whether it can run on several videos at once
  (batch). The batch dialog (`components/app/app-bar/ModalPlugin.vue`) lists the batch
  plugins from this registry.

**Runnable plugins.** A backend plugin can run only if every Ray plugin in its
`Task.ray_plugins` is deployed and running. `plugin_catalogue.py` decides this, and both
`plugin/available` (which the UI uses to filter what it offers) and `plugin/run/new` (which
rejects anything else) rely on it. Today all registered plugins can run except the generic
`aggregate_scalar` and `invert_scalar`, whose Ray plugins are not deployed.

**Guard tests.** `tests/config/test_deploy_files.py` pins both lists: the plugins
that can run and the two that can't. `tests/plugins/test_ray_plugin_versions.py` fails when a Ray plugin's
logic changes without a version bump; the version is part of the result cache key, so a
missing bump would serve stale cached results.

---

## Section B — Target rules

Each rule is worded so an audit can check it. The table at the end shows where each rule
stands; the remaining work is listed in `docs/todos/`.

The rules come from these ADRs:

| ADR                                                                                                              | Rules                  |
| ---------------------------------------------------------------------------------------------------------------- | ---------------------- |
| [0001 Authorization and request security](docs/adr/0001-authorization-and-request-security.md)                   | T1, T2, T3             |
| [0002 One codebase, configuration from the environment](docs/adr/0002-one-codebase-config-from-environment.md)   | T4, T5, T6, T14        |
| [0003 Processing pipeline and plugin catalogue](docs/adr/0003-processing-pipeline-and-plugin-catalogue.md)       | T9, T10, T11, T12, T18 |
| [0004 ML provenance and checkpoint allowlist](docs/adr/0004-ml-provenance-and-checkpoint-allowlist.md)           | T15, T16               |
| [0005 API conventions and layering](docs/adr/0005-api-conventions-and-layering.md)                               | T8, T13, T19           |
| [0006 Tests, CI and observability](docs/adr/0006-tests-ci-and-observability.md)                                  | T7, T17                |
| [0007 Media served by unguessable URLs](docs/adr/0007-media-served-by-unguessable-urls.md)                       | T2 (media)             |
| [0008 Account approval and local dev admin](docs/adr/0008-account-approval-and-local-dev-admin.md)               | T1, T4                 |
| [0009 Dev defaults stay tracked; servers fail closed](docs/adr/0009-tracked-dev-defaults-servers-fail-closed.md) | T4 (amends 0002)       |
| [0010 Two-factor authentication with allauth](docs/adr/0010-two-factor-authentication-with-allauth.md) (proposed) | T1, T13 (amends T1)    |

**Security and access**

- **T1 — Default-deny authentication.** Every endpoint except `user/login`, `user/register`, `user/csrf` and `healthy` requires an authenticated user. The check is one shared decorator or mixin, never inline.
- **T2 — Object-level authorization in one place.** Any ID taken from a request is resolved through an owner-scoped queryset helper, e.g. `owned(Model, user)` / `get_owned_or_404`. Role privileges (`admin`, `researcher`) are defined once in a `permissions` module.
- **T3 — CSRF on.** `CsrfViewMiddleware` is enabled on every branch. The SPA sends the token from `user/csrf`.
- **T4 — Secrets.** No credentials or secret keys in tracked files. Settings fail closed: missing `SECRET_KEY` aborts startup, and `DEBUG` defaults to False. Committing dev-only defaults is allowed only in a clearly named `*.example` file. _(Amended by ADR 0009: `.env` and `config/backend.json` stay tracked with dev-only defaults.)_

**Configuration and deployment**

- **T5 — One codebase for all environments.** Deploy branches differ from `develop` only in compose/env/proxy files, never in Python or JS source. Every host, URL, credential, broker URL and data path comes from env or the settings secret.
- **T6 — Reproducible images.** All images are pinned to a version tag (no `:latest`, no floating `nginx:alpine-slim`). Containers start with `uv run --frozen` (or an installed venv) so nothing resolves at startup.
- **T7 — Health and observability.** Each service exposes a health endpoint wired to a compose `healthcheck`. Logs carry `plugin_run_id`/`job_id`. Unhandled exceptions reach an error reporter (tool to be decided). Error-level logging is used only for errors.

**Layering and processing**

- **T8 — Thin views.** Views parse, authorize and delegate. Domain logic (timeline/segment edits, clustering edits, bbox edits, export building) lives in per-domain service modules that tests can call without HTTP.
- **T9 — No unbounded work in request handlers.** Video decoding, inference, conversion and exports that scale with video length run as Celery tasks. The handler returns a run or job id.
- **T10 — Inference only via the pipeline.** Only `backend task → analyser (gRPC) → Ray` reaches models. Frontend and backend views never call Ray or the analyser directly.
- **T11 — Plugin catalogue consistency.** The backend is the single source of truth for runnable plugins. A plugin is offered in the UI only if (a) a backend task is registered and (b) every Ray plugin it calls has an application in **both** deploy files. The UI fetches the catalogue from `plugin/available` rather than hard-coding it.
- **T12 — Jobs are safe to retry and to restart around.** Tasks tolerate re-delivery (PluginRun state machine guards), and every Celery task has a time limit. Analyser→Ray HTTP calls have a timeout. Startup reconciliation cannot crash app boot.

**API and data**

- **T13 — API conventions.** Keep the existing `/<resource>/<verb>` style. Errors use real HTTP status codes: 400 for validation, 401 for unauthenticated, 403 for forbidden, 404 for not found, 500 for server errors. The body is `{"status":"error","type":<snake_case>}`. Success is `{"status":"ok", ...}`. List endpoints that can grow get `limit`/`offset`.
- **T14 — Storage paths from settings.** `DataManager` roots and media URLs are built from settings (`DATA_OUTPUT_PATH`, `MEDIA_ROOT`, `MEDIA_URL`, a public base URL), never literals. Schema changes go only through migrations.
- **T15 — ML provenance.** Each `PluginRun` stores its validated parameters, the backend plugin version, the Ray plugin version(s) and the model checkpoint identifier. Checkpoints are chosen from a server-side allowlist keyed by name, never as free-form paths or URLs from the client. Thresholds stay configurable per run.
- **T16 — Preprocessing parity.** Each model plugin documents and enforces its input contract (resolution/imgsz, frame sampling, normalization, coordinate convention, class-index map). Training-side settings (trak/simcalib) are referenced by version.

**Quality and features**

- **T17 — Tests for critical flows.** pytest-django characterization tests for: auth and authorization matrix, upload → HLS task enqueue, plugin run lifecycle (create, progress, cancel, delete), result listing, export. They run in CI on PRs to `develop`.
- **T18 — Feature placement.** A new analysis feature (pose estimation, event/action detection, camera-motion classification, ...) is a plugin. It has a typed output in `packages/data/.../plugins/*_data.py`, a documented output schema, and a backend task that maps the output to `PluginRunResult`/`Timeline` rows.
- **T19 — Frontend data access.** Components reach the API only through Pinia stores using the shared axios instance. Each plugin parameter form has exactly one definition.

### Rule status

✅ aligned · ⚠️ partial · ❌ open. The open parts are tracked in `docs/todos/`; the fixes are in the git history.

| Rule                                      | Status | Notes                                                                                                                                                                                                                                                    |
| ----------------------------------------- | ------ | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| T1 Default-deny authentication            | ✅     | One shared check: `backend/utils/api.py` (`ApiView`, `api_function`); a guard test fails on any route that bypasses it.                                                                                                                                  |
| T2 Object-level authorization             | ✅     | `permissions.py` with `readable()`/`writable()`, role checks on admin actions, test matrix in `tests/authz/`. Researchers read only their own segments and annotations (`RESEARCHER_OWN_ONLY`).                                                          |
| T3 CSRF on                                | ✅     |                                                                                                                                                                                                                                                          |
| T4 Secrets                                | ✅     | Servers fail closed; dev defaults tracked per ADR 0009.                                                                                                                                                                                                  |
| T5 One codebase                           | ✅     | Deploy branches take `develop`'s source; they differ only in server-only compose commits.                                                                                                                                                                |
| T6 Reproducible images                    | ⚠️     | `uv sync --frozen`, `uv run --no-sync`, `npm ci`, proxy pinned. Open: `celery-exporter:latest` and `nginx:alpine-slim` in the local files.                                                                                                               |
| T7 Health and observability               | ⚠️     | Correlation and request IDs on every log line, backend healthcheck on the servers, Prometheus metrics. Open: healthchecks for the other services, an error reporter, alerting.                                                                           |
| T8 Thin views                             | ❌     | Not started (services layer in BACKEND.md).                                                                                                                                                                                                              |
| T9 No unbounded work in handlers          | ⚠️     | Exports still run in the request (V2).                                                                                                                                                                                                                   |
| T10 Inference only via the pipeline       | ✅     |                                                                                                                                                                                                                                                          |
| T11 Plugin catalogue consistency          | ✅     | Only runnable plugins are offered and accepted (`plugin/available`), one frontend registry; `tests/config/test_deploy_files.py` guards the deploy files. `aggregate_scalar`/`invert_scalar` await a deploy-or-drop decision.                             |
| T12 Jobs safe to retry and restart around | ⚠️     | Plugin runs bounded by `PLUGIN_RUN_TIMEOUT`, HLS by its watchdog, Ray calls have timeouts, cancellation reaches Ray, interrupted runs are re-queued once, recovery can't crash boot. Open: videos left PROCESSING when a gpu worker dies mid-conversion. |
| T13 API conventions                       | ⚠️     | Every error gets its status code from its type (`ERROR_STATUS`), denied objects 404, the stores read real status codes. Open: `limit`/`offset`.                                                                                                          |
| T14 Storage paths from settings           | ⚠️     | Media URLs from `public_base_url`; literal `"/predictions/"` paths remain.                                                                                                                                                                               |
| T15 ML provenance                         | ⚠️     | Parameters, Ray plugin versions, model file hashes and allowlisted checkpoints; no backend task version yet.                                                                                                                                             |
| T16 Preprocessing parity                  | ❌     | Input contracts not documented.                                                                                                                                                                                                                          |
| T17 Tests for critical flows              | ⚠️     | Auth matrix, upload → HLS, run lifecycle, data round trip and CI done. Open: export golden files.                                                                                                                                                        |
| T18 Feature placement                     | ✅     | Applies to new features; `docs/guidelines/add-plugin.md` describes it.                                                                                                                                                                                   |
| T19 Frontend data access                  | ✅     | API access through stores; one plugin form definition per plugin (`PLUGINS`).                                                                                                                                                                            |
