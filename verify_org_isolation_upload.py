import json, os, subprocess
base=os.getenv("LEDGERIQ_API_BASE", "http://127.0.0.1:8000/api/v1")
admin_email=os.environ["LEDGERIQ_ADMIN_TEST_EMAIL"]; viewer_email=os.environ["LEDGERIQ_VIEWER_TEST_EMAIL"]; password=os.environ["LEDGERIQ_TEST_PASSWORD"]
def token(email): return json.loads(subprocess.check_output(['curl','-fsS','-H','Content-Type: application/json','-d',json.dumps({'email':email,'password':password}),base+'/auth/login']))['access_token']
admin=token(admin_email); viewer=token(viewer_email)
upload=subprocess.check_output(['curl','-fsS','-H','Authorization: Bearer '+admin,'-F',"file=@"+os.environ["LEDGERIQ_TEST_CSV"],base+'/upload'])
record=json.loads(upload); dataset_id=record['dataset_id']; print('scoped_dataset',dataset_id,record.get('original_filename'))
for label,t in [('admin',admin),('viewer',viewer)]:
 p=subprocess.run(['curl','-sS','-H','Authorization: Bearer '+t,'-o','-','-w','\nHTTP_STATUS=%{http_code}\n',base+'/datasets/'+dataset_id],capture_output=True,text=True); print(label,p.stdout[:600].replace('\n',' '))
