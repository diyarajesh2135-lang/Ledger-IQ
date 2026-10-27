"""Synthetic statement-anomaly benchmark: FCAS (R-TXN-05) vs LedgerIQ's existing detectors.

    cd backend
    python -m experiments.statement_anomaly.run_benchmark            # writes results/results.json and results/RESULTS.md

Protocol (fixed before the evaluation run; see README.md):
  * Data: seeded synthetic SME bank statements (90 days, ~140 rows) with labelled injected
    anomalies of four types. Evaluation seeds 0-29; nothing is tuned on them. The production
    thresholds are used as they are.
  * Every method runs through the production code: preprocessing -> classification ->
    anomaly stage (Isolation Forest) -> audit rules (R-TXN-01..03) and fcas_statement (R-TXN-05).
  * Metrics are per transaction against the injected labels: confusion matrix, precision,
    recall, F1, false-positive rate, per-type recall, and PR-AUC for the two score-based methods.
  * The labels are synthetic. Results describe behaviour on these injected patterns, not
    real-world fraud or error detection.
"""
from __future__ import annotations

import json
import math
import platform
import sys
import time
from pathlib import Path
from typing import Dict, List

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from sklearn.metrics import average_precision_score  # noqa: E402

from app.audit import rules  # noqa: E402
from app.audit.workspace import CONFIG_DEFAULTS  # noqa: E402
from app.services import analysis_pipeline, fcas_statement  # noqa: E402
from app.services.preprocessing import preprocess_transactions  # noqa: E402

EVAL_SEEDS = list(range(30))
TYPES = ("peer_spike", "global_spike", "burst", "new_party")
OUT = Path(__file__).resolve().parent / "results"


def generate(seed: int) -> pd.DataFrame:
    """One synthetic statement. Columns match a typical Indian bank export; `label` is the injected type or ''."""
    rng = np.random.default_rng(seed)
    start = pd.Timestamp("2025-01-01")
    rows: List[dict] = []

    def add(day, narration, amount, label=""):
        rows.append({"day": int(day), "Narration": narration, "amount": float(round(amount, 2)), "label": label})

    suppliers = []
    for i in range(8):
        base = float(np.exp(rng.uniform(np.log(3_000), np.log(60_000))))
        name = ["Bright Supplies", "Delta Computers", "Metro Logistics", "Sai Packaging", "Kumar Stationers",
                "Prime Electricals", "Green Catering", "Apex Printers"][i]
        every = int(rng.integers(6, 15))
        suppliers.append((name, base))
        for day in range(int(rng.integers(0, every)), 90, every):
            add(day, f"Payment to {name}", -max(100.0, rng.normal(base, base * 0.05)))
    for month in range(3):
        add(30 * month + 1, "Office rent", -60_000)
        add(30 * month + 5, "Salary batch", -rng.normal(150_000, 2_000))
        add(30 * month + 7, "Electricity bill", -rng.uniform(2_500, 5_500))
        add(30 * month + 9, "Software subscription", -4_500)
        add(30 * month + 28, "Bank charges", -rng.uniform(150, 400))
    customers = [("Nova Labs", 120_000), ("Orbit Retail", 80_000), ("Zen Foods", 45_000), ("Lotus Pharma", 200_000), ("Kite Media", 30_000)]
    for name, base in customers:
        for day in range(int(rng.integers(0, 10)), 90, int(rng.integers(8, 16))):
            add(day, f"Client receipt - {name}", rng.normal(base, base * 0.08))

    payments = [r for r in rows if r["amount"] < 0]
    global_median = float(np.median([-r["amount"] for r in payments]))
    p90 = float(np.quantile([-r["amount"] for r in payments], 0.9))
    for _ in range(2):  # a regular supplier paid 3-6x its usual amount
        name, base = suppliers[int(rng.integers(len(suppliers)))]
        add(rng.integers(5, 88), f"Payment to {name}", -base * rng.uniform(3, 6), "peer_spike")
    name, _ = suppliers[int(rng.integers(len(suppliers)))]  # an extreme payment
    add(rng.integers(5, 88), f"Payment to {name}", -global_median * rng.uniform(8, 15), "global_spike")
    name, base = suppliers[int(rng.integers(len(suppliers)))]  # three extra payments to one supplier within 2 days
    day = int(rng.integers(10, 85))
    for k in range(3):
        add(day + k % 2, f"Payment to {name}", -rng.normal(base, base * 0.05), "burst")
    add(rng.integers(5, 88), f"Payment to {['Vertex', 'Nimbus', 'Quartz', 'Falcon'][int(rng.integers(4))]} Enterprises",
        -p90 * rng.uniform(1.0, 1.5), "new_party")

    df = pd.DataFrame(rows).sort_values(["day", "Narration"], kind="mergesort").reset_index(drop=True)
    df["Txn Date"] = [(start + pd.Timedelta(days=int(d))).strftime("%d-%m-%Y") for d in df["day"]]
    df["Withdrawal Amt."] = df["amount"].map(lambda a: round(-a, 2) if a < 0 else "")
    df["Deposit Amt."] = df["amount"].map(lambda a: round(a, 2) if a > 0 else "")
    df["Chq/Ref No"] = [f"REF{seed:02d}{i:04d}" for i in range(len(df))]
    return df


