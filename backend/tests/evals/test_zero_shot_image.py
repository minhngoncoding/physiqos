"""load_image: reads a dataset image only if it is the file that was labeled."""

import hashlib

import pytest

from evals.predictors.zero_shot_image import load_image


def image_ref(path, data: bytes) -> dict:
    return {"path": str(path), "sha256": hashlib.sha256(data).hexdigest()}


def test_loads_the_labeled_file(tmp_path):
    file = tmp_path / "meal.png"
    file.write_bytes(b"png-bytes")

    image = load_image(image_ref(file, b"png-bytes"))  # absolute path: resolve() keeps it

    assert image.data == b"png-bytes"
    assert image.media_type == "image/png"


def test_changed_file_is_refused(tmp_path):
    file = tmp_path / "meal.png"
    file.write_bytes(b"re-encoded")

    with pytest.raises(ValueError, match="sha256 mismatch"):
        load_image(image_ref(file, b"png-bytes"))


def test_missing_file_is_refused(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_image(image_ref(tmp_path / "gone.png", b"x"))
