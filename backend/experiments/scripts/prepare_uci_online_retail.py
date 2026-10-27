"""Prepare UCI Online Retail locally; raw files remain outside the source archive."""
import argparse, json
from pathlib import Path
from ..adapters.online_retail import adapt, read_source
from ..schemas import DatasetManifest

def main() -> None:
    parser=argparse.ArgumentParser(); parser.add_argument("source", type=Path); parser.add_argument("output_dir", type=Path); args=parser.parse_args()
    result=adapt(read_source(args.source)); args.output_dir.mkdir(parents=True, exist_ok=True)
    result.data.to_csv(args.output_dir/"uci_online_retail_normalized.csv", index=False)
    q=result.quality
    manifest=DatasetManifest("UCI Online Retail", "https://archive.ics.uci.edu/dataset/352/online+retail", DatasetManifest.now_date(), "CC BY 4.0", [args.source.name], ["InvoiceNo","StockCode","Description","Quantity","InvoiceDate","UnitPrice","CustomerID","Country"], int(q["source_rows"]), 8, {}, result.transformations, {"none_in_adapter":0}, q["missing_value_statistics"], q["duplicate_statistics"], "No supervised label; use chronological descriptive/anomaly analysis", 42, ["flagged proportion", "score distribution", "threshold sensitivity"], ["No verified fraud label; do not call anomalies fraud."], status="processed", notes=["Currency assumption: source UnitPrice is sterling/GBP per UCI metadata."])
    (args.output_dir/"manifest.json").write_text(json.dumps(manifest.to_dict(), indent=2, default=str)+"\n")
    print(json.dumps({"rows":len(result.data),"output":str(args.output_dir)}, indent=2))
if __name__ == "__main__": main()
