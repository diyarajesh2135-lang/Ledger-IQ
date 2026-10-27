import pytest
from experiments.metrics import classification_metrics, anomaly_metrics, ocr_text_metrics, exact_match_metrics


def test_classification_metrics_hand_verifiable():
    result = classification_metrics([0, 0, 1, 1], [0, 1, 1, 1])
    assert result["accuracy"] == pytest.approx(0.75)
    assert result["recall"] == pytest.approx(0.75)
    assert result["confusion_matrix"] == [[1, 1], [0, 2]]


def test_anomaly_metrics_and_top_k():
    result = anomaly_metrics([0, 1, 0, 1], [0.1, 0.9, 0.8, 0.2], [False, True, True, False], k=2)
    assert result["precision"] == pytest.approx(0.5)
    assert result["precision_at_k"] == pytest.approx(0.5)
    assert result["recall_at_k"] == pytest.approx(0.5)


def test_unlabeled_anomaly_metrics_are_explicitly_unavailable():
    assert anomaly_metrics(None, [0.1], [True])["label_metrics"] is None


def test_ocr_metrics_and_exact_match():
    result = ocr_text_metrics("Total 10.00", "Total 10.0")
    assert result["cer"] > 0
    assert result["wer"] == 0.5
    exact = exact_match_metrics({"total": "10.00", "name": "Shop"}, {"total": "10.00", "name": "shop"})
    assert exact["exact_match_accuracy"] == 1.0


def test_invalid_top_k_is_rejected():
    with pytest.raises(ValueError): anomaly_metrics(None, [0.1], [False], k=0)
