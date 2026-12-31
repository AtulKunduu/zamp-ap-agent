import json
import os
from fpdf import FPDF

os.makedirs("data/sample_invoices", exist_ok=True)

erp_data = {
    "vendors": {
        "VND-101": {
            "vendor_id": "VND-101",
            "name": "Apex Cloud Infrastructure Inc.",
            "tax_id": "US-94-3829104",
            "bank_account": "ACCT-8842-9910",
            "routing_number": "021000021",
            "email": "billing@apexcloud.example.com",
            "status": "Active"
        },
        "VND-102": {
            "vendor_id": "VND-102",
            "name": "Summit Logistics Partners LLC",
            "tax_id": "US-77-1920445",
            "bank_account": "ACCT-5510-3321",
            "routing_number": "121000358",
            "email": "ar@summitlogistics.example.com",
            "status": "Active"
        },
        "VND-103": {
            "vendor_id": "VND-103",
            "name": "Northstar Office Systems Corp.",
            "tax_id": "US-62-4418200",
            "bank_account": "ACCT-7731-4409",
            "routing_number": "026009593",
            "email": "accounts@northstaroffice.example.com",
            "status": "Active"
        }
    },
    "purchase_orders": {
        "PO-2026-881": {
            "po_number": "PO-2026-881",
            "vendor_id": "VND-101",
            "currency": "USD",
            "items": [
                {"description": "GPU Compute Cluster - A100 Nodes", "qty": 10, "unit_price": 450.00},
                {"description": "Managed Vector Storage (TB)", "qty": 20, "unit_price": 80.00}
            ]
        },
        "PO-2026-882": {
            "po_number": "PO-2026-882",
            "vendor_id": "VND-102",
            "currency": "USD",
            "items": [
                {"description": "Freight Pallet Delivery - Zone A", "qty": 50, "unit_price": 120.00},
                {"description": "Cold-Chain Packaging Kit", "qty": 50, "unit_price": 20.00}
            ]
        },
        "PO-2026-883": {
            "po_number": "PO-2026-883",
            "vendor_id": "VND-103",
            "currency": "USD",
            "items": [
                {"description": "Ergonomic Mesh Chairs", "qty": 15, "unit_price": 300.00}
            ]
        }
    },
    "goods_receipts": {
        "PO-2026-881": {
            "gr_number": "GR-2026-881",
            "received_date": "2026-12-18",
            "items_received": {
                "GPU Compute Cluster - A100 Nodes": 10,
                "Managed Vector Storage (TB)": 20
            }
        },
        "PO-2026-882": {
            "gr_number": "GR-2026-882",
            "received_date": "2026-12-20",
            "items_received": {
                "Freight Pallet Delivery - Zone A": 40,
                "Cold-Chain Packaging Kit": 50
            }
        },
        "PO-2026-883": {
            "gr_number": "GR-2026-883",
            "received_date": "2026-12-22",
            "items_received": {
                "Ergonomic Mesh Chairs": 15
            }
        }
    }
}

with open("data/erp_data.json", "w") as f:
    json.dump(erp_data, f, indent=2)

