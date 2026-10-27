import pandas as pd
import pytest
from experiments.adapters.online_retail import SOURCE_COLUMNS, adapt
from experiments.adapters.ieee_cis import prepare_train, prepare_train_test
from experiments.adapters.sroie import manifest
from experiments.quality import temporal_split


def retail_fixture():
    return pd.DataFrame([
        ["100", "A", "Widget", 2, "2024-01-02", 5.0, 1, "UK"],
        ["C101", "A", "Widget return", -1, "2024-01-03", 5.0, None, "UK"],
        ["102", "B", None, 1, "bad-date", -2.0, 2, "FR"],
        ["102", "B", None, 1, "bad-date", -2.0, 2, "FR"],
    ], columns=SOURCE_COLUMNS)


def test_uci_adapter_preserves_returns_cancellations_and_duplicates():
    result = adapt(retail_fixture())
    out = result.data
    assert len(out) == 4
    assert bool(out.loc[1, "is_cancellation"])
    assert bool(out.loc[1, "is_return"])
    assert out.loc[1, "transaction_amount"] == -5
    assert result.quality["duplicate_statistics"]["duplicate_rows"] == 1
    assert result.quality["invalid_dates"] == 2


def test_uci_adapter_requires_source_schema():
    with pytest.raises(ValueError): adapt(pd.DataFrame({"InvoiceNo": [1]}))


def test_temporal_split_is_chronological_and_deterministic():
    train, test = temporal_split(pd.DataFrame({"date": ["2024-03-01", "2024-01-01", "2024-02-01", "2024-04-01"]}), "date", 0.25)
    assert list(train["date"]) == ["2024-01-01", "2024-02-01", "2024-03-01"]
    assert list(test["date"]) == ["2024-04-01"]


def test_ieee_adapter_preserves_label_and_identity_missingness():
    tx = pd.DataFrame({"TransactionID": [1, 2], "isFraud": [0, 1], "TransactionDT": [10, 20]})
    ident = pd.DataFrame({"TransactionID": [1], "DeviceType": ["mobile"]})
    result = prepare_train(tx, ident)
    assert result.data["isFraud"].tolist() == [0, 1]
    assert pd.isna(result.data.loc[1, "DeviceType"])
    assert result.quality["label_distribution"] == {"0": 1, "1": 1}


def test_ieee_train_test_overlap_is_rejected_and_test_cannot_have_label():
    train = pd.DataFrame({"TransactionID": [1], "isFraud": [0]})
    with pytest.raises(ValueError): prepare_train_test(train, pd.DataFrame({"TransactionID": [1]}))
    with pytest.raises(ValueError): prepare_train_test(train, pd.DataFrame({"TransactionID": [2], "isFraud": [1]}))


def test_sroie_manifest_is_explicitly_unacquired():
    assert manifest().status == "not_acquired"
    assert "CER" in manifest().evaluation_metrics
