"""calibration_lens_solve falls back to a plain DLT+RANSAC fit (pinhole, no lens correction) only where the lens solver
does not apply to the video (another sport, a moving camera, ...), and records why on the calibration
(Calibration.lens_notice). Where the solver applies but finds no usable lens -- too few keypoints, a lens the clicks
can't pin down -- the run fails and asks for more or better-spread keypoints: on such clicks a plain DLT is far off
too (~5 m median ground error on the DSHS recordings), so a silent fallback would hand out a wrong calibration."""
import json
from contextlib import contextmanager
from types import SimpleNamespace

import numpy as np
import pytest

from backend.models import Calibration, CalibrationAssets, LensProfile, PluginRun, PointCorrespondence, Video
from backend.utils.task import TaskFailure
from tests.factories import make_run, make_user, make_video, run_plugin_now


@pytest.fixture
def video(db):
    return make_video(make_user("owner"), camera_motion=Video.CAMERA_MOTION_STATIC)


@pytest.fixture(autouse=True)
def grpc_settings(settings):
    settings.GRPC_HOST, settings.GRPC_PORT = "localhost", 1


@pytest.fixture
def lens_profile(db):
    return LensProfile.objects.create(
        key="test", name="Test lens", group="g", brand="b", model="m", calib_width=1920, calib_height=1080,
        camera_matrix=[[1000.0, 0.0, 960.0], [0.0, 1000.0, 540.0], [0.0, 0.0, 1.0]],
        distortion_coeffs=[0.01, 0.0, 0.0, 0.0], raw={},
    )


@contextmanager
def _data(**fields):
    yield SimpleNamespace(**fields)


def _asset(video):
    """An asset of 4 placed points that no pitch model resolves (so the lens solver has no keypoints)."""
    asset = CalibrationAssets.objects.create(owner=video.owner, video=video, name="cal", sport="soccer")
    for i, (vx, vy, px, py) in enumerate([(0.1, 0.2, 0.0, 0.0), (0.9, 0.2, 1.0, 0.0),
                                          (0.9, 0.8, 1.0, 1.0), (0.1, 0.8, 0.0, 1.0)]):
        PointCorrespondence.objects.create(
            calibration_asset=asset, name=f"p{i}", video_coords_rel=[{"x": vx, "y": vy}],
            comp_area_coords_rel=[{"x": px, "y": py}],
        )
    return asset


def _fake_dlt(monkeypatch, task_cls):
    """Answer the homography fit without an analyser; any other analyser call is a test failure."""
    calls = []

    def run_analyser(self, client, analyser, **kwargs):
        calls.append((analyser, kwargs))
        assert analyser == "calibration_static_dlt"
        return None, {"homography": _data(y=np.eye(3))}

    monkeypatch.setattr(task_cls, "run_analyser", run_analyser)
    return calls


@pytest.mark.parametrize(
    "motion, notice",
    [
        pytest.param(Video.CAMERA_MOTION_PAN, "camera_not_static", id="panning"),
        # not classified (yet): the solver isn't guessed at either
        pytest.param(Video.CAMERA_MOTION_UNKNOWN, "camera_motion_unknown", id="unknown_motion"),
        pytest.param(None, "camera_motion_unknown", id="unclassified"),
    ],
)
def test_where_the_solver_does_not_apply_it_falls_back_to_a_pinhole_fit_with_a_notice(video, monkeypatch, motion, notice):
    """No lens profile and a video the solver can't run on: the run still succeeds, fitted on the raw clicks, and
    the calibration says why no lens was used."""
    from backend.tasks.calibration_lens_solve import CalibrationLensSolve

    video.camera_motion = motion
    video.save()
    calls = _fake_dlt(monkeypatch, CalibrationLensSolve)
    asset = _asset(video)
    run = run_plugin_now(video, "calibration_lens_solve", {"calibration_id": asset.id.hex})

    assert run.status == PluginRun.STATUS_DONE
    assert run.failure_reason is None
    # the clicks reach the homography fit unchanged
    src = [p["src"] for p in json.loads(calls[0][1]["parameters"]["point_correspondences"])]
    assert {(s["x"], s["y"]) for s in src} == {(0.1, 0.2), (0.9, 0.2), (0.9, 0.8), (0.1, 0.8)}

    calibration = Calibration.objects.get(calibration_asset=asset)
    assert calibration.lens_intrinsics is None
    assert calibration.lens_notice["type"] == notice
    assert calibration.to_dict()["lens_notice"] == calibration.lens_notice
    assert calibration.to_dict()["lens_model"] is None


