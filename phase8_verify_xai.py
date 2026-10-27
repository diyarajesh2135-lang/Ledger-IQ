import json
import os
import subprocess

base = os.getenv("LEDGERIQ_API_BASE", "http://127.0.0.1:8000/api/v1")
login = subprocess.check_output([
    "curl", "-fsS", "-H", "Content-Type: application/json",
    "-d", json.dumps({"email": os.environ["LEDGERIQ_DEMO_EMAIL"], "password": os.environ["LEDGERIQ_DEMO_PASSWORD"]}),
    base + "/auth/login",
])
token = json.loads(login)["access_token"]
headers = ["-H", f"Authorization: Bearer {token}"]
datasets = json.loads(subprocess.check_output(["curl", "-fsS", *headers, base + "/datasets"]))
dataset_id = datasets[0]["dataset_id"]
classification = json.loads(subprocess.check_output(["curl", "-fsS", *headers, "-X", "POST", base + f"/analysis/{dataset_id}/classify"]))
transaction_id = classification["transactions"][0]["row_id"]
print("dataset_available", bool(dataset_id), "transaction_available", bool(transaction_id))
for name, path in [("classification", "classification/explain"), ("anomaly", "anomalies/explain")]:
    output = subprocess.run(["curl", "-sS", *headers, "-H", "Content-Type: application/json", "-X", "POST", "-d", json.dumps({"transaction_id": transaction_id}), base + f"/analysis/{dataset_id}/{path}"], capture_output=True, text=True)
    print(name, output.stdout[:220].replace("\n", " "))
