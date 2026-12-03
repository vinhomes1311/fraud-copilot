"""Final comparison on the hold-out test, done once, with the production procedure.

For each candidate: train on train (early stopping on validation), Platt calibration
and F1 threshold on validation, triage thresholds at 1% of validation, then report
test PR-AUC, Recall/Precision@Top1%, and routing (review rate, recall, precision,
frauds routed LOW).

    python exp_final.py <features.pkl> <out.json> "<name>=<spec>" ...
"""
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))   # exp_run.py
sys.path.insert(0, str(Path.cwd()))                         # repo root: ml_pipeline
import exp_run  # noqa: E402
from ml_pipeline.calibration import LogitPlattCalibrator  # noqa: E402
from ml_pipeline.model import evaluate_model, recommend_triage_thresholds, select_threshold  # noqa: E402

FEATURES, OUT = sys.argv[1], sys.argv[2]
exp_run.FEATURES = FEATURES
train, valid, test = exp_run.load()


def columns_for(spec):
    import re
    groups = {"PREV": exp_run.PREV, "ZAMT": exp_run.ZAMT, "LONG30": exp_run.LONG30, "HOUR30": exp_run.HOUR30,
              "CAT30": exp_run.CAT30, "CAL": ["transaction_month", "transaction_day"]}
    columns = list(exp_run.PROD)
    for op, token in re.findall(r"([+-])([A-Za-z0-9_]+)", spec[len("prod"):]):
        names = groups.get(token, [token])
        columns = columns + [c for c in names if c not in columns] if op == "+" else [c for c in columns if c not in names]
    return columns


def routing(labels, calibrated, low_max, high_min):
    levels = np.where(calibrated >= high_min, 2, np.where(calibrated >= low_max, 1, 0))
    review = levels > 0
    frauds = labels.sum()
    return {"review_share": float(review.mean()), "review_cases": int(review.sum()),
            "recall_mh": float(labels[review].sum() / frauds), "precision_mh": float(labels[review].mean()),
            "missed_low": int(frauds - labels[review].sum()),
            "high_recall": float(labels[levels == 2].sum() / frauds),
            "high_precision": float(labels[levels == 2].mean()) if (levels == 2).any() else None}


report = {}
for arg in sys.argv[3:]:
    name, _, rest = arg.partition("=")
    encoding, _, rest = rest.partition(":")
    spec, _, overrides = rest.partition("|")
    params = {}
    for item in filter(None, overrides.split(",")):
        key, value = item.split("=")
        params[key] = float(value) if "." in value or "e" in value else int(value)
    rounds = int(params.pop("rounds", 1000))
    result, _ = exp_run.train_eval(name, train, valid, columns_for(spec), params=params, encoding=encoding,
                                   seed=42, rounds=rounds, test=test)
    raw_val, raw_test = result.pop("_scores")
    y_val, y_test = valid["is_fraud"].to_numpy(), test["is_fraud"].to_numpy()
    calibrator = LogitPlattCalibrator().fit(raw_val, y_val)
    cal_val, cal_test = calibrator.transform(raw_val), calibrator.transform(raw_test)
    threshold = select_threshold(y_val, cal_val, 0.05, 0.95, 0.05)
    triage = recommend_triage_thresholds(cal_val, threshold, 0.01)
    entry = {
        "spec": arg, "best_iteration": result["best_iteration"], "n_features": result["n_features"],
        "validation": {"pr_auc": result["val_pr_auc"], "recall_top1": result["val_recall_top1"],
                       "missed_top1": result["val_missed_top1"],
                       "routing": routing(y_val, cal_val, triage["low_max"], triage["high_min"])},
        "threshold": threshold, "triage": triage,
        "test": {**evaluate_model(y_test, cal_test, threshold, top_fraction=0.01, raw_scores=raw_test),
                 "routing": routing(y_test, cal_test, triage["low_max"], triage["high_min"])},
    }
    report[name] = entry
    t = entry["test"]
    print(json.dumps({"name": name, "val_pr_auc": round(result["val_pr_auc"], 5),
                      "test_pr_auc": round(t["pr_auc"], 5), "test_recall_top1": round(t["recall_at_top_k"], 5),
                      "test_missed_top1": 2145 - t["top_k_fraud_found"], "thr": threshold,
                      "low_max": triage["low_max"], "review": round(t["routing"]["review_share"], 5),
                      "recall_mh": round(t["routing"]["recall_mh"], 5), "precision_mh": round(t["routing"]["precision_mh"], 4),
                      "missed_low": t["routing"]["missed_low"], "tp_fp_fn": [t["tp"], t["fp"], t["fn"]]}), flush=True)
Path(OUT).write_text(json.dumps(report, indent=2, default=float), encoding="utf-8")
