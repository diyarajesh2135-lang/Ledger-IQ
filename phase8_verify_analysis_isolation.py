import json, os, secrets, shutil, subprocess, tempfile, time, urllib.error, urllib.request
from pathlib import Path
root=Path(tempfile.mkdtemp(prefix='phase8-analysis-isolation-')); test_password='TemporaryTest-'+secrets.token_urlsafe(18)
for name in ('uploads','processed','sample','rag/documents','rag/index','logs'):(root/'data'/name).mkdir(parents=True,exist_ok=True)
env=os.environ.copy(); env.update({'ENVIRONMENT':'production','SECURITY_ENFORCE_AUTH':'true','JWT_SECRET_KEY':secrets.token_urlsafe(32),'DATA_DIR':str(root/'data'),'UPLOAD_DIR':str(root/'data/uploads'),'PROCESSED_DIR':str(root/'data/processed'),'SAMPLE_DIR':str(root/'data/sample'),'RAG_DOCUMENTS_DIR':str(root/'data/rag/documents'),'RAG_INDEX_DIR':str(root/'data/rag/index'),'LOG_DIR':str(root/'logs'),'PYTHONPATH':str(Path(__file__).resolve().parent/'backend'),'PADDLE_PDX_ENABLE_MKLDNN_BYDEFAULT':'False'})
server=subprocess.Popen(['uvicorn','app.main:app','--host','127.0.0.1','--port','8006'],cwd=str(Path(__file__).resolve().parent/'backend'),env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
def call(path,payload=None,token=None,method=None):
 data=json.dumps(payload).encode() if payload is not None else None; req=urllib.request.Request('http://127.0.0.1:8006'+path,data=data,method=method or ('POST' if payload is not None else 'GET'))
 if payload is not None:req.add_header('Content-Type','application/json')
 if token:req.add_header('Authorization','Bearer '+token)
 try:
  with urllib.request.urlopen(req,timeout=20) as r:return r.status,json.loads(r.read())
 except urllib.error.HTTPError as e:return e.code,{}
try:
 for _ in range(30):
  try:
   if call('/api/v1/health')[0]==200:break
  except Exception:pass
  time.sleep(.5)
 base=lambda email,org:{'email':email,'password':test_password,'organization_id':org,'role':'ACCOUNTANT'}
 call('/api/v1/auth/register',base('a@x.test','org-a')); call('/api/v1/auth/register',base('b@x.test','org-b'))
 _,la=call('/api/v1/auth/login',{'email':'a@x.test','password':test_password}); _,lb=call('/api/v1/auth/login',{'email':'b@x.test','password':test_password}); ta=la['access_token'];tb=lb['access_token']
 boundary='----phase8'; body=(f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="x.csv"\r\nContent-Type: text/csv\r\n\r\ntransaction_date,description,amount\n2026-01-01,Income,100\r\n--{boundary}--\r\n').encode(); req=urllib.request.Request('http://127.0.0.1:8006/api/v1/upload',data=body,method='POST',headers={'Authorization':'Bearer '+ta,'Content-Type':f'multipart/form-data; boundary={boundary}'})
 with urllib.request.urlopen(req) as r:dataset=json.loads(r.read())['dataset_id']
 print('dataset_preview_other_org=',call('/api/v1/datasets/'+dataset,token=tb)[0]); print('analysis_other_org=',call('/api/v1/analysis/'+dataset+'/full',token=tb,method='POST')[0])
finally:
 server.terminate(); server.wait(timeout=5); shutil.rmtree(root,ignore_errors=True)
