"""Email ticket delivery service supporting AWS SES (primary), Gmail SMTP (fallback), and local outbox preview."""

from __future__ import annotations

import os
import smtplib
from email import encoders
from email.mime.base import MIMEBase
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Any, Dict, Optional

import boto3
from botocore.exceptions import BotoCoreError, ClientError

from sportsphere.services.storage import BaseRepository, utc_now_iso


def render_ticket_email_html(ticket: Dict[str, Any]) -> str:
    seats_str = ", ".join(ticket.get("seats", [])) or f"{ticket.get('quantity', 1)} General Seat(s)"
    payment_ref = ticket.get("payment_ref", "QR-VERIFIED")
    return f"""
    <div style="font-family:Arial,sans-serif;background:#0b1120;color:#f1f5f9;padding:28px;border-radius:14px;max-width:600px;margin:auto;border:1px solid #1e293b;">
      <div style="border-bottom:1px dashed #334155;padding-bottom:16px;margin-bottom:20px;">
        <span style="background:#10b981;color:#052e16;padding:4px 10px;border-radius:999px;font-size:12px;font-weight:bold;">CONFIRMED E-TICKET</span>
        <h1 style="margin:12px 0 4px;font-size:22px;color:#ffffff;">{ticket.get('event_title')}</h1>
        <p style="margin:0;color:#38bdf8;font-size:14px;">{ticket.get('sport')} • {ticket.get('tier')} Pass</p>
      </div>
      <table style="width:100%;border-collapse:collapse;font-size:14px;color:#cbd5e1;">
        <tr><td style="padding:6px 0;color:#94a3b8;">Attendee</td><td style="padding:6px 0;text-align:right;font-weight:bold;color:#fff;">{ticket.get('user_name')}</td></tr>
        <tr><td style="padding:6px 0;color:#94a3b8;">Date &amp; Time</td><td style="padding:6px 0;text-align:right;">{ticket.get('event_date')} at {ticket.get('event_time')}</td></tr>
        <tr><td style="padding:6px 0;color:#94a3b8;">Venue</td><td style="padding:6px 0;text-align:right;">{ticket.get('venue')}</td></tr>
        <tr><td style="padding:6px 0;color:#94a3b8;">Selected Seats</td><td style="padding:6px 0;text-align:right;font-weight:bold;color:#34d399;">{seats_str}</td></tr>
        <tr><td style="padding:6px 0;color:#94a3b8;">Amount Paid</td><td style="padding:6px 0;text-align:right;font-weight:bold;color:#10b981;">&#8377;{float(ticket.get('total_price', 0)):.2f}</td></tr>
        <tr><td style="padding:6px 0;color:#94a3b8;">Payment Ref</td><td style="padding:6px 0;text-align:right;font-family:monospace;">{payment_ref}</td></tr>
      </table>
      <div style="margin-top:22px;padding:16px;background:#ffffff;color:#0f172a;border-radius:10px;text-align:center;">
        <div style="font-size:11px;text-transform:uppercase;letter-spacing:1px;color:#475569;">Stadium Gate Pass Code</div>
        <div style="font-family:monospace;font-size:22px;font-weight:900;letter-spacing:2px;margin-top:4px;">{ticket.get('ticket_code')}</div>
      </div>
      <p style="margin-top:18px;font-size:12px;color:#64748b;text-align:center;">
        Your official PDF ticket with scannable QR code is attached. Present it at the stadium gate. Powered by SportSphere Cloud.
      </p>
    </div>
    """


