"""``pose.fit_multistart`` fits every start focal length both from the homography decomposition and from an SQPnP
pose. From the decomposition alone, a low camera looking along the pitch, or few clicks (4-6), often end in a basin
the fit cannot leave: non-physical, or physical but useless (f ~ 1e5 px, the camera kilometres away). A fallback that
ran SQPnP only when nothing was physical missed the second kind (trak-lab ``reports/pose_starts.py``: at 4 clicks
it found a plausible pose in 87 % of the cases, SQPnP at every start in 95 %).

The scenario: a camera 4 m above the ground, 10 m behind the goal line of a 105 x 68 m pitch, looking along it.
The decomposition start is simulated as failing (every ``fit`` from it non-physical) or as converging to a far,
telephoto camera."""
import numpy as np

from inference_ray.calib import pose
from inference_ray.calib.camera import pinhole_project

F, PP = 1400.0, np.array([959.5, 539.5])
C_TRUE = np.array([-62.5, 0.0, -4.0])            # z points down: the camera is above the ground
PIT = np.array([[-52.5, -34.0], [-52.5, 34.0], [-36.0, -20.16], [-36.0, 20.16], [-47.0, -9.16], [-47.0, 9.16],
                [0.0, -34.0], [0.0, 34.0], [0.0, 0.0], [-41.5, 0.0], [-20.0, -34.0], [-20.0, 34.0]])


def _look_at(C: np.ndarray, target: np.ndarray) -> np.ndarray:
    """World -> camera rotation: camera z towards ``target``, camera y towards the ground (world +z)."""
    z = (target - C) / np.linalg.norm(target - C)
    x = np.cross(np.array([0.0, 0.0, 1.0]), z)
    x /= np.linalg.norm(x)
    return np.stack([x, np.cross(z, x), z])


R_TRUE = _look_at(C_TRUE, np.array([-10.0, 0.0, 0.0]))
X = np.c_[PIT, np.zeros(len(PIT))]
IMG = pinhole_project(R_TRUE, C_TRUE, F, PP, X)[0]
R_BAD, C_BAD = np.eye(3), np.array([-45.0, 0.0, -1.0])   # a decomposition start inside the goal area


def _from_bad_start(result):
    """``fit`` that, from the bad start, does ``result()`` instead of fitting."""
    real_fit = pose.fit

    def fit(img, pit, pp, R0, C0, f0):
        if np.array_equal(R0, R_BAD):
            return result()
        return real_fit(img, pit, pp, R0, C0, f0)
    return fit


def _assert_true_pose(s):
    assert s is not None
    assert abs(s["f"] - F) / F < 1e-3
    assert np.linalg.norm(s["C"] - C_TRUE) < 0.05
    assert pose.rms(s["res"]) < 0.1


def test_scenario_is_physical():
    assert (pinhole_project(R_TRUE, C_TRUE, F, PP, X)[1][:, 2] > 0).all()


def test_sqpnp_recovers_pose_when_decomposition_start_is_non_physical(monkeypatch):
    def non_physical():
        raise ValueError("non-physical solution")

    monkeypatch.setattr(pose, "fit", _from_bad_start(non_physical))
    _assert_true_pose(pose.fit_multistart(IMG, PIT, PP, R_BAD, C_BAD, 1000.0))


def test_sqpnp_wins_over_a_physical_but_wrong_basin(monkeypatch):
    def far_telephoto():
        C = np.array([-4000.0, 0.0, -250.0])
        return dict(f=1e5, R=R_TRUE, C=C, res=np.full(len(PIT), 5.0), cost=1e3)

    monkeypatch.setattr(pose, "fit", _from_bad_start(far_telephoto))
    _assert_true_pose(pose.fit_multistart(IMG, PIT, PP, R_BAD, C_BAD, 1000.0))


def test_sqpnp_is_tried_even_when_the_decomposition_start_is_physical(monkeypatch):
    calls = []
    real = pose.sqpnp_start
    monkeypatch.setattr(pose, "sqpnp_start", lambda *a: calls.append(1) or real(*a))
    _assert_true_pose(pose.fit_multistart(IMG, PIT, PP, R_TRUE, C_TRUE, F))
    assert len(calls) == len(pose.F_MULTI_START)


def test_sqpnp_start_needs_three_points():
    assert pose.sqpnp_start(IMG[:2], PIT[:2], PP, F) is None


def test_none_when_every_start_fails(monkeypatch):
    def fit(*_args, **_kwargs):
        raise ValueError("non-physical solution")

    monkeypatch.setattr(pose, "fit", fit)
    assert pose.fit_multistart(IMG, PIT, PP, R_BAD, C_BAD, 1000.0) is None