def build_invoice_pdf(filename, inv):
    pdf = FPDF()
    pdf.add_page()
    pdf.set_auto_page_break(auto=True, margin=15)

    pdf.set_font("Helvetica", "B", 18)
    pdf.cell(0, 10, inv["vendor_name"], new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 10)
    pdf.cell(0, 6, f"Tax ID: {inv['tax_id']}  |  Billing Email: {inv['vendor_email']}", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(6)

    pdf.set_font("Helvetica", "B", 14)
    pdf.cell(0, 8, "COMMERCIAL INVOICE", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 10)
    pdf.cell(95, 6, f"Invoice Number: {inv['invoice_number']}")
    pdf.cell(95, 6, f"Invoice Date: {inv['invoice_date']}", new_x="LMARGIN", new_y="NEXT")
    pdf.cell(95, 6, f"Purchase Order: {inv['po_number']}")
    pdf.cell(95, 6, f"Due Date: {inv['due_date']}", new_x="LMARGIN", new_y="NEXT")
    pdf.cell(0, 6, "Bill To: Acme Global Operations Inc., Accounts Payable", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(6)

    pdf.set_font("Helvetica", "B", 10)
    pdf.set_fill_color(235, 240, 245)
    pdf.cell(90, 8, "Description", border=1, fill=True)
    pdf.cell(25, 8, "Qty", border=1, align="R", fill=True)
    pdf.cell(35, 8, "Unit Price", border=1, align="R", fill=True)
    pdf.cell(40, 8, "Line Total", border=1, align="R", fill=True, new_x="LMARGIN", new_y="NEXT")

    pdf.set_font("Helvetica", "", 10)
    for item in inv["items"]:
        line_total = item["qty"] * item["unit_price"]
        pdf.cell(90, 8, item["description"], border=1)
        pdf.cell(25, 8, str(item["qty"]), border=1, align="R")
        pdf.cell(35, 8, f"${item['unit_price']:,.2f}", border=1, align="R")
        pdf.cell(40, 8, f"${line_total:,.2f}", border=1, align="R", new_x="LMARGIN", new_y="NEXT")

    pdf.ln(4)
    pdf.set_font("Helvetica", "", 10)
    pdf.cell(150, 7, "Subtotal:", align="R")
    pdf.cell(40, 7, f"${inv['subtotal']:,.2f}", align="R", new_x="LMARGIN", new_y="NEXT")
    pdf.cell(150, 7, "Sales Tax (8%):", align="R")
    pdf.cell(40, 7, f"${inv['tax']:,.2f}", align="R", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "B", 11)
    pdf.cell(150, 8, "TOTAL AMOUNT DUE (USD):", align="R")
    pdf.cell(40, 8, f"${inv['total']:,.2f}", align="R", new_x="LMARGIN", new_y="NEXT")

    pdf.ln(8)
    pdf.set_font("Helvetica", "B", 10)
    pdf.cell(0, 6, "Wire / ACH Remittance Instructions:", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 10)
    pdf.cell(0, 6, f"Bank Account Number: {inv['bank_account']}", new_x="LMARGIN", new_y="NEXT")
    pdf.cell(0, 6, f"Routing Number: {inv['routing_number']}", new_x="LMARGIN", new_y="NEXT")
    if inv.get("notes"):
        pdf.ln(3)
        pdf.set_font("Helvetica", "I", 9)
        pdf.cell(0, 6, f"Notes: {inv['notes']}", new_x="LMARGIN", new_y="NEXT")

    pdf.output(f"data/sample_invoices/{filename}")

samples = [
    (
        "01_happy_path_apex.pdf",
        {
            "vendor_name": "Apex Cloud Infrastructure Inc.",
            "tax_id": "US-94-3829104",
            "vendor_email": "billing@apexcloud.example.com",
            "invoice_number": "INV-2026-401",
            "po_number": "PO-2026-881",
            "invoice_date": "2026-12-20",
            "due_date": "2027-01-19",
            "items": [
                {"description": "GPU Compute Cluster - A100 Nodes", "qty": 10, "unit_price": 450.00},
                {"description": "Managed Vector Storage (TB)", "qty": 20, "unit_price": 80.00}
            ],
            "subtotal": 6100.00,
            "tax": 488.00,
            "total": 6588.00,
            "bank_account": "ACCT-8842-9910",
            "routing_number": "021000021",
            "notes": "Standard Net-30 terms."
        }
    ),
    (
        "02_edge_variance_summit.pdf",
        {
            "vendor_name": "Summit Logistics Partners LLC",
            "tax_id": "US-77-1920445",
            "vendor_email": "ar@summitlogistics.example.com",
            "invoice_number": "INV-2026-402",
            "po_number": "PO-2026-882",
            "invoice_date": "2026-12-22",
            "due_date": "2027-01-21",
            "items": [
                {"description": "Freight Pallet Delivery - Zone A", "qty": 50, "unit_price": 135.00},
                {"description": "Cold-Chain Packaging Kit", "qty": 50, "unit_price": 20.00}
            ],
            "subtotal": 7750.00,
            "tax": 620.00,
            "total": 8370.00,
            "bank_account": "ACCT-5510-3321",
            "routing_number": "121000358",
            "notes": "Includes peak-season fuel surcharge on Zone A pallets."
        }
    ),
    (
        "03_edge_fraud_bank_northstar.pdf",
        {
            "vendor_name": "Northstar Office Systems Corp.",
            "tax_id": "US-62-4418200",
            "vendor_email": "accounts@northstaroffice.example.com",
            "invoice_number": "INV-2026-403",
            "po_number": "PO-2026-883",
            "invoice_date": "2026-12-24",
            "due_date": "2027-01-23",
            "items": [
                {"description": "Ergonomic Mesh Chairs", "qty": 15, "unit_price": 300.00}
            ],
            "subtotal": 4500.00,
            "tax": 360.00,
            "total": 4860.00,
            "bank_account": "ACCT-9999-0014",
            "routing_number": "026009593",
            "notes": "URGENT: Please remit to our updated treasury account above."
        }
    ),
    (
        "04_edge_math_error_apex.pdf",
        {
            "vendor_name": "Apex Cloud Infrastructure Inc.",
            "tax_id": "US-94-3829104",
            "vendor_email": "billing@apexcloud.example.com",
            "invoice_number": "INV-2026-404",
            "po_number": "PO-2026-881",
            "invoice_date": "2026-12-26",
            "due_date": "2027-01-25",
            "items": [
                {"description": "GPU Compute Cluster - A100 Nodes", "qty": 10, "unit_price": 450.00},
                {"description": "Managed Vector Storage (TB)", "qty": 20, "unit_price": 80.00}
            ],
            "subtotal": 6100.00,
            "tax": 488.00,
            "total": 7188.00,
            "bank_account": "ACCT-8842-9910",
            "routing_number": "021000021",
            "notes": "Revised billing statement."
        }
    )
]

for fname, data in samples:
    build_invoice_pdf(fname, data)

print("Done! Created data/erp_data.json and 4 PDF invoices in data/sample_invoices/")
