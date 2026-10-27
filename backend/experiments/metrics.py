"""Metrics used by Phase 9A; unavailable metrics are never fabricated."""
from typing import Any, Iterable, Optional
import numpy as np
from sklearn.metrics import accuracy_score, confusion_matrix, f1_score, precision_score, recall_score, average_precision_score


def classification_metrics(y_true: Iterable[Any], y_pred: Iterable[Any]) -> dict[str, Any]:
    true, pred = list(y_true), list(y_pred)
    labels = sorted(set(true) | set(pred), key=str)
    return {
        "accuracy": float(accuracy_score(true, pred)),
        "precision": float(precision_score(true, pred, average="weighted", zero_division=0)),
        "recall": float(recall_score(true, pred, average="weighted", zero_division=0)),
        "f1": float(f1_score(true, pred, average="weighted", zero_division=0)),
        "macro_f1": float(f1_score(true, pred, average="macro", zero_division=0)),
        "confusion_matrix": confusion_matrix(true, pred, labels=labels).tolist(),
        "labels": [str(x) for x in labels],
    }


def anomaly_metrics(y_true: Optional[Iterable[Any]], scores: Iterable[float], flagged: Iterable[bool], review_threshold: Optional[float] = None, k: Optional[int] = None) -> dict[str, Any]:
    score_list, flag_list = list(scores), list(flagged)
    if k is not None and (k <= 0 or k > len(score_list)): raise ValueError("k must be within the score vector")
    result: dict[str, Any] = {"flagged_count": int(sum(flag_list)), "flagged_proportion": float(np.mean(flag_list)) if flag_list else 0.0}
    if y_true is None:
        result["label_metrics"] = None
        return result
    truth = np.asarray(list(y_true)).astype(int)
    predicted = np.asarray(flag_list).astype(int)
    result["precision"] = float(precision_score(truth, predicted, zero_division=0))
    result["recall"] = float(recall_score(truth, predicted, zero_division=0))
    result["pr_auc"] = float(average_precision_score(truth, score_list)) if len(set(truth.tolist())) > 1 else None
    if k is not None:
        # Stable ordering makes ties deterministic with respect to input order.
        top = np.argsort(-np.asarray(score_list), kind="stable")[:k]
        result["precision_at_k"] = float(truth[top].mean())
        result["recall_at_k"] = float(truth[top].sum() / max(1, truth.sum()))
    return result


def _levenshtein(a: list[str], b: list[str]) -> int:
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1): cur.append(min(cur[-1] + 1, prev[j] + 1, prev[j - 1] + (x != y)))
        prev = cur
    return prev[-1]


def _normalize_text(value: str) -> str:
    return " ".join(str(value).strip().lower().split())


def ocr_text_metrics(reference: str, prediction: str) -> dict[str, Any]:
    ref, pred = _normalize_text(reference), _normalize_text(prediction)
    char_den, word_den = max(1, len(ref)), max(1, len(ref.split()))
    return {"cer": _levenshtein(list(ref), list(pred)) / char_den, "wer": _levenshtein(ref.split(), pred.split()) / word_den, "reference_chars": len(ref), "reference_words": len(ref.split())}


def exact_match_metrics(references: dict[str, Any], predictions: dict[str, Any]) -> dict[str, Any]:
    keys = sorted(references)
    matches = [ _normalize_text(str(references[k])) == _normalize_text(str(predictions.get(k, ""))) for k in keys ]
    return {"exact_match_count": int(sum(matches)), "field_count": len(keys), "exact_match_accuracy": float(np.mean(matches)) if matches else None}
