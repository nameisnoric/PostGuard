"""
Compare posture classification with and without Personal Baseline.

Offline, on existing validation outputs only (no video reprocessing).
Each *_frame_details.csv from the threshold experiments stores, per frame,
the ground-truth label and the raw measured angle. This script re-classifies
every frame two ways with the same thresholds:

    absolute : label from the raw angle            (what the system does today)
    relative : label from (raw angle - baseline)   (baseline-corrected)

Baseline sources (reported separately):
    measured : mean of the participant's Personal Baseline runs
               (baseline_ground_truth.csv, from the real calibration)
    clip     : mean raw angle over the clip's first NEUTRAL ground-truth
               interval (same session, so it absorbs per-clip setup offsets)

Classification follows current_posture_assessment.py (strict < and >,
exact threshold == neutral). The absolute condition is checked against the
'predicted' column of each CSV so the rule mapping is verified, not assumed.

Usage (from desktop/):
    .venv/Scripts/python.exe tools/video_validation/baseline_comparison.py \
        --root "C:/Users/.../Validation PostGuard" --out OUT_DIR
"""

from __future__ import annotations

import argparse
import csv
import json
import statistics
from pathlib import Path

# feature -> (negative_label, positive_label, [(name, neg, pos), ...], folder, csv glob)
FEATURES = {
    "shoulder_tilt": {
        "labels": ("LEFT_SHOULDER_HIGH", "RIGHT_SHOULDER_HIGH"),
        "thresholds": [("paper_production", -2.0, 4.0), ("system_default", -3.0, 3.0)],
        "folder": "PostureProductShoulder",
        "csv": "shoulder_tilt_production_-2_4_frame_details.csv",
        # The -3/+3 run has its own CSV; reading it keeps the absolute result
        # identical to the validation engine's report (paper Table 9).
        "csv_by_threshold": {
            "system_default": ("PostureResearchShoulder",
                               "shoulder_tilt_research_candidate_-3_3_frame_details.csv"),
        },
    },
    "neck_lateral_tilt": {
        # value > +5 -> TILT_LEFT, value < -7 -> TILT_RIGHT
        "labels": ("TILT_RIGHT", "TILT_LEFT"),
        "thresholds": [("paper_production", -7.0, 5.0)],
        "folder": "PostureProductNecklateral",
        "csv": "neck_lateral_tilt_production_-7_5_frame_details.csv",
    },
    "neck_flexion": {
        "labels": ("EXTENSION", "FLEXION"),
        "thresholds": [("paper_production", -10.0, 10.0)],
        "folder": "PostureProductNeckflex",
        "csv": "neck_flexion_production_-10_10_frame_details.csv",
    },
}
BASELINE_FIELD = {
    "shoulder_tilt": "shoulder_tilt",
    "neck_lateral_tilt": "neck_lateral_tilt",
    "neck_flexion": "neck_flexion",
}
CLIP_FOLDERS = ("NewTestPosture", "NewTestPosture2", "NewTestPosture3")
BASELINE_FOLDERS = ("NewBaseline1", "NewBaseline2", "NewBaseline3")


def classify(value, neg, pos, labels):
    if value < neg:
        return labels[0]
    if value > pos:
        return labels[1]
    return "NEUTRAL"


def metrics(pairs, classes):
    total = len(pairs)
    correct = sum(1 for gt, pr in pairs if gt == pr)
    recalls, f1s, per_class = [], [], {}
    for c in classes:
        tp = sum(1 for gt, pr in pairs if gt == c and pr == c)
        fp = sum(1 for gt, pr in pairs if gt != c and pr == c)
        fn = sum(1 for gt, pr in pairs if gt == c and pr != c)
        support = tp + fn
        rec = tp / support if support else 0.0
        prec = tp / (tp + fp) if tp + fp else 0.0
        f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
        if support:
            recalls.append(rec)
            f1s.append(f1)
        per_class[c] = {"support": support, "tp": tp, "recall": rec, "f1": f1}
    return {
        "frames": total,
        "correct": correct,
        "accuracy": correct / total if total else 0.0,
        "balanced_accuracy": statistics.fmean(recalls) if recalls else 0.0,
        "macro_f1": statistics.fmean(f1s) if f1s else 0.0,
        "per_class": per_class,
    }