class EmailService:
    """Sends HTML + PDF attachment e-tickets via AWS SES or Gmail SMTP, with local outbox fallback."""

    def __init__(
        self,
        repo: BaseRepository,
        gmail_user: Optional[str] = None,
        gmail_app_password: Optional[str] = None,
        sender_name: str = "SportSphere Tickets",
        use_ses: bool = False,
        ses_sender_email: Optional[str] = None,
        ses_region: str = "us-east-1",
    ):
        self.repo = repo
        self.gmail_user = (gmail_user or "").strip() or None
        raw_pw = (gmail_app_password or "").replace(" ", "").strip()
        self.gmail_app_password = raw_pw or None
        self.sender_name = sender_name
        self.use_ses = bool(use_ses and (ses_sender_email or "").strip())
        self.ses_sender_email = (ses_sender_email or "").strip() or None
        self.ses_region = ses_region
        self._ses_client = boto3.client("ses", region_name=ses_region) if self.use_ses else None

    @property
    def is_ses_configured(self) -> bool:
        return bool(self.use_ses and self.ses_sender_email and self._ses_client is not None)

    @property
    def is_smtp_configured(self) -> bool:
        return bool(self.gmail_user and self.gmail_app_password)

    def status_info(self) -> Dict[str, Any]:
        if self.is_ses_configured:
            return {
                "mode": "aws_ses",
                "sender": self.ses_sender_email,
                "region": self.ses_region,
            }
        if self.is_smtp_configured:
            return {
                "mode": "gmail_smtp",
                "sender": self.gmail_user,
            }
        return {
            "mode": "local_outbox_preview",
            "sender": "Not configured (previewing in-app outbox)",
        }

    def _build_mime_message(
        self,
        from_addr: str,
        to_email: str,
        subject: str,
        text_body: str,
        html_body: str,
        pdf_path: Optional[str] = None,
    ) -> MIMEMultipart:
        msg = MIMEMultipart("mixed")
        msg["Subject"] = subject
        msg["From"] = f"{self.sender_name} <{from_addr}>"
        msg["To"] = to_email

        alt = MIMEMultipart("alternative")
        alt.attach(MIMEText(text_body, "plain", "utf-8"))
        alt.attach(MIMEText(html_body, "html", "utf-8"))
        msg.attach(alt)

        if pdf_path and os.path.isfile(pdf_path):
            with open(pdf_path, "rb") as fh:
                part = MIMEBase("application", "pdf")
                part.set_payload(fh.read())
            encoders.encode_base64(part)
            part.add_header(
                "Content-Disposition",
                f'attachment; filename="{os.path.basename(pdf_path)}"',
            )
            msg.attach(part)

        return msg

    def send_ticket_email(
        self,
        ticket: Dict[str, Any],
        recipient_email: Optional[str] = None,
        pdf_path: Optional[str] = None,
    ) -> Dict[str, Any]:
        to_email = (recipient_email or ticket.get("user_email", "")).strip()
        subject = f"Your SportSphere E-Ticket: {ticket['event_title']} ({ticket['ticket_code']})"
        html_body = render_ticket_email_html(ticket)
        seats_str = ", ".join(ticket.get("seats", [])) or f"x{ticket.get('quantity', 1)}"
        text_body = (
            f"SportSphere Confirmed E-Ticket\n"
            f"Event: {ticket['event_title']} ({ticket['sport']})\n"
            f"Date/Time: {ticket['event_date']} {ticket['event_time']}\n"
            f"Venue: {ticket['venue']}\n"
            f"Tier: {ticket['tier']} | Seats: {seats_str}\n"
            f"Total Paid: INR {float(ticket['total_price']):.2f}\n"
            f"Pass Code: {ticket['ticket_code']}\n"
        )

        delivery_status = "simulated_outbox"
        error_msg = None
        ses_message_id = None
        from_email = self.ses_sender_email or self.gmail_user or "tickets@sportsphere.io (simulated)"

        if self.is_ses_configured and to_email:
            try:
                msg = self._build_mime_message(
                    from_addr=self.ses_sender_email,
                    to_email=to_email,
                    subject=subject,
                    text_body=text_body,
                    html_body=html_body,
                    pdf_path=pdf_path,
                )
                resp = self._ses_client.send_raw_email(
                    Source=self.ses_sender_email,
                    Destinations=[to_email],
                    RawMessage={"Data": msg.as_string()},
                )
                ses_message_id = resp.get("MessageId")
                delivery_status = "sent_aws_ses"
                from_email = self.ses_sender_email
            except (BotoCoreError, ClientError, Exception) as exc:
                delivery_status = "ses_error_fallback"
                error_msg = str(exc)

        elif self.is_smtp_configured and to_email:
            try:
                msg = self._build_mime_message(
                    from_addr=self.gmail_user,
                    to_email=to_email,
                    subject=subject,
                    text_body=text_body,
                    html_body=html_body,
                    pdf_path=pdf_path,
                )
                with smtplib.SMTP("smtp.gmail.com", 587, timeout=12) as server:
                    server.ehlo()
                    server.starttls()
                    server.ehlo()
                    if isinstance(getattr(server, "esmtp_features", None), dict) and "auth" in server.esmtp_features:
                        server.esmtp_features["auth"] = "PLAIN"
                    server.login(self.gmail_user, self.gmail_app_password)
                    server.sendmail(self.gmail_user, [to_email], msg.as_string())
                delivery_status = "sent_gmail_smtp"
                from_email = self.gmail_user
            except Exception as exc:
                delivery_status = "smtp_error_fallback"
                error_msg = str(exc)

        record = {
            "ticket_id": ticket["ticket_id"],
            "ticket_code": ticket["ticket_code"],
            "to_email": to_email,
            "from_email": from_email,
            "subject": subject,
            "html_body": html_body,
            "text_body": text_body,
            "pdf_attached": bool(pdf_path and os.path.isfile(pdf_path)),
            "pdf_filename": os.path.basename(pdf_path) if pdf_path else ticket.get("pdf_filename"),
            "delivery_status": delivery_status,
            "ses_message_id": ses_message_id,
            "error": error_msg,
            "sent_at": utc_now_iso(),
        }
        self.repo.save_email_record(record)
        self.repo.log_event(
            category="EMAIL_DELIVERY",
            action="TICKET_EMAILED",
            actor=to_email,
            details={
                "ticket_code": ticket["ticket_code"],
                "delivery_status": delivery_status,
                "pdf_attached": record["pdf_attached"],
                "ses_message_id": ses_message_id,
                "subject": subject,
                "error": error_msg,
            },
        )
        return record
