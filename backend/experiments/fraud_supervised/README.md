# Phase 9C supervised fraud experiment

This isolated research package implements an IEEE-CIS supervised training/evaluation pipeline. It is separate from FCAS and production anomaly services.

- Local authorized data requirements and run command: [Phase 9C runbook](../../../docs/phase9c/IEEE_CIS_ACQUISITION_AND_RUNBOOK.md)
- Experimental implementation: `pipeline.py`
- CLI: `run_ieee_cis.py`
- Configuration/provenance state: `../manifests/ieee_cis_phase9c_experiment.json`
- Fixture-only tests: `backend/tests/experiments/test_fraud_supervised.py`

No real IEEE-CIS rows or model results are bundled. The CLI requires authorized local `train_transaction.csv` and `train_identity.csv`; it does not download files or use substitutes.
