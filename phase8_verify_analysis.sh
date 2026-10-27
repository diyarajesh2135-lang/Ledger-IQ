#!/usr/bin/env bash
set -euo pipefail
TEST_PASSWORD="$(python3 -c 'import secrets; print("Tmp-" + secrets.token_urlsafe(18))')"
ROOT=/tmp/phase8-analysis
rm -rf "$ROOT" && mkdir -p "$ROOT"/{data/uploads,data/processed,data/sample,data/rag/documents,data/rag/index,logs}
(
  cd "$(dirname "${BASH_SOURCE[0]}")/backend"
  ENVIRONMENT=production SECURITY_ENFORCE_AUTH=true JWT_SECRET_KEY="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')" DATA_DIR="$ROOT/data" UPLOAD_DIR="$ROOT/data/uploads" PROCESSED_DIR="$ROOT/data/processed" SAMPLE_DIR="$ROOT/data/sample" RAG_DOCUMENTS_DIR="$ROOT/data/rag/documents" RAG_INDEX_DIR="$ROOT/data/rag/index" LOG_DIR="$ROOT/logs" PADDLE_PDX_ENABLE_MKLDNN_BYDEFAULT=False PYTHONPATH=. uvicorn app.main:app --host 127.0.0.1 --port 8005 >"$ROOT/server.log" 2>&1 & echo $! >"$ROOT/server.pid"
)
cleanup(){ kill "$(cat "$ROOT/server.pid")" 2>/dev/null || true; }
trap cleanup EXIT
for _ in $(seq 1 30); do curl -fsS http://127.0.0.1:8005/api/v1/health >/dev/null 2>&1 && break; sleep 1; done
printf 'register='; curl -sS -o "$ROOT/register.json" -w '%{http_code}\n' -H 'Content-Type: application/json' -d "{\"email\":\"analysis@example.com\",\"password\":\"$TEST_PASSWORD\",\"organization_id\":\"analysis-org\",\"role\":\"ACCOUNTANT\"}" http://127.0.0.1:8005/api/v1/auth/register
curl -sS -o "$ROOT/login.json" -H 'Content-Type: application/json' -d "{\"email\":\"analysis@example.com\",\"password\":\"$TEST_PASSWORD\"}" http://127.0.0.1:8005/api/v1/auth/login
TOKEN=$(sed -n 's/.*"access_token":"\([^"]*\)".*/\1/p' "$ROOT/login.json")
printf 'upload='; printf 'transaction_date,description,amount\n2026-01-01,Consulting,1250\n2026-01-02,Software,-100\n2026-02-03,Client payment,2200\n2026-02-05,Rent,-900\n' >"$ROOT/transactions.csv"; curl -sS -o "$ROOT/upload.json" -w '%{http_code}\n' -H "Authorization: Bearer $TOKEN" -F "file=@$ROOT/transactions.csv;filename=analysis.csv" http://127.0.0.1:8005/api/v1/upload
DATASET_ID=$(sed -n 's/.*"dataset_id":"\([^"]*\)".*/\1/p' "$ROOT/upload.json")
printf 'full_analysis='; curl -sS -o "$ROOT/full.json" -w '%{http_code}\n' -X POST -H "Authorization: Bearer $TOKEN" "http://127.0.0.1:8005/api/v1/analysis/$DATASET_ID/full"
printf 'analysis_fields='; python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print("dataset",d["dataset_id"],"transactions",d["total_transactions"],"income",d["analytics"]["total_inflow"],"expense",d["analytics"]["total_outflow"],"risk",d["risk_assessment"]["risk_score"],"anomalies",d["anomaly_detection"]["total_anomalies"],"recommendations",d["recommendations"]["total_recommendations"])' "$ROOT/full.json"
printf 'unauthorized_full='; curl -sS -o /dev/null -w '%{http_code}\n' -X POST "http://127.0.0.1:8005/api/v1/analysis/$DATASET_ID/full"
