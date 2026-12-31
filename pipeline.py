import json
import time
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Generator, Union

import db
from extractor import draft_dispute_email, extract_invoice_data, extract_text_from_pdf


@dataclass
class PolicyConfig:
    price_tolerance_pct: float = 2.0
    qty_tolerance_pct: float = 0.0
    auto_approve_limit: float = 10000.0
    check_duplicates: bool = True
    block_bank_mismatch: bool = True


def load_erp_data() -> dict:
    with open("data/erp_data.json", "r") as f:
        return json.load(f)


def _match_vendor(invoice: dict, vendors: dict):
    tax_id = (invoice.get("tax_id") or "").strip().lower()
    inv_name = (invoice.get("vendor_name") or "").strip().lower()
    for v in vendors.values():
        if tax_id and v["tax_id"].strip().lower() == tax_id:
            return v
    for v in vendors.values():
        if inv_name and (inv_name in v["name"].lower() or v["name"].lower() in inv_name):
            return v
    return None


def _find_matching_po_item(desc: str, po_items: list[dict]):
    d_lower = desc.strip().lower()
    for item in po_items:
        if item["description"].strip().lower() == d_lower:
            return item
    d_words = set(d_lower.replace("-", " ").split())
    best, best_score = None, 0
    for item in po_items:
        i_words = set(item["description"].strip().lower().replace("-", " ").split())
        score = len(d_words & i_words)
        if score > best_score:
            best, best_score = item, score
    return best if best_score >= 2 else None


