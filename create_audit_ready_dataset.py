import os
from pathlib import Path
import pandas as pd
source=Path(os.environ["LEDGERIQ_SOURCE_TRANSACTIONS_CSV"])
out=Path(os.environ.get("LEDGERIQ_OUTPUT_CSV", str(Path(__file__).resolve().parent / "demo_dataset" / "sample_transactions_audit_ready.csv"))); out.parent.mkdir(parents=True,exist_ok=True)
df=pd.read_csv(source)
date_column='Txn Date'
missing=df[date_column].isna() | (df[date_column].astype(str).str.strip()=='')
print('missing_before',int(missing.sum()))
df.loc[missing,date_column]='31-08-2025'
df.to_csv(out,index=False)
print('output',out,'rows',len(df),'missing_after',int(df[date_column].isna().sum()))
