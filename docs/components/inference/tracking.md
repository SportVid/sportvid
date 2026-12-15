# Tracking (`inference_ray/plugins/object_tracker.py`, `plugins/tracker/`)

How the `object_tracker` plugin turns detections into player tracks and one ball track. Code: `inference_ray/src/inference_ray/plugins/`.

## Object tracker

`object_tracker.py`, class `ObjectTracker`: detectors → player tracker + ball tracker → tracklets, in stages.

1. **Detection** over the decoded video: the (player) detector, and the optional ball detector, a second detector instance with its own parameters (`ball_detector` / `ball_detector_params`). Either can run sliced (`sahi`, SAHI-style tiles, see [detection.md](detection.md#sliced-inference)).
2. **Routing** by `output_class_mapping`: the `entity_type: ball` classes never reach the player tracker. The ball candidates come from the ball detector when it runs (the player detector's ball class is dropped), else from the player detector.
3. **Player tracking** (`tracker`: `bytetrack` | `deep_eiou`), frame by frame inside the detection loop with the frame's pixels (appearance embeddings), then `Tracker.finalize` once over the whole clip (GTA-Link, optionally cutting the tracklets at crossings and re-linking the pieces; interpolation).
4. **Per-track class votes** (`TrackClassMapper`) give each track its default team.
5. **Ball tracking** (`ball_tracker`: `kalman`) over the whole clip, from the ball candidates alone. Without a ball tracker, or below its `min_fps`, the candidates are written untracked. For the ball tracker the camera motion is estimated in the detection loop (`camera_motion_params`, [Camera motion](#camera-motion), the player detector's boxes masked) and compensated if the camera moves.
6. **Output**: player tracks, the ball (entity id 0, team `BALL`), and in detection-only runs (no tracker) the other detections untracked (entity id 0).

### Tracker interface

`tracker/tracker.py`, class `Tracker`, the interface of the player trackers run by `object_tracker`:

- `process` tracks a sequence of frames and appends one `track_frame` dict per input frame to `self.state`.
- `finalize` runs once after the last frame: the offline refinements over the whole clip configured in the parameters (`gta_link`, `interpolation`; [Refinement](#refinement)) replace `self.state` there.

GTA-Link embeds the output boxes while their frame is in memory, so `process` gets the frames as well (`inputs['frames']`, HWC uint8 RGB) and passes each to `_record`.

With `tracker_params.export_embeddings`, `exported_embeddings()` gives one embedding per final track (the median of its boxes' embeddings, `track_embeddings`), which `object_tracker` stores with the tracklets (`BboxesData.track_embeddings`) for `team_clustering`. The boxes' embeddings come from `embeddings()`: by default from the last refiner in `self.refiners` that provides them (GTA-Link); a tracker with its own appearance model can override it.

## Tracklet format

`tracker/tracklets.py`: the `BboxesData` tracklet format shared by `object_tracker` (writer), `osnet_reid` and `team_clustering` (readers).

`bboxes`: JSON `{frame_time_ms: [row, ...]}`, one row per box, coordinates normalised by the frame size:

```
[entity_id, team_id, game_section, x_center, y_bottom, x, y, w, h, score]
```

`x, y` is the top-left corner, `x_center, y_bottom` the foot point. `team_id` follows `TeamId`.

`meta_data`: JSON with `team_ids`, `player_ids` / `ref_ids` / `ball_ids` (the entity scheme of `data.compute_bboxes_meta`) and `video: {fps, h, w}`, the decoding rate and the frame size the boxes are normalised by.

`video_meta()` reads `video.h` / `video.w`, which `object_tracker` writes. `detector_h` / `detector_w` are read as a fallback: the readers used to look for them, which `object_tracker` never wrote, so they always fell back to 1080p.

## ByteTrack

`tracker/bytetrack.py`, class `ByteTrack` (BYTE):

- Matches the high-score detection boxes to the tracklets by motion similarity or appearance similarity.
- A Kalman filter predicts each tracklet's location in the next frame.
- Similarity is the IoU or the Re-ID feature distance between the predicted box and the detection box.
- A first matching, then a second matching between the unmatched tracklets and the low-score detection boxes, with the same motion similarity.
- Removes false positives without association.
- Detection by tracking: occluded objects are often detected correctly but with low scores. To reduce missed detections and keep trajectories persistent, all detection boxes are kept and associated.
- Location and motion similarity are accurate for short-range matching; appearance similarity (cosine similarity of Re-ID features, as in DeepSORT) helps long-range matching, e.g. after an occlusion.

## Deep-EIoU

`tracker/deep_eiou.py`: Deep-EIoU (Huang et al., "Iterative Scale-Up ExpansionIoU and Deep Features Association for Multi-Object Tracking in Sports", WACV-W 2024), re-implemented for SportVid. The upstream repository (hsiangwei0903/Deep-EIoU) has no license, so none of its code is used.

- Association compares a track's *last detection box* with the detections, both enlarged by the expansion scale (Expansion IoU), not a motion prediction. High-score detections are matched in two iterations with growing expansion (0.7, then 0.8); the IoU cost is fused with the cosine distance of the appearance embeddings (halved, gated by `appearance_thresh` and by `proximity_thresh` on the EIoU cost).
- Low-score detections (`track_low_thresh` < score < `track_high_thresh`) are matched to the tracks still unmatched by EIoU alone (expansion 0.5, cost <= 0.5); tracks lost in the first round take no part in the second iteration or this round.
- Unconfirmed tracks (a new track from a frame other than the first) are confirmed by a match in the next frame or removed; new tracks start from unmatched detections >= `new_track_thresh`.
- The constant-velocity Kalman filter (center x, y, width, height) is initiated on activation and corrected only when a lost track is re-found; no prediction step runs. Its box is used only to drop duplicate tracked / lost pairs (IoU > 0.85). Output boxes are the last detection boxes (`last_tlwh`).
- Expanded boxes grow by floor((2 e + 1) * size / 2) on each side, and IoU uses the inclusive pixel convention (+1 on widths and heights).
- The appearance embedding of a track is an exponential moving average (0.9) of its L2-normalised detection embeddings.

Class `DeepEIoU` puts this behind the `Tracker` interface (SportsMOT setting). Detections with score > `track_low_thresh` are embedded (`appearance.ReIDEncoder`); frames without detections skip the association, so tracks do not age there and no boxes are written for them (as upstream's `sport_track.py`). Output boxes are the last detection boxes, filtered by `min_box_area` only.

## Appearance embeddings

`tracker/appearance.py`, class `ReIDEncoder`: a torchreid model (OSNet-AIN by default) embedding boxes of an RGB frame.

Preprocessing as Deep-EIoU's SportsMOT embeddings and GTA-Link's `generate_tracklets.py`: a PIL crop of the RGB frame (boxes reaching outside the image are padded black), resize to 256x128 (224x224 for DeiT / ViT), ImageNet normalisation, no feature normalisation (the trackers L2-normalise). Resizing is a per-crop PIL op; ToTensor + Normalize run batched on the device.

## Refinement

`tracker/refine.py`: offline refinement of a finished player-track state (`Tracker.finalize`). Both steps work on top of any player tracker and are configured in its parameters (`gta_link` / `interpolation`, each with `enabled`).

- `GTALink`: GTA-Link (Sun et al., ACCV-W 2024, MIT, vendored in `third_party/gta_link`) splits tracklets whose appearance clusters into several identities and connects tracklets of the same identity. Optionally it cuts the split tracklets and re-links the pieces instead of running GTA-Link's connect step ([Crossing cuts and re-linking](#crossing-cuts-and-re-linking)).
- `Interpolation`: linear interpolation of short gaps, re-implementing the behaviour of Deep-EIoU's `tools/sport_interpolation.py` (that repository has no license, so none of its code is used).

`GTALink` embeds every output box while its frame is in memory (`observe`), then splits and connects the tracklets over the whole clip (`refine`), as GTA-Link's `generate_tracklets.py` + `refine_tracklets.py`. Differences from upstream: the boxes come from the tracker state instead of a MOT file; output IDs are renumbered 1..N in sorted order and every score is 1 (upstream's `save_results`). The connect step (or the re-linker) always runs: upstream's `use_connect` switch is not offered. `spatial_factor` applies to GTA-Link's connect step only.

## Crossing cuts and re-linking

`tracker/crossings.py` and `tracker/relink.py`: optional steps of `refine.GTALink` between GTA-Link's split and connect. `gta_link.cut` cuts the split tracklets into pieces, and `gta_link.relink` connects the pieces in place of GTA-Link's connect step. Both are on in the Deep-EIoU preset. Their parameters and defaults are in `backend/serializers/object_tracker.py` (`default_gta_link_params`, `GTALinkCutParamsSerializer`, `GTALinkRelinkParamsSerializer`); the tests are in `tests/plugins/test_crossing_relink.py`.

## Camera motion

`tracker/camera_motion.py`: camera motion between consecutive frames, estimated from the video and consumed by trackers.

Per frame t a homography `rel[t]` maps frame t pixels to frame t-1 pixels (`rel[0]` = identity); `ok[t]` says whether that step was estimated or is a guess (a failed estimate, e.g. at a scene cut). Trackers warp their state step by step (`step`) and map positions between two frames only across a short gap (`between`), so estimation errors do not pile up in one global plane. Only a whole-clip rule such as the ball tracker's decoy tracklets needs a common plane (`to_mosaic`: frame 0).

Estimation (`StepEstimator`, one frame at a time; `CameraMotionEstimator` wraps it for the object tracker):

- **Point pairs** from the background of the two frames. `features`: `klt` (default) tracks Shi-Tomasi corners of frame t-1 into frame t with pyramidal Lucas-Kanade optical flow and keeps a corner only if tracking it back lands within `fb_px` of where it started; `orb` matches ORB descriptors with Lowe's ratio test. The detections of each frame (grown by `box_margin`) are masked out, since players and the ball move on their own.
- **Model**, fitted with RANSAC. `model="auto"` (default) fits a similarity (pan, tilt, zoom, roll) and a homography and keeps the homography only if it explains clearly more pairs (`auto_margin`). `homography`, `affine` and `similarity` force one model (the first two fall back to a similarity). For a planar scene (the pitch) or a camera that only rotates and zooms, one homography is exact for the whole image.
- **Plausibility.** A step is accepted only with enough inliers (`min_inliers` and `min_inlier_share` of the pairs), the image corners moving by at most `max_step` of the image diagonal, a scale change of at most `max_scale_step` and no fold.
- **Failures.** If no model is accepted, the previous step is repeated once (a pan continues), else identity. These steps are flagged (`ok` False) so a tracker can widen its position uncertainty there.
- **Fixed or moving.** `mode`: `auto` (default) passes the motion on only if at least `moving_share` of the steps move the image corners by more than `static_px`, so a fixed camera gives the same result as no estimation; `on` always passes it; `off` skips the estimation.

Per-frame limits (`static_px`, `max_step`, `max_scale_step`) are given at 30 fps and scaled to the decoding rate.

Known limits: on-screen overlays (score bug, logos) that are numerous enough pull a step towards identity; a non-planar background (stands) seen from a translating camera is only approximated by a homography.

## Ball tracker

`tracker/ball_tracker.py`, class `BallTracker`.

Integration with SportVid:

- Parameters are in physical units ([Units, ball scale and motion model](#units-ball-scale-and-motion-model)), converted per clip to pixels and frames at the decoding rate. Below `min_fps` the tracker is not `usable`; `object_tracker` then writes the ball candidates untracked.
- The caller passes only ball-class detections (`detections`), in frame pixels; there is no class filter here.
- The backend accepts `min_conf`, `init_conf`, `gate_mps`, `max_gap_s`, `decoy_tracklets` and `min_fps` (`KalmanBallTrackerParamsSerializer`); every other value is a plugin default (`DEFAULTS`) or a fixed internal (`FIXED`, never tuned). Keys of older runs that no longer exist (`gate_px`, `max_gap`, `player_hint`, ...) are ignored with a warning.

There is at most one ball in play, so this is not multi-object tracking: per frame the ball detections are *candidates*, and the tracker picks at most one of them as the ball. It works on the full candidate list of the clip (post-hoc, after the frame loop), in two stages:

1. **Global linking**: short tracklets, decoy spots left out ([Decoy tracklets](#decoy-tracklets)), then one best path through them for the whole clip.
2. **Segment refinement**: per track segment a confidence-weighted RTS smoother validates the weak detections, finds kick corners and fills gaps.

Given the camera's motion it also handles a moving camera ([Ball tracking with a moving camera](#ball-tracking-with-a-moving-camera)).

The defaults are not tuned to one detector or dataset; the design favours what is least sensitive to the footage, the detector and the noise model: global linking (every decision sees the whole clip), distance gates (a Mahalanobis gate is only as good as the noise model and shuts when the model is overconfident), a frame-rate-independent motion model, a fixed `max_gap_s` for gap filling, and decoys handled inside the linking rather than by a whole-clip filter. Evaluated on the DSHS recordings (amateur football, GoPro HERO11, Kinexon positional ground truth); the one sensitive value there is the gate (`gate_mps` 40 m/s: a hard shot of ~35 m/s plus a small prediction error).

### Global linking

Association is solved for the whole clip instead of greedily frame by frame. Detection confidence is used throughout, so a weak false positive cannot hijack the path while the real ball is unseen.

- **Tracklets**: short, unambiguous chains of candidates, each with its own constant-velocity Kalman filter (any number in parallel; every unclaimed candidate starts one). A candidate joins a chain inside its gate, `gate_mps` + `gate_growth_mps` per unseen frame (as distances per frame), the growth scaled by the candidate's confidence (0 at `min_conf`, full at `init_conf`): a weak candidate is only accepted near the prediction, however long the chain has been unseen. Candidates are assigned greedily by the cost (distance / gate - conf / 2). The Kalman update uses the measurement noise `meas_d / conf`, so a weak detection barely moves the filter. A chain ends after `tracklet_max_missed_s` unseen; single weak detections (fewer than `min_tracklet_len` and none >= `init_conf`) are discarded.
- **One best path** through the tracklets (dynamic programming; tracklets on the path never overlap in time). Path score = sum of tracklet scores + link scores:
  - tracklet: `det_reward + log LR(conf)` per detection minus half its innovations' squared Mahalanobis distance; log LR(conf) = `lr_scale * (logit(conf) - logit(init_conf))`;
  - *continuation* (same segment, gap <= `link_max_gap_s`): A's forward prediction lands within `gate_mps + gate_growth_mps * gap` (capped at `reacquire_max_m`) of B's backward estimate at B's first frame; score `-miss_cost_per_s` per second of gap minus half their Mahalanobis distance. A may lose up to `link_trim_max` *weak* trailing detections that overlap B (a coasting chain that picked up clutter before the ball's next chain starts). Into a non-eligible (short, unconfirmed) B only where the prediction's position sigma <= `gate_mps` (per frame); otherwise clutter in the middle of a long gap would be inserted just for its detection reward;
  - *resume* (new segment, gap <= `resume_max_gap_s`): B starts within `reacquire_m` of where A ended (a ball at rest where it was lost) and A has no consistent continuation into B; score `-resume_cost`;
  - *restart* / path start (new segment, any gap): only for an *eligible* tracklet, i.e. at least `confirm_frames` detections that fit a constant-velocity line within `tentative_resid_d` RMS and either move (>= `min_move_d` along that line) or are confident (mean conf >= `init_conf`); score `-birth_cost`. Hopping between static clutter spots is neither smooth nor moving, so static clutter (a sign, a cone, a spare ball) needs confident detections to start a path.

A decoy or clutter chain only wins where it out-scores the ball, and a ball that reappears far away is picked up as soon as its chain is eligible.

### Segment refinement

Per track segment, a confidence-weighted Kalman (RTS) smoother runs over the whole segment; gaps of up to `max_gap_s` are filled from the smoothed path. With confident detections on both sides this is the straight-line (constant-velocity) motion between them. The smoothed position std is reported per frame as `ball_sigma`.

Kicks (sudden changes of direction) are allowed where there is evidence for them:

- **One-sided support**: at every detection the path predicted from the *earlier* detections alone (forward filter) and from the *later* ones alone (backward filter) are compared with it. A kick corner lies on both: the ball arrives along the old direction and leaves along the new one. Where both agree (`outlier_d`) and the arriving and leaving velocities differ by more than `corner_dv_mps` (and significantly, given both filters' velocity uncertainty, so an unsettled estimate after a gap or at a segment end is no corner), the velocity is reset there (`kick_mps`) and the path bends instead of cutting the corner. The significance test is `_CORNER_D2` (~2 sigma).
- **Weak detections**: one (< `init_conf`) off the smoothed path (> `outlier_d`) is kept only if it is supported by both sides; at the end of a segment (no later detection within `max_gap_s`) by the earlier side. Anything else is dropped as a false positive and its frame treated as a gap. A supported weak detection is corroborated, so the final smoothing weights it as `init_conf`; gap fills follow the smoothed path, shifted to meet the kept detections on both sides.

### Decoy tracklets

A spot where the detector calls something "ball" that never moves (a cone, a spare ball, a marking) yields tracklets that stand still, and the more steadily it is detected, the longer they get. The path search rewards every detection, so a decoy seen in nearly every frame outscores the real ball's broken-up tracklets and the whole output sits on it.

Before the path search (`decoy_tracklets`, on by default; `_drop_decoys`), tracklets that stand still (90 % of their detections within `decoy_radius_d` of their median) and have >= `confirm_frames` detections are grouped by location, largest first. A group whose detections fill at least `decoy_min_share` of their span (first to last detection) is a decoy spot if

- **long tier**: the span is >= `decoy_min_span_s` (60 s), or
- **evidence tier**: the span is >= `min(decoy_min_span_s, max(decoy_short_span_s, decoy_clip_share * clip length))` and *moving* tracklets (not still, covering >= `min_move_d` on a constant-velocity run) are detected more than `reacquire_m` from the spot in at least `decoy_min_share` of its span: the ball is visibly in play elsewhere while the spot is seen.

Its tracklets, plus any tracklet whose detections all lie on a decoy spot, are left out of the path.

Only tracklets that stand still count, so a ball that keeps passing the same image spot (in play, it moves) is never a decoy. `decoy_min_span_s` is far longer than any rest of a ball in play (a set piece), and the share keeps a spot where the ball rests now and then over a match (a corner arc, the penalty spot) from qualifying. The long tier never fires on a clip shorter than `decoy_min_span_s`, and short uploads (15-60 s) are where a spare ball beside play takes the whole path: seen in every frame, it outscores the match ball's two or three tracklets. The evidence tier covers those. A ball at rest for a set piece has no moving ball elsewhere, so it stays; moving clutter (a player's foot or head called "ball") can supply false evidence, which is why a share of the span is required rather than a single moving tracklet. With the default clip share (0.5) the evidence tier only works on clips shorter than `2 * decoy_min_span_s`, so long footage keeps the long tier's behaviour exactly.

### Units, ball scale and motion model

Parameters carry their unit in the key's suffix: `_d` ball diameters, `_m` metres, `_mps` m/s, `_s` seconds, `_per_s` per second; no suffix: unitless (confidences, costs, counts, shares). `to_internal` converts them to pixels and frames; the internal names drop the suffix and add `_px` to lengths (`gate_mps` -> `gate_px` in px / frame, `max_gap_s` -> `max_gap` in frames).

The ball is the ruler: its diameter in px (`ball_size_px`, per clip: the median short side of the confident candidates, one vote per place so a still object does not outvote the ball) is taken as `BALL_DIAMETER_M` (0.22 m). So the same values hold at any resolution, zoom and frame rate: scaling the footage scales the track exactly. One scale per clip ignores perspective (the ball is 1.5-3x larger on the near side of a wide view) and a zooming camera. Without any candidate a placeholder scale is used (nothing is tracked then).

Motion model (`_Motion`): constant velocity on the ball centre, state [x, y, vx, vy], one step per frame, with continuous white-noise acceleration, Q_n = q [[n³/3, n²/2], [n²/2, n]] per axis (n frames), q from `vel_noise_mps` (the velocity std gained per √s of unseen motion). The noise injected per second does not depend on the frame rate. Measurement noise: (`meas_d` / conf)². `vel_prior_mps` is the velocity std of a new track, `kick_mps` the one released at a kick corner.

### Ball tracking with a moving camera

If the caller passes a camera motion (`inputs["camera_motion"]`, a `CameraMotion` from [Camera motion](#camera-motion); `None` for a fixed camera), the tracker compensates it. All tracking geometry stays in the *current frame's* pixels, so every converted parameter keeps its meaning however far the camera moves:

- every Kalman step (tracklets, the refinement's filters and smoother) predicts in the previous frame and maps the state into the next one: position through the homography, velocity and covariance through its Jacobian (the smoother uses the linearised step);
- comparisons across frames (continuation and resume links, the constant-velocity checks of new chains) map the earlier position into the later frame;
- a step whose estimate failed (`CameraMotion.ok`) adds `cam_fail_m`² to the position variance instead of trusting a guess;
- only the decoy rule needs one plane for the whole clip: frame 0's (the chained homographies, `CameraMotion.to_mosaic`), with `decoy_radius_d` converted by the local scale of that mapping. The chain drifts slowly, so a decoy seen across a long camera move may split into two spots.

### Output

One dict per frame:

```python
{
    "frame_id": int,
    "ball_box": np.ndarray (4,) tlwh | None,
    "ball_score": float,           # detection confidence; 0 when interpolated / missing
    "ball_segment": int,           # track segment (a restart or resume starts a new one); -1 if none
    "ball_status": "detected" | "interpolated" | "none",
    "ball_sigma": float | None,    # smoothed position std (px); None if no ball
}
```

## Open TODOs

- `object_tracker.py` › `ObjectTracker.call`, video decoding: batch decoding with a `VideoBatcher` for mini-batch inference.
- `object_tracker.py` › `ObjectTracker.call`, output `meta_dict["team_ids"]`: the team/role assignment assumes team sports. Make it sport-agnostic.
