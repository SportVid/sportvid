"""The angular lens is fitted in one direction, ``r_u = tan(undist_poly(r_d))``; projecting pitch points into the
video needs its inverse. ``dist_poly``, a polynomial refit of that inverse, is only approximate: used on its own it
put reprojected keypoints up to ~4 px off their clicks. Both the solver's lens and the backend's snapshot now invert
``undist_poly`` numerically, with ``dist_poly`` as the start only.

The scenario: a curved ``undist_poly`` (about 36 deg at the content corner of a 1920 x 1080 frame) and a
``dist_poly`` that is a deliberately poor inverse (a low-degree fit), so the exact inverse is visibly needed."""
import numpy as np
import pytest

from backend.utils import lens as backend_lens
from inference_ray.calib.lens import AngularLensModel, polyval

W, H = 1920, 1080
UNDIST_POLY = np.array([-0.35, 0.45, 0.0, 1.0, 0.0])        # theta(r_d), r_d normalised by the width
F_NEW = 900.0


def _poor_dist_poly() -> np.ndarray:
    """A degree-3 refit of the inverse ``theta -> r_d``: good near the centre, a few px off towards the corners."""
    r_d = np.linspace(0.0, 0.6, 200)
    theta = polyval(UNDIST_POLY, r_d)
    return np.r_[np.polyfit(theta, r_d, 3)[:-1], 0.0]


def _solver_lens() -> AngularLensModel:
    K = np.array([[W, 0.0, (W - 1) / 2.0], [0.0, W, (H - 1) / 2.0], [0.0, 0.0, 1.0]])
    K_new = np.array([[F_NEW, 0.0, 1500.0], [0.0, F_NEW, 900.0], [0.0, 0.0, 1.0]])
    return AngularLensModel(undist_poly=UNDIST_POLY, dist_poly=_poor_dist_poly(), K=K, size=(W, H), K_new=K_new,
                            size_new=(3000, 1800))


def _snapshot() -> dict:
    K = [[float(W), 0.0, W / 2.0], [0.0, float(W), H / 2.0], [0.0, 0.0, 1.0]]
    K_new = [[F_NEW, 0.0, W / 2.0], [0.0, F_NEW, H / 2.0], [0.0, 0.0, 1.0]]
    return {"model": backend_lens.MODEL_ANGULAR, "width": W, "height": H, "camera_matrix": K,
            "camera_matrix_undistorted": K_new, "undist_poly": UNDIST_POLY.tolist(),
            "dist_poly": _poor_dist_poly().tolist()}


def _frame_grid() -> np.ndarray:
    """Frame px over the whole frame, corners included."""
    xs, ys = np.meshgrid(np.linspace(0, W - 1, 33), np.linspace(0, H - 1, 19))
    return np.c_[xs.ravel(), ys.ravel()]


def test_dist_poly_alone_misses_the_lens():
    """Control: the scenario needs the exact inverse; the refit alone is px off towards the corners."""
    lens = _solver_lens()
    grid = _frame_grid()
    n = (lens.undistort_points(grid) - lens.K_new[:2, 2]) / lens.K_new[0, 0]
    r_u = np.linalg.norm(n, axis=1)
    r_d = polyval(lens.dist_poly, np.arctan(r_u))
    approx = n * np.divide(r_d, r_u, out=np.ones_like(r_u), where=r_u > 1e-12)[:, None] * W + lens.K[:2, 2]
    assert np.max(np.linalg.norm(approx - grid, axis=1)) > 1.0


def test_solver_lens_distort_inverts_undistort_exactly():
    lens = _solver_lens()
    grid = _frame_grid()
    back = lens.distort_points(lens.undistort_points(grid))
    assert np.max(np.linalg.norm(back - grid, axis=1)) < 1e-6


@pytest.mark.parametrize("points", [
    pytest.param(_frame_grid() / [W, H], id="whole_frame"),
    pytest.param(np.array([[0.5, 0.5]]), id="centre"),
])
def test_snapshot_distort_inverts_undistort_exactly(points):
    """The backend's pitch -> video direction (``distort_with_snapshot``) lands back on the undistorted point."""
    snapshot = _snapshot()
    back = backend_lens.distort_with_snapshot(backend_lens.undistort_with_snapshot(points, snapshot), snapshot)
    assert np.max(np.linalg.norm((back - points) * [W, H], axis=1)) < 1e-6


def test_snapshot_without_dist_poly_still_inverts():
    """``dist_poly`` is only the Newton start: a snapshot without it maps the same."""
    snapshot = _snapshot()
    points = _frame_grid() / [W, H]
    und = backend_lens.undistort_with_snapshot(points, snapshot)
    back = backend_lens.distort_with_snapshot(und, {k: v for k, v in snapshot.items() if k != "dist_poly"})
    assert np.max(np.linalg.norm((back - points) * [W, H], axis=1)) < 1e-6
