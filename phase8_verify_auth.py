import json
import os
import secrets
import shutil
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

root = Path(tempfile.mkdtemp(prefix="phase8-auth-"))
for name in ("uploads", "processed", "sample", "rag/documents", "rag/index", "logs"):
    (root / "data" / name).mkdir(parents=True, exist_ok=True)
env = os.environ.copy()
env.update({
    "ENVIRONMENT": "production",
    "SECURITY_ENFORCE_AUTH": "true",
    "JWT_SECRET_KEY": secrets.token_urlsafe(32),
    "DATA_DIR": str(root / "data"),
    "UPLOAD_DIR": str(root / "data/uploads"),
    "PROCESSED_DIR": str(root / "data/processed"),
    "SAMPLE_DIR": str(root / "data/sample"),
    "RAG_DOCUMENTS_DIR": str(root / "data/rag/documents"),
    "RAG_INDEX_DIR": str(root / "data/rag/index"),
    "LOG_DIR": str(root / "logs"),
    "PYTHONPATH": str(Path(__file__).resolve().parent / "backend"),
    "PADDLE_PDX_ENABLE_MKLDNN_BYDEFAULT": "False",
})
server = subprocess.Popen(["uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8003"], cwd=str(Path(__file__).resolve().parent / "backend"), env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

def call(path, payload=None, token=None):
    data = json.dumps(payload).encode() if payload is not None else None
    request = urllib.request.Request(f"http://127.0.0.1:8003{path}", data=data, method="POST" if payload is not None else "GET")
    if payload is not None: request.add_header("Content-Type", "application/json")
    if token: request.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        try: body = json.loads(error.read())
        except Exception: body = {}
        return error.code, body

try:
    for _ in range(30):
        try:
            status, _ = call("/api/v1/health")
            if status == 200: break
        except Exception: pass
        time.sleep(0.5)
    test_password = "TemporaryTest-" + secrets.token_urlsafe(18)
    registration = {"email": "phase8-auth-check@example.com", "password": test_password, "organization_id": "org-phase8", "role": "ACCOUNTANT"}
    print("unauthorized_me=", call("/api/v1/auth/me")[0])
    print("weak_password=", call("/api/v1/auth/register", {**registration, "email": "weak@example.com", "password": "short"})[0])
    print("register=", call("/api/v1/auth/register", registration)[0])
    print("duplicate_register=", call("/api/v1/auth/register", registration)[0])
    login_status, login = call("/api/v1/auth/login", {"email": registration["email"], "password": registration["password"]})
    print("login=", login_status)
    token = login.get("access_token", "")
    me_status, me = call("/api/v1/auth/me", token=token)
    print("me=", me_status)
    print("me_organization=", me.get("organization_id"))
    print("me_role=", me.get("role"))
    print("protected_datasets=", call("/api/v1/datasets", token=token)[0])
finally:
    server.terminate()
    try: server.wait(timeout=5)
    except subprocess.TimeoutExpired: server.kill()
    shutil.rmtree(root, ignore_errors=True)
