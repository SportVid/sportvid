"""``pose.fit_multistart`` falls back to a perspective-n-point start when no homography start gives a physical
solution: a low camera looking along the pitch gives a homography whose decomposition lands far from the true pose
(inside the goal area), and the fit cannot leave that basin. Ported from trak's ``fitting/pose.py``.

The scenario: a camera 4 m above the ground, 10 m behind the goal line of a 105 x 68 m pitch, looking along it.
The homography start is simulated as failing (every ``fit`` from it is non-physical)."""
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
R_BAD, C_BAD = np.eye(3), np.array([-45.0, 0.0, -1.0])   # a start inside the goal area


def test_scenario_is_physical():
    assert (pinhole_project(R_TRUE, C_TRUE, F, PP, X)[1][:, 2] > 0).all()


def test_pnp_fallback_recovers_pose_when_homography_start_fails(monkeypatch):
    real_fit = pose.fit

    def fit(img, pit, pp, R0, C0, f0):
        if np.array_equal(R0, R_BAD):
            raise ValueError("non-physical solution")
        return real_fit(img, pit, pp, R0, C0, f0)

    monkeypatch.setattr(pose, "fit", fit)
    s = pose.fit_multistart(IMG, PIT, PP, R_BAD, C_BAD, 1000.0)
    assert s is not None
    assert abs(s["f"] - F) / F < 1e-3
    assert np.linalg.norm(s["C"] - C_TRUE) < 0.05
    assert pose.rms(s["res"]) < 0.1


def test_no_pnp_when_homography_start_is_physical(monkeypatch):
    called = []
    monkeypatch.setattr(pose.cv2, "solvePnP", lambda *a, **k: called.append(1))
    s = pose.fit_multistart(IMG, PIT, PP, R_TRUE, C_TRUE, F)
    assert s is not None and not called


def test_none_when_every_start_fails(monkeypatch):
    def fit(*a, **k):
        raise ValueError("non-physical solution")

    monkeypatch.setattr(pose, "fit", fit)
    assert pose.fit_multistart(IMG, PIT, PP, R_BAD, C_BAD, 1000.0) is None
