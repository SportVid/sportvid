"""Four placed points with three on one pitch line (say, three corners along a goal line) leave a homography that is
singular: it has no inverse, so drawing the pitch into the video (pitch -> video) has nothing to work with. The DLT
plugin now rejects such a fit; a stored calibration that still has one maps nothing instead of crashing.

The scenario: a rank-deficient homography that maps the whole plane onto one line, as such a fit can come out."""
import numpy as np

from backend.utils.projection import pitch_to_video

SINGULAR = np.array([[1.0, 0.0, 0.0], [0.0, 0.0, 0.0], [0.0, 0.0, 1.0]])   # maps the whole plane onto y = 0


def test_pitch_to_video_with_a_singular_homography_maps_nothing():
    points = pitch_to_video([[0.2, 0.3], [0.6, 0.7]], SINGULAR, None)
    assert points.shape == (2, 2)
    assert np.isnan(points).all()


def test_pitch_to_video_with_a_regular_homography_still_maps():
    """Control: the guard only catches the singular case."""
    H = np.diag([2.0, 2.0, 1.0])
    points = pitch_to_video([[0.4, 0.4]], H, None, in_front=[[0.2, 0.2]])
    np.testing.assert_allclose(points, [[0.2, 0.2]])
