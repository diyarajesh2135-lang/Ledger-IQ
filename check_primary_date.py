import os
import pandas as pd
p=os.environ["LEDGERIQ_LOCAL_CSV"]; df=pd.read_csv(p); parsed=pd.to_datetime(df['transaction_date'],errors='coerce'); print(df.loc[parsed.isna(),['row_id','transaction_date','description']].to_string(index=False))
