# Autonomous Accounts Payable — 3-Way Match & Triage Agent

An end-to-end automated Accounts Payable (AP) workflow built for operational reliability: **AI extracts unstructured invoice PDFs and drafts communications, while deterministic Python rules enforce arithmetic, duplicate detection, bank-fraud verification, and 3-way PO/Goods Receipt matching.**

## Pipeline Stages
1. **Intake & AI Extraction (Gemini LLM):** Parses PDF invoices into a strict Pydantic JSON schema.
2. **Document Integrity & Duplicate Check (Deterministic):** Verifies line-item math (`subtotal + tax == total`) and blocks normalized duplicate invoice IDs.
3. **Vendor Master & Fraud Verification (Deterministic):** Validates active vendor status and hard-blocks mismatched remittance bank accounts.
4. **3-Way Match & Operating Policy (Deterministic):** Compares billed price and quantity against ERP Purchase Orders and Warehouse Goods Receipts using configurable sidebar tolerances.
5. **Decision, Action & Audit Trail:** Generates downloadable ERP Payment JSON for clean runs, or halts payment, drafts a vendor dispute email, and enables Human-in-the-Loop override/rejection with SQLite persistence.
