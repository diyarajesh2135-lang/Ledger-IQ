# Phase 9A dataset acquisition guide

## UCI Online Retail

The official UCI page identifies the source as a UK non-store online retailer transaction dataset covering 2010-12-01 through 2011-12-09. It lists 541,909 instances and eight source variables: `InvoiceNo`, `StockCode`, `Description`, `Quantity`, `InvoiceDate`, `UnitPrice`, `CustomerID`, and `Country`. UCI lists the dataset under CC BY 4.0, so the source may be downloaded and adapted with attribution [1].

Acquire it with:

```bash
mkdir -p backend/data/experiments/raw/uci_online_retail
curl -L -o backend/data/experiments/raw/uci_online_retail/online_retail.zip \\
  https://archive.ics.uci.edu/static/public/352/online+retail.zip
unzip -o backend/data/experiments/raw/uci_online_retail/online_retail.zip \\
  -d backend/data/experiments/raw/uci_online_retail
PYTHONPATH=backend python -m experiments.scripts.prepare_uci_online_retail \\
  backend/data/experiments/raw/uci_online_retail/'Online Retail.xlsx' \\
  backend/data/experiments/normalized/uci_online_retail
```

The adapter keeps negative quantities because they may represent returns or credit events. It marks cancellation invoices whose identifier starts with `C`, derives `transaction_amount = Quantity * UnitPrice`, documents the GBP assumption from the source metadata, and reports duplicates and missing values rather than silently deleting them.

## IEEE-CIS Fraud Detection

The competition page describes real-world e-commerce transactions from Vesta and evaluates predicted fraud probabilities by ROC-AUC. The IEEE DataPort documentation states that the source is split into transaction and identity files joined by `TransactionID`, with `isFraud` present in training data and `TransactionDT` representing elapsed time rather than a calendar timestamp [2] [3].

No IEEE-CIS files were obtained in Phase 9A. Access remains subject to Kaggle account/competition rules. Do not bypass the access gate or claim benchmark results. After authorized acquisition, place the five expected files under a local raw-data directory excluded from source control and use `experiments.adapters.ieee_cis` to validate labels, preserve identifiers, left-join identity data, and reject train/test overlap.

## SROIE

The official ICDAR challenge page describes two tasks: receipt OCR, including text detection/recognition, and key information extraction [4]. Phase 9A does not download or commit SROIE data because the applicable challenge/data terms must be reviewed before acquisition. After permitted acquisition, record the official split and use the planned metrics: CER, WER, field exact match, total extraction accuracy, processing latency, and failure rate.

## References

[1]: https://archive.ics.uci.edu/dataset/352/online+retail "UCI Online Retail dataset"
[2]: https://www.kaggle.com/competitions/ieee-fraud-detection "IEEE-CIS Fraud Detection competition"
[3]: https://ieee-dataport.org/documents/ieee-cis-fraud-detection "IEEE-CIS Fraud Detection data documentation"
[4]: https://rrc.cvc.uab.es/?ch=13 "ICDAR 2019 SROIE challenge overview"
