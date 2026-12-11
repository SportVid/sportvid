"""plugin/run/restart: stop a run and start its plugin again with adjusted parameters.

The new run is created first (validated like plugin/run/new), then the old one is deleted and
its work stopped like plugin/run/delete does. A refused restart leaves the old run as it was.
"""
import json

import pytest

from backend.models import PluginRun
from backend.utils.events import cancel_channel
from tests.factories import make_run, make_user, make_video


@pytest.fixture
def video(alice):
    return make_video(alice)


def restart(client, run_id, parameters=None, **extra):
    body = {"plugin_run_id": run_id, **extra}
    if parameters is not None:
        body["parameters"] = parameters
    return client.post("/plugin/run/restart", json.dumps(body), content_type="application/json")


def new_run(client, plugin, video, parameters):
    body = {"plugin": plugin, "video_id": video.id.hex, "parameters": parameters}
    r = client.post("/plugin/run/new", json.dumps(body), content_type="application/json")
    return PluginRun.objects.get(id=r.json()["plugin_run_id"])


def enqueued_runs(enqueued_tasks):
    return [kwargs["args"][0] for name, _, kwargs in enqueued_tasks if name == "run_plugin"]


def revoked(enqueued_tasks):
    return {args[0] for name, args, kwargs in enqueued_tasks if name == "revoke"}


def running(run, task_id="t-old"):
    PluginRun.objects.filter(id=run.id).update(status=PluginRun.STATUS_RUNNING, task_id=task_id)
    run.refresh_from_db()
    return run


def test_restart_replaces_a_running_run_with_the_new_parameters(client, video, enqueued_tasks, cancel_messages):
    old = running(new_run(client, "team_clustering", video, {"K": 3}))
    enqueued_tasks.clear()

    r = restart(client, old.id.hex, {"K": 5})

    assert r.status_code == 200
    body = r.json()
    assert body["replaced_plugin_run_id"] == old.id.hex
    new = PluginRun.objects.get(id=body["plugin_run_id"])
    assert (new.type, new.video, new.status) == ("team_clustering", video, PluginRun.STATUS_QUEUED)
    assert new.parameters["K"] == 5
    assert new.request_parameters["K"] == 5
    assert body["entry"]["id"] == new.id.hex
    [payload] = enqueued_runs(enqueued_tasks)
    assert payload["plugin_run"] == str(new.id)
    assert payload["parameters"]["K"] == 5
    # the old run is gone and its work stopped, as plugin/run/delete does it
    assert not PluginRun.objects.filter(id=old.id).exists()
    assert revoked(enqueued_tasks) == {"t-old"}
    assert cancel_messages == [(cancel_channel("plugin_run", old.id.hex), "cancel")]


def test_restart_without_parameters_reuses_the_submitted_ones(client, video, enqueued_tasks, cancel_messages):
    old = running(new_run(client, "team_clustering", video, {"K": 4, "clustering_algo": "HDBSCAN"}))

    r = restart(client, old.id.hex)

    new = PluginRun.objects.get(id=r.json()["plugin_run_id"])
    assert new.request_parameters == old.request_parameters
    assert (new.parameters["K"], new.parameters["clustering_algo"]) == (4, "HDBSCAN")


@pytest.mark.parametrize("status", [PluginRun.STATUS_ERROR, PluginRun.STATUS_UNKNOWN])
def test_a_failed_or_interrupted_run_can_be_restarted(client, video, enqueued_tasks, cancel_messages, status):
    old = new_run(client, "team_clustering", video, {"K": 3})
    PluginRun.objects.filter(id=old.id).update(status=status)

    r = restart(client, old.id.hex, {"K": 4})

    assert r.status_code == 200
    assert not PluginRun.objects.filter(id=old.id).exists()


def test_a_finished_run_is_not_restarted(client, video, enqueued_tasks, cancel_messages):
    """Its results would be deleted: only with replace_finished."""
    old = new_run(client, "team_clustering", video, {"K": 3})
    PluginRun.objects.filter(id=old.id).update(status=PluginRun.STATUS_DONE)
    enqueued_tasks.clear()

    r = restart(client, old.id.hex, {"K": 4})

    assert (r.status_code, r.json()["type"]) == (409, "run_finished")
    assert PluginRun.objects.filter(id=old.id).exists()
    assert enqueued_runs(enqueued_tasks) == []


