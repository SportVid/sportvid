"""Ball tracker: picks at most one (active) ball per frame from the clip's ball detections.

Algorithm, parameters and the per-frame output: docs/components/inference/tracking.md (Ball tracker).
"""

import logging
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from .camera_motion import CameraMotion, apply_h, h_jacobian
from .tracker import Tracker

logger = logging.getLogger(__name__)

STATUS = ("none", "detected", "interpolated")
_CORNER_D2 = 4.0        # velocity change must exceed ~2 sigma of the one-sided estimates' uncertainty
_H = np.array([[1, 0, 0, 0], [0, 1, 0, 0]], dtype=np.float64)
_I2 = np.eye(2)
_I4 = np.eye(4)
_POS = np.diag([1.0, 1.0, 0.0, 0.0])

# link types on the global path
_START, _CONT, _RESUME, _RESTART = 0, 1, 2, 3

BALL_DIAMETER_M = 0.22     # size-5 ball: the ruler that turns metres into pixels
_SIZE_MIN_SAMPLES = 10     # confident candidates needed to measure the ball size from them alone
_SIZE_CELL_D = 2.0         # ball size: one vote per cell of this many diameters (a still object counts once)

# The configurable parameters and their defaults; the backend serializer (KalmanBallTrackerParamsSerializer) lets a
# request override a few of them. The unit is the key's suffix: _d ball diameters, _m metres, _mps m/s, _s seconds,
# _per_s per second; no suffix: unitless (docs/components/inference/tracking.md, Units, ball scale and motion model).
DEFAULTS: Dict[str, Any] = {
    "min_conf": 0.10, "init_conf": 0.40,
    # ---- gating (tracklets, continuation links)
    "gate_mps": 40.0, "gate_growth_mps": 20.0,
    # ---- eligibility of new chains, resume links
    "confirm_frames": 4, "tentative_resid_d": 0.9, "min_move_d": 3.0, "link_max_gap_s": 2.0, "reacquire_max_m": 13.3,
    "resume_max_gap_s": 30.0, "reacquire_m": 2.0,
    # ---- path search
    "det_reward": 2.0, "miss_cost_per_s": 6.0, "resume_cost": 3.0, "birth_cost": 6.0,
    # ---- motion / measurement model
    "vel_noise_mps": 21.9, "meas_d": 0.3,
    # ---- segment refinement
    "max_gap_s": 0.67, "outlier_d": 3.8, "corner_dv_mps": 5.0,
    # ---- decoy tracklets (left out of the path)
    "decoy_tracklets": True, "decoy_radius_d": 1.8, "decoy_min_span_s": 60.0, "decoy_min_share": 0.25,
    "decoy_short_span_s": 3.0, "decoy_clip_share": 0.5,
    # ---- below this decoding rate the ball is not tracked (``usable``)
    "min_fps": 10.0,
}

# fixed internals (not configurable, never tuned), same unit suffixes
FIXED: Dict[str, Any] = {
    "tracklet_max_missed_s": 5 / 30,  # unseen time before a tracklet ends
    "min_tracklet_len": 2,            # shorter tracklets are discarded unless one detection is >= init_conf
    "link_trim_max": 3,               # weak trailing detections a continuation may drop off its predecessor
    "lr_scale": 2.0,                  # log LR(conf) = lr_scale * (logit(conf) - logit(init_conf))
    "cam_fail_m": 2 / 3,              # position std added at a step whose camera estimate failed
    "vel_prior_mps": 30.0,            # velocity std of a new track: unknown, within ball speeds
    "kick_mps": 100.0,                # velocity std released at a kick corner: effectively unknown
}

# keys read as they are, not converted to pixels or frames
_PLAIN_KEYS = ("decoy_tracklets", "min_fps")

# suffix -> internal unit (px, frames, px / frame); ppm: pixels per metre, ball_px: ball diameter in px
_CONVERT = {
    "_d": lambda v, fps, ball_px, ppm: v * ball_px,                    # -> px
    "_m": lambda v, fps, ball_px, ppm: v * ppm,                        # -> px
    "_mps": lambda v, fps, ball_px, ppm: v * ppm / fps,                # -> px / frame
    "_s": lambda v, fps, ball_px, ppm: max(1, int(round(v * fps))),    # -> frames
    "_per_s": lambda v, fps, ball_px, ppm: v / fps,                    # -> per frame
}
# tracker config keys read by the Tracker base class (refiners)
_OTHER_KEYS = ("gta_link", "interpolation")


def to_internal(params: Dict[str, Any], fps: float, ball_px: float) -> Dict[str, Any]:
    """Parameters in physical units -> pixels and frames for a ball ``ball_px`` wide at ``fps``. The internal names
    drop the unit suffix and add ``_px`` to lengths (``gate_mps`` -> ``gate_px`` in px / frame, ``max_gap_s`` ->
    ``max_gap`` in frames, ``miss_cost_per_s`` -> ``miss_cost`` per frame); ``vel_noise_mps`` becomes ``q``, the
    process noise intensity in px^2 / frame^3. Unitless values stay."""
    fps, ball_px = float(fps), float(ball_px)
    ppm = ball_px / BALL_DIAMETER_M
    out: Dict[str, Any] = {}
    for key, v in params.items():
        if key == "vel_noise_mps":
            out["q"] = (float(v) * ppm) ** 2 / fps ** 3
            continue
        suffix = None if key in _PLAIN_KEYS else next(
            (x for x in ("_per_s", "_mps", "_d", "_m", "_s") if key.endswith(x)), None)
        if suffix is None:
            out[key] = v
            continue
        base = key[: -len(suffix)]
        name = base + "_px" if suffix in ("_d", "_m", "_mps") else base
        out[name] = _CONVERT[suffix](float(v), fps, ball_px, ppm)
    return out