def test_too_few_keypoints_fail_the_run_and_ask_for_more(video, monkeypatch):
    """A static soccer camera with fewer than 6 keypoints: no silent pinhole fit, the run fails and says what to do."""
    from backend.tasks.calibration_lens_solve import CalibrationLensSolve

    video.camera_motion = Video.CAMERA_MOTION_STATIC
    video.save()
    calls = _fake_dlt(monkeypatch, CalibrationLensSolve)
    asset = _asset(video)
    run = run_plugin_now(video, "calibration_lens_solve", {"calibration_id": asset.id.hex})

    assert run.status == PluginRun.STATUS_ERROR
    assert run.failure_reason["type"] == "not_enough_keypoints"
    assert run.failure_reason["details"]["required"] == 6
    assert "spread over the visible pitch" in run.failure_reason["message"]
    assert calls == []
    assert not Calibration.objects.filter(calibration_asset=asset).exists()


def test_lens_profile_comes_first(video, lens_profile, monkeypatch):
    """A lens profile the user picked is used as in the plain DLT; the solver isn't run, there is no notice."""
    from backend.tasks.calibration_lens_solve import CalibrationLensSolve

    video.lens_profile = lens_profile
    video.save()

    def solve_lens(self, *args):
        raise AssertionError("the solver must not run with a lens profile")

    monkeypatch.setattr(CalibrationLensSolve, "solve_lens", solve_lens)
    calls = _fake_dlt(monkeypatch, CalibrationLensSolve)
    asset = _asset(video)
    run = run_plugin_now(video, "calibration_lens_solve", {"calibration_id": asset.id.hex})

    assert run.status == PluginRun.STATUS_DONE
    calibration = Calibration.objects.get(calibration_asset=asset)
    assert calibration.lens_intrinsics["model"] == "opencv_fisheye"
    assert calibration.lens_notice is None
    # fitted on undistorted clicks
    src = [p["src"] for p in json.loads(calls[0][1]["parameters"]["point_correspondences"])]
    assert {(round(s["x"], 6), round(s["y"], 6)) for s in src} != {(0.1, 0.2), (0.9, 0.2), (0.9, 0.8), (0.1, 0.8)}


def test_lens_profile_that_leaves_too_few_points_fails(video, lens_profile, monkeypatch):
    """The picked profile is not dropped silently for a pinhole fit: the run fails as the plain DLT does."""
    from backend.tasks import calibration_static_dlt
    from backend.tasks.calibration_lens_solve import CalibrationLensSolve

    video.lens_profile = lens_profile
    video.save()
    monkeypatch.setattr(
        calibration_static_dlt, "undistort_with_snapshot", lambda points, lens: [[np.nan, np.nan]] * len(points)
    )
    _fake_dlt(monkeypatch, CalibrationLensSolve)
    asset = _asset(video)
    run = run_plugin_now(video, "calibration_lens_solve", {"calibration_id": asset.id.hex})

    assert run.status == PluginRun.STATUS_ERROR
    assert run.failure_reason["type"] == "not_enough_points_after_undistortion"
    assert not Calibration.objects.filter(calibration_asset=asset).exists()


def test_plain_dlt_has_no_notice(video, monkeypatch):
    """The notice belongs to the lens solver's fallback; the plain DLT never tries to solve a lens."""
    from backend.tasks.calibration_static_dlt import CalibrationStaticDlt

    _fake_dlt(monkeypatch, CalibrationStaticDlt)
    asset = _asset(video)
    assert run_plugin_now(video, "calibration_static_dlt", {"calibration_id": asset.id.hex}).status == PluginRun.STATUS_DONE
    assert Calibration.objects.get(calibration_asset=asset).lens_notice is None


