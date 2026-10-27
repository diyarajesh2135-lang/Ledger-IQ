import os
import json
import subprocess
from pathlib import Path
BASE = 'http://127.0.0.1:8000/api/v1'
email = os.environ["LEDGERIQ_DEMO_EMAIL"]; password = os.environ["LEDGERIQ_DEMO_PASSWORD"]
login = subprocess.check_output(['curl','-fsS','-H','Content-Type: application/json','-d',json.dumps({'email':email,'password':password}),BASE+'/auth/login'])
token = json.loads(login)['access_token']; auth=['-H',f'Authorization: Bearer {token}']
root = Path(os.getenv("LEDGERIQ_DEMO_DOCS_DIR", str(Path(__file__).resolve().parent / "demo_docs")))
for path in sorted(root.glob('*.txt')):
    result = subprocess.run(['curl','-sS',*auth,'-F',f'file=@{path}',BASE+'/rag/documents'],capture_output=True,text=True)
    print('upload',path.name,result.stdout[:240].replace('\n',' '))
rebuild = subprocess.check_output(['curl','-fsS',*auth,'-X','POST',BASE+'/rag/index/rebuild'])
print('rebuild',rebuild.decode()[:500])
status = subprocess.check_output(['curl','-fsS',*auth,BASE+'/rag/status'])
print('status',status.decode()[:700])
queries = [
    'What evidence is required for an expense reimbursement?',
    'What approval band applies to a purchase above 100000 INR?',
    'How should a bank reconciliation exception be documented?',
    'What should an auditor do with an unusual transaction signal?',
]
for question in queries:
    result = subprocess.check_output(['curl','-fsS',*auth,'-H','Content-Type: application/json','-d',json.dumps({'question':question,'top_k':5}),BASE+'/rag/query'])
    payload = json.loads(result)
    print('query',question)
    print(json.dumps({'status':payload.get('generation_status'),'grounded':payload.get('grounded'),'answer':payload.get('answer'),'sources':payload.get('sources'),'chunks':[(c.get('document_name'),c.get('similarity_score')) for c in payload.get('retrieved_chunks',[])[:3]],'confidence_note':payload.get('confidence_note')},indent=2))
