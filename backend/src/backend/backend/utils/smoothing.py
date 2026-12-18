"""
Problem statement:
The projections of player positions on the 2D pitch are very jittery and show larger jumps.
Occasionally, the foot point can move several pixels from frame to frame with the top of the box only shifting slightly (<= 1px).
This is a problem, since on the pitch foot movements of several pixels can mean several meters.
To set this into perspective: For a test video, a single vertical pixel is about 0.09m for players near the camera, and 0.33m for far ones.

RTS smoothing in "pitch coordinates" (m) with outlier handling can help here. 

This class needs a completed calibration and an optional preceeding pitch_filter that post-processed the player tracks.
It just applies the basic math, all the backend logic is done in the file `tasks/player_smoothing.py`.
"""

# TODO
def motion_model():
    """Defines the motion model for the player state in meters and m/s.
    """    