def test_a_finished_run_is_replaced_with_replace_finished(client, video, enqueued_tasks, cancel_messages):
    """The user chose to replace it: the new run is queued, the finished one deleted."""
    old = new_run(client, "team_clustering", video, {"K": 3})
    PluginRun.objects.filter(id=old.id).update(status=PluginRun.STATUS_DONE)
    enqueued_tasks.clear()

    r = restart(client, old.id.hex, {"K": 4}, replace_finished=True)

    assert r.status_code == 200
    assert not PluginRun.objects.filter(id=old.id).exists()
    assert len(enqueued_runs(enqueued_tasks)) == 1


def test_given_parameters_are_applied_over_the_submitted_ones(client, video, enqueued_tasks, cancel_messages):
    """Only the names in the request change; the others keep their submitted values, not the defaults."""
    old = running(new_run(client, "team_clustering", video, {"K": 4, "clustering_algo": "HDBSCAN"}))

    r = restart(client, old.id.hex, {"K": 5})

    new = PluginRun.objects.get(id=r.json()["plugin_run_id"])
    assert (new.parameters["K"], new.parameters["clustering_algo"]) == (5, "HDBSCAN")
    assert new.request_parameters == {"K": 5, "clustering_algo": "HDBSCAN", "_files": {}}


def test_of_two_restarts_of_the_same_run_only_one_keeps_its_new_run(client, alice, video, enqueued_tasks,
                                                                    cancel_messages):
    """A double click: both requests passed the checks before either deleted the old run."""
    from backend.plugin_run_actions import RestartRefused, restart_plugin_run

    old = running(new_run(client, "team_clustering", video, {"K": 3}))
    first = restart_plugin_run(old, alice, {"K": 4})

    with pytest.raises(RestartRefused) as refused:
        restart_plugin_run(old, alice, {"K": 5})  # the same row, read before the first delete

    assert refused.value.type == "not_exist"
    assert [r.id.hex for r in PluginRun.objects.all()] == [first["plugin_run_id"]]


@pytest.mark.parametrize("parameters, field", [
    ({"K": 1}, "K"),
    ([1, 2], "parameters"),
])
def test_invalid_parameters_leave_the_old_run_alone(client, video, enqueued_tasks, cancel_messages, parameters, field):
    old = running(new_run(client, "team_clustering", video, {"K": 3}))
    enqueued_tasks.clear()

    r = restart(client, old.id.hex, parameters)

    assert r.status_code == 400
    assert r.json()["type"] == "validation_error"
    assert field in r.json()["errors"]
    assert list(PluginRun.objects.values_list("id", "status")) == [(old.id, PluginRun.STATUS_RUNNING)]
    assert enqueued_tasks == []
    assert cancel_messages == []


@pytest.mark.parametrize("fields, error_type", [
    # the files' temporary paths are gone; the frontend opens the plugin form again
    ({"parameters": {"_files": {"positions": "positions.csv"}}, "request_parameters": None}, "restart_needs_uploads"),
    # started before migration 0072
    ({"parameters": {"K": 3}, "request_parameters": None}, "not_restartable"),
])
def test_a_run_that_cannot_be_replayed_is_not_restarted(client, video, enqueued_tasks, cancel_messages, fields,
                                                         error_type):
    old = make_run(video, type="team_clustering", status=PluginRun.STATUS_RUNNING, **fields)

    r = restart(client, old.id.hex, {"K": 3})

    assert (r.status_code, r.json()["type"]) == (409, error_type)
    assert PluginRun.objects.filter(id=old.id).exists()
    assert enqueued_runs(enqueued_tasks) == []
    assert cancel_messages == []


def test_a_run_that_unfinished_runs_depend_on_is_not_restarted(client, video, enqueued_tasks, cancel_messages):
    tracker = make_run(video, type="object_tracker", status=PluginRun.STATUS_RUNNING, request_parameters={"_files": {}})
    waiting = make_run(video, type="team_clustering", status=PluginRun.STATUS_WAITING,
                       parameters={"object_tracker_id": tracker.id.hex})

    r = restart(client, tracker.id.hex, {})

    assert r.status_code == 409
    assert r.json()["type"] == "run_has_dependents"
    assert r.json()["plugin_run_ids"] == [waiting.id.hex]
    assert PluginRun.objects.filter(id=tracker.id).exists()
    assert enqueued_runs(enqueued_tasks) == []
    assert cancel_messages == []