def ball_size_px(candidates: Sequence[np.ndarray], init_conf: float) -> Optional[float]:
    """The ball's diameter in px, from the short side of the candidate boxes (motion blur lengthens a box along the
    motion only). Each place counts once: the candidates are grouped in cells ``_SIZE_CELL_D`` of their own size
    wide, and the result is the median over the cells' medians, so a still object detected in every frame (a spare
    ball, a marking) does not outvote the ball, which moves over many places. Uses the confident candidates (>=
    ``init_conf``), or all if fewer than ``_SIZE_MIN_SAMPLES`` are confident; ``None`` without candidates."""
    c = np.vstack([np.asarray(x, dtype=np.float64).reshape(-1, 5) for x in candidates]) if len(candidates) else \
        np.zeros((0, 5))
    if not len(c):
        return None
    conf = c[:, 4] >= init_conf
    if conf.sum() >= _SIZE_MIN_SAMPLES:
        c = c[conf]
    side = np.maximum(np.minimum(c[:, 2], c[:, 3]), 1e-6)
    cell = np.floor((c[:, :2] + c[:, 2:4] / 2.0) / (_SIZE_CELL_D * side)[:, None]).astype(np.int64)
    _, inv = np.unique(cell, axis=0, return_inverse=True)
    inv = inv.ravel()
    order = np.argsort(inv, kind="stable")
    groups = np.split(side[order], np.flatnonzero(np.diff(inv[order])) + 1)
    return float(np.median([np.median(g) for g in groups]))


