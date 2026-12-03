"""Experiment harness: same splits as production, selection on validation only.

    python exp_run.py <features.pkl> <results.jsonl> <experiment> [<experiment> ...]
"""
import json
import sys
import time

import numpy as np
import pandas as pd
import scipy.sparse as sp
import xgboost as xgb
from sklearn.metrics import average_precision_score, roc_auc_score

FEATURES, RESULTS = sys.argv[1], sys.argv[2]
NTHREAD = 8

PROD = ["merchant", "category", "amt", "city_pop", "transaction_hour", "transaction_dayofweek",
        "transaction_month", "transaction_day", "is_weekend", "customer_age", "customer_merchant_distance_km",
        "time_since_last_trans_sec", "trans_count_1h", "trans_count_24h", "trans_count_7d", "sum_amt_24h",
        "avg_amt_7d", "std_amt_7d", "max_amt_7d", "amt_to_avg_7d_ratio", "amt_to_max_7d_ratio"]
PREV = ["prev_amt", "amt_to_prev_ratio", "time_since_prev2_sec", "prev_merchant_distance_km", "speed_from_prev_kmh"]
ZAMT = ["z_amt_7d"]
LONG30 = ["trans_count_30d", "avg_amt_30d", "amt_to_avg_30d_ratio"]
HOUR30 = ["hour_mean_30d", "hour_dev_30d", "night_share_30d"]
CAT30 = ["cat_count_30d", "cat_avg_amt_30d", "amt_to_cat_avg_30d_ratio", "cat_share_30d", "cat_time_since_last_sec"]

BASE_PARAMS = {"objective": "binary:logistic", "eval_metric": "aucpr", "tree_method": "hist", "max_depth": 6,
               "eta": 0.1, "subsample": 0.8, "colsample_bytree": 0.8, "min_child_weight": 1, "lambda": 1.0,
               "nthread": NTHREAD}


def load():
    df = pd.read_pickle(FEATURES)
    train_source = df[df["source"] == 0].sort_values(["_sort_time", "rid"], kind="mergesort").reset_index(drop=True)
    cut = int(len(train_source) * 0.85)
    return train_source.iloc[:cut], train_source.iloc[cut:], df[df["source"] == 1].reset_index(drop=True)


def onehot_matrix(frames, columns):
    """Production-style: numeric as is, merchant/category one-hot (sparse)."""
    numeric = [c for c in columns if c not in ("merchant", "category")]
    cats = [c for c in columns if c in ("merchant", "category")]
    out = []
    for frame in frames:
        blocks = [sp.csr_matrix(frame[numeric].to_numpy(dtype="float32", na_value=np.nan))]
        for c in cats:
            codes = frame[c].cat.codes.to_numpy()
            n = len(frame[c].cat.categories)
            blocks.append(sp.csr_matrix((np.ones(len(codes), dtype="float32"), (np.arange(len(codes)), codes)),
                                        shape=(len(codes), n)))
        out.append(sp.hstack(blocks, format="csr"))
    return out


def top_k(labels, scores, fraction=0.01):
    k = int(np.ceil(len(scores) * fraction))
    idx = np.argsort(-scores, kind="stable")[:k]
    found = int(labels[idx].sum())
    return {"k": k, "found": found, "recall_top1": found / labels.sum(), "precision_top1": found / k,
            "missed_top1": int(labels.sum() - found)}


