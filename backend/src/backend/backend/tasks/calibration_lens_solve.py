import json
import logging
from typing import Dict, List, Optional

from backend.models import PluginRun, Video
from backend.plugin_manager import PluginManager
from backend.utils.lens import angular_snapshot
from backend.utils.pitch import soccer_fits
from backend.utils.task import TaskFailure
from .calibration_static_dlt import CalibrationStaticDlt
from ..utils.analyser_client import TaskAnalyserClient


logger = logging.getLogger(__name__)

# solver parameters passed through to the calibration_lens_solve analyser plugin when set
SOLVER_PARAMETERS = ("num_frames", "rounds", "poly_degree", "outlier_px", "first_round_outlier_px")

# Reasons the lens solver does not apply to a video at all. Only for these is the homography fitted without lens
# correction (with a notice): there is nothing better. When the solver applies but finds no usable lens, the run
# fails and asks for more or better-spread clicks instead: those click sets are exactly the ones a plain DLT gets
# badly wrong too (a median ground error of ~5 m on the DSHS recordings, against ~0.5 m with a solved lens).
NOT_APPLICABLE = (
    "video_resolution_unknown", "unsupported_sport", "pitch_too_small", "camera_not_static", "camera_motion_unknown",
)
CLICK_ADVICE = (
    "Place at least {required} different keypoints spread over the visible pitch, including near the image edges "
    "and close to the camera, and run the calibration again."
)


