"""
FPS / latency benchmark for PostGuard on recorded videos (offline).

Replays recorded clips through the same per-frame processing the
monitoring page uses, and times each stage:

    decode -> camera roll correction (level_frame) -> DetectionService
           -> assess_current_posture -> BlinkDetectionService
           -> ValidatedRiskPipelineService

No program code is changed; this only adds timing around real modules.

Notes
- The monitoring page runs detection on every 5th camera frame
  (monitoring_page.py, `frame_count % 5 == 0`) with a 30 ms UI timer.
  The report gives both the pipeline capacity (1 / per-frame time) and
  the effective detection rate the app would reach at 30 FPS camera input.
- Risk pipeline gets baseline_data=None (no recorded baseline exists for
  these clips), so its timing is a lower bound; it is pure Python and
  small next to MediaPipe.

Usage (from desktop/):
    .venv/Scripts/python.exe tools/video_validation/fps_benchmark.py \
        VIDEO [VIDEO ...] --out OUT_DIR [--roll 2.0] [--max-frames N] [--stride 1]
"""

from __future__ import annotations

import argparse
import csv
import json
import platform
import statistics
import sys
import time
from pathlib import Path

import cv2

SCRIPT_DIR = Path(__file__).resolve().parent
DESKTOP_DIR = SCRIPT_DIR.parents[1]
BACKEND_DIR = DESKTOP_DIR.parent / "backend"

# Keep tools/video_validation/app.py from shadowing the desktop `app` package.
sys.path = [p for p in sys.path if Path(p or ".").resolve() != SCRIPT_DIR]
for path in (BACKEND_DIR, DESKTOP_DIR):
    sys.path.insert(0, str(path))

from app.services.detection_service import DetectionService  # noqa: E402
from app.services.blink_detection_service import BlinkDetectionService  # noqa: E402
from app.services.validated_risk_pipeline_service import (  # noqa: E402
    ValidatedRiskPipelineService,
)
from app.services.camera_setup.roll_correction import level_frame  # noqa: E402
from camera_card.posture_assessment.current_posture_assessment import (  # noqa: E402
    assess_current_posture,
)

STAGES = ("decode", "roll", "detect", "assess", "blink", "risk")
APP_DETECTION_EVERY_N_FRAMES = 5
CAMERA_FPS = 30.0


def percentile(values, q):
    if not values:
        return None
    ordered = sorted(values)
    k = (len(ordered) - 1) * q
    lo = int(k)
    hi = min(lo + 1, len(ordered) - 1)
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (k - lo)


def summarize_ms(values):
    return {
        "mean_ms": statistics.fmean(values),
        "sd_ms": statistics.pstdev(values),
        "p50_ms": percentile(values, 0.50),
        "p95_ms": percentile(values, 0.95),
        "max_ms": max(values),
    }


def system_info():
    info = {
        "platform": platform.platform(),
        "processor": platform.processor(),
        "python": platform.python_version(),
        "opencv": cv2.__version__,
    }
    try:
        import psutil

        info["cpu_physical"] = psutil.cpu_count(logical=False)
        info["cpu_logical"] = psutil.cpu_count(logical=True)
        info["ram_gb"] = round(psutil.virtual_memory().total / 1024**3, 1)
    except ImportError:
        pass
    try:
        import mediapipe

        info["mediapipe"] = mediapipe.__version__
    except Exception:
        pass
    return info


