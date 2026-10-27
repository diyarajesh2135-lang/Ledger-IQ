#!/usr/bin/env bash
set -euo pipefail
BASE=${LEDGERIQ_API_BASE:-http://127.0.0.1:8000/api/v1}
: "${LEDGERIQ_DEMO_EMAIL:?set LEDGERIQ_DEMO_EMAIL}"
: "${LEDGERIQ_DEMO_PASSWORD:?set LEDGERIQ_DEMO_PASSWORD}"
EMAIL=$LEDGERIQ_DEMO_EMAIL
PASSWORD=$LEDGERIQ_DEMO_PASSWORD
LOGIN=$(curl -fsS -H 'Content-Type: application/json' -d "{\"email\":\"$EMAIL\",\"password\":\"$PASSWORD\"}" "$BASE/auth/login")
TOKEN=$(printf '%s' "$LOGIN" | python3 -c 'import json,sys; print(json.load(sys.stdin)["access_token"])')
AUTH=(-H "Authorization: Bearer $TOKEN")
status(){ local name=$1; shift; local out=/tmp/phase8-$name.json; local code; code=$(curl -sS "${AUTH[@]}" -o "$out" -w '%{http_code}' "$@"); printf '%-22s %s\n' "$name" "$code"; }
DATASET=$(curl -fsS "${AUTH[@]}" "$BASE/datasets" | python3 -c 'import json,sys; d=json.load(sys.stdin); print(d[0]["dataset_id"] if d else "")')
printf 'login                  200\n'
printf 'dataset_id             %s\n' "${DATASET:-<none>}"
status me "$BASE/auth/me"
status datasets "$BASE/datasets"
status rag_status "$BASE/rag/status"
status security_status "$BASE/security/status"
if [ -n "$DATASET" ]; then
  status analysis_full -X POST "$BASE/analysis/$DATASET/full"
  status classify -X POST "$BASE/analysis/$DATASET/classify"
  status anomalies -X POST "$BASE/analysis/$DATASET/anomalies"
  status analytics "$BASE/analysis/$DATASET/analytics"
  status risk "$BASE/analysis/$DATASET/risk"
  status recommendations "$BASE/analysis/$DATASET/recommendations"
  status risk_explain "$BASE/analysis/$DATASET/risk/explain"
  status classification_explain -X POST -H 'Content-Type: application/json' -d '{"transaction_id":0}' "$BASE/analysis/$DATASET/classification/explain"
  status anomaly_explain -X POST -H 'Content-Type: application/json' -d '{"transaction_id":0}' "$BASE/analysis/$DATASET/anomalies/explain"
  status financial_report "$BASE/reports/$DATASET/financial"
  status audit_report "$BASE/reports/$DATASET/audit"
  status audit_summary "$BASE/audit/$DATASET/summary"
  status audit_findings "$BASE/audit/$DATASET/findings"
fi
status admin_events "$BASE/security/events?limit=5"
printf '\nkey response summaries\n'
for f in analysis_full rag_status security_status financial_report audit_summary admin_events; do if [ -s "/tmp/phase8-$f.json" ]; then printf '%-22s ' "$f"; python3 - "$f" <<'PY'
import json,sys
name=sys.argv[1]
try:
 d=json.load(open('/tmp/phase8-'+name+'.json'))
 if name=='analysis_full': print('transactions=',d.get('total_transactions'),'anomalies=',d.get('anomaly_detection',{}).get('total_anomalies'))
 elif name=='rag_status': print('documents=',d.get('total_documents'),'index=',d.get('index_available'))
 elif name=='security_status': print('role=',d.get('user_role'),'rbac=',d.get('rbac'))
 elif name=='financial_report': print('report_id=',d.get('report_id'))
 elif name=='audit_summary': print('findings=',d.get('total_findings'))
 else: print(type(d).__name__)
except Exception as e: print('unavailable')
PY
fi; done
