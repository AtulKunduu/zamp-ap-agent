import json
import os
import re
import sqlite3
from datetime import datetime

DB_PATH = "data/ap_runs.db"


def normalize_invoice_id(inv_num: str) -> str:
    if not inv_num:
        return ""
    cleaned = re.sub(r"[^A-Za-z0-9]", "", inv_num).upper()
    if cleaned.startswith("INV"):
        cleaned = cleaned[3:]
    return cleaned


def get_conn():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_conn()
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS runs (
            run_id TEXT PRIMARY KEY,
            timestamp TEXT,
            filename TEXT,
            invoice_number TEXT,
            normalized_invoice_number TEXT,
            vendor_name TEXT,
            po_number TEXT,
            total_amount REAL,
            decision TEXT,
            human_status TEXT,
            human_note TEXT,
            runtime_ms INTEGER,
            extracted_json TEXT,
            stages_json TEXT,
            output_artifact_json TEXT,
            dispute_email TEXT,
            is_seeded INTEGER DEFAULT 0
        )
        """
    )
    conn.commit()
    count = conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0]
    conn.close()
    if count == 0:
        seed_historical_runs()


def seed_historical_runs():
    seeded = [
        ("RUN-20261224-01", "2026-12-24 09:12:10", "apex_dec_batch1.pdf", "INV-2026-301", "Apex Cloud Infrastructure Inc.", "PO-2026-881", 6588.00, "AUTO_APPROVED", None, "", 1840),
        ("RUN-20261225-02", "2026-12-25 11:04:33", "northstar_chairs_q4.pdf", "INV-2026-302", "Northstar Office Systems Corp.", "PO-2026-883", 4860.00, "AUTO_APPROVED", None, "", 1620),
        ("RUN-20261226-03", "2026-12-26 14:22:05", "summit_freight_w51.pdf", "INV-2026-303", "Summit Logistics Partners LLC", "PO-2026-882", 7560.00, "AUTO_APPROVED", None, "", 1910),
        ("RUN-20261227-04", "2026-12-27 10:45:19", "summit_surcharge_inv.pdf", "INV-2026-304", "Summit Logistics Partners LLC", "PO-2026-882", 8120.00, "NEEDS_REVIEW", "APPROVED_OVERRIDE", "VP Ops approved seasonal fuel surcharge.", 2150),
        ("RUN-20261228-05", "2026-12-28 16:08:42", "northstar_wire_change.pdf", "INV-2026-305", "Northstar Office Systems Corp.", "PO-2026-883", 4860.00, "BLOCKED", "REJECTED_BY_HUMAN", "Confirmed phishing attempt with vendor controller.", 1490),
        ("RUN-20261229-06", "2026-12-29 09:50:11", "apex_gpu_renewal.pdf", "INV-2026-306", "Apex Cloud Infrastructure Inc.", "PO-2026-881", 6588.00, "AUTO_APPROVED", None, "", 1730),
        ("RUN-20261229-07", "2026-12-29 15:17:28", "summit_partial_drop.pdf", "INV-2026-307", "Summit Logistics Partners LLC", "PO-2026-882", 7940.00, "NEEDS_REVIEW", None, "", 2080),
        ("RUN-20261230-08", "2026-12-30 10:05:54", "northstar_desks_dec.pdf", "INV-2026-308", "Northstar Office Systems Corp.", "PO-2026-883", 4860.00, "AUTO_APPROVED", None, "", 1580),
    ]
    conn = get_conn()
    for r in seeded:
        run_id, ts, fname, inv_no, vendor, po, total, decision, h_status, h_note, rt = r
        summary_stage = [
            {
                "stage_num": 1,
                "name": "Intake & AI Extraction",
                "engine": "Gemini LLM",
                "status": "PASSED",
                "duration_ms": int(rt * 0.7),
                "summary": f"Extracted {inv_no} for {vendor} (${total:,.2f}).",
                "details": {"invoice_number": inv_no, "po_number": po, "total": total},
            },
            {
                "stage_num": 5,
                "name": "Final Decision & Audit Log",
                "engine": "Deterministic Rules",
                "status": "PASSED" if decision == "AUTO_APPROVED" else ("BLOCKED" if decision == "BLOCKED" else "FLAGGED"),
                "duration_ms": int(rt * 0.3),
                "summary": f"Historical run completed with decision: {decision}.",
                "details": {"decision": decision, "human_note": h_note},
            },
        ]
        conn.execute(
            """
            INSERT OR IGNORE INTO runs (
                run_id, timestamp, filename, invoice_number, normalized_invoice_number,
                vendor_name, po_number, total_amount, decision, human_status, human_note,
                runtime_ms, extracted_json, stages_json, output_artifact_json, dispute_email, is_seeded
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
            """,
            (
                run_id, ts, fname, inv_no, normalize_invoice_id(inv_no),
                vendor, po, total, decision, h_status, h_note, rt,
                json.dumps({"invoice_number": inv_no, "vendor_name": vendor, "po_number": po, "total": total}),
                json.dumps(summary_stage),
                json.dumps({"status": decision, "invoice_number": inv_no, "amount_usd": total}),
                "",
            ),
        )
    conn.commit()
    conn.close()


def find_duplicate(invoice_number: str, vendor_name: str):
    norm_id = normalize_invoice_id(invoice_number)
    if not norm_id:
        return None
    conn = get_conn()
    row = conn.execute(
        """
        SELECT run_id, timestamp, invoice_number, decision
        FROM runs
        WHERE normalized_invoice_number = ?
          AND LOWER(vendor_name) = LOWER(?)
        ORDER BY timestamp DESC
        LIMIT 1
        """,
        (norm_id, vendor_name or ""),
    ).fetchone()
    conn.close()
    return dict(row) if row else None


def save_run(record: dict):
    conn = get_conn()
    conn.execute(
        """
        INSERT INTO runs (
            run_id, timestamp, filename, invoice_number, normalized_invoice_number,
            vendor_name, po_number, total_amount, decision, human_status, human_note,
            runtime_ms, extracted_json, stages_json, output_artifact_json, dispute_email, is_seeded
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
        """,
        (
            record["run_id"],
            record["timestamp"],
            record["filename"],
            record["invoice_number"],
            normalize_invoice_id(record["invoice_number"]),
            record["vendor_name"],
            record["po_number"],
            record["total_amount"],
            record["decision"],
            record.get("human_status"),
            record.get("human_note", ""),
            record["runtime_ms"],
            json.dumps(record["extracted"]),
            json.dumps(record["stages"]),
            json.dumps(record["output_artifact"]),
            record.get("dispute_email", ""),
        ),
    )
    conn.commit()
    conn.close()


def get_all_runs():
    init_db()
    conn = get_conn()
    rows = conn.execute("SELECT * FROM runs ORDER BY timestamp DESC").fetchall()
    conn.close()
    results = []
    for row in rows:
        item = dict(row)
        item["extracted"] = json.loads(item["extracted_json"]) if item["extracted_json"] else {}
        item["stages"] = json.loads(item["stages_json"]) if item["stages_json"] else []
        item["output_artifact"] = json.loads(item["output_artifact_json"]) if item["output_artifact_json"] else {}
        results.append(item)
    return results


def update_human_decision(run_id: str, human_status: str, human_note: str):
    conn = get_conn()
    conn.execute(
        "UPDATE runs SET human_status = ?, human_note = ? WHERE run_id = ?",
        (human_status, human_note, run_id),
    )
    conn.commit()
    conn.close()


def reset_live_runs():
    conn = get_conn()
    conn.execute("DELETE FROM runs WHERE is_seeded = 0")
    conn.commit()
    conn.close()
