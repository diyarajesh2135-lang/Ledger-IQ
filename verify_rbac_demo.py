import json, os, subprocess, uuid
BASE=os.getenv("LEDGERIQ_API_BASE", "http://127.0.0.1:8000/api/v1"); suffix=uuid.uuid4().hex[:8]; password=os.environ["LEDGERIQ_TEST_PASSWORD"]
users=[('ADMIN','admin-demo-'+suffix+'@example.com','demo-admin-'+suffix+'-org'),('ACCOUNTANT','accountant-demo-'+suffix+'@example.com','demo-accountant-'+suffix+'-org'),('VIEWER','viewer-demo-'+suffix+'@example.com','demo-viewer-'+suffix+'-org')]
created=[]
def req(args, fail=False):
 p=subprocess.run(['curl','-sS']+(['-f'] if fail else [])+args,capture_output=True,text=True); return p.stdout, p.returncode
for role,email,org in users:
 body=json.dumps({'email':email,'password':password,'organization_id':org,'role':role})
 out,code=req(['-H','Content-Type: application/json','-X','POST','-d',body,BASE+'/auth/register']); print('register',role,code,out[:180].replace('\n',' '))
 login=json.loads(req(['-H','Content-Type: application/json','-X','POST','-d',json.dumps({'email':email,'password':password}),BASE+'/auth/login'],True)[0]); token=login['access_token']; h=['-H','Authorization: Bearer '+token]; me=json.loads(req(h+[BASE+'/auth/me'],True)[0]);
 print('me',role,me.get('role'),me.get('organization_id'))
 for endpoint in ['/datasets','/security/status','/security/events?limit=1']:
  out,code=req(h+[BASE+endpoint]); print('access',role,endpoint,code,out[:110].replace('\n',' '))
 created.append((role,email,org,token))
# Cross-org access to a known dataset using viewer's token.
dataset=json.loads(req(['-H','Authorization: Bearer '+created[0][3],BASE+'/datasets'],True)[0])[0]['dataset_id']
out,code=req(['-H','Authorization: Bearer '+created[2][3],BASE+'/datasets/'+dataset]); print('cross_org_dataset',code,out[:220].replace('\n',' '))
