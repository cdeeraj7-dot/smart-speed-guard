"""
Model Comparison
=================
Loads the training report and validates JSON inference parity, then
produces a human-readable comparison and selects the deployment model.

Usage:
    PYTHONPATH=. python -m ai.driver_behavior.compare_models \
        [--report ai/models/training_report.json]

Output:
    Prints comparison table to stdout.
    Writes ai/models/deployment_selection.json.
    Creates ai/models/model_deployed.json (symlink or copy of winner).
"""

from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

from config.settings import MODELS_DIR, FEATURE_NAMES


def compare_and_select(report_path: str | Path, output_dir: str | Path = MODELS_DIR):
    report_path = Path(report_path)
    output_dir = Path(output_dir)

    with open(report_path, "r", encoding="utf-8") as fh:
        report = json.load(fh)

    dt = report["decision_tree"]
    rf = report["random_forest"]

    # Validate JSON inference parity against sklearn
    parity_results = {}
    for name, json_path, joblib_path in (
        ("Decision Tree", output_dir / "model_dt.json", output_dir / "model_dt.joblib"),
        ("Random Forest", output_dir / "model_rf.json", output_dir / "model_rf.joblib"),
    ):
        if json_path.exists() and joblib_path.exists():
            try:
                from ai.driver_behavior.inference import validate_against_sklearn
                from ai.preprocessing.signal_processing import (
                    load_telemetry_csv, preprocess_records,
                )
                from ai.preprocessing.windowing import create_windows
                from ai.features.extractor import extract_features, feature_vector
                from config.settings import (
                    BEHAVIOUR_CLASS_INDEX,
                    WINDOW_DURATION_MS, WINDOW_OVERLAP, WINDOW_MIN_SAMPLES,
                )
                import numpy as np

                dataset_path = report.get("dataset_path", "data/synthetic/telemetry_dataset.csv")
                records = load_telemetry_csv(dataset_path)
                processed = preprocess_records(records)
                windows = create_windows(
                    processed,
                    window_ms=WINDOW_DURATION_MS,
                    overlap=WINDOW_OVERLAP,
                    min_samples=WINDOW_MIN_SAMPLES,
                )
                X = []
                for w in windows[:500]:  # sample first 500 for speed
                    feats = extract_features(w)
                    if feats:
                        X.append(feature_vector(feats, FEATURE_NAMES))
                parity = validate_against_sklearn(json_path, joblib_path, X)
                parity_results[name] = parity
            except Exception as ex:
                parity_results[name] = {"error": str(ex)}
        else:
            parity_results[name] = {"error": "model files not found"}

    # Decision criteria (all on test set)
    dt_f1 = dt["f1_macro"]
    rf_f1 = rf["f1_macro"]
    dt_size_kb = dt["model_size_bytes_json"] / 1024
    rf_size_kb = rf["model_size_bytes_json"] / 1024
    dt_infer_us = dt["inference_time_per_sample_us"]
    rf_infer_us = rf["inference_time_per_sample_us"]

    # Score: weight F1 (60%) + size penalty (20%) + speed (20%)
    # Normalise size: smaller is better (up to 10x difference)
    max_size = max(dt_size_kb, rf_size_kb)
    dt_size_norm = 1.0 - (dt_size_kb / max(max_size, 1))
    rf_size_norm = 1.0 - (rf_size_kb / max(max_size, 1))
    max_infer = max(dt_infer_us, rf_infer_us)
    dt_infer_norm = 1.0 - (dt_infer_us / max(max_infer, 1))
    rf_infer_norm = 1.0 - (rf_infer_us / max(max_infer, 1))

    dt_composite = 0.60 * dt_f1 + 0.20 * dt_size_norm + 0.20 * dt_infer_norm
    rf_composite = 0.60 * rf_f1 + 0.20 * rf_size_norm + 0.20 * rf_infer_norm

    if rf_composite >= dt_composite:
        winner = "random_forest"
        winner_name = "Random Forest"
        winner_json = output_dir / "model_rf.json"
    else:
        winner = "decision_tree"
        winner_name = "Decision Tree"
        winner_json = output_dir / "model_dt.json"

    # Print comparison table
    print("\n" + "=" * 60)
    print("MODEL COMPARISON — Smart Speed Guard DBA")
    print("=" * 60)
    print(f"{'Metric':<36} {'Decision Tree':>12} {'Random Forest':>12}")
    print("-" * 60)
    print(f"{'Test Accuracy':<36} {dt['accuracy']:>12.4f} {rf['accuracy']:>12.4f}")
    print(f"{'Test Macro F1':<36} {dt_f1:>12.4f} {rf_f1:>12.4f}")
    print(f"{'Test Macro Precision':<36} {dt['precision_macro']:>12.4f} {rf['precision_macro']:>12.4f}")
    print(f"{'Test Macro Recall':<36} {dt['recall_macro']:>12.4f} {rf['recall_macro']:>12.4f}")
    print(f"{'JSON model size (KB)':<36} {dt_size_kb:>12.1f} {rf_size_kb:>12.1f}")
    print(f"{'Inference time / sample (µs)':<36} {dt_infer_us:>12.1f} {rf_infer_us:>12.1f}")
    print(f"{'Training time (s)':<36} {dt['training_time_s']:>12.2f} {rf['training_time_s']:>12.2f}")
    print("-" * 60)
    print(f"{'Composite deployment score':<36} {dt_composite:>12.4f} {rf_composite:>12.4f}")
    print("=" * 60)
    print(f"\nPer-class F1 scores (test set):")
    for cls in report["decision_tree"]["per_class"]:
        dt_cls_f1 = dt["per_class"][cls]["f1"]
        rf_cls_f1 = rf["per_class"][cls]["f1"]
        print(f"  {cls:<30} DT={dt_cls_f1:.3f}   RF={rf_cls_f1:.3f}")

    print(f"\nJSON inference parity:")
    for name, parity in parity_results.items():
        if "error" in parity:
            print(f"  {name}: ERROR - {parity['error']}")
        else:
            print(
                f"  {name}: {parity['agreement_rate']*100:.2f}% agreement, "
                f"max prob delta={parity['max_probability_delta']:.2e}"
            )

    print(f"\n--- DEPLOYMENT SELECTION: {winner_name} ---")
    print(f"    Composite score: {rf_composite:.4f} vs {dt_composite:.4f}")
    print("=" * 60)

    # Copy winner to deployed path
    deployed_path = output_dir / "model_deployed.json"
    shutil.copy2(winner_json, deployed_path)
    print(f"\nDeployment model written to: {deployed_path}")

    # Write selection record
    selection = {
        "selected_model": winner,
        "selected_model_name": winner_name,
        "selected_model_path": str(deployed_path),
        "decision_tree": {
            "f1_macro": dt_f1,
            "size_kb": dt_size_kb,
            "inference_us": dt_infer_us,
            "composite_score": dt_composite,
        },
        "random_forest": {
            "f1_macro": rf_f1,
            "size_kb": rf_size_kb,
            "inference_us": rf_infer_us,
            "composite_score": rf_composite,
        },
        "inference_parity": parity_results,
        "data_source": "GENERATED_DEVELOPMENT_DATA",
    }
    with open(output_dir / "deployment_selection.json", "w", encoding="utf-8") as fh:
        json.dump(selection, fh, indent=2)

    return selection


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Compare and select deployment model")
    parser.add_argument("--report", default=str(MODELS_DIR / "training_report.json"))
    parser.add_argument("--output-dir", default=str(MODELS_DIR))
    args = parser.parse_args()
    compare_and_select(args.report, args.output_dir)
