from dataclasses import dataclass

@dataclass(frozen=True)
class BaselineConfig:
    name: str
    seed: int
    split_strategy: str
    metrics: tuple[str, ...]

UCI_ANOMALY_BASELINE = BaselineConfig("uci_online_retail_existing_anomaly_pipeline", 42, "chronological analysis split; no fraud labels", ("flagged_proportion", "score_distribution", "threshold_sensitivity"))
IEEE_CIS_FRAUD_BASELINE = BaselineConfig("ieee_cis_existing_supervised_baseline", 42, "competition-aware temporal split; fit preprocessing on train only", ("precision", "recall", "f1", "macro_f1", "pr_auc", "confusion_matrix"))
SROIE_OCR_BASELINE = BaselineConfig("sroie_existing_paddleocr_pipeline", 42, "official challenge split", ("cer", "wer", "field_exact_match", "total_accuracy", "latency", "failure_rate"))
