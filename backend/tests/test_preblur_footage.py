import json
import subprocess
from pathlib import Path

import cv2
import numpy as np
import pytest

from backend.pass_fixture import load_passes
from backend import preblur_footage
from backend.preblur_footage import blur_boxes_by_frame, plate_blur, preblur_clip

FFMPEG = "/opt/homebrew/bin/ffmpeg"
FFPROBE = "/opt/homebrew/bin/ffprobe"


def noise(height, width, seed=0):
    return np.random.default_rng(seed).integers(0, 256, (height, width, 3), dtype=np.uint8)


def test_plate_blur_covers_bottom_35_percent_plus_8px_only():
    image = noise(400, 400)
    original = image.copy()
    plate_blur(image, [100, 100, 200, 200])
    # Box height 100: blurred rows are 165..208, columns 100..200.
    assert np.array_equal(image[:165], original[:165])
    assert np.array_equal(image[208:], original[208:])
    assert np.array_equal(image[:, :100], original[:, :100])
    assert np.array_equal(image[:, 200:], original[:, 200:])
    inside = image[170:200, 110:190].astype(float)
    assert inside.std() < original[170:200, 110:190].astype(float).std() / 4


def test_plate_blur_clips_box_to_image():
    image = noise(100, 100)
    plate_blur(image, [-20, 50, 130, 140])
    assert image.shape == (100, 100, 3)


def test_blur_boxes_include_regular_and_snapshot_box_on_snapshot_frames():
    record = {
        "passId": "X",
        "geometry": [[1, [0, 0, 10, 10], None], [2, [1, 1, 11, 11], None]],
        "best_snapshots": [{"frame": 2, "box_px": [5, 5, 50, 50]}],
    }
    boxes = blur_boxes_by_frame([record])
    assert boxes[1] == [[0, 0, 10, 10]]
    assert boxes[2] == [[1, 1, 11, 11], [5, 5, 50, 50]]


def test_blur_boxes_cover_every_fixture_geometry_row_of_a_clip():
    records = [r for r in load_passes().values() if r["clip"]["id"] == "Cba002"]
    boxes = blur_boxes_by_frame(records)
    for record in records:
        for frame, box, _ in record["geometry"]:
            assert box in boxes[frame] or any(s["frame"] == frame for s in record["best_snapshots"])


def probe(path, *entries):
    out = subprocess.run(
        [FFPROBE, "-v", "error", "-count_frames", "-select_streams", "v", "-show_entries",
         "stream=" + ",".join(entries), "-of", "json", str(path)],
        capture_output=True, text=True, check=True).stdout
    return json.loads(out)["streams"][0]


@pytest.fixture
def source_clip(tmp_path):
    path = tmp_path / "src.mp4"
    frames = 12
    subprocess.run(
        [FFMPEG, "-v", "error", "-f", "lavfi", "-i", "color=gray:size=320x180:rate=25,noise=alls=80:allf=t",
         "-f", "lavfi", "-i", "sine=frequency=440", "-frames:v", str(frames), "-shortest",
         "-c:v", "libx264", "-g", "25", "-pix_fmt", "yuv420p", "-c:a", "aac", str(path)],
        check=True)
    return path


def test_preblur_clip_keeps_frame_count_drops_audio_keyframes_and_blurs(tmp_path, source_clip):
    out = tmp_path / "out" / "clip.mp4"
    box = [100, 40, 220, 140]
    preblur_clip(source_clip, out, {3: [box], 4: [box]}, bitrate="20M", gop=5)

    info = probe(out, "codec_name", "codec_tag_string", "profile", "pix_fmt", "width", "height", "r_frame_rate", "nb_read_frames")
    assert (info["codec_name"], info["codec_tag_string"], info["profile"], info["pix_fmt"]) == ("hevc", "hvc1", "Main", "yuv420p")
    assert (info["width"], info["height"]) == (320, 180)
    assert info["r_frame_rate"] == "25/1"
    assert info["nb_read_frames"] == "12"
    streams = subprocess.run([FFPROBE, "-v", "error", "-show_entries", "stream=codec_type", "-of", "csv=p=0", str(out)],
                             capture_output=True, text=True, check=True).stdout.split()
    assert streams == ["video"]
    flags = subprocess.run(
        [FFPROBE, "-v", "error", "-select_streams", "v", "-show_entries", "packet=flags", "-of", "csv=p=0", str(out)],
        capture_output=True, text=True, check=True).stdout.split()
    key = [i for i, f in enumerate(flags) if f.startswith("K")]
    assert key[0] == 0 and max(b - a for a, b in zip(key, key[1:] + [len(flags)])) <= 5

    def frame(path, n):
        cap = cv2.VideoCapture(str(path))
        cap.set(cv2.CAP_PROP_POS_FRAMES, n)
        ok, image = cap.read()
        assert ok
        return image.astype(float)

    def lower(image):
        return image[100:140, 110:210]

    def sharpness(image):
        return np.abs(np.diff(lower(image), axis=1)).mean()

    assert sharpness(frame(out, 3)) < sharpness(frame(source_clip, 3)) / 2
    assert abs(sharpness(frame(out, 8)) - sharpness(frame(source_clip, 8))) < 0.2 * sharpness(frame(source_clip, 8))


def test_preblur_clip_fails_clearly_when_ffmpeg_is_not_on_the_path(tmp_path, monkeypatch):
    monkeypatch.setattr(preblur_footage.shutil, "which", lambda name: None)
    with pytest.raises(RuntimeError, match="ffmpeg"):
        preblur_clip(tmp_path / "in.mp4", tmp_path / "out.mp4", {})