def train_eval(name, train, valid, columns, params=None, encoding="native", seed=42, rounds=1000, early=100,
               test=None):
    params = {**BASE_PARAMS, **(params or {}), "seed": seed}
    y_tr, y_va = train["is_fraud"].to_numpy(), valid["is_fraud"].to_numpy()
    params.setdefault("scale_pos_weight", float((y_tr == 0).sum() / (y_tr == 1).sum()))
    start = time.time()
    if encoding == "onehot":
        mats = onehot_matrix([train, valid] + ([test] if test is not None else []), columns)
        d_tr, d_va = xgb.DMatrix(mats[0], label=y_tr), xgb.DMatrix(mats[1], label=y_va)
        d_te = xgb.DMatrix(mats[2]) if test is not None else None
    else:
        d_tr = xgb.DMatrix(train[columns], label=y_tr, enable_categorical=True)
        d_va = xgb.DMatrix(valid[columns], label=y_va, enable_categorical=True)
        d_te = xgb.DMatrix(test[columns], enable_categorical=True) if test is not None else None
    booster = xgb.train(params, d_tr, num_boost_round=rounds, evals=[(d_va, "valid")],
                        early_stopping_rounds=early, verbose_eval=False)
    it = (0, booster.best_iteration + 1)
    s_va = booster.predict(d_va, iteration_range=it)
    result = {"name": name, "encoding": encoding, "seed": seed, "n_features": len(columns),
              "best_iteration": booster.best_iteration, "seconds": round(time.time() - start, 1),
              "val_pr_auc": average_precision_score(y_va, s_va), "val_roc_auc": roc_auc_score(y_va, s_va),
              **{f"val_{k}": v for k, v in top_k(y_va, s_va).items()},
              "params": {k: v for k, v in params.items() if k not in ("objective", "eval_metric", "nthread")}}
    if test is not None:
        s_te = booster.predict(d_te, iteration_range=it)
        y_te = test["is_fraud"].to_numpy()
        result.update({"test_pr_auc": average_precision_score(y_te, s_te),
                       **{f"test_{k}": v for k, v in top_k(y_te, s_te).items()}})
        result["_scores"] = (s_va, s_te)
    return result, booster


def log(result):
    printable = {k: (round(v, 5) if isinstance(v, float) else v) for k, v in result.items()
                 if not k.startswith("_") and k != "params"}
    print(json.dumps(printable), flush=True)
    with open(RESULTS, "a", encoding="utf-8") as handle:
        handle.write(json.dumps({k: v for k, v in result.items() if not k.startswith("_")}, default=float) + "\n")


if __name__ == "__main__":
    train, valid, test = load()
    print(f"train {len(train):,} ({int(train.is_fraud.sum())} fraud) · valid {len(valid):,} "
          f"({int(valid.is_fraud.sum())}) · test {len(test):,} ({int(test.is_fraud.sum())})", flush=True)
    GROUPS = {"PREV": PREV, "ZAMT": ZAMT, "LONG30": LONG30, "HOUR30": HOUR30, "CAT30": CAT30,
              "CAL": ["transaction_month", "transaction_day"], "ALL": PREV + ZAMT + LONG30 + HOUR30 + CAT30}

    def spec_columns(spec):
        """'prod+PREV+CAT30-merchant-CAL' -> column list."""
        import re
        columns = list(PROD)
        assert spec.startswith("prod"), spec
        for op, token in re.findall(r"([+-])([A-Za-z0-9_]+)", spec[len("prod"):]):
            names = GROUPS.get(token, [token])
            if op == "+":
                columns += [c for c in names if c not in columns]
            else:
                columns = [c for c in columns if c not in names]
        return columns

    def run_spec(arg, seed):
        """'onehot:prod+PREV|max_depth=8,eta=0.05' """
        encoding, _, rest = arg.partition(":")
        spec, _, overrides = rest.partition("|")
        params = {}
        for item in filter(None, overrides.split(",")):
            key, value = item.split("=")
            params[key] = float(value) if "." in value or "e" in value else int(value)
        rounds = int(params.pop("rounds", 1000))
        return train_eval(arg, train, valid, spec_columns(spec), params=params, encoding=encoding, seed=seed,
                          rounds=rounds)

    for arg in sys.argv[3:]:
        name, _, seeds = arg.partition("@")
        if name == "check_processed":
            processed = pd.read_csv("data/processed/validation.csv")
            for column in ["trans_count_7d", "time_since_last_trans_sec", "sum_amt_24h", "customer_age",
                           "customer_merchant_distance_km", "amt_to_max_7d_ratio"]:
                mine, theirs = float(valid[column].astype("float64").sum()), float(processed[column].sum())
                print(f"  {column:32s} mine {mine:,.2f} processed {theirs:,.2f} rel.diff {abs(mine-theirs)/abs(theirs):.2e}")
            continue
        for seed in [int(s) for s in seeds.split(",")] if seeds else [42]:
            result, _ = run_spec(name, seed)
            log(result)
