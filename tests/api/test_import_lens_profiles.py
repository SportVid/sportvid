"""import_lens_profiles runs at every backend start with --if-missing: it downloads Gyroflow's lens profiles once per
pinned commit, so a restart costs nothing and bumping the commit imports the new ones on the next start."""
import json

import pytest
from django.core.management import call_command

from backend.management.commands import import_lens_profiles as command
from backend.models import LensProfile

PROFILE = {
    "name": "GoPro HERO11 Wide 4K",
    "camera_brand": "GoPro",
    "camera_model": "HERO11 Black",
    "calib_dimension": {"w": 3840, "h": 2160},
    "fisheye_params": {
        "camera_matrix": [[1800.0, 0.0, 1920.0], [0.0, 1800.0, 1080.0], [0.0, 0.0, 1.0]],
        "distortion_coeffs": [0.05, 0.01, 0.0, 0.0],
    },
}


@pytest.fixture
def downloads(monkeypatch):
    """The commits downloaded; each download yields one GoPro profile."""
    commits = []

    def fake_tarball(commit):
        commits.append(commit)
        yield "GoPro/HERO11/wide.json", json.dumps(PROFILE).encode()

    monkeypatch.setattr(command, "_iter_tarball", fake_tarball)
    return commits


def test_imports_once_per_commit(db, downloads):
    call_command("import_lens_profiles", "--if-missing")
    call_command("import_lens_profiles", "--if-missing")
    assert downloads == [command.DEFAULT_COMMIT]
    assert LensProfile.objects.filter(source_commit=command.DEFAULT_COMMIT).count() == 1


def test_a_new_commit_is_imported(db, downloads):
    call_command("import_lens_profiles", "--if-missing")
    call_command("import_lens_profiles", "--if-missing", "--commit", "newer")
    assert downloads == [command.DEFAULT_COMMIT, "newer"]
    assert LensProfile.objects.get().source_commit == "newer"


def test_without_the_flag_it_always_downloads(db, downloads):
    call_command("import_lens_profiles")
    call_command("import_lens_profiles")
    assert len(downloads) == 2