def detect(df: pd.DataFrame) -> pd.DataFrame:
    """All methods through the production code; one row per transaction with flags and scores."""
    raw = df[["Txn Date", "Narration", "Withdrawal Amt.", "Deposit Amt.", "Chq/Ref No"]]
    clean, _ = preprocess_transactions(raw)
    classified = analysis_pipeline.run_classification_stage(clean, "bench")["_df"]
    scored = analysis_pipeline.run_anomaly_stage(classified, "bench")["_df"]
    findings, _ = rules.transaction_findings(scored, rules.audit_rule_config(dict(CONFIG_DEFAULTS)))
    rule_rows = {t["row_id"] for f in findings if set(f.rule_hits) & {"R-TXN-01", "R-TXN-02", "R-TXN-03"} for t in f.transactions}
    fcas = fcas_statement.score_statement(scored)
    out = pd.DataFrame({
        "ref": scored["reference_number"].astype(str).values,
        "rules": scored["row_id"].isin(rule_rows).values,
        "iforest": scored["is_anomaly"].astype(bool).values,
        "iforest_score": scored["anomaly_score"].astype(float).values,
        "fcas": (fcas["fcas_flagged"] == True).values,  # noqa: E712
        "fcas_score": pd.to_numeric(fcas["fcas_score"], errors="coerce").fillna(0.0).values,
    })
    out["production_default"] = out["rules"] | out["iforest"]          # R-TXN-01..04 as deployed
    out["production_plus_fcas"] = out["production_default"] | out["fcas"]  # R-TXN-01..05
    labels = df.set_index("Chq/Ref No")["label"]
    out["label"] = out["ref"].map(labels).fillna("")
    return out


METHODS = ("rules", "iforest", "production_default", "fcas", "production_plus_fcas", "random_at_fcas_budget")


def evaluate() -> Dict:
    started = time.perf_counter()
    per_seed, frames = [], []
    for seed in EVAL_SEEDS:
        d = detect(generate(seed))
        rng = np.random.default_rng(10_000 + seed)
        k = int(d["fcas"].sum())
        d["random_at_fcas_budget"] = False
        if k:
            d.loc[rng.choice(d.index, size=k, replace=False), "random_at_fcas_budget"] = True
        d["seed"] = seed
        frames.append(d)
        y = d["label"] != ""
        row = {"seed": seed, "rows": len(d), "anomalies": int(y.sum())}
        for m in METHODS:
            tp = int((d[m] & y).sum())
            fp = int((d[m] & ~y).sum())
            fn = int((~d[m] & y).sum())
            row[m] = {"tp": tp, "fp": fp, "fn": fn, "precision": tp / (tp + fp) if tp + fp else None, "recall": tp / (tp + fn) if tp + fn else None}
        per_seed.append(row)
    pooled = pd.concat(frames, ignore_index=True)
    y = pooled["label"] != ""

    def summary(m: str) -> Dict:
        pred = pooled[m]
        tp, fp = int((pred & y).sum()), int((pred & ~y).sum())
        fn, tn = int((~pred & y).sum()), int((~pred & ~y).sum())
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        seeds_p = [s[m]["precision"] for s in per_seed if s[m]["precision"] is not None]
        seeds_r = [s[m]["recall"] for s in per_seed]
        return {
            "confusion": {"tp": tp, "fp": fp, "fn": fn, "tn": tn},
            "precision": round(precision, 4), "recall": round(recall, 4), "f1": round(f1, 4),
            "false_positive_rate": round(fp / (fp + tn), 4), "flagged_per_statement": round(float(pred.sum()) / len(EVAL_SEEDS), 2),
            "precision_per_seed_mean_sd": [round(float(np.mean(seeds_p)), 4), round(float(np.std(seeds_p)), 4)] if seeds_p else None,
            "recall_per_seed_mean_sd": [round(float(np.mean(seeds_r)), 4), round(float(np.std(seeds_r)), 4)],
            "recall_by_type": {t: round(float((pred & (pooled["label"] == t)).sum() / max(1, (pooled["label"] == t).sum())), 4) for t in TYPES},
        }

    result = {
        "benchmark": "synthetic statement anomalies v1",
        "protocol": {"eval_seeds": [EVAL_SEEDS[0], EVAL_SEEDS[-1]], "statements": len(EVAL_SEEDS), "anomaly_types": TYPES,
                     "thresholds": {"rules": "production R-TXN-01..03 defaults", "iforest": "production (contamination 0.05, 200 trees, seed 42)",
                                    "fcas": {"min_score": fcas_statement.MIN_SCORE, "review_budget": fcas_statement.REVIEW_BUDGET,
                                             "min_peer": fcas_statement.MIN_PEER, "velocity_days": fcas_statement.VELOCITY_DAYS}},
                     "tuning": "none on evaluation seeds"},
        "data": {"rows": int(len(pooled)), "anomalies": int(y.sum()), "anomaly_rate": round(float(y.mean()), 4),
                 "by_type": {t: int((pooled["label"] == t).sum()) for t in TYPES}},
        "methods": {m: summary(m) for m in METHODS},
        "ranking": {"fcas_score_pr_auc": round(float(average_precision_score(y, pooled["fcas_score"])), 4),
                    "iforest_score_pr_auc": round(float(average_precision_score(y, pooled["iforest_score"])), 4),
                    "prevalence_baseline": round(float(y.mean()), 4)},
        "per_seed": per_seed,
        "environment": {"python": platform.python_version(), "numpy": np.__version__, "pandas": pd.__version__,
                        "seconds": round(time.perf_counter() - started, 1)},
    }
    return result


