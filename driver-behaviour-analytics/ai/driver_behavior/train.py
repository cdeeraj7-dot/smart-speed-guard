"""
Model Training Pipeline
========================
Trains Decision Tree and Random Forest classifiers on the synthetic
driving dataset with session-based train/val/test split (no leakage).

Usage:
    PYTHONPATH=. python -m ai.driver_behavior.train \
        --dataset data/synthetic/telemetry_dataset.csv \
        --output-dir ai/models

Produces:
    ai/models/model_dt.json        (portable JSON model)
    ai/models/model_rf.json        (portable JSON model)
    ai/models/training_report.json
"""

from __future__ import annotations

import argparse
import json
import math
import time
from pathlib import Path
from typing import Any

import numpy as np

from ai.preprocessing.signal_processing import (
    load_telemetry_csv,
    preprocess_records,
)
from ai.preprocessing.windowing import (
    create_windows,
    split_sessions_by_fraction,
)
from ai.features.extractor import (
    extract_features,
    feature_vector,
    extract_window_label,
)
from config.settings import (
    BEHAVIOUR_CLASSES,
    BEHAVIOUR_CLASS_INDEX,
    DECISION_TREE_PARAMS,
    RANDOM_FOREST_PARAMS,
    FEATURE_NAMES,
    FEATURE_SCHEMA_VERSION,
    TRAIN_FRACTION,
    VALIDATION_FRACTION,
    DATASET_SEED,
    WINDOW_DURATION_MS,
    WINDOW_OVERLAP,
    WINDOW_MIN_SAMPLES,
    MODELS_DIR,
)


# ---------------------------------------------------------------------------
# Dataset preparation
# ---------------------------------------------------------------------------

def build_window_dataset(
    records: list[dict[str, Any]],
    window_ms: int = WINDOW_DURATION_MS,
    overlap: float = WINDOW_OVERLAP,
    min_samples: int = WINDOW_MIN_SAMPLES,
) -> tuple[list[list[float]], list[int], list[str]]:
    """
    Convert raw records to (X, y, sessions) via preprocessing, windowing
    and feature extraction.
    """
    processed = preprocess_records(records)
    windows = create_windows(
        processed,
        window_ms=window_ms,
        overlap=overlap,
        min_samples=min_samples,
    )

    X: list[list[float]] = []
    y: list[int] = []
    sessions: list[str] = []

    for window in windows:
        features = extract_features(window)
        if features is None:
            continue
        X.append(feature_vector(features, FEATURE_NAMES))
        label = extract_window_label(window)
        y.append(BEHAVIOUR_CLASS_INDEX[label])
        sessions.append(window[0].get("session_id", "__no_session__"))

    return X, y, sessions


# ---------------------------------------------------------------------------
# Portable JSON model export
# ---------------------------------------------------------------------------

def export_decision_tree_to_json(
    tree, feature_names: list[str], classes: list[str]
) -> dict:
    """Export a scikit-learn DecisionTree to a portable JSON dict."""
    t = tree.tree_
    class_indices = [int(class_index) for class_index in tree.classes_]

    def node_to_dict(node_id: int) -> dict:
        if t.children_left[node_id] == -1:  # leaf
            values = t.value[node_id][0]
            total = values.sum()
            probs = [0.0] * len(classes)
            for class_index, value in zip(class_indices, values):
                probs[class_index] = float(value / total) if total > 0 else 0.0
            return {
                "type": "leaf",
                "probabilities": probs,
                "n_samples": int(total),
            }
        return {
            "type": "split",
            "feature": int(t.feature[node_id]),
            "feature_name": feature_names[t.feature[node_id]],
            "threshold": float(t.threshold[node_id]),
            "left": node_to_dict(t.children_left[node_id]),
            "right": node_to_dict(t.children_right[node_id]),
        }

    return {
        "model_type": "decision_tree",
        "format_version": "1.0",
        "feature_schema_version": FEATURE_SCHEMA_VERSION,
        "feature_names": feature_names,
        "classes": classes,
        "root": node_to_dict(0),
    }