# -- small helpers ------------------------------------------------------------
def _maha(y: np.ndarray, S: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """Squared Mahalanobis distance and log det for (..., 2) residuals and (..., 2, 2) covariances
    (closed form)."""
    a, b, c, d = S[..., 0, 0], S[..., 0, 1], S[..., 1, 0], S[..., 1, 1]
    det = np.maximum(a * d - b * c, 1e-12)
    y0, y1 = y[..., 0], y[..., 1]
    return (d * y0 * y0 - (b + c) * y0 * y1 + a * y1 * y1) / det, np.log(det)


def _logit(c) -> np.ndarray:
    c = np.clip(np.asarray(c, dtype=np.float64), 1e-4, 1 - 1e-4)
    return np.log(c / (1.0 - c))


def _pos_sigma(P: np.ndarray) -> np.ndarray:
    """Largest position std of (..., 4, 4) state covariances."""
    return np.sqrt(np.maximum(np.linalg.eigvalsh(P[..., :2, :2])[..., -1], 0.0))


def _cv_motion(frames: np.ndarray, xy: np.ndarray, k_min: int, max_rms: float, k_max: int = 30) -> float:
    """Distance (px) covered along the longest recent run of >= ``k_min`` detections that fits a
    constant-velocity line within ``max_rms``; -1 if even the last ``k_min`` do not."""
    for k in range(min(len(frames), k_max), k_min - 1, -1):
        t = np.asarray(frames[-k:], dtype=np.float64)
        A = np.c_[t - t[0], np.ones(len(t))]
        coef, *_ = np.linalg.lstsq(A, xy[-k:], rcond=None)        # rows: velocity, offset
        if np.sqrt(np.mean(np.sum((A @ coef - xy[-k:]) ** 2, axis=1))) <= max_rms:
            return float(np.linalg.norm(coef[0]) * abs(t[-1] - t[0]))
    return -1.0


# -- motion / measurement model ------------------------------------------------
def _warp_states(W: np.ndarray, X: np.ndarray, P: np.ndarray):
    """States (N, 4) and covariances (N, 4, 4) through the homography ``W`` (one frame's pixels -> the next
    one's): position mapped, velocity and covariance through its Jacobian at the position. Returns X, P and
    the Jacobians A (N, 4, 4) of the state map."""
    J = h_jacobian(W, X[:, :2])
    A = np.zeros((len(X), 4, 4))
    A[:, :2, :2] = J
    A[:, 2:, 2:] = J
    Xw = np.empty_like(X)
    Xw[:, :2] = apply_h(W, X[:, :2])
    Xw[:, 2:] = np.einsum("nij,nj->ni", J, X[:, 2:])
    return Xw, A @ P @ np.swapaxes(A, 1, 2), A


class _Motion:
    """Constant-velocity model on the ball centre, state [x, y, vx, vy], one step per frame.

    Continuous white-noise acceleration: Q_n = q [[n^3/3, n^2/2], [n^2/2, n]] per axis (n frames), q in
    px^2 / frame^3 (``to_internal``: the velocity variance gained per frame), so the noise injected per second does
    not depend on fps. Measurement noise: (``meas_px`` / conf)^2. ``vel_prior_px`` / ``kick_px``: velocity std
    (px / frame) of a new track and released at a kick."""

    def __init__(self, q: float, meas_px: float, vel_prior_px: float, kick_px: float):
        self.q = float(q)
        self.meas_px = float(meas_px)
        self.v0 = float(vel_prior_px) ** 2 # unknown initial velocity
        kv = float(kick_px) ** 2
        self.Q_kick = np.diag([0.0, 0.0, kv, kv])
        self._cache: Dict[int, Tuple[np.ndarray, np.ndarray]] = {}
        self._Fa = self._Qa = None

    def FQ(self, n: int = 1) -> Tuple[np.ndarray, np.ndarray]:
        """Transition and process noise over ``n`` >= 1 frames."""
        n = int(n)
        if n not in self._cache:
            F = np.eye(4)
            F[0, 2] = F[1, 3] = n
            a = self.q * np.array([[n ** 3 / 3.0, n ** 2 / 2.0], [n ** 2 / 2.0, float(n)]])
            self._cache[n] = (F, np.kron(a, _I2))
        return self._cache[n]

    def FQ_stack(self, ns: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        """``FQ`` for an array of step counts: (len, 4, 4) each."""
        nmax = int(ns.max())
        if self._Fa is None or len(self._Fa) <= nmax:
            size = max(nmax + 1, 2 * (0 if self._Fa is None else len(self._Fa)))
            fq = [self.FQ(max(k, 1)) for k in range(size)]
            self._Fa = np.stack([f for f, _ in fq])
            self._Qa = np.stack([q for _, q in fq])
        return self._Fa[ns], self._Qa[ns]

    def r2(self, conf) -> np.ndarray:
        """Measurement variance per axis for confidence(s) ``conf``."""
        return (self.meas_px / np.maximum(np.asarray(conf, dtype=np.float64), 0.05)) ** 2

    def init(self, xy, conf: Optional[float] = None) -> Tuple[np.ndarray, np.ndarray]:
        """State at a first detection: position variance of a conf=1 detection, or of ``conf``."""
        r2 = self.meas_px ** 2 if conf is None else float(self.r2(conf))
        return np.array([xy[0], xy[1], 0.0, 0.0], dtype=np.float64), np.diag([r2, r2, self.v0, self.v0])

    def predict(self, x, P, kick: bool = False, W: Optional[np.ndarray] = None, cam_var: float = 0.0):
        """One step. ``kick``: the velocity is reset before this step (a touch / kick at the current
        frame), so the next position already moves with the new, unknown velocity. ``W``: the camera's
        homography into the next frame (the state is mapped there); ``cam_var``: extra position variance
        (a failed camera estimate). Returns x, P and the linearised transition (for the smoother)."""
        F, Q = self.FQ(1)
        if kick:
            P = P + self.Q_kick
        x, P, Fe = F @ x, F @ P @ F.T + Q, F
        if W is not None:
            X, Pw, A = _warp_states(W, x[None], P[None])
            x, P, Fe = X[0], Pw[0], A[0] @ F
        if cam_var > 0:
            P = P + cam_var * _POS
        return x, P, Fe

    def update(self, x, P, z, conf: float):
        """Joseph-form update. Returns x, P."""
        r2 = float(self.r2(conf))
        S = P[:2, :2] + r2 * _I2
        K = np.linalg.solve(S, P[:2, :]).T  # P H^T S^-1 (S symmetric)
        x = x + K @ (np.asarray(z, dtype=np.float64) - x[:2])
        IKH = _I4 - K @ _H
        return x, IKH @ P @ IKH.T + r2 * (K @ K.T)


def _filter(z: np.ndarray, conf: np.ndarray, kick_into: np.ndarray, m: _Motion,
            warps: Optional[Sequence] = None, cam_var: Optional[np.ndarray] = None):
    """Forward Kalman pass over consecutive frames.

    ``z``: (T, 2) centres (each in its own frame's pixels), NaN where there is no detection (the first
    row must be one); ``conf``: (T,) confidences; ``kick_into[t]``: the velocity may jump in the step into
    frame t; ``warps[t]`` / ``cam_var[t]``: the camera's homography into frame t and the extra position
    variance of that step (``None``: fixed camera). Returns predicted (``xp``, ``Pp``: before the update at
    t, i.e. from earlier frames only) and filtered (``xf``, ``Pf``) states, and the linearised transitions
    ``Fe`` into each frame."""
    T = len(z)
    xp, Pp = np.zeros((T, 4)), np.zeros((T, 4, 4))
    xf, Pf = np.zeros((T, 4)), np.zeros((T, 4, 4))
    Fe = np.zeros((T, 4, 4))
    x, P = m.init(z[0])
    xp[0], Pp[0], xf[0], Pf[0], Fe[0] = x, P, x, P, _I4
    for t in range(1, T):
        x, P, Fe[t] = m.predict(x, P, bool(kick_into[t]), None if warps is None else warps[t],
                                0.0 if cam_var is None else float(cam_var[t]))
        xp[t], Pp[t] = x, P
        if np.isfinite(z[t]).all():
            x, P = m.update(x, P, z[t], conf[t])
        xf[t], Pf[t] = x, P
    return xp, Pp, xf, Pf, Fe


def _smooth(xp, Pp, xf, Pf, Fe) -> Tuple[np.ndarray, np.ndarray]:
    """RTS backward pass over a ``_filter`` run (linearised transitions ``Fe``). Returns smoothed states
    (T, 4) and covariances."""
    xs, Ps = xf.copy(), Pf.copy()
    for t in range(len(xf) - 2, -1, -1):
        C = np.linalg.solve(Pp[t + 1], Fe[t + 1] @ Pf[t]).T  # Pf Fe^T Pp^-1 (Pp symmetric)
        xs[t] = xf[t] + C @ (xs[t + 1] - xp[t + 1])
        Ps[t] = Pf[t] + C @ (Ps[t + 1] - Pp[t + 1]) @ C.T
    return xs, Ps


class _Tracklet:
    """A short chain of candidates (global linking). Keeps the forward-filtered state at every detection."""
    __slots__ = ("x", "P", "frames", "rows", "xy", "d2", "misses", "xf", "Pf")

    def __init__(self, m: _Motion, i: int, row: np.ndarray, xy: np.ndarray):
        self.x, self.P = m.init(xy, row[4])
        self.frames, self.rows, self.xy, self.d2 = [i], [row.copy()], [xy.copy()], [0.0]
        self.xf, self.Pf = [self.x], [self.P]
        self.misses = 0

    def hit(self, m: _Motion, i: int, row: np.ndarray, xy: np.ndarray, d2: float) -> None:
        self.x, self.P = m.update(self.x, self.P, xy, row[4])
        self.frames.append(i)
        self.rows.append(row.copy())
        self.xy.append(xy.copy())
        self.d2.append(float(d2))
        self.xf.append(self.x)
        self.Pf.append(self.P)
        self.misses = 0


class BallTracker(Tracker):

    def __init__(self, tracker_params: Dict[str, Any], fps: float = 30.0, device: str = "cpu",
                 ball_px: Optional[float] = None, **kwargs):
        """``fps``: the processing (decoding) rate. ``ball_px``: the ball's diameter in px; ``None`` (default)
        measures it per clip from the candidates (``ball_size_px``). A fixed value is for tests, not a tuning
        parameter."""
        super().__init__(tracker_params, device, **kwargs)
        p = self.tracker_params
        unknown = sorted(k for k in p if k not in DEFAULTS and k not in _OTHER_KEYS)
        if unknown:
            logger.warning("ball_tracker: unknown tracker_params key(s) ignored: %s", ", ".join(unknown))
        self.fps = float(fps)
        self._params = {**DEFAULTS, **{k: v for k, v in p.items() if k in DEFAULTS and v is not None}, **FIXED}
        self.params = dict(self._params)
        self.fixed_ball_px = None if ball_px is None else float(ball_px)
        self.ball_px: Optional[float] = None  # of the last track() call
        self._configure(self.fixed_ball_px or BALL_DIAMETER_M * 30.0)  # placeholder scale until track()
        self.camera_motion: Optional[CameraMotion] = None  # of the last track() call
        self._cm: Optional[CameraMotion] = None
        self._failcum = None

    def _configure(self, ball_px: float) -> None:
        """Set the internal parameters (px, frames) for a ball ``ball_px`` wide at ``self.fps``."""
        for key, v in to_internal(self._params, self.fps, ball_px).items():
            setattr(self, key, v)
        self.confirm_frames = int(self.confirm_frames)
        self.min_tracklet_len, self.link_trim_max = int(self.min_tracklet_len), int(self.link_trim_max)
        self.decoy_tracklets, self.min_fps = bool(self.decoy_tracklets), float(self.min_fps)
        self.model = _Motion(self.q, self.meas_px, self.vel_prior_px, self.kick_px)
        self._logit_ref = float(_logit(self.init_conf))

    @property
    def usable(self) -> bool:
        """Below ``min_fps`` the ball moves too far between frames to associate it; the caller then writes
        the candidates untracked."""
        return self.fps >= self.min_fps

    # -- pipeline interface ---------------------------------------------------
    def preprocess(self, inputs: Dict[Any, Any], **kwargs) -> List[np.ndarray]:
        """Per frame ``(N, 5)`` candidates ``[x, y, w, h (tlwh), conf]``; ``detections`` holds ball-class
        detector dicts only, in frame pixels."""
        cands = []
        for dets in inputs.get("detections") or []:
            rows = [(*np.asarray(d["xyxy"], dtype=np.float64)[:4], float(d["conf"])) for d in (dets or [])
                    if float(d["conf"]) >= self.min_conf]
            a = np.asarray(rows, dtype=np.float64).reshape(-1, 5)
            a[:, 2:4] -= a[:, 0:2]  # xyxy -> tlwh
            cands.append(a)
        return cands

    def process(self, inputs: Dict[Any, Any], **kwargs) -> List[Dict[str, Any]]:
        """``inputs``: ``detections`` (per-frame detector output) and optionally ``camera_motion`` (a
        ``CameraMotion``; given, the tracker compensates it)."""
        return self.track(self.preprocess(inputs, **kwargs), camera_motion=inputs.get("camera_motion"))

    # -- camera motion helpers (identity without compensation) -----------------
    def _fail_var(self, t: int) -> float:
        """Extra position variance of the camera step into frame ``t`` (a failed estimate)."""
        return 0.0 if self._cm is None or t <= 0 or self._cm.ok[t] else self.cam_fail_px ** 2

    def _cam_step(self, t: int) -> Tuple[Optional[np.ndarray], float]:
        """The camera's homography into frame ``t`` and that step's extra position variance."""
        if self._cm is None or t <= 0:
            return None, 0.0
        return self._cm.step(t), self._fail_var(t)

    def _map(self, xy, a: int, b: int) -> np.ndarray:
        """Point(s) from frame ``a``'s pixels to frame ``b``'s."""
        if self._cm is None or a == b:
            return np.asarray(xy, dtype=np.float64)
        return apply_h(self._cm.between(int(a), int(b)), xy).reshape(np.shape(xy))

    def _common_xy(self, frames: Sequence[int], xy: np.ndarray, ref: int) -> np.ndarray:
        """Positions (N, 2), each in its own frame, in frame ``ref``'s pixels."""
        xy = np.asarray(xy, dtype=np.float64).reshape(-1, 2)
        if self._cm is None:
            return xy
        return np.vstack([self._map(p, f, ref) for f, p in zip(frames, xy)])

    def _span_warps(self, a0: int, T: int):
        """Camera steps for a span of ``T`` frames from ``a0``: forward (into local frame t) and backward
        (reversed index r: from frame a0+T-r into a0+T-1-r) homographies and extra variances."""
        if self._cm is None:
            return None, None, None, None
        fw = [None] + [self._cm.step(a0 + t) for t in range(1, T)]
        fv = np.array([0.0] + [self._fail_var(a0 + t) for t in range(1, T)])
        bw = [None] + [self._cm.rel[a0 + T - r] for r in range(1, T)]
        bv = np.array([0.0] + [self._fail_var(a0 + T - r) for r in range(1, T)])
        return fw, fv, bw, bv

    def _gate(self, missed, conf: np.ndarray) -> np.ndarray:
        """Gate radius for a tracklet: the growth while the ball is unseen scales with confidence. Broadcasts
        ``missed`` against ``conf``."""
        w = np.clip((conf - self.min_conf) / max(self.init_conf - self.min_conf, 1e-6), 0.0, 1.0)
        return self.gate_px + self.gate_growth_px * np.asarray(missed, dtype=np.float64) * w

    def _log_lr(self, conf) -> np.ndarray:
        """log p(conf | ball) / p(conf | clutter), neutral at ``init_conf``."""
        return self.lr_scale * (_logit(conf) - self._logit_ref)

    # -- tracking -------------------------------------------------------------
    def track(self, candidates: List[np.ndarray], camera_motion: Optional[CameraMotion] = None,
              **kwargs) -> List[Dict[str, Any]]:
        """``candidates``: per frame (N, 5) ``[x, y, w, h, conf]`` (``preprocess``); ``camera_motion``: the
        camera's frame-to-frame homographies (``None``: fixed camera)."""
        self.reset_state()
        n = len(candidates)
        if camera_motion is not None and len(camera_motion) != n:
            raise ValueError(f"ball_tracker: camera motion for {len(camera_motion)} frames, {n} frames of candidates")
        self.camera_motion = self._cm = camera_motion
        cands = [np.asarray(c, dtype=np.float64).reshape(-1, 5) for c in candidates]
        self.ball_px = self.fixed_ball_px or ball_size_px(cands, float(self._params["init_conf"]))
        if self.ball_px is not None:
            self._configure(self.ball_px)
            logger.info("ball_tracker: ball %.1f px wide (%s) -> %.1f px / m", self.ball_px,
                        "fixed" if self.fixed_ball_px else "median of the candidates", self.ball_px / BALL_DIAMETER_M)
        if camera_motion is not None:
            fv = np.array([self._fail_var(t) for t in range(n)])
            self._failcum = np.cumsum(fv)  # sum of the failed steps' variance into frame t
        box, score, seg, n_seg, info = self._link(cands)

        status = np.where(seg >= 0, 1, 0)
        sigma = np.full(n, np.nan)
        stats = np.zeros(2, dtype=int)  # dropped outliers, kept kick corners
        for s in range(n_seg):
            stats += self._refine_segment(box, score, seg, status, sigma, s)
        self.state = [{"frame_id": i,
                       "ball_box": None if status[i] == 0 else box[i].copy(),
                       "ball_score": float(score[i]),
                       "ball_segment": int(seg[i]),
                       "ball_status": STATUS[status[i]],
                       "ball_sigma": None if status[i] == 0 or not np.isfinite(sigma[i]) else float(sigma[i])}
                      for i in range(n)]
        self.frame_id = n
        n_det, n_int = int((status == 1).sum()), int((status == 2).sum())
        logger.info("ball_tracker: ball in %d/%d frames (%d detected, %d interpolated), %d segment(s), %s; "
                    "%d weak detection(s) dropped as outliers, %d kick corner(s)%s.", n_det + n_int, n, n_det, n_int,
                    n_seg, info, stats[0], stats[1], "" if camera_motion is None else " (camera compensated)")
        return self.state

    # -- global linking: tracklets --------------------------------------------
    def _link(self, candidates: List[np.ndarray]):
        """Tracklets, then the best path through them. Returns per-frame box, score, segment, the number of
        segments and a log note."""
        n = len(candidates)
        tracklets, decoy_info = self._drop_decoys(self._build_tracklets(candidates), n)
        path = self._best_path(tracklets)
        box = np.full((n, 4), np.nan)
        score = np.zeros(n)
        seg = np.full(n, -1, dtype=np.int64)
        segment, n_links, n_trimmed = -1, np.zeros(4, dtype=int), 0
        for t_idx, etype, keep in path:
            tr = tracklets[t_idx]
            n_links[etype] += 1
            n_trimmed += len(tr["frames"]) - keep
            if etype != _CONT:
                segment += 1
            f = tr["frames"][:keep]
            box[f], score[f], seg[f] = tr["rows"][:keep, :4], tr["rows"][:keep, 4], segment
        info = (f"{len(path)} of {len(tracklets)} tracklet(s) on the path ({n_links[_CONT]} continued, "
                f"{n_links[_RESUME]} resumed, {n_links[_RESTART] + n_links[_START]} started; {n_trimmed} weak tail "
                f"detection(s) trimmed){decoy_info}")
        return box, score, seg, segment + 1, info

    def _build_tracklets(self, candidates: List[np.ndarray]) -> List[Dict[str, Any]]:
        m = self.model
        F1, Q1 = m.FQ(1)
        active: List[_Tracklet] = []
        done: List[_Tracklet] = []
        for i, c in enumerate(candidates):
            ctr = c[:, :2] + c[:, 2:4] / 2.0
            used = np.zeros(len(c), dtype=bool)
            if active:  # batched predict
                X = np.stack([tr.x for tr in active])
                P = np.stack([tr.P for tr in active])
                misses = np.array([tr.misses for tr in active], dtype=np.float64)
                X = X @ F1.T
                P = F1 @ P @ F1.T + Q1
                Wc, cv = self._cam_step(i)  # camera motion into this frame
                if Wc is not None:
                    X, P, _ = _warp_states(Wc, X, P)
                if cv > 0:
                    P = P + cv * _POS
                for a, tr in enumerate(active):
                    tr.x, tr.P = X[a], P[a]
                taken = np.zeros(len(active), dtype=bool)
                if len(c):
                    y = ctr[None, :, :] - X[:, None, :2]
                    d2 = _maha(y, P[:, None, :2, :2] + m.r2(c[:, 4])[None, :, None, None] * _I2)[0]
                    d = np.linalg.norm(y, axis=2)
                    gate = self._gate(misses[:, None], c[None, :, 4])
                    cost = d / gate - 0.5 * c[None, :, 4]
                    aa, jj = np.nonzero(d <= gate)
                    for k in np.argsort(cost[aa, jj], kind="stable"):  # greedy by cost (one ball: few candidates)
                        a, j = aa[k], jj[k]
                        if taken[a] or used[j]:
                            continue
                        active[a].hit(m, i, c[j], ctr[j], d2[a, j])
                        taken[a] = used[j] = True
                for a in np.flatnonzero(~taken):
                    active[a].misses += 1
            keep = []
            for tr in active:
                (keep if tr.misses <= self.tracklet_max_missed else done).append(tr)
            active = keep
            for j in np.flatnonzero(~used):
                active.append(_Tracklet(m, i, c[j], ctr[j]))
        done.extend(active)

        out = []
        for tr in done:
            conf = np.array([r[4] for r in tr.rows])
            if len(tr.frames) < self.min_tracklet_len and conf.max() < self.init_conf:
                continue
            out.append(self._summarise(tr, conf))
        out.sort(key=lambda t: (t["start"], t["end"]))
        return out

    def _summarise(self, tr: _Tracklet, conf: np.ndarray) -> Dict[str, Any]:
        """Start state (backward filter over the tracklet; the forward states were kept while building),
        eligibility and score."""
        frames = np.asarray(tr.frames, dtype=np.int64)
        xy = np.asarray(tr.xy)
        a0, a1 = frames[0], frames[-1]
        if len(frames) == 1:
            xs0, Ps0 = tr.xf[0], tr.Pf[0]
        else:
            z = np.full((a1 - a0 + 1, 2), np.nan)
            z[frames - a0] = xy
            cspan = np.zeros(a1 - a0 + 1)
            cspan[frames - a0] = conf
            kick = np.zeros(a1 - a0 + 1, dtype=bool)
            _, _, bw, bv = self._span_warps(int(a0), len(z))
            bf, bPf = _filter(z[::-1], cspan[::-1], kick[::-1], self.model, bw, bv)[2:4]    # reversed: t+1 -> t
            flip = np.diag([1.0, 1.0, -1.0, -1.0])                                          # reversed time -> forward velocity
            xs0, Ps0 = bf[-1] @ flip, flip @ bPf[-1] @ flip
        covered = -1.0
        if len(frames) >= self.confirm_frames:          # a CV-consistent run at either end (a tail or
            xyc = self._common_xy(frames, xy, int(a1))  # head may hold clutter), in one frame's pixels
            covered = max(_cv_motion(frames, xyc, self.confirm_frames, self.tentative_resid_px),
                          _cv_motion(frames[::-1], xyc[::-1], self.confirm_frames, self.tentative_resid_px))
        eligible = covered >= 0 and (covered >= self.min_move_px or conf.mean() >= self.init_conf)
        d2 = np.asarray(tr.d2)
        d2[0] = 0.0
        dscore = self.det_reward + self._log_lr(conf) - 0.5 * d2
        return {"frames": frames, "rows": np.asarray(tr.rows), "xy": xy,
                "start": int(a0), "end": int(a1), "xs": xs0, "Ps": Ps0,
                "xfd": np.asarray(tr.xf), "Pfd": np.asarray(tr.Pf), "dscore": dscore, "weak": conf < self.init_conf,
                "eligible": bool(eligible), "moving": bool(covered >= self.min_move_px), "node": float(dscore.sum())}

    def _drop_decoys(self, T: List[Dict[str, Any]], n_frames: int) -> Tuple[List[Dict[str, Any]], str]:
        """Remove the tracklets of decoy spots before the path search (docs/components/inference/tracking.md,
        Decoy tracklets). Returns the kept tracklets and a note for the log."""
        if not self.decoy_tracklets or not T:
            return T, ""
        rad = max(self.decoy_radius_px, 1e-6)
        plane, scale = [], []
        for t in T:
            xy = np.asarray(t["xy"], dtype=np.float64).reshape(-1, 2)
            sc = np.ones(len(xy))
            if self._cm is not None:
                Hm = self._cm.to_mosaic(np.asarray(t["frames"]))
                sc = np.sqrt(np.abs(np.linalg.det(h_jacobian(Hm, xy))))
                xy = apply_h(Hm, xy)
            plane.append(xy)
            scale.append(sc)
        centre = np.array([np.median(xy, axis=0) for xy in plane])
        still = np.array([len(t["frames"]) >= self.confirm_frames and
                          np.quantile(np.linalg.norm(plane[k] - centre[k], axis=1) / scale[k], 0.9) <= rad
                          for k, t in enumerate(T)])
        moving = np.flatnonzero(~still & np.array([bool(t.get("moving", False)) for t in T]))
        short_span = min(self.decoy_min_span, max(self.decoy_short_span, int(round(self.decoy_clip_share * n_frames))))
        idx = np.flatnonzero(still)
        idx = idx[np.argsort([-len(T[k]["frames"]) for k in idx], kind="stable")]
        assigned = np.zeros(len(T), dtype=bool)
        spots = []          # (centre in the plane, member tracklets)
        n_tier = [0, 0]     # long, evidence
        for k in idx:
            if assigned[k]:
                continue
            near = idx[~assigned[idx] & (np.linalg.norm(centre[idx] - centre[k], axis=1)
                                         / float(np.median(scale[k])) <= rad)]
            assigned[near] = True
            frames = np.unique(np.concatenate([T[j]["frames"] for j in near]))
            span = int(frames[-1] - frames[0]) + 1
            if frames.size < self.decoy_min_share * span:
                continue
            c = np.median(np.vstack([plane[j] for j in near]), axis=0)
            if span >= self.decoy_min_span:
                n_tier[0] += 1
            elif span >= short_span and self._decoy_evidence(T, plane, scale, moving, c, int(frames[0]),
                                                             int(frames[-1])) >= self.decoy_min_share * span:
                n_tier[1] += 1
            else:
                continue
            spots.append((c, near))
        if not spots:
            return T, ""
        drop = np.zeros(len(T), dtype=bool)
        for c, near in spots:
            drop[near] = True
            for k in np.flatnonzero(~drop): # short pieces on the spot (any length)
                if (np.linalg.norm(plane[k] - c, axis=1) / scale[k] <= rad).all():
                    drop[k] = True
        n_det = int(sum(len(T[k]["frames"]) for k in np.flatnonzero(drop)))
        logger.info("ball_tracker: %d decoy spot(s) (%d still for >= %d frames, %d for >= %d frames with a moving ball "
                    "elsewhere): %d tracklet(s), %d detection(s) not linked", len(spots), n_tier[0],
                    self.decoy_min_span, n_tier[1], short_span, int(drop.sum()), n_det)
        return ([t for k, t in enumerate(T) if not drop[k]],
                f"; {len(spots)} decoy spot(s) ({n_tier[1]} by evidence), {int(drop.sum())} tracklet(s) removed")

    def _decoy_evidence(self, T: List[Dict[str, Any]], plane: List[np.ndarray], scale: List[np.ndarray],
                        moving: np.ndarray, c: np.ndarray, f0: int, f1: int) -> int:
        """Frames in ``[f0, f1]`` in which a moving tracklet is detected more than ``reacquire_m`` from the
        spot ``c`` (in the decoy plane)."""
        seen = []
        for k in moving:
            f = np.asarray(T[k]["frames"])
            far = (f >= f0) & (f <= f1) & (np.linalg.norm(plane[k] - c, axis=1) / scale[k] > self.reacquire_px)
            seen.append(f[far])
        return int(np.unique(np.concatenate(seen)).size) if seen else 0

    # -- global linking: best path --------------------------------------------
    def _continuations(self, b: Dict[str, Any], s: int, xe: np.ndarray, P: np.ndarray, ee: np.ndarray,
                       base: np.ndarray) -> np.ndarray:
        """Continuation scores into tracklet ``b`` (starting at ``s``) from predecessor end states ``xe``,
        ``P`` (at frames ``ee``) with path scores ``base``; -inf where inadmissible."""
        g = (s - ee).astype(np.int64)                        # >= 1 steps
        _, Q = self.model.FQ_stack(g)
        gg = g[:, None].astype(np.float64)
        xp = xe[:, :2] + gg * xe[:, 2:]                      # constant velocity over g frames
        gq = g[:, None, None].astype(np.float64)
        Ppos = P[:, :2, :2] + gq * (P[:, :2, 2:] + P[:, 2:, :2]) + gq ** 2 * P[:, 2:, 2:] + Q[:, :2, :2]
        if self._cm is not None:                             # predicted in the predecessor's frame -> frame s
            for j in range(len(g)):
                H = self._cm.between(int(ee[j]), int(s))
                J = h_jacobian(H, xp[j][None])[0]
                xp[j] = apply_h(H, xp[j][None])[0]
                Ppos[j] = J @ Ppos[j] @ J.T + (self._failcum[s] - self._failcum[ee[j]]) * _I2
        y = xp - b["xs"][None, :2]
        d2, _ = _maha(y, Ppos + b["Ps"][None, :2, :2])
        ok = np.linalg.norm(y, axis=1) <= np.minimum(self.gate_px + self.gate_growth_px * g, self.reacquire_max_px)
        if not b["eligible"]:
            # a short / unconfirmed chain is only evidence where the prediction into it is precise; across a
            # long gap it would be inserted just for its detection reward (clutter mid-gap)
            ok &= np.sqrt(np.linalg.eigvalsh(Ppos)[:, -1]) <= self.gate_px
        sc = base - self.miss_cost * (g - 1) - 0.5 * d2
        sc[~ok] = -np.inf
        return sc

    def _best_path(self, T: List[Dict[str, Any]]) -> List[Tuple[int, int, int]]:
        """Best non-overlapping chain of tracklets. Returns [(tracklet index, link type into it, number of its
        detections kept)]. A continuation may trim up to ``link_trim_max`` *weak* trailing detections off its
        predecessor (a coasting tracklet that picked up clutter before the ball's next tracklet starts)."""
        N = len(T)
        if not N:
            return []
        start = np.array([t["start"] for t in T])
        end = np.array([t["end"] for t in T])
        first = np.array([t["xy"][0] for t in T])
        last = np.array([t["xy"][-1] for t in T])
        xe = np.array([t["xfd"][-1] for t in T])
        Pe = np.array([t["Pfd"][-1] for t in T])
        best = np.full(N, -np.inf)
        pred = np.full(N, -1, dtype=np.int64)
        pred_keep = np.full(N, -1, dtype=np.int64)      # detections of pred kept (-1: all)
        etype = np.zeros(N, dtype=np.int64)

        by_end = np.argsort(end, kind="stable")
        end_sorted = end[by_end]
        W = max(self.link_max_gap + 1, self.resume_max_gap)
        ptr, run_best, run_arg = 0, 0.0, -1             # best path ending before the current start (0 = empty)
        for b in range(N):                              # T is sorted by start
            s = start[b]
            while ptr < N and end_sorted[ptr] < s:
                a = by_end[ptr]
                if best[a] > run_best:
                    run_best, run_arg = best[a], a
                ptr += 1
            opts = []                                   # (score, pred, type, keep)
            if T[b]["eligible"]:
                opts.append((run_best - self.birth_cost, run_arg, _START if run_arg < 0 else _RESTART, -1))
            # predecessors that ended in [s - W, s - 1]: a contiguous run of by_end[:ptr]
            lo = np.searchsorted(end_sorted[:ptr], s - W, side="left")
            cand = by_end[lo:ptr]
            cand = cand[np.isfinite(best[cand])]
            cont_ok = np.zeros(cand.size, dtype=bool)
            if cand.size:
                cm = np.flatnonzero(s - end[cand] <= self.link_max_gap + 1)
                if cm.size:
                    ca = cand[cm]
                    sc = self._continuations(T[b], s, xe[ca], Pe[ca], end[ca], best[ca])
                    cont_ok[cm] = np.isfinite(sc)
                    if cont_ok.any():
                        k = int(np.argmax(sc))
                        opts.append((float(sc[k]), int(ca[k]), _CONT, -1))
            # trimmed continuations: predecessors still running at s whose detections from s on are all weak
            if self.link_trim_max > 0 and b:
                ov = np.flatnonzero((end[:b] >= s) & (start[:b] < s) & np.isfinite(best[:b]))
                rows = []
                for a in ov:
                    fa = T[a]["frames"]
                    keep = int(np.searchsorted(fa, s))  # detections before s
                    if (keep < 1 or len(fa) - keep > self.link_trim_max or not T[a]["weak"][keep:].all()
                            or s - fa[keep - 1] > self.link_max_gap + 1):
                        continue
                    rows.append((a, keep, best[a] - float(T[a]["dscore"][keep:].sum())))
                if rows:
                    ta = np.array([r[0] for r in rows])
                    tk = np.array([r[1] for r in rows])
                    xs_ = np.stack([T[a]["xfd"][k - 1] for a, k in zip(ta, tk)])
                    Ps_ = np.stack([T[a]["Pfd"][k - 1] for a, k in zip(ta, tk)])
                    es_ = np.array([T[a]["frames"][k - 1] for a, k in zip(ta, tk)])
                    sc = self._continuations(T[b], s, xs_, Ps_, es_, np.array([r[2] for r in rows]))
                    if np.isfinite(sc).any():
                        k = int(np.argmax(sc))
                        opts.append((float(sc[k]), int(ta[k]), _CONT, int(tk[k])))
            # resume (ball at rest where it was lost): only from a predecessor that has no consistent
            # continuation into B -- a continuation carries strictly more information (same segment, filled)
            if cand.size:
                last_s = (last[cand] if self._cm is None else
                          np.array([self._map(last[a], end[a], s) for a in cand]).reshape(-1, 2))
                rs = cand[~cont_ok & (s - end[cand] <= self.resume_max_gap) &
                          (np.linalg.norm(last_s - first[b], axis=1) <= self.reacquire_px)]
                if rs.size:
                    a = rs[np.argmax(best[rs])]
                    opts.append((best[a] - self.resume_cost, int(a), _RESUME, -1))
            if opts:
                sc, p, ty, keep = max(opts, key=lambda o: o[0])
                best[b], pred[b], etype[b], pred_keep[b] = T[b]["node"] + sc, p, ty, keep
        if not np.isfinite(best).any() or best.max() <= 0:
            return []
        b = int(np.argmax(best))
        path, keep = [], len(T[b]["frames"])
        while b >= 0:
            path.append((b, int(etype[b]), keep))
            keep = int(pred_keep[b]) if pred_keep[b] >= 0 else (len(T[pred[b]]["frames"]) if pred[b] >= 0 else 0)
            b = int(pred[b])
        path.reverse()
        return path

    # -- segment refinement ---------------------------------------------------
    def _paths(self, z: np.ndarray, conf: np.ndarray, kick: np.ndarray, a0: int):
        """Smoothed path and covariances plus the one-sided predictions (position, velocity) at every
        frame of a span starting at frame ``a0`` (each in its own frame's pixels): ``fwd`` from frames < t
        only, ``bwd`` from frames > t only. ``kick[t]``: the velocity may change between t and t + 1."""
        fw, fv, bw, bv = self._span_warps(int(a0), len(z))
        kick_into = np.r_[False, kick[:-1]]                  # forward: step t -> t+1 enters t+1
        xp, Pp, xf, Pf, Fe = _filter(z, conf, kick_into, self.model, fw, fv)
        bp, bPp = _filter(z[::-1], conf[::-1], kick[::-1], self.model, bw, bv)[:2]  # reversed: t+1 -> t enters t
        bp, bPp = bp[::-1].copy(), bPp[::-1]
        bp[:, 2:] *= -1.0                                    # reversed time -> forward velocity
        xs, Ps = _smooth(xp, Pp, xf, Pf, Fe)
        return xs[:, :2], Ps, (xp, Pp), (bp, bPp)

    def _refine_segment(self, box: np.ndarray, score: np.ndarray, seg: np.ndarray, status: np.ndarray,
                        sigma: np.ndarray, s: int) -> np.ndarray:
        """Validate the weak detections of segment ``s`` against the smoothed / one-sided paths,
        then fill its gaps of <= ``max_gap`` frames from the smoothed path and write the smoothed
        position std to ``sigma`` (in place). Returns ``[n dropped, n kick corners]``."""
        det = np.flatnonzero((seg == s) & (status == 1))
        if det.size == 0:
            return np.zeros(2, dtype=int)
        if det.size == 1:
            sigma[det] = np.sqrt(self.model.r2(score[det]))
            return np.zeros(2, dtype=int)
        centres = box[:, :2] + box[:, 2:4] / 2.0
        corners: set = set()
        n_drop = 0
        while True:
            a0, a1 = det[0], det[-1]                          # weak detections at the ends shrink the span
            z = np.full((a1 - a0 + 1, 2), np.nan)
            z[det - a0] = centres[det]
            kick = np.zeros(a1 - a0 + 1, dtype=bool)
            kick[np.array([t - a0 for t in det if int(t) in corners], dtype=int)] = True
            path, Ps, (fwd, fP), (bwd, bP) = self._paths(z, score[a0:a1 + 1], kick, a0)
            fwd, fP, bwd, bP = fwd[det - a0], fP[det - a0], bwd[det - a0], bP[det - a0]

            nxt = np.r_[det[1:], np.iinfo(np.int64).max]
            weak = score[det] < self.init_conf
            resid = np.linalg.norm(centres[det] - path[det - a0], axis=1)
            fwd_ok = np.linalg.norm(centres[det] - fwd[:, :2], axis=1) <= self.outlier_px
            bwd_ok = np.linalg.norm(centres[det] - bwd[:, :2], axis=1) <= self.outlier_px
            has_later = (nxt - det) <= self.max_gap + 1
            supported = np.where(has_later, bwd_ok & fwd_ok, fwd_ok)

            # corner: supported from the later side, and the ball arrives and leaves at different velocities
            dv = fwd[:, 2:] - bwd[:, 2:]
            d2 = _maha(dv, fP[:, 2:, 2:] + bP[:, 2:, 2:])[0]
            turn = (np.linalg.norm(dv, axis=1) > self.corner_dv_px) & (d2 > _CORNER_D2)
            new_corners = {int(t) for t in det[has_later & supported & turn]} - corners
            if new_corners:                                   # let the path bend there, re-check
                corners |= new_corners
                continue
            bad = weak & (resid > self.outlier_px) & ~supported
            if not bad.any():
                # corroborated weak detections count as confident for the final path
                conf = score[a0:a1 + 1].copy()
                ok = det[weak & supported] - a0
                conf[ok] = np.maximum(conf[ok], self.init_conf)
                path, Ps = self._paths(z, conf, kick, a0)[:2]
                break
            worst = det[bad][np.argmax(resid[bad])]          # drop one at a time, then re-check
            box[worst], score[worst], seg[worst], status[worst] = np.nan, 0.0, -1, 0
            det = det[det != worst]
            corners.discard(int(worst))
            n_drop += 1
            if det.size < 2:
                sigma[det] = np.sqrt(self.model.r2(score[det]))
                return np.array([n_drop, len(corners)])
        sig = _pos_sigma(Ps)
        sigma[det] = sig[det - a0]
        for a, b in zip(det[:-1], det[1:]):
            gap = b - a - 1
            if 0 < gap <= self.max_gap:
                t = (np.arange(1, gap + 1) / (gap + 1))[:, None]
                wh = (1 - t) * box[a, 2:4] + t * box[b, 2:4]  # box size: linear between the two sides
                # smoothed shape, shifted to meet the kept detections on both sides (no jumps)
                pin = (1 - t) * (centres[a] - path[a - a0]) + t * (centres[b] - path[b - a0])
                box[a + 1:b] = np.c_[path[a + 1 - a0:b - a0] + pin - wh / 2.0, wh]
                seg[a + 1:b], status[a + 1:b], sigma[a + 1:b] = s, 2, sig[a + 1 - a0:b - a0]
        return np.array([n_drop, len(corners)])

    # -- helpers --------------------------------------------------------------
    def reset_state(self):
        self.state = []
        self.frame_id = 0