@PluginManager.export_plugin("calibration_lens_solve")
class CalibrationLensSolve(CalibrationStaticDlt):
    """The static DLT calibration with the lens chosen in this order: the video's lens profile, a lens
    self-calibrated from the clicks and markings, or, only where the solver does not apply (``NOT_APPLICABLE``),
    none (plain DLT, with a ``lens_notice``). A solver that applies but finds no usable lens fails the run, asking for
    more or better-spread clicks. See docs/components/backend/calibration.md (Lens solve)."""

    dlt_progress_range = (0.9, 1.0)
    MIN_KEYPOINTS = 6

    # the lens solve runs first, then the inherited homography fit
    ray_plugins = ("calibration_lens_solve", "calibration_static_dlt")

    def __call__(self, parameters: Dict, **kwargs):
        self.solver_parameters = {k: parameters[k] for k in SOLVER_PARAMETERS if parameters.get(k) is not None}
        return super().__call__(parameters, **kwargs)

    def lens_intrinsics(
        self,
        client: TaskAnalyserClient,
        video_db: Optional[Video],
        keypoints: List[Dict],
        field_length: float,
        field_width: float,
        sport: Optional[str],
        plugin_run: Optional[PluginRun],
    ) -> Optional[Dict]:
        """The video's lens profile if it has one, else the lens solved from the video. None (a pinhole fit, with
        ``self.lens_notice`` saying why) only where the solver does not apply; otherwise a lens that can't be solved
        fails the run (``lens_unusable``)."""
        self.lens_from_profile = video_db is not None and video_db.lens_profile is not None
        if self.lens_from_profile:
            logger.info(f"Video {video_db.id}: using its lens profile, the lens solver is not run")
            return super().lens_intrinsics(
                client, video_db, keypoints, field_length, field_width, sport, plugin_run
            )
        try:
            return self.solve_lens(client, video_db, keypoints, field_length, field_width, sport, plugin_run)
        except TaskFailure as failure:
            self.lens_notice = self.lens_unusable(failure, video_db, plugin_run)
        except Exception:
            logger.exception(
                f"Calibration of video {video_db.id if video_db else None}: the lens solver crashed"
            )
            self.lens_notice = self.lens_unusable(
                TaskFailure("lens_solver_failed", "The lens solver crashed on these keypoints"),
                video_db,
                plugin_run,
            )
        return None

    def lens_unusable(
        self, failure: TaskFailure, video_db: Optional[Video], plugin_run: Optional[PluginRun]
    ) -> Dict:
        """Where the solver does not apply (``NOT_APPLICABLE``), fall back to a fit without lens correction and
        return the ``lens_notice`` for it; otherwise raise the failure that ends the run (``click_failure``).
        docs/components/backend/calibration.md (Lens solve)."""
        if getattr(self, "lens_from_profile", False):
            return super().lens_unusable(failure, video_db, plugin_run)
        if failure.type not in NOT_APPLICABLE:
            raise self.click_failure(failure, plugin_run)
        # a run the user deleted meanwhile is cancelled, not fallen back
        if plugin_run is not None and not PluginRun.objects.filter(id=plugin_run.id).exists():
            raise failure
        notice = failure.to_dict()
        logger.warning(
            f"Calibration of video {video_db.id if video_db else None}: the lens solver does not apply "
            f"({notice['type']}: {notice.get('message')}), fitting without lens correction"
        )
        return notice

    def click_failure(self, failure: TaskFailure, plugin_run: Optional[PluginRun]) -> TaskFailure:
        """The failure a run ends with when the lens solver applies but found no usable lens. A failed analyser
        call (a timeout, say) keeps its own reason, which more clicks would not fix; everything else asks for more or
        better-spread clicks, with the solver's own explanation as ``reason``."""
        prior = plugin_run.failure_reason if plugin_run is not None else None
        if prior:
            return TaskFailure(prior["type"], prior.get("message") or failure.message, **(prior.get("details") or {}))
        advice = CLICK_ADVICE.format(required=self.MIN_KEYPOINTS)
        if failure.type == "not_enough_keypoints":
            return TaskFailure(failure.type, f"{failure.message}. {advice}", **failure.details)
        reason = failure.details.get("reason") or failure.message
        return TaskFailure(
            "lens_solver_failed",
            f"No lens could be fitted from the placed keypoints ({reason}). {advice}",
            reason=reason,
            required=self.MIN_KEYPOINTS,
        )

    def solve_lens(
        self,
        client: TaskAnalyserClient,
        video_db: Optional[Video],
        keypoints: List[Dict],
        field_length: float,
        field_width: float,
        sport: Optional[str],
        plugin_run: Optional[PluginRun],
    ) -> Optional[Dict]:
        """The lens solved from the clicks and the painted markings; raises TaskFailure when it can't be."""
        if video_db is None or not video_db.width or not video_db.height:
            raise TaskFailure(
                "video_resolution_unknown", "The lens solver needs the calibration asset's video and its resolution"
            )
        if sport != "soccer":
            raise TaskFailure(
                "unsupported_sport", f"The lens solver only supports soccer pitches, not '{sport}'", sport=sport
            )
        if not soccer_fits(field_length, field_width):
            raise TaskFailure(
                "pitch_too_small",
                f"A {field_length} x {field_width} m pitch is too small for the standard markings the solver fits",
                field_length=field_length,
                field_width=field_width,
            )
        # The markings are detected in frames across the whole video, so only a camera confirmed as static
        # qualifies; one that isn't classified (yet) is not guessed at.
        motion = video_db.camera_motion
        if motion in (Video.CAMERA_MOTION_PAN, Video.CAMERA_MOTION_ZOOM, Video.CAMERA_MOTION_PAN_ZOOM):
            raise TaskFailure(
                "camera_not_static",
                f"The lens solver needs a static camera, the video was classified as '{motion}'",
                camera_motion=motion,
            )
        if motion != Video.CAMERA_MOTION_STATIC:
            raise TaskFailure(
                "camera_motion_unknown",
                f"The lens solver needs a static camera, the video's camera motion is '{motion}'",
                camera_motion=motion,
            )
        # Several annotated frames can carry the same keypoint more than once; those repeats are extra
        # observations of one pitch point, so the minimum counts the different keypoints.
        distinct_keypoints = {k["name"] for k in keypoints}
        if len(distinct_keypoints) < self.MIN_KEYPOINTS:
            raise TaskFailure(
                "not_enough_keypoints",
                f"The lens calibration needs at least {self.MIN_KEYPOINTS} different keypoints on the pitch "
                f"template, got {len(distinct_keypoints)} ({len(keypoints)} click(s) in total)",
                count=len(distinct_keypoints),
                required=self.MIN_KEYPOINTS,
            )

        video_id = self.upload_video(client, video_db)
        result = self.run_analyser(
            client,
            "calibration_lens_solve",
            parameters={
                "keypoints": json.dumps(keypoints),
                "field_length": field_length,
                "field_width": field_width,
                **self.solver_parameters,
            },
            inputs={"video": video_id},
            downloads=["lens"],
            progress_range=(0.0, 0.9),
        )
        if result is None:
            # the analyser call itself failed (crash, timeout, gRPC error): it does not pass on why
            raise TaskFailure("lens_solver_failed", "The lens solver could not fit a lens to this video")
        with result[1]["lens"] as data:
            # solver reports metrics it could not measure (e.g. the arc RMS when no arc was detected) as
            # NaN, which Python's json accepts but Postgres' jsonb rejects: store them as null.
            solver_result = json.loads(data.text, parse_constant=lambda _: None)
        if solver_result.get("failure"):
            # the solver ran but found no usable lens; its message says what was missing
            failure = solver_result["failure"]
            raise TaskFailure(
                failure.get("type") or "lens_solver_failed",
                f"No lens could be fitted from the placed keypoints: {failure.get('message')}",
                reason=failure.get("message"),
            )

        snapshot = angular_snapshot(solver_result, video_db.width, video_db.height)
        solver = snapshot["solver"]

        def fmt(value, digits):
            return "n/a" if value is None else f"{value:.{digits}f}"

        logger.info(
            f"Video {video_db.id}: lens solved in {len(solver['rounds'] or [])} round(s) from "
            f"{len(solver['markings'] or [])} marking(s) (dropped: {solver['dropped_markings'] or 'none'}), "
            f"line RMS {fmt(solver['line_rms_px'], 2)} px, pose RMSE {fmt(solver['pose_rmse_px'], 2)} px, "
            f"horizontal FoV {fmt(solver['horizontal_fov_deg'], 1)} deg"
        )
        return snapshot
