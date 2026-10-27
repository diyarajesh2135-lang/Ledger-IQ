import json, os, subprocess, tempfile
from pathlib import Path
BASE=os.getenv("LEDGERIQ_API_BASE", "http://127.0.0.1:8000/api/v1"); email=os.environ["LEDGERIQ_DEMO_EMAIL"]; password=os.environ["LEDGERIQ_DEMO_PASSWORD"]
def login(email,password): return json.loads(subprocess.check_output(['curl','-fsS','-H','Content-Type: application/json','-d',json.dumps({'email':email,'password':password}),BASE+'/auth/login']))
session=login(email,password); token=session['access_token']; h=['-H',f'Authorization: Bearer {token}']
def get(path,extra=None,fail=True):
 args=['curl'] + (['-fsS'] if fail else ['-sS']) + h + (extra or []) + [BASE+path]; p=subprocess.run(args,capture_output=True,text=True); return p.returncode,p.stdout
user=json.loads(get('/auth/me')[1]); datasets=json.loads(get('/datasets')[1]); d=datasets[0]['dataset_id']; print('login',user['email'],'role',user['role'],'dataset',d)
for label,path,extra in [('full_analysis',f'/analysis/{d}/full',['-X','POST']),('analytics',f'/analysis/{d}/analytics',[]),('risk_xai',f'/analysis/{d}/risk/explain',[]),('financial_report',f'/reports/{d}/financial',[]),('audit_report',f'/reports/{d}/audit',[]),('audit_summary_before',f'/audit/{d}/summary',[])]:
 code,out=get(path,extra); print(label,code,out[:180].replace('\n',' '))
code,out=get(f'/audit/{d}/run',['-X','POST','-H','Content-Type: application/json','-d',json.dumps({'run_policy_review':True})]); print('audit_run_raw',code,out[:500].replace('\\n',' ')); audit=json.loads(out) if out.strip().startswith('{') else {'findings':[],'summary':{}}; print('audit_run',code,'findings',len(audit.get('findings',[])),'summary',audit.get('summary',{}))
if audit.get('findings'):
 finding=audit['findings'][0]; fid=finding['finding_id']; code,out=get(f'/audit/{d}/findings/{fid}/review',['-X','PATCH','-H','Content-Type: application/json','-d',json.dumps({'status':'UNDER_REVIEW','reviewer_id':user['user_id'],'comment':'Academic demo review completed.'})]); print('finding_review',code,out[:260].replace('\n',' '))
for label,path in [('financial_pdf',f'/reports/{d}/financial/pdf'),('audit_pdf',f'/reports/{d}/audit/pdf')]:
 p=subprocess.run(['curl','-sS',*h,'-o',str(Path(tempfile.gettempdir()) / f"{label}.pdf"),'-w','%{http_code}',BASE+path],capture_output=True,text=True); print(label,p.stdout,'bytes',Path(str(Path(tempfile.gettempdir()) / f"{label}.pdf")).stat().st_size)
# Backend organization isolation: request an inaccessible random ID.
code,out=get('/datasets/does-not-belong-to-this-org',fail=False); print('dataset_isolation_unknown_id',code,out[:180].replace('\n',' '))
# Admin-only event endpoint must be forbidden for accountant.
code,out=get('/security/events?limit=5',fail=False); print('admin_events_accountant',code,out[:180].replace('\n',' '))
