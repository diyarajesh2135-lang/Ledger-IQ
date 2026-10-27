#!/usr/bin/env bash
set -euo pipefail
TEST_PASSWORD="$(python3 -c 'import secrets; print("Tmp-" + secrets.token_urlsafe(18))')"
ROOT=/tmp/phase8-preview
rm -rf "$ROOT" && mkdir -p "$ROOT"/{data/uploads,data/processed,data/sample,data/rag/documents,data/rag/index,logs}
(
  cd "$(dirname "${BASH_SOURCE[0]}")/backend"
  ENVIRONMENT=production SECURITY_ENFORCE_AUTH=true JWT_SECRET_KEY="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')" DATA_DIR="$ROOT/data" UPLOAD_DIR="$ROOT/data/uploads" PROCESSED_DIR="$ROOT/data/processed" SAMPLE_DIR="$ROOT/data/sample" RAG_DOCUMENTS_DIR="$ROOT/data/rag/documents" RAG_INDEX_DIR="$ROOT/data/rag/index" LOG_DIR="$ROOT/logs" PADDLE_PDX_ENABLE_MKLDNN_BYDEFAULT=False PYTHONPATH=. uvicorn app.main:app --host 127.0.0.1 --port 8004 >"$ROOT/server.log" 2>&1 & echo $! >"$ROOT/server.pid"
)
cleanup(){ kill "$(cat "$ROOT/server.pid")" 2>/dev/null || true; }
trap cleanup EXIT
for _ in $(seq 1 30); do curl -fsS http://127.0.0.1:8004/api/v1/health >/dev/null 2>&1 && break; sleep 1; done
printf 'register_a='; curl -sS -o "$ROOT/register-a.json" -w '%{http_code}\n' -H 'Content-Type: application/json' -d "{\"email\":\"preview-a@example.com\",\"password\":\"$TEST_PASSWORD\",\"organization_id\":\"preview-org-a\",\"role\":\"ACCOUNTANT\"}" http://127.0.0.1:8004/api/v1/auth/register
curl -sS -o "$ROOT/login-a.json" -H 'Content-Type: application/json' -d "{\"email\":\"preview-a@example.com\",\"password\":\"$TEST_PASSWORD\"}" http://127.0.0.1:8004/api/v1/auth/login
TOKEN_A=$(sed -n 's/.*"access_token":"\([^"]*\)".*/\1/p' "$ROOT/login-a.json")
printf 'upload='; printf 'transaction_date,description,amount\n2026-01-01,Consulting,1250\n2026-01-02,Software,-100\n' >"$ROOT/transactions.csv"; curl -sS -o "$ROOT/upload.json" -w '%{http_code}\n' -H "Authorization: Bearer $TOKEN_A" -F "file=@$ROOT/transactions.csv;filename=preview.csv" http://127.0.0.1:8004/api/v1/upload
DATASET_ID=$(sed -n 's/.*"dataset_id":"\([^"]*\)".*/\1/p' "$ROOT/upload.json")
printf 'preview='; curl -sS -o "$ROOT/preview.json" -w '%{http_code}\n' -H "Authorization: Bearer $TOKEN_A" "http://127.0.0.1:8004/api/v1/datasets/$DATASET_ID"
printf 'preview_fields='; python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print(d["dataset_id"], d["row_count"], len(d["columns"]), len(d["preview"]))' "$ROOT/preview.json"
printf 'register_b='; curl -sS -o "$ROOT/register-b.json" -w '%{http_code}\n' -H 'Content-Type: application/json' -d "{\"email\":\"preview-b@example.com\",\"password\":\"$TEST_PASSWORD\",\"organization_id\":\"preview-org-b\",\"role\":\"ACCOUNTANT\"}" http://127.0.0.1:8004/api/v1/auth/register
curl -sS -o "$ROOT/login-b.json" -H 'Content-Type: application/json' -d "{\"email\":\"preview-b@example.com\",\"password\":\"$TEST_PASSWORD\"}" http://127.0.0.1:8004/api/v1/auth/login
TOKEN_B=$(sed -n 's/.*"access_token":"\([^"]*\)".*/\1/p' "$ROOT/login-b.json")
printf 'cross_org_preview='; curl -sS -o /dev/null -w '%{http_code}\n' -H "Authorization: Bearer $TOKEN_B" "http://127.0.0.1:8004/api/v1/datasets/$DATASET_ID"
