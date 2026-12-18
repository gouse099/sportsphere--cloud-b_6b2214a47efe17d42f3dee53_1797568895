"""Digital PDF ticket generation (ReportLab) and QR code rendering for SportSphere."""

from __future__ import annotations

import base64
import io
import os
from typing import Any, Dict

import qrcode
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


def build_qr_payload(ticket: Dict[str, Any]) -> str:
    """Build a structured verification payload containing the unpredictable token and ticket code."""
    token = ticket.get("verification_token") or ticket.get("ticket_id", "")
    code = ticket.get("ticket_code", "")
    return f"SPORTSPHERE|token={token}|code={code}"


def generate_qr_png_bytes(payload: str, box_size: int = 8) -> bytes:
    """Render a crisp QR code PNG into memory."""
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=box_size,
        border=2,
    )
    qr.add_data(payload)
    qr.make(fit=True)
    img = qr.make_image(fill_color="#0b1120", back_color="#ffffff")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def generate_qr_data_uri(payload: str) -> str:
    """Return a base64 PNG data URI for embedding QR codes in HTML templates."""
    png_bytes = generate_qr_png_bytes(payload, box_size=7)
    return "data:image/png;base64," + base64.b64encode(png_bytes).decode("ascii")


def generate_ticket_pdf(ticket: Dict[str, Any], output_dir: str) -> str:
    """Generate a professional commercial-grade PDF stadium pass and return its file path."""
    os.makedirs(output_dir, exist_ok=True)
    filename = ticket.get("pdf_filename") or f"{ticket['ticket_code']}.pdf"
    pdf_path = os.path.join(output_dir, filename)

    qr_payload = build_qr_payload(ticket)
    qr_bytes = generate_qr_png_bytes(qr_payload, box_size=8)
    qr_stream = io.BytesIO(qr_bytes)

    doc = SimpleDocTemplate(
        pdf_path,
        pagesize=A4,
        leftMargin=16 * mm,
        rightMargin=16 * mm,
        topMargin=14 * mm,
        bottomMargin=14 * mm,
        title=f"SportSphere E-Ticket - {ticket.get('ticket_code')}",
        author="SportSphere Cloud Ticketing",
    )

    styles = getSampleStyleSheet()
    brand_style = ParagraphStyle(
        "BrandHeader",
        parent=styles["Heading1"],
        fontName="Helvetica-Bold",
        fontSize=20,
        textColor=colors.HexColor("#ffffff"),
        spaceAfter=2,
    )
    sub_style = ParagraphStyle(
        "BrandSub",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=9.5,
        textColor=colors.HexColor("#38bdf8"),
    )
    event_title_style = ParagraphStyle(
        "EventTitle",
        parent=styles["Heading2"],
        fontName="Helvetica-Bold",
        fontSize=16,
        textColor=colors.HexColor("#0f172a"),
        spaceAfter=4,
    )
    meta_style = ParagraphStyle(
        "MetaText",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=10,
        textColor=colors.HexColor("#334155"),
        leading=14,
    )
    code_style = ParagraphStyle(
        "CodeStyle",
        parent=styles["Normal"],
        fontName="Courier-Bold",
        fontSize=12,
        textColor=colors.HexColor("#059669"),
        alignment=1,
    )
    footer_style = ParagraphStyle(
        "FooterStyle",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=8.5,
        textColor=colors.HexColor("#64748b"),
        leading=12,
    )

    # 1. Branded dark header banner
    header_table = Table(
        [
            [
                Paragraph("SPORTSPHERE", brand_style),
                Paragraph("OFFICIAL DIGITAL STADIUM PASS<br/>VERIFIED E-TICKET", sub_style),
            ]
        ],
        colWidths=[110 * mm, 68 * mm],
    )
    header_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#0b1120")),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("ALIGN", (1, 0), (1, 0), "RIGHT"),
                ("LEFTPADDING", (0, 0), (-1, -1), 14),
                ("RIGHTPADDING", (0, 0), (-1, -1), 14),
                ("TOPPADDING", (0, 0), (-1, -1), 14),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 14),
                ("LINEBELOW", (0, 0), (-1, 0), 3, colors.HexColor("#10b981")),
            ]
        )
    )

    seats_str = ", ".join(ticket.get("seats", [])) or f"{ticket.get('quantity', 1)} General Seat(s)"
    pay_status = str(ticket.get("payment_status", "paid")).upper()
    if ticket.get("status") == "cancelled":
        pay_status = "CANCELLED"

    # 2. Event & Attendee Details + QR Code side-by-side
    left_info = [
        Paragraph(f"{ticket.get('sport', 'Sports').upper()} • {ticket.get('tier', 'Standard').upper()} PASS", sub_style),
        Spacer(1, 3),
        Paragraph(str(ticket.get("event_title", "")), event_title_style),
        Paragraph(
            f"<b>Venue:</b> {ticket.get('venue', '')}"
            + (f", {ticket.get('city')}" if ticket.get("city") else ""),
            meta_style,
        ),
        Paragraph(
            f"<b>Schedule:</b> {ticket.get('event_date', '')} at {ticket.get('event_time', '')}",
            meta_style,
        ),
        Spacer(1, 8),
        Paragraph(f"<b>Attendee:</b> {ticket.get('user_name', '')}", meta_style),
        Paragraph(f"<b>Email:</b> {ticket.get('user_email', '')}", meta_style),
        Paragraph(f"<b>Seats:</b> {seats_str} (Qty: {ticket.get('quantity', 1)})", meta_style),
        Paragraph(
            f"<b>Amount Paid:</b> INR {float(ticket.get('total_price', 0)):.2f} &nbsp;|&nbsp; "
            f"<b>Payment Status:</b> {pay_status}",
            meta_style,
        ),
    ]

    qr_image = Image(qr_stream, width=42 * mm, height=42 * mm)
    right_qr = [
        qr_image,
        Spacer(1, 4),
        Paragraph(str(ticket.get("ticket_code", "")), code_style),
        Paragraph("Scan at Stadium Gate", ParagraphStyle("ScanCap", parent=footer_style, alignment=1)),
    ]

    body_table = Table([[left_info, right_qr]], colWidths=[124 * mm, 54 * mm])
    body_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f8fafc")),
                ("BOX", (0, 0), (-1, -1), 1, colors.HexColor("#cbd5e1")),
                ("LINEBEFORE", (1, 0), (1, 0), 1, colors.HexColor("#cbd5e1")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("ALIGN", (1, 0), (1, 0), "CENTER"),
                ("LEFTPADDING", (0, 0), (-1, -1), 12),
                ("RIGHTPADDING", (0, 0), (-1, -1), 12),
                ("TOPPADDING", (0, 0), (-1, -1), 14),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 14),
            ]
        )
    )

    # 3. Verification & Audit Metadata Table
    meta_rows = [
        ["Booking / Ticket ID", str(ticket.get("ticket_id", "")), "Pass Code", str(ticket.get("ticket_code", ""))],
        ["Ticket Category", str(ticket.get("tier", "")), "Payment Method", str(ticket.get("payment_method", "RAZORPAY"))],
        ["Payment Reference", str(ticket.get("payment_ref", "-")), "Issued At (UTC)", str(ticket.get("booked_at", ""))],
        ["Verification Token", str(ticket.get("verification_token", ""))[:24] + "...", "Gate Status", "USED" if ticket.get("checked_in") else "VALID FOR ENTRY"],
    ]
    meta_table = Table(meta_rows, colWidths=[36 * mm, 53 * mm, 36 * mm, 53 * mm])
    meta_table.setStyle(
        TableStyle(
            [
                ("FONTNAME", (0, 0), (-1, -1), "Helvetica"),
                ("FONTSIZE", (0, 0), (-1, -1), 8.5),
                ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
                ("FONTNAME", (2, 0), (2, -1), "Helvetica-Bold"),
                ("TEXTCOLOR", (0, 0), (0, -1), colors.HexColor("#475569")),
                ("TEXTCOLOR", (2, 0), (2, -1), colors.HexColor("#475569")),
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#ffffff")),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#e2e8f0")),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )

    elements = [
        header_table,
        Spacer(1, 10),
        body_table,
        Spacer(1, 10),
        meta_table,
        Spacer(1, 12),
        Paragraph(
            "<b>Entry Rules &amp; Security Notice:</b> Each QR code contains a single-use cryptographic verification token "
            "registered in SportSphere Cloud (Amazon DynamoDB). Once scanned at the stadium gate, this pass is atomically "
            "marked as USED and cannot be re-entered. Arrive 45 minutes prior to kickoff/start time with valid photo ID.",
            footer_style,
        ),
    ]
    doc.build(elements)
    return pdf_path