def _solver_with_result(monkeypatch, solver_result):
    """A lens solve task whose Ray call answers ``solver_result`` (no video upload, no analyser)."""
    from backend.tasks.calibration_lens_solve import CalibrationLensSolve

    task = CalibrationLensSolve()
    task.solver_parameters = {}
    monkeypatch.setattr(task, "upload_video", lambda client, video: "video-id")
    monkeypatch.setattr(
        task, "run_analyser",
        lambda client, analyser, **kwargs: (None, {"lens": _data(text=json.dumps(solver_result))}),
    )
    return task


KEYPOINTS = [{"name": f"keypoint_{i}", "video": [0.1 * i, 0.5], "pitch": [10.0 * i, 34.0]} for i in range(6)]


def test_solver_failure_fails_the_run_with_its_reason_and_advice(video, monkeypatch):
    """The Ray plugin reports a lens it couldn't fit as a result carrying "failure": the run fails, keeping the
    solver's reason and asking for more or better-spread keypoints."""
    reason = "no physical camera pose from the clicks under the round-1 lens"
    task = _solver_with_result(monkeypatch, {"failure": {"type": "lens_solver_failed", "message": reason}})
    with pytest.raises(TaskFailure) as failure:
        task.lens_intrinsics(None, video, KEYPOINTS, 105.0, 68.0, "soccer", None)
    assert failure.value.type == "lens_solver_failed"
    assert failure.value.details == {"reason": reason, "required": 6}
    assert reason in failure.value.message and "spread over the visible pitch" in failure.value.message


def test_failed_analyser_call_keeps_its_own_reason(video):
    """A timed-out solver call marked the run with its reason; more keypoints wouldn't fix that, so the run fails
    with it rather than with the advice."""
    from backend.tasks.calibration_lens_solve import CalibrationLensSolve

    timeout = {"type": "analyser_timeout", "message": "...", "details": {"timeout_seconds": 5}}
    run = make_run(video, type="calibration_lens_solve", status=PluginRun.STATUS_ERROR, failure_reason=timeout)
    with pytest.raises(TaskFailure) as failure:
        CalibrationLensSolve().lens_unusable(TaskFailure("lens_solver_failed", "..."), video, run)
    assert failure.value.to_dict() == timeout


def test_deleted_run_does_not_fall_back(video):
    """A run the user deleted is cancelled, not fitted without a lens."""
    from backend.tasks.calibration_lens_solve import CalibrationLensSolve

    run = make_run(video, type="calibration_lens_solve", status=PluginRun.STATUS_RUNNING)
    PluginRun.objects.filter(id=run.id).delete()
    with pytest.raises(TaskFailure) as failure:
        CalibrationLensSolve().lens_unusable(TaskFailure("camera_not_static", "..."), video, run)
    assert failure.value.type == "camera_not_static"


def test_solved_lens_that_leaves_too_few_points_fails_the_run(video, monkeypatch):
    """A lens whose valid range excludes the clicks constrains too little: the run fails and asks for better-spread
    keypoints, like any other lens the solver can't make usable."""
    from backend.tasks import calibration_static_dlt
    from backend.tasks.calibration_lens_solve import CalibrationLensSolve

    monkeypatch.setattr(CalibrationLensSolve, "solve_lens", lambda self, *args: {"model": "angular"})
    monkeypatch.setattr(
        calibration_static_dlt, "undistort_with_snapshot", lambda points, lens: [[np.nan, np.nan]] * len(points)
    )
    _fake_dlt(monkeypatch, CalibrationLensSolve)
    asset = _asset(video)
    run = run_plugin_now(video, "calibration_lens_solve", {"calibration_id": asset.id.hex})

    assert run.status == PluginRun.STATUS_ERROR
    assert run.failure_reason["type"] == "lens_solver_failed"
    assert "valid range" in run.failure_reason["details"]["reason"]
    assert not Calibration.objects.filter(calibration_asset=asset).exists()