def export_random_forest_to_json(
    forest, feature_names: list[str], classes: list[str]
) -> dict:
    """Export a scikit-learn RandomForest to a portable JSON dict."""
    trees = [
        export_decision_tree_to_json(est, feature_names, classes)
        for est in forest.estimators_
    ]
    return {
        "model_type": "random_forest",
        "format_version": "1.0",
        "feature_schema_version": FEATURE_SCHEMA_VERSION,
        "feature_names": feature_names,
        "classes": classes,
        "n_estimators": len(trees),
        "trees": [t["root"] for t in trees],
    }


# ---------------------------------------------------------------------------
# Training
# ---------------------------------------------------------------------------

def train_models(
    dataset_path: str | Path,
    output_dir: str | Path = MODELS_DIR,
    seed: int = DATASET_SEED,
) -> dict:
    """
    Train both models, evaluate on the held-out session-based test set,
    and export portable JSON models plus a training report.
    """
    from sklearn.tree import DecisionTreeClassifier
    from sklearn.ensemble import RandomForestClassifier
    from sklearn.metrics import (
        accuracy_score,
        precision_recall_fscore_support,
        confusion_matrix,
    )

    print("Loading dataset ...")
    records = load_telemetry_csv(dataset_path)
    print(f"  {len(records):,} raw records")

    print("Preprocessing, windowing, feature extraction ...")
    X, y, sessions = build_window_dataset(records)
    X_arr = np.array(X)
    y_arr = np.array(y)
    print(f"  {len(X):,} windows, {X_arr.shape[1]} features")
    print(f"  Sessions: {len(set(sessions))}")

    # Session-based split
    train_s, val_s, test_s = split_sessions_by_fraction(
        all_sessions=sessions,
        train_frac=TRAIN_FRACTION,
        val_frac=VALIDATION_FRACTION,
        seed=seed,
    )

    def _mask(sess_set):
        return np.array([s in sess_set for s in sessions])

    X_tr, y_tr = X_arr[_mask(train_s)], y_arr[_mask(train_s)]
    X_val, y_val = X_arr[_mask(val_s)], y_arr[_mask(val_s)]
    X_te, y_te = X_arr[_mask(test_s)], y_arr[_mask(test_s)]

    print(f"  Train: {len(X_tr):,} windows ({len(train_s)} sessions)")
    print(f"  Validation: {len(X_val):,} windows ({len(val_s)} sessions)")
    print(f"  Test: {len(X_te):,} windows ({len(test_s)} sessions)")

    # Instantiate models
    dt = DecisionTreeClassifier(**DECISION_TREE_PARAMS)
    rf = RandomForestClassifier(**RANDOM_FOREST_PARAMS)

    # Train
    print("Training Decision Tree ...")
    t0 = time.time()
    dt.fit(X_tr, y_tr)
    dt_train_s = time.time() - t0

    print("Training Random Forest ...")
    t0 = time.time()
    rf.fit(X_tr, y_tr)
    rf_train_s = time.time() - t0

    # Model sizes (in-memory, portable JSON size measured separately)
    import pickle
    dt_bytes = len(pickle.dumps(dt))
    rf_bytes = len(pickle.dumps(rf))

    # Evaluate on test set
    def _evaluate(model, X_t, y_t, name: str) -> dict:
        t0 = time.time()
        preds = model.predict(X_t)
        infer_s = time.time() - t0
        per_sample_us = (infer_s / max(1, len(X_t))) * 1e6

        acc = accuracy_score(y_t, preds)
        prec, rec, f1, _ = precision_recall_fscore_support(
            y_t, preds, average="macro", zero_division=0
        )
        per_class = precision_recall_fscore_support(
            y_t, preds, average=None, zero_division=0,
            labels=list(range(len(BEHAVIOUR_CLASSES))),
        )
        cm = confusion_matrix(
            y_t, preds, labels=list(range(len(BEHAVIOUR_CLASSES))),
        )
        return {
            "name": name,
            "accuracy": float(acc),
            "precision_macro": float(prec),
            "recall_macro": float(rec),
            "f1_macro": float(f1),
            "inference_time_total_s": infer_s,
            "inference_time_per_sample_us": per_sample_us,
            "per_class": {
                BEHAVIOUR_CLASSES[i]: {
                    "precision": float(per_class[0][i]),
                    "recall": float(per_class[1][i]),
                    "f1": float(per_class[2][i]),
                    "support": int(per_class[3][i]),
                }
                for i in range(len(BEHAVIOUR_CLASSES))
            },
            "confusion_matrix": cm.tolist(),
        }

    print("Evaluating ...")
    dt_eval = _evaluate(dt, X_te, y_te, "Decision Tree")
    rf_eval = _evaluate(rf, X_te, y_te, "Random Forest")

    # Validation-set results too (for overfitting check)
    dt_val = _evaluate(dt, X_val, y_val, "Decision Tree (val)")
    rf_val = _evaluate(rf, X_val, y_val, "Random Forest (val)")

    # Export portable JSON models
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    dt_json = export_decision_tree_to_json(dt, FEATURE_NAMES, BEHAVIOUR_CLASSES)
    rf_json = export_random_forest_to_json(rf, FEATURE_NAMES, BEHAVIOUR_CLASSES)

    dt_json_path = output_dir / "model_dt.json"
    rf_json_path = output_dir / "model_rf.json"

    with open(dt_json_path, "w", encoding="utf-8") as fh:
        json.dump(dt_json, fh)
    with open(rf_json_path, "w", encoding="utf-8") as fh:
        json.dump(rf_json, fh)

    # Measure portable model file sizes
    dt_json_bytes = dt_json_path.stat().st_size
    rf_json_bytes = rf_json_path.stat().st_size

    # Also save native joblib for comparison/validation
    import joblib
    joblib.dump(dt, output_dir / "model_dt.joblib")
    joblib.dump(rf, output_dir / "model_rf.joblib")

    report = {
        "trained_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "dataset_path": str(dataset_path),
        "seed": seed,
        "n_windows": len(X),
        "n_features": len(FEATURE_NAMES),
        "feature_schema_version": FEATURE_SCHEMA_VERSION,
        "window_ms": WINDOW_DURATION_MS,
        "overlap": WINDOW_OVERLAP,
        "split": {
            "train_sessions": sorted(train_s),
            "val_sessions": sorted(val_s),
            "test_sessions": sorted(test_s),
            "train_windows": int(len(X_tr)),
            "val_windows": int(len(X_val)),
            "test_windows": int(len(X_te)),
        },
        "decision_tree": {
            **dt_eval,
            "training_time_s": dt_train_s,
            "model_size_bytes_native": dt_bytes,
            "model_size_bytes_json": dt_json_bytes,
        },
        "random_forest": {
            **rf_eval,
            "training_time_s": rf_train_s,
            "model_size_bytes_native": rf_bytes,
            "model_size_bytes_json": rf_json_bytes,
        },
        "validation_results": {
            "decision_tree_f1_macro": dt_val["f1_macro"],
            "random_forest_f1_macro": rf_val["f1_macro"],
        },
        "data_source": "GENERATED_DEVELOPMENT_DATA",
        "note": (
            "Trained on synthetic generated development data. Not validated "
            "on real vehicle measurements."
        ),
    }

    with open(output_dir / "training_report.json", "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2)

    # Console summary
    print("\n=== Test-set results ===")
    for name, ev in (("Decision Tree", dt_eval), ("Random Forest", rf_eval)):
        print(f"\n{name}")
        print(f"  Accuracy:    {ev['accuracy']:.4f}")
        print(f"  Macro F1:    {ev['f1_macro']:.4f}")
        print(f"  Precision:  {ev['precision_macro']:.4f}")
        print(f"  Recall:     {ev['recall_macro']:.4f}")
        print(f"  Infer/sample: {ev['inference_time_per_sample_us']:.1f} µs")

    print(f"\nDT JSON size: {dt_json_bytes/1024:.1f} KB")
    print(f"RF JSON size: {rf_json_bytes/1024:.1f} KB")
    print("\nModels exported to", output_dir)

    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Train DBA behaviour classifiers"
    )
    parser.add_argument(
        "--dataset", default="data/synthetic/telemetry_dataset.csv"
    )
    parser.add_argument("--output-dir", default=str(MODELS_DIR))
    parser.add_argument("--seed", type=int, default=DATASET_SEED)
    args = parser.parse_args()

    train_models(args.dataset, args.output_dir, args.seed)