def markdown(r: Dict) -> str:
    names = {"rules": "Rules R-TXN-01..03", "iforest": "Isolation Forest (R-TXN-04 model)", "production_default": "Production default (rules ∪ IF)",
             "fcas": "FCAS (R-TXN-05)", "production_plus_fcas": "Production + FCAS", "random_at_fcas_budget": "Random (FCAS budget)"}
    lines = ["# Synthetic statement-anomaly benchmark — results", "",
             f"{r['protocol']['statements']} synthetic statements (seeds {r['protocol']['eval_seeds'][0]}–{r['protocol']['eval_seeds'][1]}), "
             f"{r['data']['rows']} transactions, {r['data']['anomalies']} injected anomalies ({r['data']['anomaly_rate']:.1%}): "
             + ", ".join(f"{k} {v}" for k, v in r["data"]["by_type"].items()) + ". Thresholds fixed in advance; no tuning on these seeds.", "",
             "**The labels are synthetic.** These numbers describe behaviour on injected patterns, not real-world fraud or error detection.", "",
             "| Method | TP | FP | FN | Precision | Recall | F1 | FPR | Flags / statement |", "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for m, s in r["methods"].items():
        c = s["confusion"]
        lines.append(f"| {names[m]} | {c['tp']} | {c['fp']} | {c['fn']} | {s['precision']:.3f} | {s['recall']:.3f} | {s['f1']:.3f} | {s['false_positive_rate']:.3f} | {s['flagged_per_statement']} |")
    lines += ["", "Recall by anomaly type:", "", "| Method | " + " | ".join(TYPES) + " |", "|---|" + "---:|" * len(TYPES)]
    for m, s in r["methods"].items():
        lines.append(f"| {names[m]} | " + " | ".join(f"{s['recall_by_type'][t]:.2f}" for t in TYPES) + " |")
    k = r["ranking"]
    lines += ["", f"Ranking quality (PR-AUC over all transactions): FCAS score {k['fcas_score_pr_auc']:.3f}, "
                  f"Isolation Forest score {k['iforest_score_pr_auc']:.3f}; a random ranking scores ≈ the prevalence {k['prevalence_baseline']:.3f}.", "",
              f"Per-seed mean ± SD — precision / recall: " + "; ".join(
                  f"{names[m]} {s['precision_per_seed_mean_sd'][0]:.2f}±{s['precision_per_seed_mean_sd'][1]:.2f} / {s['recall_per_seed_mean_sd'][0]:.2f}±{s['recall_per_seed_mean_sd'][1]:.2f}"
                  for m, s in r["methods"].items() if s["precision_per_seed_mean_sd"]), "",
              f"Environment: Python {r['environment']['python']}, numpy {r['environment']['numpy']}, pandas {r['environment']['pandas']}; "
              f"run time {r['environment']['seconds']} s. Regenerate with `python -m experiments.statement_anomaly.run_benchmark` from `backend/`."]
    return "\n".join(lines) + "\n"


def main() -> None:
    result = evaluate()
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "results.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    (OUT / "RESULTS.md").write_text(markdown(result), encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")  # the table uses ∪ and ±; Windows consoles default to cp1252
    print(markdown(result))


if __name__ == "__main__":
    main()