def test_finished_dependents_do_not_block_a_restart(client, video, enqueued_tasks, cancel_messages):
    tracker = make_run(video, type="object_tracker", status=PluginRun.STATUS_ERROR, request_parameters={"_files": {}})
    make_run(video, type="team_clustering", status=PluginRun.STATUS_DONE,
             parameters={"object_tracker_id": tracker.id.hex})
    make_run(video, type="osnet_reid", status=PluginRun.STATUS_ERROR,
             parameters={"object_tracker_id": tracker.id.hex})

    r = restart(client, tracker.id.hex, {})

    assert r.status_code == 200


def test_an_undeployed_plugin_is_not_restarted(client, video, enqueued_tasks, cancel_messages, deployed_ray_plugins):
    old = running(new_run(client, "team_clustering", video, {"K": 3}))
    deployed_ray_plugins.clear()

    r = restart(client, old.id.hex, {"K": 4})

    assert (r.status_code, r.json()["type"]) == (400, "plugin_unavailable")
    assert PluginRun.objects.filter(id=old.id).exists()


def test_parameters_may_only_refer_to_readable_objects(client, video, enqueued_tasks, cancel_messages):
    old = running(new_run(client, "team_clustering", video, {"K": 3}))
    foreign = make_run(make_video(make_user("bob")), type="object_tracker", status=PluginRun.STATUS_DONE)

    r = restart(client, old.id.hex, {"object_tracker_id": foreign.id.hex})

    assert r.status_code == 400
    assert "object_tracker_id" in r.json()["errors"]
    assert PluginRun.objects.filter(id=old.id).exists()


def test_uploads_cannot_be_smuggled_in_through_the_parameters(client, video, enqueued_tasks, cancel_messages):
    """'_files' carries server-side paths; only plugin/run/new sets it, from real uploads."""
    old = running(new_run(client, "team_clustering", video, {"K": 3}))
    enqueued_tasks.clear()

    restart(client, old.id.hex, {"K": 3, "_files": {"positions": {"value": "x.csv", "path": "/etc/passwd"}}})

    [payload] = enqueued_runs(enqueued_tasks)
    assert payload["parameters"]["_files"] == {}


@pytest.mark.parametrize("run_id", ["not-a-uuid", "0" * 32, None])
def test_an_unknown_run_is_not_found(client, video, run_id):
    r = restart(client, run_id)
    assert (r.status_code, r.json()["type"]) == (404, "not_exist")


def test_another_users_run_is_not_found_and_kept(db, client, enqueued_tasks, cancel_messages):
    bob_run = make_run(make_video(make_user("bob")), type="team_clustering", status=PluginRun.STATUS_RUNNING,
                       request_parameters={"K": 3, "_files": {}})
    client.force_login(make_user("rita", role="researcher"))

    r = restart(client, bob_run.id.hex)

    assert r.status_code == 404
    assert PluginRun.objects.filter(id=bob_run.id).exists()
    assert cancel_messages == []


def test_an_admin_restarts_another_users_run(db, client, enqueued_tasks, cancel_messages):
    bob_video = make_video(make_user("bob"))
    bob_run = make_run(bob_video, type="team_clustering", status=PluginRun.STATUS_RUNNING,
                       request_parameters={"K": 3, "_files": {}})
    client.force_login(make_user("adam", role="admin"))

    r = restart(client, bob_run.id.hex, {"K": 4})

    assert r.status_code == 200
    assert PluginRun.objects.get(id=r.json()["plugin_run_id"]).video == bob_video
    assert not PluginRun.objects.filter(id=bob_run.id).exists()


def test_the_run_entry_carries_its_submitted_parameters(client, video):
    """So a run form can be prefilled for a restart."""
    run = new_run(client, "team_clustering", video, {"K": 4})
    assert run.to_dict()["request_parameters"] == {"K": 4, "_files": {}}
