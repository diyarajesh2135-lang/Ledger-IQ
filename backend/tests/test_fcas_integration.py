"""FCAS in the running audit engine: adapter behaviour, rule R-TXN-05, and that the original
chronological FCAS contract is unchanged."""
import numpy as np
import pandas as pd
import pytest

from app.services import fcas_statement as F
from experiments.fcas.scorer import FCASConfig, FCASModel
from helpers import client_for, create_audit, import_file, run_audit


def _statement(spike=92000.0, n_regular=10):
    rng = np.random.default_rng(7)
    start = pd.Timestamp("2025-04-01")
    rows = [dict(row_id=i + 1, transaction_date=start + pd.Timedelta(days=3 * i), description="Payment to Bright Supplies",
                 amount=-float(round(rng.normal(25000, 800)))) for i in range(n_regular)]
    others = [("Office rent", 60000), ("Salary batch", 150000), ("Software subscription", 4500), ("Courier", 1200),
              ("Internet bill", 2000), ("Office rent", 60000), ("Salary batch", 152000), ("Consulting fee K Rao", 75000)]
    rows += [dict(row_id=100 + i, transaction_date=start + pd.Timedelta(days=2 * i + 1), description=d, amount=-float(a)) for i, (d, a) in enumerate(others)]
    rows.append(dict(row_id=999, transaction_date=start + pd.Timedelta(days=28), description="Payment to Bright Supplies", amount=-spike))
    return pd.DataFrame(rows)


def test_peer_key_normalises_descriptions_and_prefers_counterparty():
    assert F.peer_key("Payment to Bright Supplies") == F.peer_key("NEFT/BRIGHT SUPPLIES PVT LTD 123") == "bright supplies"
    assert F.peer_key("anything", counterparty="Delta Computers") == "delta computers"
    assert F.peer_key("", None) == "unknown"
    # Regression: an empty counterparty from the staged import is NaN; it must fall back to the description.
    assert F.peer_key("Payment to Bright Supplies", float("nan")) == F.peer_key("Payment to Bright Supplies", "nan") == "bright supplies"


def test_spike_for_a_regular_party_is_ranked_even_below_the_global_rule():
    df = _statement()
    assert 92000 / df["amount"].abs().median() < 5  # R-TXN-01 (5x median) cannot see it
    result = F.score_statement(df)
    flagged = result[result["fcas_flagged"] == True]  # noqa: E712
    assert list(df.loc[flagged.index, "row_id"]) == [999]
    row = result.loc[flagged.index[0]]
    assert row["fcas_peer_available"] and row["fcas_peer"] == 1.0 and row["fcas_peer_key"] == "bright supplies"
    assert "usually paid to this party" in F.describe(row)


def test_scores_are_deterministic_bounded_and_respect_the_budget():
    df = _statement()
    a, b = F.score_statement(df), F.score_statement(df.sample(frac=1, random_state=3))
    pd.testing.assert_series_equal(a["fcas_score"].astype(float).sort_index(), b["fcas_score"].astype(float).sort_index())
    scores = a["fcas_score"].astype(float)
    assert scores.between(0, 1).all()
    assert (a["fcas_flagged"] == True).sum() <= max(1, int(np.ceil(len(df) * F.REVIEW_BUDGET)))  # noqa: E712
    assert (scores[a["fcas_flagged"] == True] >= F.MIN_SCORE).all()  # noqa: E712


def test_missing_values_and_small_statements_are_handled_safely():
    df = _statement()
    df.loc[0, "transaction_date"] = None
    df.loc[1, "amount"] = float("nan")
    result = F.score_statement(df)
    assert pd.isna(result.loc[0, "fcas_score"]) and pd.isna(result.loc[1, "fcas_score"])
    assert result["fcas_score"].notna().sum() == len(df) - 2
    assert F.score_statement(df.head(5))["fcas_score"].isna().all()  # fewer than MIN_ROWS per direction: no score
    assert F.score_statement(df.iloc[0:0]).empty


def test_original_chronological_fcas_contract_is_unchanged():
    history = pd.DataFrame({"transaction_date": pd.date_range("2025-01-01", periods=12, freq="D"),
                            "transaction_amount": [100.0] * 12, "customer_id": ["c"] * 12})
    model = FCASModel(FCASConfig()).fit(history)
    with pytest.raises(ValueError, match="must not precede"):
        model.score(history)  # default: evaluation rows may not overlap the fitted history
    assert model.score(history, in_sample=True)["fcas_score"].notna().all()


@pytest.mark.parametrize("enabled", [True, False])
def test_rule_r_txn_05_runs_only_when_enabled(settings, no_llm, enabled):
    client = client_for(settings, org=f"org-fcas-{enabled}")
    audit_id = create_audit(client, fcas_check=enabled)
    import_file(client, audit_id)
    _, run = run_audit(client, audit_id)
    result = run["result"]
    check = next(c for c in result["checks"] if "R-TXN-05" in c["rule_ids"])
    assert "R-TXN-05" in result["rules"]
    if enabled:
        assert check["status"] in ("passed", "flagged") and "FCAS" in check["detail"]
        for f in (f for f in result["findings"] if f["rule_id"] == "R-TXN-05"):
            assert f["status"] == "needs_review" and f["confidence"] == "low" and "not that anything is wrong" in f["confidence_reason"]
            assert any(e["label"].startswith("FCAS score") for e in f["evidence"])
    else:
        assert check["status"] == "skipped" and "not enabled" in check["detail"]
        assert not any(f["rule_id"] == "R-TXN-05" for f in result["findings"])


def test_demo_audit_enables_fcas(settings, no_llm):
    client = client_for(settings, org="org-fcas-demo")
    audit_id = client.post("/api/v1/demo/seed").json()["audit_id"]
    assert client.get(f"/api/v1/audits/{audit_id}").json()["config"]["fcas_check"] is True


def test_benchmark_is_reproducible_and_labels_survive_preprocessing():
    from experiments.statement_anomaly.run_benchmark import detect, generate
    a, b = generate(3), generate(3)
    pd.testing.assert_frame_equal(a, b)
    d1, d2 = detect(a), detect(b)
    pd.testing.assert_frame_equal(d1, d2)
    assert (d1["label"] != "").sum() == (a["label"] != "").sum() == 7


def test_fcas_demo_statement_produces_findings_beyond_the_existing_rules(settings, no_llm):
    from pathlib import Path
    demo = Path(__file__).resolve().parents[2] / "sample_files" / "demo_statements" / "fcas_demo_statement.csv"
    client = client_for(settings, org="org-fcas-demo-statement")
    audit_id = create_audit(client, name="FCAS demo", period=("2025-01-01", "2025-03-31"), fcas_check=True)
    import_file(client, audit_id, data=demo.read_bytes(), name=demo.name)
    _, run = run_audit(client, audit_id)
    fcas = [f for f in run["result"]["findings"] if f["rule_id"] == "R-TXN-05"]
    assert fcas, "R-TXN-05 should report at least one transaction the existing rules did not"
    rule_rows = {t["row_id"] for f in run["result"]["findings"] if f["rule_id"] in ("R-TXN-01", "R-TXN-02", "R-TXN-03", "R-TXN-04") for t in f["transactions"]}
    assert all(t["row_id"] not in rule_rows for f in fcas for t in f["transactions"])
    print("R-TXN-05:", [(f["transactions"][0]["date"], f["transactions"][0]["description"], f["amount"]) for f in fcas])
