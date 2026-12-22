"""
Re-run blink validation at a reduced detection rate on recorded clips.

The monitoring page runs detection on every DETECTION_FRAME_INTERVAL-th
camera frame (2 -> ~15 Hz). The paper's blink validation processed every
frame (~30 Hz). This script replays the same clips and ground truth through
postguard_detection_validation_v4.run_detection_validation, but feeds only
every Nth frame. Timestamps stay true (frame_index * N / fps), so the
±0.25 s matching rule is unchanged. v4 itself is not modified.

Usage (from desktop/):
    .venv/Scripts/python.exe tools/video_validation/blink_rate_validation.py \
        --pair VIDEO GROUND_TRUTH_CSV [--pair ...] --out OUT_DIR --stride 2
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import cv2

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

import postguard_detection_validation_v4 as v4  # noqa: E402


class StridedCapture:
    """cv2.VideoCapture that returns every Nth frame and reports fps / N."""

    def __init__(self, path, stride):
        self._capture = _RealVideoCapture(path)
        self._stride = stride

    def isOpened(self):
        return self._capture.isOpened()

    def get(self, prop):
        value = self._capture.get(prop)
        if prop == cv2.CAP_PROP_FPS:
            return value / self._stride
        if prop == cv2.CAP_PROP_FRAME_COUNT:
            return int(value) // self._stride
        return value

    def read(self):
        ok, frame = self._capture.read()
        for _ in range(self._stride - 1):
            if not self._capture.grab():
                break
        return ok, frame

    def release(self):
        self._capture.release()


_RealVideoCapture = cv2.VideoCapture


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--pair", nargs=2, action="append", required=True,
                        metavar=("VIDEO", "GROUND_TRUTH"))
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--stride", type=int, default=2)
    args = parser.parse_args()

    stride = args.stride
    v4.cv2.VideoCapture = lambda path: StridedCapture(path, stride)

    totals = {"human": 0, "system": 0, "matched": 0}
    rows = []
    for video, gt in args.pair:
        video = Path(video)
        annotations = v4.load_ground_truth(gt)
        out_dir = args.out / f"stride{stride}" / video.stem
        print(f"{video.name} (stride {stride}) ...", flush=True)
        result = v4.run_detection_validation(video, annotations, out_dir)
        s = result["blink_summary"]
        print(f"  {s}", flush=True)
        rows.append({"video": str(video), "ground_truth": str(gt), **s})

    for r in rows:
        totals["human"] += int(r.get("human_blinks", 0) or 0)
        totals["system"] += int(r.get("system_blinks", 0) or 0)
        totals["matched"] += int(r.get("matched", 0) or 0)
    p = totals["matched"] / totals["system"] if totals["system"] else 0.0
    rc = totals["matched"] / totals["human"] if totals["human"] else 0.0
    totals.update(precision=p, recall=rc,
                  f1=(2 * p * rc / (p + rc)) if p + rc else 0.0)

    args.out.mkdir(parents=True, exist_ok=True)
    path = args.out / f"blink_rate_stride{stride}.json"
    path.write_text(json.dumps({"stride": stride, "clips": rows, "total": totals},
                               indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nTOTAL stride {stride}: {totals}\nReport: {path}")


if __name__ == "__main__":
    main()
