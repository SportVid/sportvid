"""Lens models on the content frame: the angular polynomial the solver fits and the pinhole it starts from."""
from dataclasses import dataclass, field
from typing import Any, Dict, Optional, Tuple

import numpy as np

_R_SCAN = np.linspace(0.0, 4.0, 8001)        # normalized distorted radii scanned by ``angular_range``


def even(x: float) -> int:
    """``x`` rounded to the nearest even integer (canvas sizes)."""
    return int(round(x / 2.0)) * 2


def polyval(poly: np.ndarray, x: np.ndarray) -> np.ndarray:
    """Horner's method; ``poly`` in descending order: ``poly[0] x^n + ... + poly[n]``."""
    result = np.full_like(x, poly[0], dtype=np.float64)
    for c in poly[1:]:
        result = x * result + c
    return result


def remove_angular(points: np.ndarray, undist_poly: np.ndarray) -> np.ndarray:
    """centerd, width-normalized distorted points -> undistorted. ``r_u = tan(poly(r_d))``."""
    r_d = np.linalg.norm(points, axis=-1, keepdims=True)
    r_u = np.tan(polyval(undist_poly, r_d))
    scale = np.divide(r_u, r_d, out=np.ones_like(r_d), where=r_d > 1e-10)
    return scale * points


def angular_range(undist_poly: np.ndarray) -> Tuple[float, float]:
    """``(r_max, theta_max)``: the distorted radius (normalized) up to which ``theta = undist_poly(r_d)`` keeps
    increasing and stays below 90 deg, and the ray angle there. Past it the lens has no inverse."""
    th = polyval(undist_poly, _R_SCAN)
    bad = np.flatnonzero(~np.isfinite(th[1:]) | (np.diff(th) <= 0) | (th[1:] >= np.pi / 2))
    k = int(bad[0]) if bad.size else len(_R_SCAN) - 1
    return float(_R_SCAN[k]), float(th[k])


def invert_angular(theta: np.ndarray, undist_poly: np.ndarray, r_max: float, r0: Optional[np.ndarray] = None,
                   iterations: int = 60, tol: float = 1e-14) -> np.ndarray:
    """``r_d`` in ``[0, r_max]`` with ``undist_poly(r_d) = theta``: safeguarded Newton (a step leaving the bracket
    is replaced by bisection) from ``r0``. ``undist_poly`` increases on ``[0, r_max]`` (``angular_range``), so the
    root is unique; angles past ``theta_max`` end at ``r_max``."""
    theta = np.asarray(theta, dtype=np.float64)
    deriv = np.polyder(undist_poly)
    lo, hi = np.zeros_like(theta), np.full_like(theta, r_max)
    r = np.clip(np.nan_to_num(r0, nan=0.5 * r_max) if r0 is not None else 0.5 * hi, 0.0, r_max)
    for _ in range(iterations):
        f = polyval(undist_poly, r) - theta
        lo, hi = np.where(f < 0, r, lo), np.where(f > 0, r, hi)
        df = polyval(deriv, r)
        with np.errstate(divide="ignore", invalid="ignore"):
            newton = r - f / df
        r_new = np.where(np.isfinite(newton) & (newton > lo) & (newton < hi), newton, 0.5 * (lo + hi))
        done = np.max(np.abs(r_new - r), initial=0.0) < tol
        r = r_new
        if done:
            break
    return r


@dataclass
class AngularLensModel:
    """The fitted direction is ``undist_poly`` (distorted -> undistorted). ``distort_points`` inverts it
    numerically; ``dist_poly``, a sampled polynomial refit of that inverse, only seeds the iteration: on its own
    it missed the lens by up to ~4 px, which showed as reprojected keypoints well off their clicks."""
    undist_poly: np.ndarray             # (poly_degree + 1,) descending; r_u = tan(poly(r_d))
    dist_poly: np.ndarray               # its approximate re-fit inverse, r_d ~ poly(arctan(r_u)): Newton start only
    K: np.ndarray                       # (3, 3) source (distorted) intrinsics, content px (fx=fy=width)
    size: Tuple[int, int]               # (W, H) of the content frame
    K_new: np.ndarray                   # (3, 3) intrinsics of the undistorted pinhole image
    size_new: Tuple[int, int]           # (W, H) of the undistorted image
    meta: Dict[str, Any] = field(default_factory=dict)

    def undistort_points(self, pts: np.ndarray) -> np.ndarray:
        """Distorted content px -> undistorted pinhole px (``K_new`` frame)."""
        p = np.asarray(pts, dtype=np.float64).reshape(-1, 2)
        n = (p - self.K[:2, 2]) / self.K[0, 0]
        u = remove_angular(n, self.undist_poly)
        return u * self.K_new[0, 0] + self.K_new[:2, 2]

    def distort_points(self, pts: np.ndarray) -> np.ndarray:
        """Undistorted pinhole px (``K_new`` frame) -> distorted content px: the exact inverse of
        ``undistort_points`` up to ``max_ray_angle`` (rays past it end on the fold radius)."""
        p = np.asarray(pts, dtype=np.float64).reshape(-1, 2)
        n = (p - self.K_new[:2, 2]) / self.K_new[0, 0]
        r_u = np.linalg.norm(n, axis=1)
        theta = np.arctan(r_u)
        r_max, _ = self._range
        r_d = invert_angular(theta, self.undist_poly, r_max, r0=polyval(self.dist_poly, theta))
        slope0 = float(self.undist_poly[-2]) or 1.0                 # r_d / r_u at the center
        scale = np.divide(r_d, r_u, out=np.full_like(r_u, 1.0 / slope0), where=r_u > 1e-12)
        return n * scale[:, None] * self.K[0, 0] + self.K[:2, 2]

    def max_ray_angle(self) -> float:
        """Largest ray angle (rad) up to which ``undist_poly`` is one-to-one (``angular_range``): beyond it the
        model folds rays back towards the image center, so projections there must be rejected."""
        return self._range[1]

    @property
    def _range(self) -> Tuple[float, float]:
        key = self.undist_poly.tobytes()
        if getattr(self, "_range_cache", (None,))[0] != key:
            self._range_cache = (key, angular_range(self.undist_poly))
        return self._range_cache[1]

    def to_dict(self) -> Dict[str, Any]:
        return dict(type="angular", undist_poly=self.undist_poly.tolist(), dist_poly=self.dist_poly.tolist(),
                    K=self.K.tolist(), size=list(self.size), K_new=self.K_new.tolist(),
                    size_new=list(self.size_new), meta=self.meta)


class PinholeLens:
    """No distortion at all; same interface as ``AngularLensModel``. f = half the content width."""

    def __init__(self, size: Tuple[int, int]):
        w, h = size
        self.size = self.size_new = (int(w), int(h))
        self.K = self.K_new = np.array([[0.5 * w, 0, (w - 1) / 2.0], [0, 0.5 * w, (h - 1) / 2.0], [0, 0, 1.0]])
        self.meta = dict(pinhole=True)

    def undistort_points(self, pts):
        return np.asarray(pts, dtype=np.float64).reshape(-1, 2)

    distort_points = undistort_points

    @staticmethod
    def max_ray_angle() -> float:
        return np.pi / 2
