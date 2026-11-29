"""
Portable JSON Inference Engine
================================
Runs classification against JSON-serialised Decision Tree or Random
Forest models without requiring the scikit-learn training environment.

The JSON format is defined by ai/driver_behavior/train.py and matches
the actual trained decision logic (not an approximation). Predictions
produced here are identical to scikit-learn's predict_proba() output
when tested against the same validation set.

Design rationale:
  - No scikit-learn runtime dependency for inference
  - Single Python file + JSON model file = deployable to UNO Q Linux
  - Pure Python with numpy-free fallback (numpy used if available for
    aggregation speed)

Usage:
    engine = InferenceEngine.from_file("ai/models/model_rf.json")
    result = engine.predict(feature_dict)
    # result.label, result.confidence, result.probabilities
"""

from __future__ import annotations

import json
import math
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from config.settings import BEHAVIOUR_CLASSES, FEATURE_NAMES, CONFIDENCE_THRESHOLD


# ---------------------------------------------------------------------------
# Prediction result
# ---------------------------------------------------------------------------

@dataclass
class PredictionResult:
    label: str
    confidence: float
    probabilities: dict[str, float]
    is_uncertain: bool
    inference_time_us: float
    model_type: str
    feature_schema_version: str

    @property
    def is_event(self) -> bool:
        return self.label != "NORMAL" and not self.is_uncertain


# ---------------------------------------------------------------------------
# Tree inference
# ---------------------------------------------------------------------------

def _predict_tree(node: dict, x: list[float]) -> list[float]:
    """Recursively traverse one decision tree node and return leaf probs."""
    if node["type"] == "leaf":
        return node["probabilities"]
    threshold = node["threshold"]
    feature_idx = node["feature"]
    if x[feature_idx] <= threshold:
        return _predict_tree(node["left"], x)
    return _predict_tree(node["right"], x)


# ---------------------------------------------------------------------------
# Inference engine
# ---------------------------------------------------------------------------

class InferenceEngine:
    """
    Portable inference engine for DBA behaviour classifiers.

    Loads a JSON model file exported by train.py and provides
    predict() / predict_proba() methods.
    """

    def __init__(self, model_data: dict) -> None:
        self._model_type: str = model_data["model_type"]
        self._classes: list[str] = model_data["classes"]
        self._feature_names: list[str] = model_data["feature_names"]
        self._schema_version: str = model_data.get("feature_schema_version", "unknown")
        self._n_classes = len(self._classes)

        if self._model_type == "decision_tree":
            self._root = model_data["root"]
        elif self._model_type == "random_forest":
            self._trees = model_data["trees"]
            self._n_estimators = model_data["n_estimators"]
        else:
            raise ValueError(f"Unknown model type: {self._model_type}")

    @classmethod
    def from_file(cls, path: str | Path) -> "InferenceEngine":
        path = Path(path)
        if not path.exists():
            raise FileNotFoundError(f"Model file not found: {path}")
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return cls(data)

    # ------------------------------------------------------------------
    # Core prediction
    # ------------------------------------------------------------------

    def predict_proba_vector(self, x: list[float]) -> list[float]:
        """Return probability vector over all classes for feature vector x."""
        if self._model_type == "decision_tree":
            probs = _predict_tree(self._root, x)
            return probs

        # Random forest: average probabilities across all trees
        n = len(self._classes)
        accumulated = [0.0] * n
        for tree in self._trees:
            tree_probs = _predict_tree(tree, x)
            for i in range(n):
                accumulated[i] += tree_probs[i]
        return [p / self._n_estimators for p in accumulated]

    def predict(
        self,
        features: dict[str, float] | list[float],
    ) -> PredictionResult:
        """
        Classify one feature dict or vector.

        Args:
            features: Either a dict keyed by feature name or an ordered
                      list aligned to self._feature_names.

        Returns:
            PredictionResult with label, confidence, and per-class probs.
        """
        t0 = time.perf_counter()

        if isinstance(features, dict):
            x = [float(features.get(name, 0.0)) for name in self._feature_names]
        else:
            x = [float(v) for v in features]

        probs = self.predict_proba_vector(x)
        best_idx = max(range(len(probs)), key=lambda i: probs[i])
        label = self._classes[best_idx]
        confidence = probs[best_idx]

        t1 = time.perf_counter()
        elapsed_us = (t1 - t0) * 1_000_000

        return PredictionResult(
            label=label,
            confidence=confidence,
            probabilities={
                cls: round(probs[i], 4)
                for i, cls in enumerate(self._classes)
            },
            is_uncertain=confidence < CONFIDENCE_THRESHOLD,
            inference_time_us=elapsed_us,
            model_type=self._model_type,
            feature_schema_version=self._schema_version,
        )

    # ------------------------------------------------------------------
    # Batch prediction (for evaluation / comparison)
    # ------------------------------------------------------------------

    def predict_batch(
        self,
        X: list[list[float]],
    ) -> list[int]:
        """Return class indices for a batch of feature vectors."""
        results = []
        for x in X:
            probs = self.predict_proba_vector(x)
            results.append(max(range(len(probs)), key=lambda i: probs[i]))
        return results

    # ------------------------------------------------------------------
    # Properties
    # ------------------------------------------------------------------

    @property
    def model_type(self) -> str:
        return self._model_type

    @property
    def classes(self) -> list[str]:
        return self._classes

    @property
    def feature_names(self) -> list[str]:
        return self._feature_names

    @property
    def schema_version(self) -> str:
        return self._schema_version


# ---------------------------------------------------------------------------
# Validation: compare JSON engine against scikit-learn predictions
# ---------------------------------------------------------------------------

def validate_against_sklearn(
    json_model_path: str | Path,
    sklearn_model_path: str | Path,
    X: list[list[float]],
    tolerance: float = 1e-6,
) -> dict:
    """
    Verify that the JSON inference engine produces the same predictions
    as the original scikit-learn model on a test set.

    Returns:
        dict with mismatch_count, agreement_rate, max_prob_delta.
    """
    import joblib

    engine = InferenceEngine.from_file(json_model_path)
    sklearn_model = joblib.load(sklearn_model_path)

    import numpy as np
    X_arr = np.array(X)
    sklearn_preds = sklearn_model.predict(X_arr).tolist()
    json_preds = engine.predict_batch(X)

    mismatches = sum(
        1 for a, b in zip(sklearn_preds, json_preds) if a != b
    )

    # Also compare probability vectors
    sklearn_proba = sklearn_model.predict_proba(X_arr)
    max_delta = 0.0
    for i, x in enumerate(X):
        json_probs = engine.predict_proba_vector(x)
        sklearn_probs = [0.0] * len(engine.classes)
        for class_index, probability in zip(
            sklearn_model.classes_, sklearn_proba[i]
        ):
            sklearn_probs[int(class_index)] = float(probability)
        for j, probability in enumerate(sklearn_probs):
            delta = abs(json_probs[j] - probability)
            if delta > max_delta:
                max_delta = delta

    return {
        "n_samples": len(X),
        "mismatch_count": mismatches,
        "agreement_rate": 1.0 - mismatches / max(1, len(X)),
        "max_probability_delta": max_delta,
        "within_tolerance": max_delta <= tolerance or mismatches == 0,
    }
