# Model Evaluation Report

## 1. Evaluation Setup

Both models were trained on the same generated development dataset (60,000
samples, 40 sessions, 1,600 classification windows after preprocessing), using an
identical session-based train/validation/test split to prevent data
leakage from overlapping windows:

| Partition | Sessions | Windows |
|---|---|---|
| Train | 28 | 1,120 |
| Validation | 6 | 240 |
| Test | 6 | 240 |

`class_weight="balanced"` was used for both models due to class imbalance
(75.9% NORMAL). The primary selection metric is **macro F1-score** because
normal driving dominates the sample distribution and per-class
performance matters more than raw accuracy.

Dataset: `GENERATED_DEVELOPMENT_DATA` (synthetic). These results do not
represent real-vehicle classification performance.

---

## 2. Test-Set Results

| Metric | Decision Tree | Random Forest |
|---|---|---|
| Accuracy | 0.9417 | 0.9417 |
| Macro F1 | 0.8752 | 0.8785 |
| Macro Precision | 0.8399 | 0.8301 |
| Macro Recall | 0.9285 | 0.9491 |
| JSON model size | 6.1 KB | 491.0 KB |
| Inference / sample | 3.3 µs | 58.5 µs |
| Training time | 0.03 s | 0.15 s |

---

## 3. Per-Class F1 (Test Set)

| Class | Decision Tree | Random Forest |
|---|---|---|
| NORMAL | 0.968 | 0.968 |
| HARSH_BRAKING | 0.769 | 0.769 |
| RAPID_ACCELERATION | 0.917 | 0.917 |
| SUDDEN_LEFT_TURN | 0.865 | 0.850 |
| SUDDEN_RIGHT_TURN | 0.857 | 0.889 |

HARSH_BRAKING is the weakest class for both models (F1 ≈ 0.77). This is
the expected confusion: moderate braking overlaps the upper tail of the
normal-deceleration scenario in the synthetic data. Severity-based event
detection downstream (peak-acceleration thresholds) partially compensates.

---

## 4. JSON Inference Parity

The portable JSON inference engine was validated against scikit-learn
predictions on 500 unseen windows:

| Model | Agreement | Max probability delta |
|---|---|---|
| Decision Tree | 100.00% | 1.1e-16 |
| Random Forest | 100.00% | 3.3e-16 |

The exported JSON preserves the exact trained decision logic. Floating
point differences are at machine-epsilon level.

---

## 5. Deployment Selection

Composite score = 0.6 × macro F1 + 0.2 × size-normalised + 0.2 ×
speed-normalised:

| Model | Composite |
|---|---|
| **Decision Tree** | **0.9113** (selected) |
| Random Forest | 0.5271 |

The Random Forest's marginal F1 advantage (+0.003) does not justify an
80× larger model (491 KB vs 6.1 KB) and 18× slower inference (58.5 µs vs
3.3 µs) for the Arduino UNO Q Linux target with 2 GB RAM.

**Deployed model:** Decision Tree (`ai/models/model_deployed.json`).

---

## 6. Resource Footprint (Ubuntu benchmark)

- Model file: 6.1 KB JSON
- Inference latency: 3.3 µs per window (pure Python traversal)
- Runtime dependency: Python 3 standard library only
  (scikit-learn not required for inference)

---

## 7. Limitations

- All metrics derive from synthetic data with simulation ground truth.
- Class boundaries reflect the synthetic scenario parameterisation, not
  real-world driving variability.
- Real MPU6050 gyroscope acquisition is disabled in the current firmware;
  the model's gyro-dependent features (yaw rate) need re-validation
  before real deployment.
- No cross-domain validation (different vehicle, driver, road).
- Hyperparameters were set by first principles, not exhaustive search.

Before consequential use: retrain with real labelled driving data,
re-run this evaluation, and recalibrate the scoring weights.
