import os
import pandas as pd
from pathlib import Path
p=Path(os.environ["LEDGERIQ_LOCAL_CSV"])
df=pd.read_csv(p)
parsed=pd.to_datetime(df['transaction_date'],errors='coerce')
print('rows',len(df),'nat',int(parsed.isna().sum()))
if parsed.isna().any(): print(df.loc[parsed.isna(),['row_id','transaction_date','description']].to_string())
for p in Path(os.environ["LEDGERIQ_LOCAL_CSV_DIR"]).glob('*.csv'):
 try:
  x=pd.read_csv(p); col='transaction_date' if 'transaction_date' in x else None
  if col:
   n=int(pd.to_datetime(x[col],errors='coerce').isna().sum())
   if n: print('bad_file',p.name,'rows',len(x),'nat',n)
 except Exception as exc: print('read_error',p,exc)