def load_frames(path):
    with path.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    frames = []
    for r in rows:
        try:
            value = float(r["measurement"])
        except (TypeError, ValueError):
            continue
        frames.append({
            "t": float(r["timestamp_sec"]),
            "gt": r["ground_truth"],
            "value": value,
            "predicted": r["predicted"],
        })
    return frames


def load_measured_baseline(root):
    values = {}
    for folder in BASELINE_FOLDERS:
        for path in (root / folder).rglob("baseline_ground_truth.csv"):
            with path.open(encoding="utf-8-sig", newline="") as handle:
                for r in csv.DictReader(handle):
                    if r.get("success", "True") != "True":
                        continue
                    values.setdefault(r["feature"], []).append(float(r["value"]))
    return {k: statistics.fmean(v) for k, v in values.items()}, values


def first_neutral_baseline(frames, ground_truth_csv):
    with ground_truth_csv.open(encoding="utf-8-sig", newline="") as handle:
        intervals = [r for r in csv.DictReader(handle) if r["type"] == "NEUTRAL"]
    if not intervals:
        return None
    start, end = float(intervals[0]["start"]), float(intervals[0]["end"])
    vals = [f["value"] for f in frames if start <= f["t"] <= end]
    return statistics.fmean(vals) if vals else None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    measured, measured_raw = load_measured_baseline(args.root)
    print("Measured baseline (mean of runs):",
          {k: round(v, 3) for k, v in measured.items()})

    report = {"measured_baseline": measured, "measured_baseline_runs": measured_raw,
              "features": {}}

    for feature, cfg in FEATURES.items():
        classes = ["NEUTRAL", *cfg["labels"]]
        def load_clips(folder, csv_name):
            clips = []
            for clip_folder in CLIP_FOLDERS:
                hits = list((args.root / clip_folder / folder).rglob(csv_name))
                if not hits:
                    raise SystemExit(f"Missing {csv_name} under {clip_folder}")
                path = hits[0]
                gt_csv = next(path.parents[1].glob("*_ground_truth.csv"))
                frames = [f for f in load_frames(path) if f["gt"] in classes]
                clips.append({
                    "clip": clip_folder,
                    "frames": frames,
                    "clip_baseline": first_neutral_baseline(frames, gt_csv),
                })
            return clips

        feature_report = {}
        for name, neg, pos in cfg["thresholds"]:
            folder, csv_name = cfg.get("csv_by_threshold", {}).get(
                name, (cfg["folder"], cfg["csv"]))
            clips = load_clips(folder, csv_name)
            # Verify rule mapping against the CSV's own predictions.
            if True:
                mismatches = sum(
                    1 for c in clips for f in c["frames"]
                    if classify(f["value"], neg, pos, cfg["labels"]) != f["predicted"]
                )
                if mismatches:
                    raise SystemExit(
                        f"{feature}: absolute rule reproduces CSV predictions with "
                        f"{mismatches} mismatches; mapping is wrong"
                    )

            conditions = {}
            for cond in ("absolute", "relative_measured", "relative_clip"):
                pairs, per_clip = [], {}
                for c in clips:
                    if cond == "absolute":
                        offset = 0.0
                    elif cond == "relative_measured":
                        offset = measured.get(BASELINE_FIELD[feature], 0.0)
                    else:
                        offset = c["clip_baseline"] or 0.0
                    clip_pairs = [
                        (f["gt"], classify(f["value"] - offset, neg, pos, cfg["labels"]))
                        for f in c["frames"]
                    ]
                    per_clip[c["clip"]] = {
                        "offset": offset, **metrics(clip_pairs, classes)}
                    pairs.extend(clip_pairs)
                conditions[cond] = {"overall": metrics(pairs, classes), "per_clip": per_clip}
            feature_report[f"{name}_{neg:+g}_{pos:+g}"] = conditions

            print(f"\n{feature} [{name} {neg:+g}/{pos:+g}]")
            for cond, res in conditions.items():
                o = res["overall"]
                print(f"  {cond:18s} {o['correct']:>5}/{o['frames']:<5} "
                      f"acc {o['accuracy']*100:6.2f}  bal {o['balanced_accuracy']*100:6.2f}  "
                      f"F1 {o['macro_f1']*100:6.2f}")

        report["features"][feature] = feature_report

    args.out.mkdir(parents=True, exist_ok=True)
    out = args.out / "baseline_comparison.json"
    out.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nReport: {out}")


if __name__ == "__main__":
    main()
