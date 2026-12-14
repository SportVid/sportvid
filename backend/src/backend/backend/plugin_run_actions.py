"""Deleting and restarting plugin runs (plugin/run/delete, plugin/run/restart).

See docs/components/backend/plugin-runs.md (Cancellation, Restart).
"""
import logging

from django.db.models import Q

from backend.log_context import log_event
from backend.models import CalibrationAssets, PluginRun, TrackingData
from backend.permissions import PARAMETER_REFERENCES, unreadable_references
from backend.plugin_catalogue import is_available
from backend.plugin_manager import PluginManager
from backend.utils.cancellation import active_plugin_runs, cancel_plugin_runs
from backend.utils.storage import release_used_storage

logger = logging.getLogger(__name__)

# Parameters through which a run takes another run's results as input.
RUN_REFERENCES = sorted(name for name, model in PARAMETER_REFERENCES.items() if model == "PluginRun")


class RestartRefused(Exception):
    """A run that cannot be restarted. `type` is the API error type; `fields` go into the response."""

    def __init__(self, type, **fields):
        super().__init__(type)
        self.type = type
        self.fields = fields


def delete_plugin_runs(runs, reason):
    """Delete the runs in the queryset `runs` and stop their work; returns the number of deleted rows.

    Deleting a posdata_convert run deletes its uploaded TrackingData, and with it the kpi_computation runs on it.
    `reason` goes into the cancel log (utils/cancellation.py).
    """
    tracking_data_ids = list(
        runs.filter(type="posdata_convert", tracking_data__isnull=False)
        .values_list("tracking_data_id", flat=True)
    )
    # Read before the delete. The runs derived from a deleted upload (kpi_computation) go with it.
    active_runs = active_plugin_runs(
        PluginRun.objects.filter(id__in=runs.values("id"))
        | PluginRun.objects.filter(tracking_data_id__in=tracking_data_ids)
    )
    cascaded_deleted = 0
    if tracking_data_ids:
        tdata_qs = TrackingData.objects.filter(id__in=tracking_data_ids).select_related("owner")
        # release the storage of each file's owner (an admin may delete other users' runs)
        size_by_owner = {}
        for t in tdata_qs:
            owner, size = size_by_owner.get(t.owner_id, (t.owner, 0))
            size_by_owner[t.owner_id] = (owner, size + t.file_size + (t.meta_file_size if t.meta_file else 0))
        cascaded_deleted, _ = tdata_qs.delete()
        if cascaded_deleted:
            for owner, size in size_by_owner.values():
                release_used_storage(owner, size)

    # The runs' calibrations go with them (Calibration.plugin_run cascades). An asset whose active calibration
    # was among them falls back to its newest remaining one, so it keeps an active calibration if it has any.
    affected_asset_ids = list(
        CalibrationAssets.objects.filter(active_calibration__plugin_run__in=runs).values_list("id", flat=True)
    )

    deleted, _ = runs.delete()

    for asset in CalibrationAssets.objects.filter(id__in=affected_asset_ids):
        newest = asset.calibrations.first()  # Calibration is ordered by -date
        if newest is not None:
            asset.apply_calibration(newest)

    # After the delete, like video/delete: a task that misses the cancel finds its run gone.
    # Revokes the queued Celery tasks and tells the running ones' watchers to abort their analyser job.
    cancel_plugin_runs(active_runs, reason=reason)

    return deleted + cascaded_deleted


def active_dependents(run):
    """Unfinished runs that take `run`'s results as input (object_tracker_id, ...)."""
    ids = [run.id.hex, str(run.id)]
    refers = Q()
    for name in RUN_REFERENCES:
        refers |= Q(**{f"parameters__{name}__in": ids})
    return (
        PluginRun.objects.filter(refers)
        .exclude(id=run.id)
        .exclude(status__in=[PluginRun.STATUS_DONE, PluginRun.STATUS_ERROR])
    )


def restart_plugin_run(run, user, parameters=None, replace_finished=False):
    """Start `run`'s plugin again on its video, then delete `run` and stop its work.

    A DONE run is only replaced with `replace_finished`: its results go with it, which the caller has to want.

    `parameters` (as plugin/run/new takes them) are applied over the ones `run` was submitted with,
    one top-level name at a time (a nested dict such as detector_params is replaced as a whole);
    None reuses them unchanged. Returns PluginManager.run's result ({"plugin_run_id", "entry", ...}).

    Raises RestartRefused when `run` cannot be restarted, and serializers.ValidationError for
    invalid parameters. Either way `run` is left as it was.
    """
    if run.status == PluginRun.STATUS_DONE and not replace_finished:
        # its results would be deleted; running it again next to it is plugin/run/new
        raise RestartRefused("run_finished")
    if (run.parameters or {}).get("_files"):
        # only the names of uploaded files are recorded, the files are gone: the plugin form has to be used again
        raise RestartRefused("restart_needs_uploads")
    if run.request_parameters is None:
        # started before migration 0072
        raise RestartRefused("not_restartable")

    dependents = list(active_dependents(run).values_list("id", flat=True))
    if dependents:
        # they would fail once their input is gone
        raise RestartRefused("run_has_dependents", plugin_run_ids=sorted(d.hex for d in dependents))

    submitted = {k: v for k, v in run.request_parameters.items() if k != "_files"}
    changes = {k: v for k, v in (parameters or {}).items() if k != "_files"}
    # uploads only come with plugin/run/new; "_files" is set as plugin/run/new sets it without any
    parameters = {**submitted, **changes, "_files": {}}

    denied = unreadable_references(parameters, user)
    if denied:
        from rest_framework import serializers

        raise serializers.ValidationError({name: ["Unknown object"] for name in denied})
    if not is_available(run.type):
        raise RestartRefused("plugin_unavailable")

    # validates first: invalid parameters raise before anything is created or deleted
    result = PluginManager()(run.type, user=user, video=run.video, run_async=True, parameters=parameters)
    if not result or not result.get("plugin_run_id"):
        raise RestartRefused("plugin_not_started")

    # The new run exists before the old one goes, so a failed start leaves the user with the old run.
    # Of two restarts of the same run (a double click), only the one whose delete removed the old row
    # keeps its new run; the other takes its new run back and answers like for a deleted run.
    if not delete_plugin_runs(PluginRun.objects.filter(id=run.id), reason="user_restart"):
        delete_plugin_runs(PluginRun.objects.filter(id=result["plugin_run_id"]), reason="restart_superseded")
        log_event(logger, "plugin_run.restart.superseded", plugin_run_id=run.id, plugin=run.type,
                  new_plugin_run_id=result["plugin_run_id"])
        raise RestartRefused("not_exist")
    log_event(logger, "plugin_run.restart", plugin_run_id=run.id, plugin=run.type,
              new_plugin_run_id=result["plugin_run_id"], changed=sorted(k for k in changes if submitted.get(k) != changes[k]))
    return result