def run_invoice_pipeline(
    pdf_source: Union[str, bytes],
    filename: str,
    policy: PolicyConfig = None,
) -> Generator[tuple[str, dict], None, None]:
    if policy is None:
        policy = PolicyConfig()

    db.init_db()
    erp = load_erp_data()
    pipeline_start = time.perf_counter()
    stages = []
    all_issues = []

    # ── STAGE 1: Intake & AI Extraction ─────────────────────────────
    t0 = time.perf_counter()
    raw_text = extract_text_from_pdf(pdf_source)
    extracted, model_used = extract_invoice_data(raw_text)
    s1_ms = int((time.perf_counter() - t0) * 1000)

    stage1 = {
        "stage_num": 1,
        "name": "Intake & AI Document Extraction",
        "engine": f"Gemini LLM ({model_used})",
        "status": "PASSED",
        "duration_ms": s1_ms,
        "summary": (
            f"Parsed {filename} → Invoice {extracted['invoice_number']} from "
            f"{extracted['vendor_name']} totaling ${extracted['total']:,.2f} ({len(extracted['items'])} line items)."
        ),
        "details": extracted,
    }
    stages.append(stage1)
    yield ("stage", stage1)

    # ── STAGE 2: Deterministic Math & Duplicate Check ───────────────
    t0 = time.perf_counter()
    s2_issues = []
    s2_status = "PASSED"

    calc_subtotal = round(sum(i["qty"] * i["unit_price"] for i in extracted["items"]), 2)
    inv_subtotal = round(float(extracted["subtotal"]), 2)
    inv_tax = round(float(extracted["tax"]), 2)
    inv_total = round(float(extracted["total"]), 2)
    expected_total = round(calc_subtotal + inv_tax, 2)

    if abs(calc_subtotal - inv_subtotal) > 0.05:
        s2_issues.append(
            f"Line-item sum (${calc_subtotal:,.2f}) does not match printed subtotal (${inv_subtotal:,.2f})."
        )
        s2_status = "BLOCKED"

    if abs(expected_total - inv_total) > 0.05:
        diff = inv_total - expected_total
        s2_issues.append(
            f"Arithmetic mismatch: Subtotal (${calc_subtotal:,.2f}) + Tax (${inv_tax:,.2f}) = "
            f"${expected_total:,.2f}, but invoice bills ${inv_total:,.2f} (off by ${diff:+,.2f})."
        )
        s2_status = "BLOCKED"

    dup_match = None
    if policy.check_duplicates:
        dup_match = db.find_duplicate(extracted["invoice_number"], extracted["vendor_name"])
        if dup_match:
            s2_issues.append(
                f"Duplicate invoice detected: '{extracted['invoice_number']}' matches prior run "
                f"{dup_match['run_id']} ({dup_match['invoice_number']}, status: {dup_match['decision']})."
            )
            s2_status = "BLOCKED"

    s2_ms = max(1, int((time.perf_counter() - t0) * 1000))
    all_issues.extend(s2_issues)

    stage2 = {
        "stage_num": 2,
        "name": "Document Integrity & Duplicate Check",
        "engine": "Deterministic Python",
        "status": s2_status,
        "duration_ms": s2_ms,
        "summary": (
            "Math verified and no duplicate invoice found."
            if not s2_issues
            else " | ".join(s2_issues)
        ),
        "details": {
            "calculated_subtotal": calc_subtotal,
            "invoice_subtotal": inv_subtotal,
            "invoice_tax": inv_tax,
            "expected_total": expected_total,
            "invoice_total": inv_total,
            "duplicate_match": dup_match,
            "issues": s2_issues,
        },
    }
    stages.append(stage2)
    yield ("stage", stage2)

    # ── STAGE 3: Vendor Master & Bank Fraud Verification ────────────
    t0 = time.perf_counter()
    s3_issues = []
    s3_status = "PASSED"
    vendor = _match_vendor(extracted, erp["vendors"])

    if not vendor:
        s3_issues.append(f"Vendor '{extracted['vendor_name']}' not found in ERP Vendor Master.")
        s3_status = "BLOCKED"
    else:
        if vendor["status"] != "Active":
            s3_issues.append(f"Vendor {vendor['vendor_id']} status is '{vendor['status']}' (not Active).")
            s3_status = "BLOCKED"

        inv_acct = (extracted.get("bank_account") or "").strip()
        erp_acct = vendor["bank_account"].strip()
        if inv_acct and inv_acct != erp_acct:
            s3_issues.append(
                f"FRAUD ALERT — Bank Account Mismatch: Invoice requests remittance to '{inv_acct}', "
                f"but Vendor Master has '{erp_acct}' on file."
            )
            s3_status = "BLOCKED" if policy.block_bank_mismatch else "FLAGGED"

        inv_routing = (extracted.get("routing_number") or "").strip()
        erp_routing = vendor["routing_number"].strip()
        if inv_routing and inv_routing != erp_routing:
            s3_issues.append(
                f"FRAUD ALERT — Routing Number Mismatch: Invoice has '{inv_routing}' vs Vendor Master '{erp_routing}'."
            )
            s3_status = "BLOCKED" if policy.block_bank_mismatch else "FLAGGED"

    s3_ms = max(1, int((time.perf_counter() - t0) * 1000))
    all_issues.extend(s3_issues)

    stage3 = {
        "stage_num": 3,
        "name": "Vendor Master & Bank Fraud Verification",
        "engine": "Deterministic Python",
        "status": s3_status,
        "duration_ms": s3_ms,
        "summary": (
            f"Verified Active vendor {vendor['vendor_id']} ({vendor['name']}) and remittance bank account {vendor['bank_account']}."
            if not s3_issues and vendor
            else " | ".join(s3_issues)
        ),
        "details": {
            "matched_vendor_id": vendor["vendor_id"] if vendor else None,
            "erp_bank_account": vendor["bank_account"] if vendor else None,
            "invoice_bank_account": extracted.get("bank_account"),
            "issues": s3_issues,
        },
    }
    stages.append(stage3)
    yield ("stage", stage3)

    # ── STAGE 4: 3-Way Match (Invoice vs PO vs Goods Receipt) ───────
    t0 = time.perf_counter()
    s4_issues = []
    s4_status = "PASSED"
    line_comparisons = []

    po_number = (extracted.get("po_number") or "").strip()
    po = erp["purchase_orders"].get(po_number)
    gr = erp["goods_receipts"].get(po_number)

    if not po:
        s4_issues.append(f"Purchase Order '{po_number or 'MISSING'}' not found in ERP.")
        s4_status = "FLAGGED"
    else:
        gr_items = gr["items_received"] if gr else {}
        for inv_item in extracted["items"]:
            po_item = _find_matching_po_item(inv_item["description"], po["items"])
            if not po_item:
                s4_issues.append(f"Unordered item '{inv_item['description']}' not listed on {po_number}.")
                s4_status = "FLAGGED"
                line_comparisons.append({
                    "item": inv_item["description"],
                    "po_price": None,
                    "inv_price": inv_item["unit_price"],
                    "price_var_pct": None,
                    "gr_qty": 0,
                    "inv_qty": inv_item["qty"],
                    "match_status": "UNMATCHED_ITEM",
                })
                continue

            po_price = float(po_item["unit_price"])
            inv_price = float(inv_item["unit_price"])
            price_var_pct = round(((inv_price - po_price) / po_price) * 100, 2) if po_price else 0.0

            gr_qty = float(gr_items.get(po_item["description"], 0))
            inv_qty = float(inv_item["qty"])
            qty_var_pct = round(((inv_qty - gr_qty) / gr_qty) * 100, 2) if gr_qty else (100.0 if inv_qty > 0 else 0.0)

            row_flags = []
            if price_var_pct > policy.price_tolerance_pct:
                row_flags.append(f"Price +{price_var_pct:.1f}% > {policy.price_tolerance_pct:.1f}% cap")
                s4_issues.append(
                    f"Price variance on '{po_item['description']}': billed ${inv_price:,.2f} vs PO ${po_price:,.2f} "
                    f"(+{price_var_pct:.1f}%, exceeds {policy.price_tolerance_pct:.1f}% policy tolerance)."
                )
                s4_status = "FLAGGED"

            if qty_var_pct > policy.qty_tolerance_pct:
                row_flags.append(f"Qty {int(inv_qty)} > {int(gr_qty)} received")
                s4_issues.append(
                    f"Quantity over-billing on '{po_item['description']}': billed {int(inv_qty)} units, "
                    f"but Goods Receipt {gr['gr_number']} confirmed only {int(gr_qty)} received."
                )
                s4_status = "FLAGGED"

            line_comparisons.append({
                "item": po_item["description"],
                "po_price": po_price,
                "inv_price": inv_price,
                "price_var_pct": price_var_pct,
                "gr_qty": gr_qty,
                "inv_qty": inv_qty,
                "match_status": "PASSED" if not row_flags else "; ".join(row_flags),
            })

    if extracted["total"] > policy.auto_approve_limit:
        s4_issues.append(
            f"Invoice total (${extracted['total']:,.2f}) exceeds straight-through auto-approval limit (${policy.auto_approve_limit:,.2f})."
        )
        s4_status = "FLAGGED"

    s4_ms = max(1, int((time.perf_counter() - t0) * 1000))
    all_issues.extend(s4_issues)

    stage4 = {
        "stage_num": 4,
        "name": "3-Way Match & Operating Policy Check",
        "engine": "Deterministic Python",
        "status": s4_status,
        "duration_ms": s4_ms,
        "summary": (
            f"All {len(line_comparisons)} line items matched {po_number} & {gr['gr_number']} within policy tolerances."
            if not s4_issues and po and gr
            else " | ".join(s4_issues)
        ),
        "details": {
            "po_number": po_number,
            "gr_number": gr["gr_number"] if gr else None,
            "policy_applied": {
                "price_tolerance_pct": policy.price_tolerance_pct,
                "qty_tolerance_pct": policy.qty_tolerance_pct,
                "auto_approve_limit": policy.auto_approve_limit,
            },
            "line_comparisons": line_comparisons,
            "issues": s4_issues,
        },
    }
    stages.append(stage4)
    yield ("stage", stage4)

    # ── STAGE 5: Decision, Output Artifact & Audit Persistence ──────
    t0 = time.perf_counter()
    statuses = [s["status"] for s in stages]
    if "BLOCKED" in statuses:
        decision = "BLOCKED"
    elif "FLAGGED" in statuses:
        decision = "NEEDS_REVIEW"
    else:
        decision = "AUTO_APPROVED"

    run_id = f"RUN-{datetime.now().strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:4].upper()}"
    dispute_email = ""

    if decision == "AUTO_APPROVED":
        output_artifact = {
            "artifact_type": "ERP_PAYMENT_INSTRUCTION",
            "payment_batch_id": f"PAY-{uuid.uuid4().hex[:8].upper()}",
            "run_id": run_id,
            "approval_mode": "STRAIGHT_THROUGH_AUTOMATED",
            "vendor_id": vendor["vendor_id"],
            "vendor_name": vendor["name"],
            "invoice_number": extracted["invoice_number"],
            "po_number": po_number,
            "gr_number": gr["gr_number"],
            "remittance_account": vendor["bank_account"],
            "routing_number": vendor["routing_number"],
            "currency": "USD",
            "amount_due": extracted["total"],
            "scheduled_payment_date": extracted.get("due_date") or "NET-30",
        }
        s5_summary = f"AUTO-APPROVED: Generated ERP Payment Instruction {output_artifact['payment_batch_id']} for ${extracted['total']:,.2f}."
    else:
        dispute_email = draft_dispute_email(
            extracted,
            decision,
            all_issues,
            vendor["email"] if vendor else "",
        )
        output_artifact = {
            "artifact_type": "AP_EXCEPTION_DOSSIER",
            "run_id": run_id,
            "decision": decision,
            "invoice_number": extracted["invoice_number"],
            "vendor_name": extracted["vendor_name"],
            "amount_at_risk_usd": extracted["total"],
            "exception_count": len(all_issues),
            "exceptions": all_issues,
            "recommended_owner": "Treasury Fraud Desk" if decision == "BLOCKED" and "bank account" in " ".join(all_issues).lower() else "AP Operations Specialist",
        }
        s5_summary = (
            f"{decision}: Halted payment (${extracted['total']:,.2f}), logged {len(all_issues)} exception(s), "
            f"and drafted verification/dispute email."
        )

    s5_ms = max(1, int((time.perf_counter() - t0) * 1000))
    stage5 = {
        "stage_num": 5,
        "name": "Decision, Action & Audit Persistence",
        "engine": "Rules Engine + Gemini Drafting",
        "status": "PASSED" if decision == "AUTO_APPROVED" else ("BLOCKED" if decision == "BLOCKED" else "FLAGGED"),
        "duration_ms": s5_ms,
        "summary": s5_summary,
        "details": output_artifact,
    }
    stages.append(stage5)
    yield ("stage", stage5)

    total_ms = int((time.perf_counter() - pipeline_start) * 1000)
    run_record = {
        "run_id": run_id,
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "filename": filename,
        "invoice_number": extracted["invoice_number"],
        "vendor_name": extracted["vendor_name"],
        "po_number": po_number,
        "total_amount": extracted["total"],
        "decision": decision,
        "human_status": None,
        "human_note": "",
        "runtime_ms": total_ms,
        "extracted": extracted,
        "stages": stages,
        "output_artifact": output_artifact,
        "dispute_email": dispute_email,
    }
    db.save_run(run_record)
    yield ("complete", run_record)
