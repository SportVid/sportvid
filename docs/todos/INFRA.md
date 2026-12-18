# Infrastructure TODOs

Docker, deployment, servers, CI, logging and monitoring, repo hygiene. Paths below are relative to the repo root. See [README.md](README.md) for the conventions.

## Server follow-ups

Not verifiable from the repo:

- [ ] `docker-compose.dev.yml` and `docker-compose.prod.yml` publish Valkey on all interfaces (`${VALKEY_INTERNAL_PORT}:${VALKEY_INTERNAL_PORT}`, commented "open on purpose, for debugging from outside"). Either confirm that the host firewall blocks the port from outside, or bind it to `127.0.0.1` and debug through an SSH tunnel. It matters more now that the queue is persistent.
- [ ] Confirm that `recompute_storage_usage` was run after the 2026-11-06 deploy.
- [ ] **Ray's log files in `/tmp/ray` can grow without limit** (found 2026-11-17, not measured on the servers yet). Details below.

### Ray logs in the `inference_ray` container's `/tmp`

**Where.** `inference_ray` starts Ray with `ray start --head` and `serve run deploy.<env>.yml` and mounts nothing at `/tmp` (no tmpfs, no volume; [docker-compose.dev.yml:67](../../docker-compose.dev.yml#L67), same in prod). Ray keeps everything under `/tmp/ray/session_<timestamp>/`: the logs of the raylet, GCS, dashboard, Serve controller and proxy, one `.out`/`.err` pair per worker process, one log per Serve replica, and spilled objects. All of it lives in the container's writable layer, i.e. under `/var/lib/docker` on the server's root disk, not under `/mnt/data`. Disk checks of the data folders do not see it.

**Why it grows.** (Ray 2.42, from the installed package.)

- Each log file is rotated at 512 MB and keeps 5 backups, so a single file can take about 3 GB (`ray/_private/ray_constants.py:231` in the `inference_ray` image; the local `.venv` no longer has Ray).
- The number of files is not bounded. The Serve applications scale to zero (`min_replicas: 0`, [deploy.prod.yml:27](../../inference_ray/deploy.prod.yml#L27)), and every scale-up starts new worker processes with new log files. Ray never deletes the files of workers that have ended.
- Every start of Ray (a container restart without recreating the container, a crash with the restart policy) opens a new `session_<timestamp>` folder. Ray does not remove the old ones.
- The container is only recreated, and the layer cleared, when its image or its compose configuration changes. A deploy that only changes code under the bind mounts keeps the container and its `/tmp`.

Not affected: the backend, Celery and beat containers mount `/tmp` as tmpfs. Docker's own container logs (stdout) are capped in the server compose files (`json-file`, `max-size: 50m`, `max-file: 5`); the local `docker-compose.yml`/`.cuda.yml` set no cap. The analyser container has no tmpfs either, but writes nothing large to `/tmp`.

**Check first** (dev and prod):

```sh
docker exec inference_ray_<env> du -sh /tmp/ray
docker exec inference_ray_<env> sh -c 'ls /tmp/ray; ls /tmp/ray/session_latest/logs | wc -l'
docker ps -s --filter name=inference_ray   # SIZE = the writable layer
df -h /var/lib/docker
```

**Fix, once it is measured** (in all four compose files, so local setups behave the same):

1. Cap rotation for the inference_ray service: `RAY_ROTATION_MAX_BYTES` (e.g. 50 MB) and `RAY_ROTATION_BACKUP_COUNT` (e.g. 3). `ray start` passes them to its components and workers, and Serve replica logs use the same values. Some Serve components keep the 512 MB default.
2. Bound the number of files: give `/tmp/ray` its own volume and clear old sessions on start (e.g. `find /tmp/ray -maxdepth 1 -name 'session_2*' -mtime +7 -exec rm -rf {} +` before `ray start`). A tmpfs with a size limit would also do, but then spilled objects and logs take RAM, and a full tmpfs stops Ray.
3. Optional: a periodic job that removes worker logs of ended processes older than N days.

### When the analyser worker settings are deployed

Not committed yet. No migration. The analyser defaults keep today's behaviour (4 workers, none reserved for `object_tracker`); the Celery concurrency now comes from `CELERY_IO_CONCURRENCY` / `CELERY_GPU_CONCURRENCY`, and the compose defaults change two servers' values even without an env entry:

| Server | `celery-io` | `celery-gpu` |
|---|---|---|
| prod | 16 → 24 | 8 (unchanged) |
| dev | 16 (unchanged) | 8 → 4 |

- [ ] Check that the `--concurrency=${CELERY_*_CONCURRENCY:-…}` lines survive the merge into `deploy-dev` and `deploy-prod` (server-only commits in the compose files).
- [ ] After the deploy, recreate the workers (`up -d`, a restart does not reread the env file) and check the values: `docker inspect celery-io_<env> celery-gpu_<env> --format '{{.Args}}'`.
- [ ] Prod: 24 `celery-io` threads plus gunicorn and the other workers, dev and prod together, must stay under the shared Postgres's `max_connections` (default 100; `SHOW max_connections;`).
- [ ] Ray Serve (`inference_ray/deploy*.yml`): `max_ongoing_requests` sat inside `autoscaling_config`, where Ray 2.42 drops it silently, so every replica took up to 5 requests at once; it is now a deployment option (2 per replica, prod `object_tracker` 1). `downscale_to_zero_delay_s` does not exist in Ray 2.42 and was removed (it never applied; replicas go to zero after `downscale_delay_s`, 180 s). `object_tracker` gets the servers' GPUs, one run per replica: prod up to 12 replicas at 0.25 GPU (4 per GPU, all 3 GPUs), dev up to 4 (its one GPU); was 2 at 0.2. `osnet_reid` (not in the current pipeline) is limited to 1 replica and only starts when a tracker slot is free. Tracker replicas reserve 1 CPU each (was 2); after the deploy, watch `nvidia-smi` and `top` under full load: low GPU use with busy replica cores means decoding or preprocessing is the limit. Redeploy `inference_ray`, then check in the Ray dashboard (Serve › object_tracker) that replicas start under load and spread over the GPUs (`nvidia-smi`).
- [ ] gunicorn `--timeout` default 1800 → 120 (`GUNICORN_TIMEOUT`, now also in the local compose files). With the `gthread` workers it only replaces a hung worker process sooner; it does not limit single requests (nginx's `proxy_read_timeout` does). Remove a `GUNICORN_TIMEOUT=1800` from `/opt/deploy/.env.<env>` if one is set.
- [ ] Set the analyser to the tracker replicas, or the analyser still runs at most 4 jobs, trackers included: prod `ANALYSER_NUM_WORKER=16`, `ANALYSER_NUM_TRACKER_WORKER=12` in `/opt/deploy/.env.prod`; dev `ANALYSER_NUM_WORKER=8`, `ANALYSER_NUM_TRACKER_WORKER=4` in `/opt/deploy/.env.dev`.
- [ ] Optional: set `ANALYSER_NUM_WORKER` and `ANALYSER_NUM_TRACKER_WORKER` in `/opt/deploy/.env.<env>` and recreate `analyser`; its log shows "[Analyser] N workers, M of them reserved for object_tracker". Size them to what Ray Serve can run at the same time on that server's GPUs; jobs over that number wait in Ray Serve, where `PLUGIN_RUN_TIMEOUT` already counts. Keep `ANALYSER_NUM_WORKER` below the `celery-io` concurrency: each plugin run holds an io thread while it waits.

### When `develop` @ `549e9560` is deployed

Deployed on dev on 2026-11-19 (`121bb325`); the dev steps were done on 2026-11-27 (see Done). Open for prod, which is still at `0635f1f1` (checked 2026-11-27). With the prod deploy:

- [ ] Run `./manage.sh <env> migrate` right after the deploy (migration `0072`). Until then no plugin run can be created (`request_parameters` column).
- [ ] Plugin-run uploads now live in `${DATA_PATH}/backend_cache/plugin_uploads` (created by the backend as the app user).
- [ ] The Valkey container gets a bind mount `${DATA_PATH}/valkey` (created by Docker, owned by root; Valkey runs as root in the container, as before). `manage.sh <env> wipe` does not clear it.
- [ ] A new `celery-beat` container starts per environment. Check its first `media.orphans`, `predictions.orphans` and `uploads.orphans` log lines (03:30 UTC), or run `cleanup_orphans` by hand, before turning on `ORPHAN_CLEANUP_DELETE` (BACKEND.md › Scheduled cleanup).
- [ ] After the deploy every video is uploaded to the analyser once more under its content ID, and the result cache misses once per video and plugin (its keys contain the input IDs).
- [ ] The deploy branches' celery-exporter (server-only commits) may want `--task-events` on `celery-beat` too; not needed for the schedule itself.

### When `develop` @ `61b25426` is deployed

PR #50 (`7703ea39`, `a3a0c99c`, `1b038fa1`, `657cd360`, `bc2d72c0`, `1ff1d803`), merged into `develop` on 2026-12-03 and deployed on dev on 2026-12-04 (`56773ff2`). Not on prod. No migration. The steps below have not been recorded as done for dev either; tick them per server.

- [ ] Restart backend, `celery-io`, `celery-gpu`, `analyser` and `inference_ray` in the same deploy: the gRPC contract changed (`GetPluginStatusResponse.error_type`, `error_message`, `model_sha256`). The regenerated stubs need a Protobuf runtime ≥ 5.29.0 (the lock has 5.29.3).
- [ ] `docker-compose.dev.yml` and `docker-compose.prod.yml` now mount `${DATA_PATH}/models` read-only into the analyser. Check the mount survives the merge into the deploy branches (they carry server-only commits); on `deploy-dev` it does (`docker-compose.dev.yml:94`, checked 2026-12-11), `deploy-prod` is open. Without it, model plugins still run but never use the result cache (analyser log: "model files not readable here, result cache not used").
- [ ] `object_tracker`, `osnet_reid` and `team_clustering` miss the result cache once per input after the deploy (the keys now include the model files' hashes).
- [ ] Dev: the ball checkpoint `yolox/yolox_l-sahi-sn-ball-native.pth` was replaced under the same name on 2026-11-27 while the cache keys ignored model content, so a ball result computed with the old weights can have been served from the cache since. This deploy ends that; rerun ball tracking where it matters.
- [ ] After the deploy: upload an `.MP4` file; run `object_tracker` twice (the second run comes from the cache, and its `provenance` shows `models` with hashes); run a plugin against a stopped Ray app (failure reason `analyser_plugin_not_deployed`).

### When `feature/plugin-cancellation` is deployed

`b674f4b5` (Ray cancellation) and `ac14405a` (`plugin/run/restart`), merged as PR #52 (`d2bbc472`, 2026-12-08) and deployed on dev the same day (`5a1fa8b9`); the GPU cleanup after a cancel (`ea4dc3fc`) followed on 2026-12-11 (`04493018`). Not on prod. The checks below are open for both servers. No migration, no new setting; old and new `analyser`/`inference_ray` work with each other, so no restart order is needed.

- [ ] After the deploy: start `object_tracker` on a long video and delete the run while it runs. Within a few seconds the `inference_ray` log shows "plugin stopped, the job was cancelled", the analyser log "job … cancelled", and the GPU memory of the Ray worker drops (`nvidia-smi`). Before, the plugin ran to its end.
- [ ] `plugin/run/restart` on a running `team_clustering` run with another `K`: the old run disappears, the new one runs with the new value.

### When `cleanup/plugins` is deployed

Merged into `develop` on 2026-11-19 and deployed on dev the same day; the dev steps were done on 2026-11-27 (see Done). Open for prod:

- [ ] The `inference_ray` image is rebuilt with 29 fewer packages, and its container is recreated (the compose files lost `NUMBA_CACHE_DIR`), which also empties its `/tmp/ray` once.
- [ ] Prod no longer deploys the `bytetrack` Ray application; old bytetrack runs stay readable. Optional, before: count the plugin runs per type (step 0 of `inference/plugin-cleanup.md`, removed, in git history).

### When `feature/sahi-player-crossing-relink` is deployed

Committed as `7d33cb1b`, merged into `develop` on 2026-11-19 (`f3ff9d78`) and deployed on dev the same day; the dev steps were done on 2026-11-27 (see Done). Open for prod. The checkpoint file names below match the presets in `serializers/object_tracker.py` (checked 2026-11-27).

- [ ] Copy the new player checkpoint `yolox/yolox_l-sahi-sn-player.pth` into `<data>/models` on prod (as the app user, 1003:1003; done on dev), and replace `yolox/yolox_l-sahi-sn-ball-native.pth` with the newer ball checkpoint (same file name). Without the first, `yolox_sn_player_sahi` runs fail when they load the model. Once `develop` @ `61b25426` is deployed, the replaced ball checkpoint needs no version bump: the cache key includes its hash.
- [ ] Add both files to the model bundle that README.md step 2 downloads (not a server step; independent of the deploys). Since `8ca1d1ac` on `develop` (`228a128e` on `deploy-dev`, pushed) README step 2 lists all 19 checkpoints the presets load, and `config/models.sha256` their checksums from this workstation; check the bundle with `sha256sum -c` after rebuilding it.
- [ ] `object_tracker` is now version 0.8 (0.5 with this branch, 0.7/0.8 with the ball tracker in physical units), so the result cache misses once per video. Ball results change for new runs (new defaults, decoy rule); older runs keep theirs.
- [ ] A stored request that set `gta_link.use_connect` or a removed ball tracker key fails validation on re-queue. Clients never sent them, so none should exist; check `request_parameters` if a re-queue fails.

## Deployment and CI/CD

- [ ] Run migrations automatically in the deploy pipeline when Django models change. `manage.sh <env> build` (the systemd start command) doesn't migrate; only `manage.sh <env> migrate` does. Each release with a migration (now `0072`) breaks the backend between the deploy and the manual migrate.
- [ ] Roll back automatically when deploying the current commit fails.
- [ ] Use Singularity/Apptainer instead of Docker for the inference server.

## Reproducible builds (T6)

- [ ] Pin the two floating base images: `danihodovic/celery-exporter:latest` (local compose files) and `nginx:alpine-slim` (`frontend/Dockerfile`, the local frontend). The proxy is pinned (`nginx:1.30.7-alpine-slim` on every branch). The app images tagged `:latest` are names for local builds, not pulls. (audit V8)

## Health checks and monitoring (T7)

- [ ] **Health checks for every Docker service.** On the servers only Valkey and the backend have one. Still missing: analyser, Ray, the Celery workers, `celery-beat` and the frontend; locally the backend healthcheck is commented out and points to a nonexistent `/api/readyz/` (use `/api/healthy/`, as the server files do). (audit V7 · [docker-compose.yml:328](../../docker-compose.yml#L328))
  - [ ] GPU availability health check.
- [ ] **Monitoring and alerting** for errors, services that are down, low storage and critical utilisation, e.g. [Prometheus](https://prometheus.io/docs/introduction/overview/). Metrics exist already (`django-prometheus` at `/api/metrics`, `celery-exporter` on 9808, Ray GPU metrics), and the deploy branches start Prometheus (server-only commits). Neither deploy branch has alert rules or an Alertmanager (checked 2026-10-30). The E2E test (`tests/e2e/`, `c1e00c88`) reads these metrics through the Prometheus API after a run, but only when started by hand; it does not alert.
  - [ ] Send an automatic email warning on errors during plugin execution or other backend problems.
- [ ] Choose and add an error reporter for unhandled exceptions (ADR 0006 leaves the tool open).

## Logging

- [ ] Check components and log levels to reduce overhead and workload. The server compose files default `LOG_LEVEL` to `INFO`; the local compose files default to `DEBUG` and the local `.env` sets `debug`.
  - [ ] Stop the inference server's logs from bloating; see the [Ray logging guide](https://docs.ray.io/en/latest/ray-observability/user-guides/configure-logging.html). The server deploy files set `log_level: WARNING` and turn off the access log (`32316d5`), and the ERROR-level request logging is gone; check the log volume again after the next deploy.
  - [ ] Automate cleanup of temp files and logs (logrotate for what Docker's log cap doesn't cover). Orphaned media files: BACKEND.md › Scheduled cleanup.

## Security on the servers

- [ ] Ray dashboard (allows job submission) only through an SSH tunnel: the `ray.sportvid.dshs-koeln.de` blocks are removed from `proxy/nginx.conf` on `fix/launch`. Still open: deploy through `deploy-prod` with `./manage.sh shared build proxy`, check that the hostname no longer answers, then remove its DNS entry. For prod, publish the dashboard on a free localhost port (e.g. `127.0.0.1:8266:8265`) at the rollout; dev uses 8265. (audit report § 5.7)
- [ ] Check why this workstation accepted outside connections during the 2026-10-23..26 test run (port 8010 was probed from the internet): firewall, router forwarding. The local stack itself binds to `127.0.0.1` since `79c3b7d7`.

## Repo hygiene

- [ ] Remove unnecessary prints and debug logs in the analyser and Ray (4 `print()` calls left in `analyser/src` and `inference_ray/src` outside `third_party/`, counted 2026-12-11, all in the CLI script `analyser/src/bin/export_on_success.py`; the plugin cleanup removed most of the 25 counted on 2026-11-13). The backend part is done.
- [ ] `django_celery_beat` is installed, but the new `celery-beat` service uses Celery's file scheduler with `CELERY_BEAT_SCHEDULE` from settings. Remove the app and its tables unless schedules should become editable in the admin. (audit D3)

## Done (delete after the next release note)

- [x] The proxy build files (`proxy/Dockerfile`, `proxy/nginx.conf`, `docker-compose.proxy.yml`) are identical on `develop`, `deploy-dev` and `deploy-prod` (checked 2026-11-27): nginx 1.30.7 (`3d4ef630` → `29582b45` on `develop`, `4b177128` on `deploy-dev`), restart policy and lazy Ray dashboard upstream from `4a0c4629` (`ceb9cf60` on `develop`, `73274162` on `deploy-dev`). Only `deploy-prod` builds the proxy (`manage.sh shared`). `docker-compose.db.yml` (same shared stack) still differs: `restart: unless-stopped` for Postgres is only on `deploy-prod` (`6aa4e52d`).
- [x] Dev deploy steps for `develop` @ `549e9560`, `cleanup/plugins` and `feature/sahi-player-crossing-relink` (deployed on dev on 2026-11-19, `121bb325`), done by hand on 2026-11-27: migration `0072`, plugin-upload folder and Valkey bind mount in place, first `celery-beat` orphan reports checked, `inference_ray` image rebuilt and its container recreated, SAHI player checkpoint copied and ball checkpoint replaced. The same steps for prod are open above.

- [x] End-to-end test against dev (Henrik): `tests/e2e/run_e2e.py` uploads a test video, runs `object_tracker` (and `team_clustering` in the `plugins` scenario) and checks the expected Prometheus signals for the run's time window; PASS/FAIL/INCONCLUSIVE as exit code. Manual `workflow_dispatch` only (`.github/workflows/e2e-dev.yml`, self-hosted runner on sportvid01, test videos in `/opt/e2e-data`), because it puts real GPU load on the host prod shares (`c1e00c88`, `dccbe7e5`, `1769725f`).
- [x] The server Valkey keeps the Celery queue in `${DATA_PATH}/valkey` (`--appendonly yes`), so QUEUED runs survive `manage.sh … down` (`8b856055`; checked with a recreated container).
- [x] `celery-beat` service in all four compose files for the scheduled cleanup (`8b856055`).

- [x] The backend has a compose healthcheck on the servers: `GET /api/healthy/` every 30 s in `docker-compose.{dev,prod}.yml` (`32316d5`).
- [x] Backend debug output: `print()` calls replaced by `logger.debug` (`274bdf5`, BACKEND.md).
- [x] U1 the server compose files (`docker-compose.{dev,prod,db,proxy}.yml`), `manage.sh` and the deploy workflows are tracked on `develop`; a push to `deploy-dev`/`deploy-prod` deploys through `.github/workflows/deploy-{dev,prod}.yml` (`32316d5`).
- [x] The server compose files run `manage.py reconcile_plugin_runs` before gunicorn and don't run `ensure_dev_admin` (`32316d5`).
- [x] V8 images install with `uv sync --frozen` at build time and containers start with `uv run --no-sync`, so nothing resolves at startup; the server frontend builds with `npm ci` (`32316d5`).
- [x] D5 `.gitignore` no longer ignores `*.yml`, `Dockerfile` or `README.md` (`32316d5`).
- [x] Docker log size is capped on the servers (`max-size: 50m`, `max-file: 5` for every service in `docker-compose.{dev,prod}.yml`), and their `LOG_LEVEL` defaults to INFO (`32316d5`).
- [x] D4 the stale `build/lib` copies are gone (untracked; none found on 2026-10-30).
- [x] D3 removed the `CELERY_TASK_ROUTES` entry that matched no task and the first of two identical `IMAGE_RESOLUTIONS` (`274bdf5`, 2026-10-30).

- [x] 🔴 B5 source files are unified across branches (settings, celery, events, media URLs, `app.config.js`) (`d8cafef8`); merging into `deploy-dev` is in the server checklist above.
- [x] T17 CI: `.github/workflows/tests.yml` runs the pytest suite on GitHub-hosted runners for pushes and PRs to `develop` and `refactoring`, without the GPU stack (`ce267e95`).
- [x] Local stack: all published ports bound to `127.0.0.1` (`79c3b7d7`). Before, the GPU compose file exposed backend, frontend and an unauthenticated Valkey on all interfaces.
- [x] `.env` and `config/backend.json` stay tracked with dev defaults; the servers fail closed instead (decided 2026-10-26, ADR 0009).
- [x] TODO comments in the code collected into `docs/todos/` (2026-10-23).
