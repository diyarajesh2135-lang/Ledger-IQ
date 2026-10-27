import json, os, subprocess
base=os.getenv("LEDGERIQ_API_BASE", "http://127.0.0.1:8000/api/v1")
creds={"email":os.environ["LEDGERIQ_DEMO_EMAIL"],"password":os.environ["LEDGERIQ_DEMO_PASSWORD"]}
token=json.loads(subprocess.check_output(["curl","-fsS","-H","Content-Type: application/json","-d",json.dumps(creds),base+"/auth/login"]))["access_token"]
h=["-H",f"Authorization: Bearer {token}"]
invoice_ids=[item for item in os.environ["LEDGERIQ_INVOICE_IDS"].split(",") if item]
for invoice_id in invoice_ids:
 d=json.loads(subprocess.check_output(["curl","-fsS",*h,base+"/invoices/"+invoice_id])); print(json.dumps({"extracted":d.get("extracted"),"validation":d.get("validation")},indent=2))
