"""The annotation-quality meter grades the points clicked so far like a password-strength meter: the weakest of three
measures (how many different pitch points, how many off the line holding most of them, how much of the frame they
span) sets the level, and the hints name what holds it back.

The scenario: a penalty area seen by a wide-angle camera. ``AREA`` are eight points around it (goal line, 5.5 m and
16.5 m lines, penalty mark) and ``CLICKS`` where they appear in the frame, spread over its lower half."""
import json

import numpy as np
import pytest

from backend.utils.annotation_quality import annotation_quality, points_off_line
from tests.factories import make_video

AREA = np.array([[0.0, 13.84], [0.0, 54.16], [5.5, 24.84], [5.5, 43.16], [16.5, 13.84], [16.5, 54.16], [11.0, 34.0],
                 [0.0, 34.0]])
CLICKS = np.array([[0.10, 0.45], [0.90, 0.45], [0.30, 0.52], [0.70, 0.52], [0.05, 0.75], [0.95, 0.75], [0.50, 0.62],
                   [0.50, 0.46]])


def test_a_well_spread_set_is_strong():
    quality = annotation_quality(CLICKS, AREA)
    assert (quality["label"], quality["hints"], quality["next"]) == ("strong", [], None)


def test_fewer_than_four_points_are_insufficient():
    quality = annotation_quality(CLICKS[:3], AREA[:3])
    assert quality["level"] == 0
    assert "more_points" in quality["hints"]


def test_points_along_one_line_hold_the_level_back():
    """Why the measure exists: five points on the goal line and one off it fit a homography that is nearly singular,
    however many points there are and however far they spread."""
    on_line = np.array([[0.0, y] for y in (5.0, 15.0, 25.0, 35.0, 45.0)] + [[16.5, 34.0]])
    clicks = np.array([[0.1, 0.45], [0.3, 0.46], [0.5, 0.47], [0.7, 0.46], [0.9, 0.45], [0.5, 0.9]])
    quality = annotation_quality(clicks, on_line)
    assert quality["measures"]["off_line"] == 1
    assert quality["label"] == "weak"
    assert quality["hints"] == ["off_line"]


def test_clicks_bunched_in_the_frame_hold_the_level_back():
    """The same pitch points clicked within a small part of the image: only the spread is short."""
    bunched = 0.5 + (CLICKS - 0.5) * 0.15
    quality = annotation_quality(bunched, AREA)
    assert quality["measures"]["spread"] < 0.01
    assert quality["hints"] == ["spread"]


def test_points_off_line_counts_the_points_off_the_fullest_line():
    assert points_off_line(np.array([[0.0, 0.0], [0.0, 10.0], [0.0, 20.0], [10.0, 5.0]])) == 1
    assert points_off_line(AREA) == 5          # the goal line holds three of the eight


def _post(client, body):
    return client.post("/calibration_assets/annotation_quality", json.dumps(body), content_type="application/json")


def test_the_endpoint_counts_a_point_clicked_on_several_frames_once(alice, client):
    """A marker clicked on two frames is one pitch point; its clicks are averaged."""
    video = make_video(alice, field_length=105.0, field_width=68.0)
    points = [{"name": f"p{i}", "pitch": [{"x": x / 105.0, "y": y / 68.0}], "video": [{"x": u, "y": v}]}
              for i, ((x, y), (u, v)) in enumerate(zip(AREA, CLICKS))]
    points[0]["video"].append({"x": CLICKS[0][0] + 0.02, "y": CLICKS[0][1]})
    points.append({"name": "p0-again", "pitch": points[0]["pitch"], "video": [{"x": 0.2, "y": 0.2}]})
    response = _post(client, {"video_id": video.id.hex, "sport": "soccer", "object_type": "custom", "points": points})
    quality = response.json()["quality"]
    assert quality["measures"]["count"] == len(AREA)
    assert quality["label"] == "strong"


@pytest.mark.parametrize("points", [
    pytest.param([], id="nothing_clicked"),
    pytest.param([{"name": "p", "pitch": [{"x": 0.5, "y": 0.5}], "video": [{"x": None, "y": None}]}],
                 id="placed_on_the_pitch_only"),
])
def test_the_endpoint_grades_no_clicks_as_insufficient(alice, client, points):
    response = _post(client, {"sport": "soccer", "object_type": "custom", "points": points})
    assert response.json()["quality"]["level"] == 0


def test_the_endpoint_refuses_a_video_the_user_cannot_read(alice, client):
    from tests.factories import make_user

    other = make_video(make_user("bob"))
    response = _post(client, {"video_id": other.id.hex, "points": []})
    assert response.json() == {"status": "error", "type": "not_exist"}
