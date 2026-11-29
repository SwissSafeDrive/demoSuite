"""Re-encode the demo clips as HEVC with every tracked plate region blurred into the video."""

import argparse
import shutil
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

import cv2
import numpy as np

from .footage import CLIPS, locate_clip
from .pass_fixture import load_passes
from .publish_assets import DEFAULT_FOOTAGE

DEFAULT_OUTPUT = DEFAULT_FOOTAGE
DEFAULT_BITRATE = "40M"
GOP = 5


def plate_blur(image, box):
    """Blur the bottom 35% of the box plus 8 px, as the windshield crops were cut."""
    x1, y1, x2, y2 = box
    left, top, right, bottom = np.rint([x1, y1 + .65 * (y2 - y1), x2, y2 + 8]).astype(int)
    left, right = np.clip([left, right], 0, image.shape[1])
    top, bottom = np.clip([top, bottom], 0, image.shape[0])
    patch = image[top:bottom, left:right]
    if patch.size:
        sigma = max(8, (x2 - x1) * .045)
        patch[:] = cv2.GaussianBlur(patch, (0, 0), sigma, borderType=cv2.BORDER_REPLICATE)


def blur_boxes_by_frame(records):
    """Every fixture box per frame; Snapshot frames also carry the Snapshot box."""
    boxes = defaultdict(list)
    for record in records:
        for frame, box, _ in record["geometry"]:
            boxes[frame].append(box)
        for snapshot in record["best_snapshots"]:
            boxes[snapshot["frame"]].append(snapshot["box_px"])
    return boxes


def bitrate_kbps(bitrate):
    """x265 VBV limits take kbit/s, while ffmpeg's -b:v takes suffixes like 40M."""
    scale = {"k": 1, "M": 1000}.get(bitrate[-1])
    return int(float(bitrate[:-1]) * scale) if scale else int(bitrate) // 1000


def preblur_clip(source, output, boxes, bitrate=DEFAULT_BITRATE, gop=GOP):
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg was not found on PATH; install it to pre-blur footage")
    capture = cv2.VideoCapture(str(source))
    try:
        width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT))
        fps = capture.get(cv2.CAP_PROP_FPS)
        output.parent.mkdir(parents=True, exist_ok=True)
        kbps = bitrate_kbps(bitrate)
        encoder = subprocess.Popen(
            [ffmpeg, "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24",
             "-s", f"{width}x{height}", "-r", f"{fps:g}", "-i", "-", "-an",
             "-vf", "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p",
             "-c:v", "libx265", "-preset", "fast", "-profile:v", "main", "-b:v", bitrate,
             "-x265-params",
             f"keyint={gop}:min-keyint={gop}:scenecut=0:open-gop=0:bframes=2:vbv-maxrate={kbps}:vbv-bufsize={kbps}:log-level=error",
             "-tag:v", "hvc1",
             "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
             "-color_range", "tv", "-movflags", "+faststart", str(output)],
            stdin=subprocess.PIPE)
        frame = 0
        while True:
            ok, image = capture.read()
            if not ok:
                break
            for box in boxes.get(frame, ()):
                plate_blur(image, box)
            encoder.stdin.write(image.tobytes())
            frame += 1
        encoder.stdin.close()
        if encoder.wait():
            raise OSError(f"{source}: ffmpeg failed")
    finally:
        capture.release()
    return frame


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--bitrate", default=DEFAULT_BITRATE)
    parser.add_argument("--clip", action="append", choices=CLIPS)
    args = parser.parse_args(argv)
    cv2.setNumThreads(8)
    records = list(load_passes().values())
    for clip in args.clip or CLIPS:
        clip_records = [r for r in records if r["clip"]["id"] == clip]
        count = preblur_clip(locate_clip(clip), args.output / f"{clip}.mp4",
                             blur_boxes_by_frame(clip_records), args.bitrate)
        print(f"{clip}: {count} frames", flush=True)


if __name__ == "__main__":
    sys.exit(main())
