import json, os, subprocess
base=os.getenv("LEDGERIQ_API_BASE", "http://127.0.0.1:8000/api/v1")
creds={"email":os.environ["LEDGERIQ_DEMO_EMAIL"],"password":os.environ["LEDGERIQ_DEMO_PASSWORD"]}
dataset_id=os.environ["LEDGERIQ_DATASET_ID"]
token=json.loads(subprocess.check_output(["curl","-fsS","-H","Content-Type: application/json","-d",json.dumps(creds),base+"/auth/login"]))["access_token"]
h=["-H",f"Authorization: Bearer {token}"]
for body in ["{}", "{\"run_policy_review\":false}", "{\"expect_supporting_documents\":true,\"run_policy_review\":false}"]:
 p=subprocess.run(["curl","-sS",*h,"-H","Content-Type: application/json","-X","POST","-d",body,"-w","\nHTTP_STATUS=%{http_code}\n",base+f"/audit/{dataset_id}/run"],capture_output=True,text=True)
 print("body",body,"\n",p.stdout[:2000])
