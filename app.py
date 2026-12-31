import json
import os
import time
import pandas as pd
import streamlit as st

import db
from pipeline import PolicyConfig, load_erp_data, run_invoice_pipeline

st.set_page_config(
    page_title="Zamp AP Triage Agent — 3-Way Match Automation",
    page_icon="🧾",
    layout="wide",
    initial_sidebar_state="expanded",
)

# Subtle styling compatible with both light and dark themes
st.markdown(
    """
    <style>
    .status-badge {
        display: inline-block;
        padding: 3px 10px;
        border-radius: 999px;
        font-size: 0.78rem;
        font-weight: 700;
        letter-spacing: 0.03em;
    }
    .badge-pass { background: rgba(16, 185, 129, 0.16); color: #10b981; border: 1px solid rgba(16, 185, 129, 0.35); }
    .badge-flag { background: rgba(245, 158, 11, 0.16); color: #f59e0b; border: 1px solid rgba(245, 158, 11, 0.35); }
    .badge-block { background: rgba(239, 68, 68, 0.16); color: #ef4444; border: 1px solid rgba(239, 68, 68, 0.35); }
    .stage-card {
        border: 1px solid rgba(128, 128, 128, 0.25);
        border-radius: 10px;
        padding: 12px 16px;
        margin-bottom: 10px;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

db.init_db()
erp_data = load_erp_data()

SAMPLE_INVOICES = {
    "Happy Path — Apex Cloud ($6,588)": {
        "path": "data/sample_invoices/01_happy_path_apex.pdf",
        "desc": "Clean invoice matching PO-2026-881 & GR-2026-881 → Auto-Approves & generates ERP Payment JSON.",
    },
    "Edge Case 1 — Price & Qty Variance ($8,370)": {
        "path": "data/sample_invoices/02_edge_variance_summit.pdf",
        "desc": "Billed $135 vs $120 PO (+12.5%) & 50 units vs 40 received → Escalates to Human Review + Dispute Email.",
    },
    "Edge Case 2 — Bank Fraud Mismatch ($4,860)": {
        "path": "data/sample_invoices/03_edge_fraud_bank_northstar.pdf",
        "desc": "Remittance account changed from Vendor Master → Hard Blocked with Treasury Fraud Alert.",
    },
    "Edge Case 3 — Broken Invoice Math ($7,188)": {
        "path": "data/sample_invoices/04_edge_math_error_apex.pdf",
        "desc": "Printed total is $600 higher than Subtotal + Tax → Deterministic check catches arithmetic error.",
    },
}


def status_badge(status: str) -> str:
    s = (status or "").upper()
    if s in ("PASSED", "AUTO_APPROVED", "APPROVED_OVERRIDE"):
        return f'<span class="status-badge badge-pass">{s}</span>'
    if s in ("FLAGGED", "NEEDS_REVIEW"):
        return f'<span class="status-badge badge-flag">{s}</span>'
    return f'<span class="status-badge badge-block">{s}</span>'


def render_stage_card(stage: dict):
    st.markdown(
        f"""
        <div class="stage-card">
            <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:6px;">
                <div>
                    <strong>Stage {stage['stage_num']}: {stage['name']}</strong>
                    <span style="opacity:0.65; font-size:0.85rem; margin-left:8px;">({stage['engine']})</span>
                </div>
                <div>
                    <span style="opacity:0.65; font-size:0.82rem; margin-right:10px;">{stage['duration_ms']} ms</span>
                    {status_badge(stage['status'])}
                </div>
            </div>
            <div style="font-size:0.93rem;">{stage['summary']}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    details = stage.get("details") or {}
    if stage["stage_num"] == 4 and details.get("line_comparisons"):
        with st.expander("Inspect Stage 4 — Line-by-Line 3-Way Match Table", expanded=(stage["status"] != "PASSED")):
            df_cmp = pd.DataFrame(details["line_comparisons"])
            df_cmp = df_cmp.rename(
                columns={
                    "item": "Line Item",
                    "po_price": "PO Price ($)",
                    "inv_price": "Invoice Price ($)",
                    "price_var_pct": "Price Var (%)",
                    "gr_qty": "Received Qty (GR)",
                    "inv_qty": "Billed Qty",
                    "match_status": "Rule Check",
                }
            )
            st.dataframe(df_cmp, hide_index=True)
    else:
        with st.expander(f"Inspect Stage {stage['stage_num']} Evidence (JSON)", expanded=False):
            st.json(details)


def render_final_outputs(run_record: dict, key_prefix: str = "live"):
    decision = run_record["decision"]
    st.divider()
    st.subheader("Final Decision & Generated Output")

    if decision == "AUTO_APPROVED":
        st.success(
            f"**AUTO-APPROVED** — Run `{run_record['run_id']}` passed all 5 verification stages in "
            f"**{run_record['runtime_ms']} ms**. ERP Payment Instruction is ready for settlement."
        )
    elif decision == "NEEDS_REVIEW":
        st.warning(
            f"**ESCALATED TO HUMAN REVIEW** — Run `{run_record['run_id']}` triggered policy variance flags "
            f"on **${run_record['total_amount']:,.2f}**. Payment is paused pending AP approval."
        )
    else:
        st.error(
            f"**HARD BLOCKED** — Run `{run_record['run_id']}` halted **${run_record['total_amount']:,.2f}** "
            f"due to a critical integrity, duplicate, or fraud control failure."
        )

    col_left, col_right = st.columns([1, 1], gap="large")

    with col_left:
        artifact_label = (
            "ERP Payment Instruction (JSON)"
            if decision == "AUTO_APPROVED"
            else "AP Exception Audit Dossier (JSON)"
        )
        st.markdown(f"**{artifact_label}**")
        artifact_str = json.dumps(run_record["output_artifact"], indent=2)
        st.code(artifact_str, language="json")
        st.download_button(
            label=f"Download {artifact_label}",
            data=artifact_str,
            file_name=f"{run_record['run_id']}_{decision.lower()}.json",
            mime="application/json",
            key=f"{key_prefix}_dl_{run_record['run_id']}",
        )

    with col_right:
        if run_record.get("dispute_email"):
            st.markdown("**Auto-Drafted Vendor Communication (Ready to Send)**")
            st.text_area(
                "Vendor Email Draft",
                value=run_record["dispute_email"],
                height=230,
                label_visibility="collapsed",
                key=f"{key_prefix}_email_{run_record['run_id']}",
            )
        else:
            st.markdown("**Straight-Through Processing Summary**")
            st.info(
                "No vendor follow-up required. All invoice fields, vendor bank details, PO unit prices, "
                "and warehouse goods receipts matched within active Operating Policy thresholds."
            )

        # Human-in-the-Loop resolution for non-auto-approved runs
        if decision != "AUTO_APPROVED":
            st.markdown("**Human-in-the-Loop Resolution**")
            current_h = run_record.get("human_status")
            if current_h:
                st.markdown(
                    f"Current Reviewer Action: {status_badge(current_h)} — _{run_record.get('human_note') or 'No note'}_",
                    unsafe_allow_html=True,
                )
            with st.form(key=f"{key_prefix}_hitl_{run_record['run_id']}"):
                note = st.text_input(
                    "Audit override / rejection note",
                    value=run_record.get("human_note") or "",
                    placeholder="e.g., Confirmed surcharge with procurement manager / Confirmed phishing with vendor",
                )
                b1, b2 = st.columns(2)
                approve_clicked = b1.form_submit_button("Approve with Override")
                reject_clicked = b2.form_submit_button("Confirm Hold / Reject")

                if approve_clicked:
                    db.update_human_decision(
                        run_record["run_id"],
                        "APPROVED_OVERRIDE",
                        note or "Approved by AP Reviewer override.",
                    )
                    run_record["human_status"] = "APPROVED_OVERRIDE"
                    run_record["human_note"] = note or "Approved by AP Reviewer override."
                    st.success("Logged APPROVED_OVERRIDE to SQLite audit trail.")
                    st.rerun()
                elif reject_clicked:
                    db.update_human_decision(
                        run_record["run_id"],
                        "REJECTED_BY_HUMAN",
                        note or "Rejected and dispute sent to vendor.",
                    )
                    run_record["human_status"] = "REJECTED_BY_HUMAN"
                    run_record["human_note"] = note or "Rejected and dispute sent to vendor."
                    st.error("Logged REJECTED_BY_HUMAN to SQLite audit trail.")
                    st.rerun()


# ── SIDEBAR: Agent Operating Policy (AOP) ────────────────────────────────────
with st.sidebar:
    st.title("Agent Operating Policy")
    st.caption("Adjust deterministic rules without changing code — re-run any invoice to test policy impact.")

    price_tol = st.slider("Max Price Variance Tolerance (%)", 0.0, 20.0, 2.0, 0.5)
    qty_tol = st.slider("Max Quantity Variance Tolerance (%)", 0.0, 25.0, 0.0, 1.0)
    auto_limit = st.number_input("Straight-Through Auto-Approve Cap ($)", min_value=1000.0, max_value=50000.0, value=10000.0, step=1000.0)
    check_dups = st.toggle("Enforce Duplicate Invoice Block", value=True)
    block_bank = st.toggle("Hard-Block Bank Account Mismatch", value=True)

    policy = PolicyConfig(
        price_tolerance_pct=price_tol,
        qty_tolerance_pct=qty_tol,
        auto_approve_limit=auto_limit,
        check_duplicates=check_dups,
        block_bank_mismatch=block_bank,
    )

    st.divider()
    st.markdown("**Architecture Principle**")
    st.caption("AI reads unstructured PDFs & drafts comms. Deterministic Python rules perform all arithmetic, fraud checks, and 3-way matching.")

    st.divider()
    if st.button("Reset Live Demo Runs"):
        db.reset_live_runs()
        st.session_state.pop("last_run", None)
        st.toast("Cleared live runs — seeded history restored.")
        st.rerun()


# ── MAIN HEADER ──────────────────────────────────────────────────────────────
st.title("Autonomous Accounts Payable — 3-Way Match Agent")
st.caption(
    "Ingests real PDF invoices → Extracts structured JSON via Gemini → Validates math, duplicates, "
    "vendor bank details & PO/Goods Receipt match → Emits ERP payment instructions or auditable escalations."
)

tab_run, tab_dash, tab_erp = st.tabs([
    "1. Live Pipeline Runner",
    "2. Past Runs & Audit Dashboard",
    "3. ERP Reference Data (Ground Truth)",
])


# ── TAB 1: LIVE PIPELINE RUNNER ──────────────────────────────────────────────
with tab_run:
    c_in1, c_in2 = st.columns([1.2, 1], gap="large")

    with c_in1:
        st.subheader("Option A: One-Click Realistic Sample Invoices")
        selected_label = st.radio(
            "Select a sample PDF invoice to process:",
            list(SAMPLE_INVOICES.keys()),
            label_visibility="collapsed",
        )
        sample_info = SAMPLE_INVOICES[selected_label]
        st.caption(sample_info["desc"])

        btn_col1, btn_col2 = st.columns([1, 1])
        run_sample_btn = btn_col1.button("Run Selected Sample Invoice", type="primary")
        with open(sample_info["path"], "rb") as f_pdf:
            btn_col2.download_button(
                "Download This PDF",
                data=f_pdf.read(),
                file_name=os.path.basename(sample_info["path"]),
                mime="application/pdf",
            )

    with c_in2:
        st.subheader("Option B: Upload Your Own Invoice PDF")
        uploaded_file = st.file_uploader(
            "Drop any PDF invoice here (tip: download a sample on the left or upload a modified invoice)",
            type=["pdf"],
        )
        run_upload_btn = st.button(
            "Run Uploaded PDF",
            type="primary",
            disabled=(uploaded_file is None),
        )

    trigger_source = None
    trigger_filename = None
    if run_sample_btn:
        trigger_source = sample_info["path"]
        trigger_filename = os.path.basename(sample_info["path"])
    elif run_upload_btn and uploaded_file is not None:
        trigger_source = uploaded_file.getvalue()
        trigger_filename = uploaded_file.name

    if trigger_source is not None:
        st.divider()
        st.subheader(f"Live Execution Trace — `{trigger_filename}`")
        stage_placeholder = st.container()

        with st.status(f"Processing {trigger_filename} across 5 stages...", expanded=True) as status_box:
            final_record = None
            try:
                for event_type, payload in run_invoice_pipeline(trigger_source, trigger_filename, policy):
                    if event_type == "stage":
                        status_box.write(
                            f"**Stage {payload['stage_num']} — {payload['name']}**: "
                            f"`{payload['status']}` ({payload['duration_ms']} ms)"
                        )
                        with stage_placeholder:
                            render_stage_card(payload)
                        # Brief visual beat on 1ms deterministic stages so live progress is easy to follow
                        if payload["duration_ms"] < 50:
                            time.sleep(0.25)
                    elif event_type == "complete":
                        final_record = payload

                if final_record:
                    st.session_state["last_run"] = final_record
                    dec = final_record["decision"]
                    status_box.update(
                        label=f"Completed in {final_record['runtime_ms']} ms — Final Decision: {dec}",
                        state="complete" if dec == "AUTO_APPROVED" else "error",
                        expanded=False,
                    )
            except Exception as exc:
                status_box.update(label="Pipeline execution failed", state="error")
                st.error(f"Error processing invoice: {exc}")

        if st.session_state.get("last_run"):
            render_final_outputs(st.session_state["last_run"], key_prefix="live")

    elif st.session_state.get("last_run"):
        prev = st.session_state["last_run"]
        st.divider()
        st.subheader(f"Most Recent Run — `{prev['filename']}` ({prev['run_id']})")
        for stage in prev["stages"]:
            render_stage_card(stage)
        render_final_outputs(prev, key_prefix="cached")


# ── TAB 2: PAST RUNS DASHBOARD ───────────────────────────────────────────────
with tab_dash:
    runs = db.get_all_runs()
    total_runs = len(runs)
    auto_runs = sum(1 for r in runs if r["decision"] == "AUTO_APPROVED")
    review_runs = sum(1 for r in runs if r["decision"] == "NEEDS_REVIEW")
    blocked_runs = sum(1 for r in runs if r["decision"] == "BLOCKED")
    protected_value = sum(r["total_amount"] for r in runs if r["decision"] != "AUTO_APPROVED")
    avg_ms = int(sum(r["runtime_ms"] for r in runs) / total_runs) if total_runs else 0
    stp_pct = (auto_runs / total_runs * 100) if total_runs else 0.0

    m1, m2, m3, m4, m5 = st.columns(5)
    m1.metric("Total Runs Logged", total_runs)
    m2.metric("Straight-Through Rate", f"{stp_pct:.1f}%", f"{auto_runs} auto-approved")
    m3.metric("Escalated / Blocked", review_runs + blocked_runs, f"{blocked_runs} blocked")
    m4.metric("At-Risk Value Held", f"${protected_value:,.0f}")
    m5.metric("Avg Pipeline Speed", f"{avg_ms:,} ms")

    st.divider()

    f1, f2 = st.columns([1, 2])
    decision_filter = f1.selectbox(
        "Filter by Decision",
        ["All", "AUTO_APPROVED", "NEEDS_REVIEW", "BLOCKED"],
    )
    search_q = f2.text_input("Search by Invoice #, Vendor, or Run ID", placeholder="e.g., INV-2026-401 or Summit")

    filtered = []
    for r in runs:
        if decision_filter != "All" and r["decision"] != decision_filter:
            continue
        if search_q:
            blob = f"{r['run_id']} {r['invoice_number']} {r['vendor_name']} {r['po_number']}".lower()
            if search_q.lower() not in blob:
                continue
        filtered.append(r)

    if filtered:
        table_rows = [
            {
                "Run ID": r["run_id"],
                "Timestamp": r["timestamp"],
                "Invoice #": r["invoice_number"],
                "Vendor": r["vendor_name"],
                "PO #": r["po_number"],
                "Amount ($)": round(r["total_amount"], 2),
                "Agent Decision": r["decision"],
                "Human Override": r["human_status"] or "—",
                "Runtime (ms)": r["runtime_ms"],
                "Source": "Seeded" if r["is_seeded"] else "Live Run",
            }
            for r in filtered
        ]
        st.dataframe(pd.DataFrame(table_rows), hide_index=True)

        st.divider()
        st.subheader("Audit Trace Inspector")
        run_options = {
            f"{r['run_id']}  |  {r['invoice_number']}  |  {r['vendor_name']}  |  {r['decision']}": r
            for r in filtered
        }
        chosen_key = st.selectbox("Select any run to inspect its full stage-by-stage audit log:", list(run_options.keys()))
        chosen_run = run_options[chosen_key]

        for stage in chosen_run["stages"]:
            render_stage_card(stage)
        render_final_outputs(chosen_run, key_prefix="dash")
    else:
        st.info("No runs match the current filter.")


# ── TAB 3: ERP REFERENCE DATA ────────────────────────────────────────────────
with tab_erp:
    st.subheader("Approved Vendor Master")
    st.dataframe(pd.DataFrame(list(erp_data["vendors"].values())), hide_index=True)

    c_po, c_gr = st.columns(2, gap="large")
    with c_po:
        st.subheader("Open Purchase Orders (PO)")
        po_rows = []
        for po_num, po in erp_data["purchase_orders"].items():
            for item in po["items"]:
                po_rows.append({
                    "PO #": po_num,
                    "Vendor ID": po["vendor_id"],
                    "Item Description": item["description"],
                    "Ordered Qty": item["qty"],
                    "Approved Unit Price ($)": item["unit_price"],
                })
        st.dataframe(pd.DataFrame(po_rows), hide_index=True)

    with c_gr:
        st.subheader("Warehouse Goods Receipts (GR)")
        gr_rows = []
        for po_num, gr in erp_data["goods_receipts"].items():
            for desc, qty in gr["items_received"].items():
                gr_rows.append({
                    "GR #": gr["gr_number"],
                    "PO #": po_num,
                    "Received Date": gr["received_date"],
                    "Item Description": desc,
                    "Confirmed Qty Received": qty,
                })
        st.dataframe(pd.DataFrame(gr_rows), hide_index=True)
