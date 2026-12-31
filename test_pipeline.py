import db
from pipeline import PolicyConfig, run_invoice_pipeline

db.init_db()
db.reset_live_runs()

test_files = [
    "data/sample_invoices/01_happy_path_apex.pdf",
    "data/sample_invoices/02_edge_variance_summit.pdf",
    "data/sample_invoices/03_edge_fraud_bank_northstar.pdf",
    "data/sample_invoices/04_edge_math_error_apex.pdf",
    "data/sample_invoices/01_happy_path_apex.pdf",  # Run again to prove duplicate detection works!
]

for path in test_files:
    fname = path.split("/")[-1]
    print(f"\n================ {fname} ================")
    for event, payload in run_invoice_pipeline(path, fname, PolicyConfig()):
        if event == "stage":
            print(f"  Stage {payload['stage_num']} [{payload['status']:7}] ({payload['duration_ms']}ms) - {payload['summary']}")
        elif event == "complete":
            print(f"  >>> FINAL DECISION: {payload['decision']} | Run ID: {payload['run_id']}")

# Clean up test runs so the DB stays clean for our UI demo
db.reset_live_runs()
print("\nAll tests finished cleanly!")