def benchmark_video(video_path, roll_deg, max_frames, stride, warmup):
    capture = cv2.VideoCapture(str(video_path))
    if not capture.isOpened():
        raise RuntimeError(f"Cannot open video: {video_path}")

    video_fps = capture.get(cv2.CAP_PROP_FPS) or 0.0
    width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT))

    detector = DetectionService()
    blink = BlinkDetectionService()
    risk = ValidatedRiskPipelineService()

    rows = []
    cpu_samples = []
    try:
        import psutil

        process = psutil.Process()
        process.cpu_percent(None)
    except ImportError:
        process = None

    frame_index = -1
    processed = 0
    wall_start = time.perf_counter()
    try:
        while True:
            t0 = time.perf_counter()
            ok, frame = capture.read()
            t_decode = time.perf_counter() - t0
            if not ok:
                break
            frame_index += 1
            if frame_index % stride:
                continue

            t = {"decode": t_decode}

            s = time.perf_counter()
            corrected = (
                level_frame(frame, roll_deg, remove_black_border=True)
                if abs(roll_deg) > 1e-9
                else frame
            )
            t["roll"] = time.perf_counter() - s

            s = time.perf_counter()
            detection = detector.process_frame(corrected)
            t["detect"] = time.perf_counter() - s

            s = time.perf_counter()
            assess_current_posture(detection)
            t["assess"] = time.perf_counter() - s

            now = time.monotonic()
            s = time.perf_counter()
            blink.process_detection(detection, now=now)
            t["blink"] = time.perf_counter() - s

            s = time.perf_counter()
            try:
                risk.process_detection(detection, None, now=now)
            except Exception:
                pass
            t["risk"] = time.perf_counter() - s

            processed += 1
            if processed <= warmup:
                continue

            row = {"frame_index": frame_index}
            row.update({k: v * 1000.0 for k, v in t.items()})
            row["processing_ms"] = sum(t[k] for k in STAGES if k != "decode") * 1000.0
            row["total_ms"] = row["processing_ms"] + row["decode"]
            row["pose_detected"] = bool(detection.get("pose_detected"))
            row["face_detected"] = bool(detection.get("face_detected"))
            rows.append(row)

            if process is not None and processed % 30 == 0:
                cpu_samples.append(process.cpu_percent(None))

            if max_frames and len(rows) >= max_frames:
                break
            if processed % 1000 == 0:
                print(f"  {video_path.name}: {processed:,} frames", flush=True)
    finally:
        capture.release()
        close = getattr(detector, "close", None)
        if callable(close):
            close()

    wall = time.perf_counter() - wall_start
    if not rows:
        raise RuntimeError(f"No frames measured: {video_path}")

    processing = [r["processing_ms"] for r in rows]
    total = [r["total_ms"] for r in rows]

    # Per-second throughput windows (consecutive groups of measured frames
    # whose summed processing time fills ~1 s) -> FPS mean/SD/min.
    window_fps = []
    acc, count = 0.0, 0
    for value in processing:
        acc += value
        count += 1
        if acc >= 1000.0:
            window_fps.append(count / (acc / 1000.0))
            acc, count = 0.0, 0

    capacity_fps = 1000.0 / statistics.fmean(processing)
    summary = {
        "video": str(video_path),
        "resolution": f"{width}x{height}",
        "video_fps": round(video_fps, 3),
        "roll_correction_deg": roll_deg,
        "frames_measured": len(rows),
        "warmup_frames_excluded": warmup,
        "wall_seconds": round(wall, 2),
        "pose_detected_ratio": sum(r["pose_detected"] for r in rows) / len(rows),
        "face_detected_ratio": sum(r["face_detected"] for r in rows) / len(rows),
        "processing_per_frame": summarize_ms(processing),
        "total_with_decode_per_frame": summarize_ms(total),
        "stages": {k: summarize_ms([r[k] for r in rows]) for k in STAGES},
        "capacity_fps_mean": capacity_fps,
        "capacity_fps_p95_frame": 1000.0 / percentile(processing, 0.95),
        "window_fps_mean": statistics.fmean(window_fps) if window_fps else None,
        "window_fps_sd": statistics.pstdev(window_fps) if window_fps else None,
        "window_fps_min": min(window_fps) if window_fps else None,
        "app_effective_detection_hz": min(
            CAMERA_FPS / APP_DETECTION_EVERY_N_FRAMES, capacity_fps
        ),
        "process_cpu_percent_mean": statistics.fmean(cpu_samples) if cpu_samples else None,
    }
    return summary, rows


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("videos", nargs="+", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--roll", type=float, default=2.0,
                        help="roll correction in degrees (0 = skip); default 2.0")
    parser.add_argument("--max-frames", type=int, default=0)
    parser.add_argument("--stride", type=int, default=1)
    parser.add_argument("--warmup", type=int, default=30)
    parser.add_argument("--label", default="",
                        help="load condition label, e.g. idle / normal / heavy")
    args = parser.parse_args()

    args.out.mkdir(parents=True, exist_ok=True)
    report = {"label": args.label, "system": system_info(), "videos": []}
    all_processing = []

    for video in args.videos:
        print(f"Benchmarking {video} ...", flush=True)
        summary, rows = benchmark_video(
            video, args.roll, args.max_frames, args.stride, args.warmup
        )
        report["videos"].append(summary)
        all_processing.extend(r["processing_ms"] for r in rows)

        csv_path = args.out / f"{video.stem}_fps_frames.csv"
        with csv_path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
            writer.writeheader()
            writer.writerows(rows)

        p = summary["processing_per_frame"]
        print(
            f"  capacity {summary['capacity_fps_mean']:.1f} FPS | "
            f"{p['mean_ms']:.1f} ms mean, P95 {p['p95_ms']:.1f} ms | "
            f"window FPS min {summary['window_fps_min']:.1f}",
            flush=True,
        )

    overall = summarize_ms(all_processing)
    overall["capacity_fps_mean"] = 1000.0 / overall["mean_ms"]
    overall["frames_measured"] = len(all_processing)
    report["overall"] = overall

    suffix = f"_{args.label}" if args.label else ""
    json_path = args.out / f"fps_benchmark{suffix}.json"
    json_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nOverall: {overall['capacity_fps_mean']:.1f} FPS "
          f"({overall['mean_ms']:.1f} ms mean, P95 {overall['p95_ms']:.1f} ms) "
          f"over {overall['frames_measured']:,} frames")
    print(f"Report: {json_path}")


if __name__ == "__main__":
    main()
