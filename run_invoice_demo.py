import os
import json
import subprocess
from pathlib import Path
BASE='http://127.0.0.1:8000/api/v1'
email=os.environ["LEDGERIQ_DEMO_EMAIL"]; password=os.environ["LEDGERIQ_DEMO_PASSWORD"]
login=subprocess.check_output(['curl','-fsS','-H','Content-Type: application/json','-d',json.dumps({'email':email,'password':password}),BASE+'/auth/login'])
token=json.loads(login)['access_token']; auth=['-H',f'Authorization: Bearer {token}']
def curl_json(path, extra=None):
    args = ['curl','-fsS',*auth] + (extra or []) + [BASE + path]
    return json.loads(subprocess.check_output(args))
datasets=curl_json('/datasets'); dataset_id=datasets[0]['dataset_id']; preview=curl_json(f'/datasets/{dataset_id}')['preview']
records={}
for path in sorted(Path(os.getenv("LEDGERIQ_DEMO_INVOICES_DIR", str(Path(__file__).resolve().parent / "demo_invoices_corrected"))).glob('*.pdf')):
    raw=subprocess.check_output(['curl','-fsS',*auth,'-F',f'file=@{path}',BASE+'/invoices/upload'])
    upload=json.loads(raw); invoice_id=upload['invoice_id']; detail=curl_json(f'/invoices/{invoice_id}'); records[path.name]=detail
    print('uploaded',path.name,invoice_id,'status',upload.get('status'),'vendor',detail.get('extracted',{}).get('vendor'),'total',detail.get('extracted',{}).get('total_amount'),'validation',detail.get('validation',{}).get('status'))
    transaction=curl_json(f'/invoices/{invoice_id}/transaction',['-X','POST'])
    print('transaction',json.dumps(transaction)[:250])
    validation=curl_json(f'/invoices/{invoice_id}/validate',['-X','POST'])
    print('validated',validation.get('status'),'issues',len(validation.get('issues',[])))
recon_id=records['invoice_02_reconciliation_demo_corrected.pdf']['invoice_id']
recon=curl_json(f'/invoices/{recon_id}/reconcile',['-X','POST','-H','Content-Type: application/json','-d',json.dumps({'transactions':preview})])
print('reconciliation',json.dumps(recon,indent=2))
base_invoice=records['invoice_01_normal_demo_corrected.pdf']['extracted']
dup_id=records['invoice_03_duplicate_demo_corrected.pdf']['invoice_id']
dup=curl_json(f'/invoices/{dup_id}/duplicate-check',['-X','POST','-H','Content-Type: application/json','-d',json.dumps({'candidates':[base_invoice]})])
print('duplicate',json.dumps(dup,indent=2))
