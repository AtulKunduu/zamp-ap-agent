import io
import os
from typing import List, Union
from dotenv import load_dotenv
from google import genai
from google.genai import types
from pydantic import BaseModel, Field
from pypdf import PdfReader

load_dotenv()

MODEL_CANDIDATES = [
    "gemini-3.1-flash-lite",
    "gemini-3.5-flash-lite",
    "gemini-3.5-flash",
    "gemini-3.6-flash",
    "gemini-3.7-flash",
    "gemini-3.8-flash",
]


class LineItem(BaseModel):
    description: str = Field(description="Exact line item description from the invoice")
    qty: float = Field(description="Quantity billed")
    unit_price: float = Field(description="Unit price in USD")


class InvoiceData(BaseModel):
    vendor_name: str = Field(description="Legal name of the vendor issuing the invoice")
    tax_id: str = Field(default="", description="Vendor tax ID or EIN if present")
    vendor_email: str = Field(default="", description="Vendor billing email if present")
    invoice_number: str = Field(description="Unique invoice number")
    po_number: str = Field(default="", description="Referenced Purchase Order number")
    invoice_date: str = Field(default="", description="Invoice issue date")
    due_date: str = Field(default="", description="Payment due date")
    items: List[LineItem] = Field(description="List of billed line items")
    subtotal: float = Field(description="Subtotal before tax")
    tax: float = Field(default=0.0, description="Tax amount")
    total: float = Field(description="Total amount due printed on the invoice")
    bank_account: str = Field(default="", description="Remittance bank account number")
    routing_number: str = Field(default="", description="Remittance bank routing number")
    notes: str = Field(default="", description="Any notes or payment instructions on the invoice")


def extract_text_from_pdf(pdf_source: Union[str, bytes]) -> str:
    if isinstance(pdf_source, bytes):
        reader = PdfReader(io.BytesIO(pdf_source))
    else:
        reader = PdfReader(pdf_source)
    pages = [page.extract_text() or "" for page in reader.pages]
    return "\n".join(pages).strip()


def _get_api_key() -> str:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        try:
            import streamlit as st
            api_key = st.secrets.get("GEMINI_API_KEY", "").strip()
        except Exception:
            pass
    if not api_key:
        raise ValueError("GEMINI_API_KEY is missing. Add it to .env or Streamlit secrets.")
    return api_key


def _call_gemini(prompt: str, schema=None):
    api_key = _get_api_key()
    client = genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(timeout=15_000),
    )
    last_error = None

    for model_name in MODEL_CANDIDATES:
        try:
            cfg_kwargs = {"temperature": 0.0}
            if schema is not None:
                cfg_kwargs["response_mime_type"] = "application/json"
                cfg_kwargs["response_schema"] = schema
            response = client.models.generate_content(
                model=model_name,
                contents=prompt,
                config=types.GenerateContentConfig(**cfg_kwargs),
            )
            return response.text, model_name
        except Exception as e:
            last_error = e
            continue

    raise RuntimeError(f"Gemini API call failed across candidate models: {last_error}")


def extract_invoice_data(pdf_text: str) -> tuple[dict, str]:
    prompt = f"""
You are a precision Accounts Payable document parser.
Extract all invoice fields accurately from the raw PDF text below.
Do NOT fix or recalculate any numbers — extract the exact subtotal, tax, and total printed on the invoice so downstream deterministic checks can catch vendor math errors.

RAW INVOICE TEXT:
{pdf_text}
"""
    raw_json, model_used = _call_gemini(prompt, schema=InvoiceData)
    parsed = InvoiceData.model_validate_json(raw_json)
    return parsed.model_dump(), model_used


def draft_dispute_email(invoice: dict, decision: str, issues: list[str], official_vendor_email: str) -> str:
    recipient = official_vendor_email or invoice.get("vendor_email") or "vendor-billing@example.com"
    is_fraud = any("bank account" in i.lower() or "routing" in i.lower() for i in issues)

    prompt = f"""
You are an Accounts Payable Operations Specialist at Acme Global Operations Inc.
Write a concise, professional email (under 150 words) regarding Invoice {invoice.get('invoice_number')} (PO: {invoice.get('po_number')}).

Decision: {decision}
Recipient (Vendor Master official contact): {recipient}
Vendor Name: {invoice.get('vendor_name')}
Issues Found:
{chr(10).join('- ' + x for x in issues)}

Instructions:
- Include a clear Subject line on the first line ("Subject: ...").
- Reference exact dollar/quantity variances clearly.
{"- Because bank details changed unexpectedly, do NOT confirm payment. Request an out-of-band phone verification with their treasury controller to validate the remittance change." if is_fraud else "- Request a corrected credit memo or revised invoice before payment can be released."}
- Keep the tone polite, firm, and audit-ready.
"""
    try:
        text, _ = _call_gemini(prompt, schema=None)
        return text.strip()
    except Exception:
        issue_lines = "\n".join(f"- {x}" for x in issues)
        return (
            f"Subject: Action Required — Invoice {invoice.get('invoice_number')} ({decision})\n\n"
            f"Hello {invoice.get('vendor_name')} Billing Team,\n\n"
            f"We placed Invoice {invoice.get('invoice_number')} (PO {invoice.get('po_number')}) on hold due to:\n"
            f"{issue_lines}\n\n"
            f"Please review and reply with clarification or a revised invoice.\n\n"
            f"Best regards,\nAccounts Payable Operations"
        )
