import os
import json, subprocess
BASE=os.getenv("LEDGERIQ_API_BASE", "http://127.0.0.1:8000/api/v1"); creds={"email":os.environ["LEDGERIQ_DEMO_EMAIL"],"password":os.environ["LEDGERIQ_DEMO_PASSWORD"]}
token=json.loads(subprocess.check_output(['curl','-fsS','-H','Content-Type: application/json','-d',json.dumps(creds),BASE+'/auth/login']))['access_token']; h=['-H','Authorization: Bearer '+token]
raw=subprocess.check_output(['curl','-fsS',*h,"-F",f"file=@{os.environ['LEDGERIQ_DEMO_DATASET_PATH']}",BASE+'/upload']); up=json.loads(raw); d=up['dataset_id']; print('uploaded_dataset',d,up.get('original_filename'),up.get('row_count'))
for name,path,extra in [('analysis',f'/analysis/{d}/full',['-X','POST']),('audit',f'/audit/{d}/run',['-X','POST','-H','Content-Type: application/json','-d',json.dumps({'expect_supporting_documents':True,'run_policy_review':True})]),('financial_report',f'/reports/{d}/financial',[]),('audit_report',f'/reports/{d}/audit',[])]:
 p=subprocess.run(['curl','-sS',*h]+extra+[BASE+path],capture_output=True,text=True); print(name,'status_body_start',p.stdout[:600].replace('\n',' '))
 if name=='audit' and p.stdout.strip().startswith('{'):
  audit=json.loads(p.stdout); print('audit_findings',len(audit.get('findings',[])),'summary',audit.get('summary'))
  if audit.get('findings'):
   fid=audit['findings'][0]['finding_id']; review=subprocess.check_output(['curl','-fsS',*h,'-H','Content-Type: application/json','-X','PATCH','-d',json.dumps({'status':'UNDER_REVIEW','reviewer_id':'persistent-check','comment':'Academic demo evidence reviewed.'}),BASE+f'/audit/{d}/findings/{fid}/review']); print('review',review.decode()[:500])
