"""Unified storage abstraction supporting Amazon DynamoDB and local JSON persistence."""

from __future__ import annotations

import copy
import json
import os
import secrets
import threading
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional

import boto3
from botocore.exceptions import ClientError


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def today_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def generate_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(6)}"


def generate_ticket_code() -> str:
    return f"SS-{secrets.token_hex(2).upper()}-{secrets.token_hex(2).upper()}-{secrets.token_hex(2).upper()}"


def generate_verification_token() -> str:
    """Generate a cryptographically random, unpredictable QR ticket verification token."""
    return secrets.token_urlsafe(24)


def _to_dynamo(value: Any) -> Any:
    if isinstance(value, float):
        return Decimal(str(value))
    if isinstance(value, dict):
        return {k: _to_dynamo(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_to_dynamo(v) for v in value]
    return value


def _from_dynamo(value: Any) -> Any:
    if isinstance(value, Decimal):
        return int(value) if value % 1 == 0 else float(value)
    if isinstance(value, dict):
        return {k: _from_dynamo(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_from_dynamo(v) for v in value]
    return value


class BookingError(Exception):
    """Raised when a ticket booking, cancellation, or check-in cannot be completed."""


class BaseRepository:
    backend_name: str = "base"

    def backend_info(self) -> Dict[str, Any]:
        raise NotImplementedError

    # Users
    def create_user(self, user: Dict[str, Any]) -> Dict[str, Any]:
        raise NotImplementedError

    def get_user_by_id(self, user_id: str) -> Optional[Dict[str, Any]]:
        raise NotImplementedError

    def get_user_by_email(self, email: str) -> Optional[Dict[str, Any]]:
        raise NotImplementedError

    def list_users(self) -> List[Dict[str, Any]]:
        raise NotImplementedError

    def update_user(self, user_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        raise NotImplementedError

    # Events
    def create_event(self, event: Dict[str, Any]) -> Dict[str, Any]:
        raise NotImplementedError

    def get_event(self, event_id: str) -> Optional[Dict[str, Any]]:
        raise NotImplementedError

    def list_events(self, include_all: bool = False) -> List[Dict[str, Any]]:
        raise NotImplementedError

    def update_event(self, event_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        raise NotImplementedError

    def delete_event(self, event_id: str) -> bool:
        raise NotImplementedError

    # Tickets
    def book_tickets(
        self,
        user_id: str,
        user_name: str,
        user_email: str,
        event_id: str,
        tier_name: str,
        quantity: int,
        seats: Optional[List[str]] = None,
        payment_method: str = "QR_UPI",
        payment_ref: Optional[str] = None,
        payment_id: Optional[str] = None,
        razorpay_order_id: Optional[str] = None,
        razorpay_payment_id: Optional[str] = None,
        payment_status: str = "paid",
    ) -> Dict[str, Any]:
        raise NotImplementedError

    def get_ticket(self, ticket_id: str) -> Optional[Dict[str, Any]]:
        raise NotImplementedError

    def get_ticket_by_code(self, ticket_code: str) -> Optional[Dict[str, Any]]:
        raise NotImplementedError

    def get_ticket_by_token(self, verification_token: str) -> Optional[Dict[str, Any]]:
        raise NotImplementedError

    def get_ticket_by_code_or_token(self, identifier: str) -> Optional[Dict[str, Any]]:
        raise NotImplementedError

    def update_ticket(self, ticket_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        raise NotImplementedError

    def list_tickets_by_user(self, user_id: str) -> List[Dict[str, Any]]:
        raise NotImplementedError

    def list_tickets_by_event(self, event_id: str) -> List[Dict[str, Any]]:
        raise NotImplementedError

    def list_all_tickets(self) -> List[Dict[str, Any]]:
        raise NotImplementedError

    def cancel_ticket(self, ticket_id: str, actor_user_id: str, is_admin: bool = False) -> Dict[str, Any]:
        raise NotImplementedError

    def checkin_ticket(self, ticket_code: str, actor_user_id: str, is_admin: bool = False) -> Dict[str, Any]:
        raise NotImplementedError

    # Payments
    def create_payment(self, payment: Dict[str, Any]) -> Dict[str, Any]:
        raise NotImplementedError

    def get_payment(self, payment_id: str) -> Optional[Dict[str, Any]]:
        raise NotImplementedError

    def get_payment_by_order_id(self, order_id: str) -> Optional[Dict[str, Any]]:
        raise NotImplementedError

    def get_payment_by_razorpay_payment_id(self, razorpay_payment_id: str) -> Optional[Dict[str, Any]]:
        raise NotImplementedError

    def update_payment(self, payment_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        raise NotImplementedError

    def list_payments_by_user(self, user_id: str) -> List[Dict[str, Any]]:
        raise NotImplementedError

    def list_all_payments(self) -> List[Dict[str, Any]]:
        raise NotImplementedError

    # Notifications
    def create_notification(self, notification: Dict[str, Any]) -> Dict[str, Any]:
        raise NotImplementedError

    def list_notifications_for_user(self, user_id: str, limit: int = 50) -> List[Dict[str, Any]]:
        raise NotImplementedError

    def mark_notification_read(self, notification_id: str, user_id: str) -> bool:
        raise NotImplementedError

    def mark_all_notifications_read(self, user_id: str) -> int:
        raise NotImplementedError

    # Email Outbox Records
    def save_email_record(self, record: Dict[str, Any]) -> Dict[str, Any]:
        raise NotImplementedError

    def get_email_by_ticket(self, ticket_id: str) -> Optional[Dict[str, Any]]:
        raise NotImplementedError

    # Audit & Notification Logs
    def log_event(self, category: str, action: str, actor: str, details: Dict[str, Any]) -> Dict[str, Any]:
        raise NotImplementedError

    def list_audit_logs(self, limit: int = 100) -> List[Dict[str, Any]]:
        raise NotImplementedError


def _validate_event_booking_window(event: Dict[str, Any]) -> None:
    if event.get("status") not in ("approved", "live"):
        raise BookingError("Tickets cannot be booked for an unapproved, completed, or cancelled event.")
    deadline = (event.get("registration_deadline") or "").strip()
    if deadline and deadline < today_iso():
        raise BookingError("Registration deadline for this event has passed.")


class LocalJSONRepository(BaseRepository):
    """Thread-safe local JSON repository mirroring DynamoDB schemas and atomic capacity rules."""

    backend_name = "Local JSON Store (DynamoDB-Compatible Schema)"

    def __init__(self, db_path: str):
        self.db_path = db_path
        self._lock = threading.RLock()
        os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
        if not os.path.exists(self.db_path):
            self._write_data(
                {
                    "users": {},
                    "events": {},
                    "tickets": {},
                    "payments": {},
                    "notifications": {},
                    "audit_logs": [],
                    "emails": {},
                }
            )

    def _read_data(self) -> Dict[str, Any]:
        with open(self.db_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        data.setdefault("users", {})
        data.setdefault("events", {})
        data.setdefault("tickets", {})
        data.setdefault("payments", {})
        data.setdefault("notifications", {})
        data.setdefault("audit_logs", [])
        data.setdefault("emails", {})
        return data

    def _write_data(self, data: Dict[str, Any]) -> None:
        tmp_path = f"{self.db_path}.tmp"
        with open(tmp_path, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2)
        os.replace(tmp_path, self.db_path)

    def backend_info(self) -> Dict[str, Any]:
        with self._lock:
            data = self._read_data()
            return {
                "backend": "local",
                "label": self.backend_name,
                "path": self.db_path,
                "counts": {
                    "users": len(data.get("users", {})),
                    "events": len(data.get("events", {})),
                    "tickets": len(data.get("tickets", {})),
                    "payments": len(data.get("payments", {})),
                    "notifications": len(data.get("notifications", {})),
                    "audit_logs": len(data.get("audit_logs", [])),
                },
            }

    # --- Users ---
    def create_user(self, user: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            data = self._read_data()
            email = user["email"].strip().lower()
            for existing in data["users"].values():
                if existing["email"] == email:
                    raise ValueError("An account with this email already exists.")
            record = copy.deepcopy(user)
            record["email"] = email
            record.setdefault("user_id", generate_id("usr"))
            record.setdefault("status", "active")
            record.setdefault("phone", "")
            record.setdefault("city", "")
            record.setdefault("favorite_sports", [])
            record.setdefault("created_at", utc_now_iso())
            data["users"][record["user_id"]] = record
            self._write_data(data)
            return copy.deepcopy(record)

    def get_user_by_id(self, user_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            data = self._read_data()
            user = data["users"].get(user_id)
            return copy.deepcopy(user) if user else None

    def get_user_by_email(self, email: str) -> Optional[Dict[str, Any]]:
        target = email.strip().lower()
        with self._lock:
            data = self._read_data()
            for user in data["users"].values():
                if user["email"] == target:
                    return copy.deepcopy(user)
            return None

    def list_users(self) -> List[Dict[str, Any]]:
        with self._lock:
            data = self._read_data()
            users = list(data["users"].values())
            users.sort(key=lambda u: u.get("created_at", ""), reverse=True)
            return copy.deepcopy(users)

    def update_user(self, user_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        with self._lock:
            data = self._read_data()
            user = data["users"].get(user_id)
            if not user:
                return None
            user.update(updates)
            user["updated_at"] = utc_now_iso()
            self._write_data(data)
            return copy.deepcopy(user)

    # --- Events ---
    def create_event(self, event: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            data = self._read_data()
            record = copy.deepcopy(event)
            record.setdefault("event_id", generate_id("evt"))
            record.setdefault("created_at", utc_now_iso())
            record.setdefault("updated_at", record["created_at"])
            record.setdefault("tickets_sold", 0)
            record.setdefault("checked_in_count", 0)
            record.setdefault("revenue", 0.0)
            record.setdefault("booked_seats", [])
            record.setdefault("max_capacity", record.get("total_capacity", 0))
            record.setdefault("registration_deadline", record.get("event_date", ""))
            record.setdefault("image_file", "")
            record.setdefault("featured", False)
            data["events"][record["event_id"]] = record
            self._write_data(data)
            return copy.deepcopy(record)

    def get_event(self, event_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            data = self._read_data()
            evt = data["events"].get(event_id)
            return copy.deepcopy(evt) if evt else None

    def list_events(self, include_all: bool = False) -> List[Dict[str, Any]]:
        with self._lock:
            data = self._read_data()
            events = list(data["events"].values())
            if not include_all:
                events = [e for e in events if e.get("status") in ("approved", "live")]
            events.sort(key=lambda e: e.get("event_date", ""))
            return copy.deepcopy(events)

    def update_event(self, event_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        with self._lock:
            data = self._read_data()
            evt = data["events"].get(event_id)
            if not evt:
                return None
            evt.update(updates)
            evt["updated_at"] = utc_now_iso()
            self._write_data(data)
            return copy.deepcopy(evt)

    def delete_event(self, event_id: str) -> bool:
        with self._lock:
            data = self._read_data()
            if event_id not in data["events"]:
                return False
            del data["events"][event_id]
            self._write_data(data)
            return True

    # --- Tickets ---
    def book_tickets(
        self,
        user_id: str,
        user_name: str,
        user_email: str,
        event_id: str,
        tier_name: str,
        quantity: int,
        seats: Optional[List[str]] = None,
        payment_method: str = "QR_UPI",
        payment_ref: Optional[str] = None,
        payment_id: Optional[str] = None,
        razorpay_order_id: Optional[str] = None,
        razorpay_payment_id: Optional[str] = None,
        payment_status: str = "paid",
    ) -> Dict[str, Any]:
        cleaned_seats = [s.strip().upper() for s in (seats or []) if s and s.strip()]
        if cleaned_seats:
            if len(cleaned_seats) != len(set(cleaned_seats)):
                raise BookingError("Duplicate seats cannot be selected.")
            quantity = len(cleaned_seats)

        if quantity < 1 or quantity > 10:
            raise BookingError("Ticket quantity must be between 1 and 10 per booking.")
        with self._lock:
            data = self._read_data()
            event = data["events"].get(event_id)
            if not event:
                raise BookingError("Event not found.")
            _validate_event_booking_window(event)

            tiers = event.get("tiers", {})
            if tier_name not in tiers:
                raise BookingError("Selected ticket tier does not exist.")

            booked_seats = list(event.get("booked_seats", []))
            if cleaned_seats:
                conflict = [s for s in cleaned_seats if s in booked_seats]
                if conflict:
                    raise BookingError(f"Seat(s) {', '.join(conflict)} are already reserved. Please pick different seats.")

            tier = tiers[tier_name]
            available = int(tier.get("available", 0))
            if available < quantity:
                raise BookingError(f"Only {available} {tier_name} tickets remaining.")

            unit_price = float(tier.get("price", 0.0))
            total_price = round(unit_price * quantity, 2)

            tier["available"] = available - quantity
            tier["sold"] = int(tier.get("sold", 0)) + quantity
            event["tickets_sold"] = int(event.get("tickets_sold", 0)) + quantity
            event["available_tickets"] = sum(int(t.get("available", 0)) for t in tiers.values())
            event["revenue"] = round(float(event.get("revenue", 0.0)) + total_price, 2)
            if cleaned_seats:
                event["booked_seats"] = booked_seats + cleaned_seats
            event["updated_at"] = utc_now_iso()

            ticket_code = generate_ticket_code()
            ticket = {
                "ticket_id": generate_id("tkt"),
                "ticket_code": ticket_code,
                "verification_token": generate_verification_token(),
                "event_id": event_id,
                "event_title": event["title"],
                "event_date": event["event_date"],
                "event_time": event["event_time"],
                "venue": event["venue"],
                "city": event.get("city", ""),
                "sport": event["sport"],
                "user_id": user_id,
                "user_name": user_name,
                "user_email": user_email,
                "tier": tier_name,
                "quantity": quantity,
                "seats": cleaned_seats,
                "payment_method": payment_method,
                "payment_ref": payment_ref or f"QR-{generate_id('pay').upper()}",
                "payment_id": payment_id,
                "razorpay_order_id": razorpay_order_id,
                "razorpay_payment_id": razorpay_payment_id,
                "payment_status": payment_status,
                "unit_price": unit_price,
                "total_price": total_price,
                "status": "confirmed",
                "checked_in": False,
                "used": False,
                "checked_in_at": None,
                "booked_at": utc_now_iso(),
                "pdf_filename": f"{ticket_code}.pdf",
            }
            data["tickets"][ticket["ticket_id"]] = ticket
            self._write_data(data)
            return copy.deepcopy(ticket)

    def get_ticket(self, ticket_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            data = self._read_data()
            tkt = data["tickets"].get(ticket_id)
            return copy.deepcopy(tkt) if tkt else None

    def get_ticket_by_code(self, ticket_code: str) -> Optional[Dict[str, Any]]:
        target = ticket_code.strip().upper()
        with self._lock:
            data = self._read_data()
            for tkt in data["tickets"].values():
                if tkt.get("ticket_code", "").upper() == target:
                    return copy.deepcopy(tkt)
            return None

    def get_ticket_by_token(self, verification_token: str) -> Optional[Dict[str, Any]]:
        target = verification_token.strip()
        with self._lock:
            data = self._read_data()
            for tkt in data["tickets"].values():
                if tkt.get("verification_token") == target:
                    return copy.deepcopy(tkt)
            return None

    def get_ticket_by_code_or_token(self, identifier: str) -> Optional[Dict[str, Any]]:
        raw = (identifier or "").strip()
        if not raw:
            return None
        # Support structured QR payload formats like "SPORTSPHERE|token=<tok>|code=<code>" or URL "?token=<tok>"
        if "token=" in raw:
            for part in raw.replace("?", "|").replace("&", "|").split("|"):
                if part.startswith("token="):
                    raw = part.split("=", 1)[1].strip()
                    break
        tkt = self.get_ticket_by_token(raw)
        if tkt:
            return tkt
        return self.get_ticket_by_code(raw)

    def update_ticket(self, ticket_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        with self._lock:
            data = self._read_data()
            tkt = data["tickets"].get(ticket_id)
            if not tkt:
                return None
            tkt.update(updates)
            tkt["updated_at"] = utc_now_iso()
            self._write_data(data)
            return copy.deepcopy(tkt)

    def list_tickets_by_user(self, user_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            data = self._read_data()
            tickets = [t for t in data["tickets"].values() if t.get("user_id") == user_id]
            tickets.sort(key=lambda t: t.get("booked_at", ""), reverse=True)
            return copy.deepcopy(tickets)

    def list_tickets_by_event(self, event_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            data = self._read_data()
            tickets = [t for t in data["tickets"].values() if t.get("event_id") == event_id]
            tickets.sort(key=lambda t: t.get("booked_at", ""), reverse=True)
            return copy.deepcopy(tickets)

    def list_all_tickets(self) -> List[Dict[str, Any]]:
        with self._lock:
            data = self._read_data()
            tickets = list(data["tickets"].values())
            tickets.sort(key=lambda t: t.get("booked_at", ""), reverse=True)
            return copy.deepcopy(tickets)

    def cancel_ticket(self, ticket_id: str, actor_user_id: str, is_admin: bool = False) -> Dict[str, Any]:
        with self._lock:
            data = self._read_data()
            ticket = data["tickets"].get(ticket_id)
            if not ticket:
                raise BookingError("Ticket not found.")
            if not is_admin and ticket.get("user_id") != actor_user_id:
                raise BookingError("You are not authorized to cancel this ticket.")
            if ticket.get("status") == "cancelled":
                raise BookingError("This ticket has already been cancelled.")
            if ticket.get("checked_in") or ticket.get("used"):
                raise BookingError("Checked-in tickets cannot be cancelled.")

            event = data["events"].get(ticket["event_id"])
            qty = int(ticket["quantity"])
            if event and ticket["tier"] in event.get("tiers", {}):
                tier = event["tiers"][ticket["tier"]]
                tier["available"] = int(tier.get("available", 0)) + qty
                tier["sold"] = max(0, int(tier.get("sold", 0)) - qty)
                event["tickets_sold"] = max(0, int(event.get("tickets_sold", 0)) - qty)
                event["available_tickets"] = sum(int(t.get("available", 0)) for t in event["tiers"].values())
                event["revenue"] = round(max(0.0, float(event.get("revenue", 0.0)) - float(ticket["total_price"])), 2)
                if ticket.get("seats"):
                    released = set(ticket["seats"])
                    event["booked_seats"] = [s for s in event.get("booked_seats", []) if s not in released]
                event["updated_at"] = utc_now_iso()

            ticket["status"] = "cancelled"
            ticket["cancelled_at"] = utc_now_iso()
            self._write_data(data)
            return copy.deepcopy(ticket)

    def checkin_ticket(self, ticket_code: str, actor_user_id: str, is_admin: bool = False) -> Dict[str, Any]:
        raw = (ticket_code or "").strip()
        if "token=" in raw:
            for part in raw.replace("?", "|").replace("&", "|").split("|"):
                if part.startswith("token="):
                    raw = part.split("=", 1)[1].strip()
                    break
        target_upper = raw.upper()

        with self._lock:
            data = self._read_data()
            ticket = None
            for tkt in data["tickets"].values():
                if tkt.get("verification_token") == raw or tkt.get("ticket_code", "").upper() == target_upper:
                    ticket = tkt
                    break
            if not ticket:
                raise BookingError(f"No ticket found matching code '{target_upper}'.")
            if ticket.get("status") != "confirmed":
                raise BookingError(f"Ticket {ticket['ticket_code']} is '{ticket.get('status')}' and cannot be checked in.")
            if ticket.get("payment_status", "paid") not in ("paid", "captured", "confirmed"):
                raise BookingError(f"Ticket {ticket['ticket_code']} payment is not verified.")

            event = data["events"].get(ticket["event_id"])
            if not event:
                raise BookingError("Associated event no longer exists.")
            if event.get("status") == "cancelled":
                raise BookingError("Associated event has been cancelled.")
            if not is_admin and event.get("organizer_id") != actor_user_id:
                raise BookingError("You can only check in tickets for your own events.")
            if ticket.get("checked_in") or ticket.get("used"):
                raise BookingError(
                    f"Ticket {ticket['ticket_code']} was already checked in at {ticket.get('checked_in_at')}."
                )

            now = utc_now_iso()
            ticket["checked_in"] = True
            ticket["used"] = True
            ticket["checked_in_at"] = now
            ticket["checked_in_by"] = actor_user_id
            event["checked_in_count"] = int(event.get("checked_in_count", 0)) + int(ticket.get("quantity", 1))
            event["updated_at"] = now
            self._write_data(data)
            return copy.deepcopy(ticket)

    # --- Payments ---
    def create_payment(self, payment: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            data = self._read_data()
            record = copy.deepcopy(payment)
            record.setdefault("payment_id", generate_id("pay"))
            record.setdefault("created_at", utc_now_iso())
            record.setdefault("updated_at", record["created_at"])
            data["payments"][record["payment_id"]] = record
            self._write_data(data)
            return copy.deepcopy(record)

    def get_payment(self, payment_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            data = self._read_data()
            rec = data["payments"].get(payment_id)
            return copy.deepcopy(rec) if rec else None

    def get_payment_by_order_id(self, order_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            data = self._read_data()
            for rec in data["payments"].values():
                if rec.get("razorpay_order_id") == order_id or rec.get("order_id") == order_id:
                    return copy.deepcopy(rec)
            return None

    def get_payment_by_razorpay_payment_id(self, razorpay_payment_id: str) -> Optional[Dict[str, Any]]:
        if not razorpay_payment_id:
            return None
        with self._lock:
            data = self._read_data()
            for rec in data["payments"].values():
                if rec.get("razorpay_payment_id") == razorpay_payment_id:
                    return copy.deepcopy(rec)
            return None

    def update_payment(self, payment_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        with self._lock:
            data = self._read_data()
            rec = data["payments"].get(payment_id)
            if not rec:
                return None
            rec.update(updates)
            rec["updated_at"] = utc_now_iso()
            self._write_data(data)
            return copy.deepcopy(rec)

    def list_payments_by_user(self, user_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            data = self._read_data()
            items = [p for p in data["payments"].values() if p.get("user_id") == user_id]
            items.sort(key=lambda p: p.get("created_at", ""), reverse=True)
            return copy.deepcopy(items)

    def list_all_payments(self) -> List[Dict[str, Any]]:
        with self._lock:
            data = self._read_data()
            items = list(data["payments"].values())
            items.sort(key=lambda p: p.get("created_at", ""), reverse=True)
            return copy.deepcopy(items)

    # --- Notifications ---
    def create_notification(self, notification: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            data = self._read_data()
            rec = copy.deepcopy(notification)
            rec.setdefault("notification_id", generate_id("ntf"))
            rec.setdefault("read", False)
            rec.setdefault("created_at", utc_now_iso())
            data["notifications"][rec["notification_id"]] = rec
            self._write_data(data)
            return copy.deepcopy(rec)

    def list_notifications_for_user(self, user_id: str, limit: int = 50) -> List[Dict[str, Any]]:
        with self._lock:
            data = self._read_data()
            items = [
                n for n in data["notifications"].values()
                if n.get("user_id") in (user_id, "ALL")
            ]
            items.sort(key=lambda n: n.get("created_at", ""), reverse=True)
            return copy.deepcopy(items[:limit])

    def mark_notification_read(self, notification_id: str, user_id: str) -> bool:
        with self._lock:
            data = self._read_data()
            rec = data["notifications"].get(notification_id)
            if not rec or rec.get("user_id") not in (user_id, "ALL"):
                return False
            rec["read"] = True
            rec["read_at"] = utc_now_iso()
            self._write_data(data)
            return True

    def mark_all_notifications_read(self, user_id: str) -> int:
        with self._lock:
            data = self._read_data()
            count = 0
            now = utc_now_iso()
            for rec in data["notifications"].values():
                if rec.get("user_id") == user_id and not rec.get("read"):
                    rec["read"] = True
                    rec["read_at"] = now
                    count += 1
            self._write_data(data)
            return count

    # --- Audit Logs ---
    def log_event(self, category: str, action: str, actor: str, details: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            data = self._read_data()
            entry = {
                "log_id": generate_id("log"),
                "timestamp": utc_now_iso(),
                "category": category,
                "action": action,
                "actor": actor,
                "details": details,
            }
            data["audit_logs"].insert(0, entry)
            data["audit_logs"] = data["audit_logs"][:500]
            self._write_data(data)
            return copy.deepcopy(entry)

    def list_audit_logs(self, limit: int = 100) -> List[Dict[str, Any]]:
        with self._lock:
            data = self._read_data()
            return copy.deepcopy(data.get("audit_logs", [])[:limit])

    # --- Email Outbox ---
    def save_email_record(self, record: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            data = self._read_data()
            emails = data.setdefault("emails", {})
            entry = copy.deepcopy(record)
            emails[entry["ticket_id"]] = entry
            self._write_data(data)
            return copy.deepcopy(entry)

    def get_email_by_ticket(self, ticket_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            data = self._read_data()
            rec = data.get("emails", {}).get(ticket_id)
            return copy.deepcopy(rec) if rec else None


class DynamoDBRepository(BaseRepository):
    """Amazon DynamoDB repository using boto3 with atomic conditional updates."""

    backend_name = "Amazon DynamoDB"

    def __init__(
        self,
        region_name: str,
        users_table: str,
        events_table: str,
        tickets_table: str,
        audit_table: str,
        payments_table: str = "SportSphere_Payments",
        notifications_table: str = "SportSphere_Notifications",
        endpoint_url: Optional[str] = None,
    ):
        self.region_name = region_name
        self.endpoint_url = endpoint_url
        self.dynamodb = boto3.resource("dynamodb", region_name=region_name, endpoint_url=endpoint_url)
        self.users_table = self.dynamodb.Table(users_table)
        self.events_table = self.dynamodb.Table(events_table)
        self.tickets_table = self.dynamodb.Table(tickets_table)
        self.audit_table = self.dynamodb.Table(audit_table)
        self.payments_table = self.dynamodb.Table(payments_table)
        self.notifications_table = self.dynamodb.Table(notifications_table)

    def backend_info(self) -> Dict[str, Any]:
        return {
            "backend": "dynamodb",
            "label": self.backend_name,
            "region": self.region_name,
            "endpoint_url": self.endpoint_url or "AWS Cloud",
            "tables": {
                "users": self.users_table.name,
                "events": self.events_table.name,
                "tickets": self.tickets_table.name,
                "payments": self.payments_table.name,
                "notifications": self.notifications_table.name,
                "audit": self.audit_table.name,
            },
        }

    # --- Users ---
    def create_user(self, user: Dict[str, Any]) -> Dict[str, Any]:
        email = user["email"].strip().lower()
        if self.get_user_by_email(email):
            raise ValueError("An account with this email already exists.")
        record = copy.deepcopy(user)
        record["email"] = email
        record.setdefault("user_id", generate_id("usr"))
        record.setdefault("status", "active")
        record.setdefault("phone", "")
        record.setdefault("city", "")
        record.setdefault("favorite_sports", [])
        record.setdefault("created_at", utc_now_iso())
        self.users_table.put_item(Item=_to_dynamo(record))
        return record

    def get_user_by_id(self, user_id: str) -> Optional[Dict[str, Any]]:
        resp = self.users_table.get_item(Key={"user_id": user_id})
        item = resp.get("Item")
        return _from_dynamo(item) if item else None

    def get_user_by_email(self, email: str) -> Optional[Dict[str, Any]]:
        target = email.strip().lower()
        resp = self.users_table.scan(
            FilterExpression="email = :e",
            ExpressionAttributeValues={":e": target},
        )
        items = resp.get("Items", [])
        return _from_dynamo(items[0]) if items else None

    def list_users(self) -> List[Dict[str, Any]]:
        items = self.users_table.scan().get("Items", [])
        users = [_from_dynamo(i) for i in items]
        users.sort(key=lambda u: u.get("created_at", ""), reverse=True)
        return users

    def update_user(self, user_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        user = self.get_user_by_id(user_id)
        if not user:
            return None
        user.update(updates)
        user["updated_at"] = utc_now_iso()
        self.users_table.put_item(Item=_to_dynamo(user))
        return user

    # --- Events ---
    def create_event(self, event: Dict[str, Any]) -> Dict[str, Any]:
        record = copy.deepcopy(event)
        record.setdefault("event_id", generate_id("evt"))
        record.setdefault("created_at", utc_now_iso())
        record.setdefault("updated_at", record["created_at"])
        record.setdefault("tickets_sold", 0)
        record.setdefault("checked_in_count", 0)
        record.setdefault("revenue", 0.0)
        record.setdefault("booked_seats", [])
        record.setdefault("max_capacity", record.get("total_capacity", 0))
        record.setdefault("registration_deadline", record.get("event_date", ""))
        record.setdefault("image_file", "")
        record.setdefault("featured", False)
        self.events_table.put_item(Item=_to_dynamo(record))
        return record

    def get_event(self, event_id: str) -> Optional[Dict[str, Any]]:
        resp = self.events_table.get_item(Key={"event_id": event_id})
        item = resp.get("Item")
        return _from_dynamo(item) if item else None

    def list_events(self, include_all: bool = False) -> List[Dict[str, Any]]:
        items = self.events_table.scan().get("Items", [])
        events = [_from_dynamo(i) for i in items]
        if not include_all:
            events = [e for e in events if e.get("status") in ("approved", "live")]
        events.sort(key=lambda e: e.get("event_date", ""))
        return events

    def update_event(self, event_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        evt = self.get_event(event_id)
        if not evt:
            return None
        evt.update(updates)
        evt["updated_at"] = utc_now_iso()
        self.events_table.put_item(Item=_to_dynamo(evt))
        return evt

    def delete_event(self, event_id: str) -> bool:
        if not self.get_event(event_id):
            return False
        self.events_table.delete_item(Key={"event_id": event_id})
        return True

    # --- Tickets ---
    def book_tickets(
        self,
        user_id: str,
        user_name: str,
        user_email: str,
        event_id: str,
        tier_name: str,
        quantity: int,
        seats: Optional[List[str]] = None,
        payment_method: str = "QR_UPI",
        payment_ref: Optional[str] = None,
        payment_id: Optional[str] = None,
        razorpay_order_id: Optional[str] = None,
        razorpay_payment_id: Optional[str] = None,
        payment_status: str = "paid",
    ) -> Dict[str, Any]:
        cleaned_seats = [s.strip().upper() for s in (seats or []) if s and s.strip()]
        if cleaned_seats:
            if len(cleaned_seats) != len(set(cleaned_seats)):
                raise BookingError("Duplicate seats cannot be selected.")
            quantity = len(cleaned_seats)

        if quantity < 1 or quantity > 10:
            raise BookingError("Ticket quantity must be between 1 and 10 per booking.")

        event = self.get_event(event_id)
        if not event:
            raise BookingError("Event not found.")
        _validate_event_booking_window(event)
        tiers = event.get("tiers", {})
        if tier_name not in tiers:
            raise BookingError("Selected ticket tier does not exist.")

        booked_seats = list(event.get("booked_seats", []))
        if cleaned_seats:
            conflict = [s for s in cleaned_seats if s in booked_seats]
            if conflict:
                raise BookingError(f"Seat(s) {', '.join(conflict)} are already reserved. Please pick different seats.")

        unit_price = float(tiers[tier_name]["price"])
        total_price = round(unit_price * quantity, 2)
        updated_booked_seats = booked_seats + cleaned_seats

        try:
            self.events_table.update_item(
                Key={"event_id": event_id},
                UpdateExpression=(
                    "SET tiers.#tier.available = tiers.#tier.available - :qty, "
                    "tiers.#tier.sold = tiers.#tier.sold + :qty, "
                    "tickets_sold = tickets_sold + :qty, "
                    "available_tickets = available_tickets - :qty, "
                    "revenue = revenue + :rev, "
                    "booked_seats = :seats, "
                    "updated_at = :now"
                ),
                ConditionExpression="tiers.#tier.available >= :qty AND (#st = :approved OR #st = :live)",
                ExpressionAttributeNames={"#tier": tier_name, "#st": "status"},
                ExpressionAttributeValues={
                    ":qty": Decimal(quantity),
                    ":rev": Decimal(str(total_price)),
                    ":seats": updated_booked_seats,
                    ":now": utc_now_iso(),
                    ":approved": "approved",
                    ":live": "live",
                },
            )
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                raise BookingError("Insufficient ticket inventory or event is unavailable.") from exc
            raise

        ticket_code = generate_ticket_code()
        ticket = {
            "ticket_id": generate_id("tkt"),
            "ticket_code": ticket_code,
            "verification_token": generate_verification_token(),
            "event_id": event_id,
            "event_title": event["title"],
            "event_date": event["event_date"],
            "event_time": event["event_time"],
            "venue": event["venue"],
            "city": event.get("city", ""),
            "sport": event["sport"],
            "user_id": user_id,
            "user_name": user_name,
            "user_email": user_email,
            "tier": tier_name,
            "quantity": quantity,
            "seats": cleaned_seats,
            "payment_method": payment_method,
            "payment_ref": payment_ref or f"QR-{generate_id('pay').upper()}",
            "payment_id": payment_id,
            "razorpay_order_id": razorpay_order_id,
            "razorpay_payment_id": razorpay_payment_id,
            "payment_status": payment_status,
            "unit_price": unit_price,
            "total_price": total_price,
            "status": "confirmed",
            "checked_in": False,
            "used": False,
            "checked_in_at": None,
            "booked_at": utc_now_iso(),
            "pdf_filename": f"{ticket_code}.pdf",
        }
        self.tickets_table.put_item(Item=_to_dynamo(ticket))
        return ticket

    def get_ticket(self, ticket_id: str) -> Optional[Dict[str, Any]]:
        resp = self.tickets_table.get_item(Key={"ticket_id": ticket_id})
        item = resp.get("Item")
        return _from_dynamo(item) if item else None

    def get_ticket_by_code(self, ticket_code: str) -> Optional[Dict[str, Any]]:
        target = ticket_code.strip().upper()
        resp = self.tickets_table.scan(
            FilterExpression="ticket_code = :c",
            ExpressionAttributeValues={":c": target},
        )
        items = resp.get("Items", [])
        return _from_dynamo(items[0]) if items else None

    def get_ticket_by_token(self, verification_token: str) -> Optional[Dict[str, Any]]:
        target = verification_token.strip()
        resp = self.tickets_table.scan(
            FilterExpression="verification_token = :t",
            ExpressionAttributeValues={":t": target},
        )
        items = resp.get("Items", [])
        return _from_dynamo(items[0]) if items else None

    def get_ticket_by_code_or_token(self, identifier: str) -> Optional[Dict[str, Any]]:
        raw = (identifier or "").strip()
        if not raw:
            return None
        if "token=" in raw:
            for part in raw.replace("?", "|").replace("&", "|").split("|"):
                if part.startswith("token="):
                    raw = part.split("=", 1)[1].strip()
                    break
        return self.get_ticket_by_token(raw) or self.get_ticket_by_code(raw)

    def update_ticket(self, ticket_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        ticket = self.get_ticket(ticket_id)
        if not ticket:
            return None
        ticket.update(updates)
        ticket["updated_at"] = utc_now_iso()
        self.tickets_table.put_item(Item=_to_dynamo(ticket))
        return ticket

    def list_tickets_by_user(self, user_id: str) -> List[Dict[str, Any]]:
        resp = self.tickets_table.scan(
            FilterExpression="user_id = :u",
            ExpressionAttributeValues={":u": user_id},
        )
        tickets = [_from_dynamo(i) for i in resp.get("Items", [])]
        tickets.sort(key=lambda t: t.get("booked_at", ""), reverse=True)
        return tickets

    def list_tickets_by_event(self, event_id: str) -> List[Dict[str, Any]]:
        resp = self.tickets_table.scan(
            FilterExpression="event_id = :e",
            ExpressionAttributeValues={":e": event_id},
        )
        tickets = [_from_dynamo(i) for i in resp.get("Items", [])]
        tickets.sort(key=lambda t: t.get("booked_at", ""), reverse=True)
        return tickets

    def list_all_tickets(self) -> List[Dict[str, Any]]:
        items = self.tickets_table.scan().get("Items", [])
        tickets = [_from_dynamo(i) for i in items]
        tickets.sort(key=lambda t: t.get("booked_at", ""), reverse=True)
        return tickets

    def cancel_ticket(self, ticket_id: str, actor_user_id: str, is_admin: bool = False) -> Dict[str, Any]:
        ticket = self.get_ticket(ticket_id)
        if not ticket:
            raise BookingError("Ticket not found.")
        if not is_admin and ticket.get("user_id") != actor_user_id:
            raise BookingError("You are not authorized to cancel this ticket.")
        if ticket.get("status") == "cancelled":
            raise BookingError("This ticket has already been cancelled.")
        if ticket.get("checked_in") or ticket.get("used"):
            raise BookingError("Checked-in tickets cannot be cancelled.")

        qty = int(ticket["quantity"])
        refund = Decimal(str(ticket["total_price"]))
        tier_name = ticket["tier"]
        event = self.get_event(ticket["event_id"])
        updated_seats = list(event.get("booked_seats", [])) if event else []
        if ticket.get("seats") and event:
            released = set(ticket["seats"])
            updated_seats = [s for s in updated_seats if s not in released]

        try:
            self.events_table.update_item(
                Key={"event_id": ticket["event_id"]},
                UpdateExpression=(
                    "SET tiers.#tier.available = tiers.#tier.available + :qty, "
                    "tiers.#tier.sold = tiers.#tier.sold - :qty, "
                    "tickets_sold = tickets_sold - :qty, "
                    "available_tickets = available_tickets + :qty, "
                    "revenue = revenue - :rev, "
                    "booked_seats = :seats, "
                    "updated_at = :now"
                ),
                ExpressionAttributeNames={"#tier": tier_name},
                ExpressionAttributeValues={
                    ":qty": Decimal(qty),
                    ":rev": refund,
                    ":seats": updated_seats,
                    ":now": utc_now_iso(),
                },
            )
        except ClientError:
            pass

        ticket["status"] = "cancelled"
        ticket["cancelled_at"] = utc_now_iso()
        self.tickets_table.put_item(Item=_to_dynamo(ticket))
        return ticket

    def checkin_ticket(self, ticket_code: str, actor_user_id: str, is_admin: bool = False) -> Dict[str, Any]:
        ticket = self.get_ticket_by_code_or_token(ticket_code)
        if not ticket:
            raise BookingError(f"No ticket found matching code '{ticket_code.strip().upper()}'.")
        if ticket.get("status") != "confirmed":
            raise BookingError(f"Ticket {ticket['ticket_code']} is '{ticket.get('status')}' and cannot be checked in.")
        if ticket.get("payment_status", "paid") not in ("paid", "captured", "confirmed"):
            raise BookingError(f"Ticket {ticket['ticket_code']} payment is not verified.")

        event = self.get_event(ticket["event_id"])
        if not event:
            raise BookingError("Associated event no longer exists.")
        if event.get("status") == "cancelled":
            raise BookingError("Associated event has been cancelled.")
        if not is_admin and event.get("organizer_id") != actor_user_id:
            raise BookingError("You can only check in tickets for your own events.")
        if ticket.get("checked_in") or ticket.get("used"):
            raise BookingError(f"Ticket {ticket['ticket_code']} was already checked in at {ticket.get('checked_in_at')}.")

        now = utc_now_iso()
        try:
            self.tickets_table.update_item(
                Key={"ticket_id": ticket["ticket_id"]},
                UpdateExpression="SET checked_in = :t, #used_attr = :t, checked_in_at = :now, checked_in_by = :actor",
                ConditionExpression="#st = :confirmed AND (attribute_not_exists(checked_in) OR checked_in = :f)",
                ExpressionAttributeNames={"#st": "status", "#used_attr": "used"},
                ExpressionAttributeValues={
                    ":t": True,
                    ":f": False,
                    ":now": now,
                    ":actor": actor_user_id,
                    ":confirmed": "confirmed",
                },
            )
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                raise BookingError(f"Ticket {ticket['ticket_code']} was already checked in.") from exc
            raise

        self.events_table.update_item(
            Key={"event_id": event["event_id"]},
            UpdateExpression="SET checked_in_count = checked_in_count + :qty, updated_at = :now",
            ExpressionAttributeValues={":qty": Decimal(int(ticket.get("quantity", 1))), ":now": now},
        )
        ticket["checked_in"] = True
        ticket["used"] = True
        ticket["checked_in_at"] = now
        ticket["checked_in_by"] = actor_user_id
        return ticket

    # --- Payments ---
    def _payment_store(self):
        return self.payments_table

    def create_payment(self, payment: Dict[str, Any]) -> Dict[str, Any]:
        record = copy.deepcopy(payment)
        record.setdefault("payment_id", generate_id("pay"))
        record.setdefault("created_at", utc_now_iso())
        record.setdefault("updated_at", record["created_at"])
        try:
            self.payments_table.put_item(Item=_to_dynamo(record))
        except ClientError:
            # Fallback to audit_table if dedicated payments table was not provisioned
            fallback = copy.deepcopy(record)
            fallback["log_id"] = f"payment_{record['payment_id']}"
            self.audit_table.put_item(Item=_to_dynamo(fallback))
        return record

    def get_payment(self, payment_id: str) -> Optional[Dict[str, Any]]:
        try:
            resp = self.payments_table.get_item(Key={"payment_id": payment_id})
            item = resp.get("Item")
            return _from_dynamo(item) if item else None
        except ClientError:
            resp = self.audit_table.get_item(Key={"log_id": f"payment_{payment_id}"})
            item = resp.get("Item")
            return _from_dynamo(item) if item else None

    def get_payment_by_order_id(self, order_id: str) -> Optional[Dict[str, Any]]:
        try:
            resp = self.payments_table.scan(
                FilterExpression="razorpay_order_id = :o OR order_id = :o",
                ExpressionAttributeValues={":o": order_id},
            )
            items = resp.get("Items", [])
            return _from_dynamo(items[0]) if items else None
        except ClientError:
            return None

    def get_payment_by_razorpay_payment_id(self, razorpay_payment_id: str) -> Optional[Dict[str, Any]]:
        if not razorpay_payment_id:
            return None
        try:
            resp = self.payments_table.scan(
                FilterExpression="razorpay_payment_id = :p",
                ExpressionAttributeValues={":p": razorpay_payment_id},
            )
            items = resp.get("Items", [])
            return _from_dynamo(items[0]) if items else None
        except ClientError:
            return None

    def update_payment(self, payment_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        rec = self.get_payment(payment_id)
        if not rec:
            return None
        rec.update(updates)
        rec["updated_at"] = utc_now_iso()
        try:
            self.payments_table.put_item(Item=_to_dynamo(rec))
        except ClientError:
            fallback = copy.deepcopy(rec)
            fallback["log_id"] = f"payment_{payment_id}"
            self.audit_table.put_item(Item=_to_dynamo(fallback))
        return rec

    def list_payments_by_user(self, user_id: str) -> List[Dict[str, Any]]:
        try:
            resp = self.payments_table.scan(
                FilterExpression="user_id = :u",
                ExpressionAttributeValues={":u": user_id},
            )
            items = [_from_dynamo(i) for i in resp.get("Items", [])]
            items.sort(key=lambda p: p.get("created_at", ""), reverse=True)
            return items
        except ClientError:
            return []

    def list_all_payments(self) -> List[Dict[str, Any]]:
        try:
            items = [_from_dynamo(i) for i in self.payments_table.scan().get("Items", [])]
            items.sort(key=lambda p: p.get("created_at", ""), reverse=True)
            return items
        except ClientError:
            return []

    # --- Notifications ---
    def create_notification(self, notification: Dict[str, Any]) -> Dict[str, Any]:
        rec = copy.deepcopy(notification)
        rec.setdefault("notification_id", generate_id("ntf"))
        rec.setdefault("read", False)
        rec.setdefault("created_at", utc_now_iso())
        try:
            self.notifications_table.put_item(Item=_to_dynamo(rec))
        except ClientError:
            fallback = copy.deepcopy(rec)
            fallback["log_id"] = f"notif_{rec['notification_id']}"
            self.audit_table.put_item(Item=_to_dynamo(fallback))
        return rec

    def list_notifications_for_user(self, user_id: str, limit: int = 50) -> List[Dict[str, Any]]:
        try:
            resp = self.notifications_table.scan(
                FilterExpression="user_id = :u OR user_id = :all",
                ExpressionAttributeValues={":u": user_id, ":all": "ALL"},
            )
            items = [_from_dynamo(i) for i in resp.get("Items", [])]
            items.sort(key=lambda n: n.get("created_at", ""), reverse=True)
            return items[:limit]
        except ClientError:
            return []

    def mark_notification_read(self, notification_id: str, user_id: str) -> bool:
        try:
            resp = self.notifications_table.get_item(Key={"notification_id": notification_id})
            item = resp.get("Item")
            if not item:
                return False
            rec = _from_dynamo(item)
            if rec.get("user_id") not in (user_id, "ALL"):
                return False
            rec["read"] = True
            rec["read_at"] = utc_now_iso()
            self.notifications_table.put_item(Item=_to_dynamo(rec))
            return True
        except ClientError:
            return False

    def mark_all_notifications_read(self, user_id: str) -> int:
        count = 0
        for rec in self.list_notifications_for_user(user_id, limit=200):
            if rec.get("user_id") == user_id and not rec.get("read"):
                if self.mark_notification_read(rec["notification_id"], user_id):
                    count += 1
        return count

    # --- Audit Logs ---
    def log_event(self, category: str, action: str, actor: str, details: Dict[str, Any]) -> Dict[str, Any]:
        entry = {
            "log_id": generate_id("log"),
            "timestamp": utc_now_iso(),
            "category": category,
            "action": action,
            "actor": actor,
            "details": details,
        }
        self.audit_table.put_item(Item=_to_dynamo(entry))
        return entry

    def list_audit_logs(self, limit: int = 100) -> List[Dict[str, Any]]:
        items = self.audit_table.scan().get("Items", [])
        logs = [
            _from_dynamo(i)
            for i in items
            if not str(i.get("log_id", "")).startswith(("email_", "payment_", "notif_"))
        ]
        logs.sort(key=lambda l: l.get("timestamp", ""), reverse=True)
        return logs[:limit]

    # --- Email Outbox ---
    def save_email_record(self, record: Dict[str, Any]) -> Dict[str, Any]:
        item = copy.deepcopy(record)
        item["log_id"] = f"email_{record['ticket_id']}"
        self.audit_table.put_item(Item=_to_dynamo(item))
        return record

    def get_email_by_ticket(self, ticket_id: str) -> Optional[Dict[str, Any]]:
        resp = self.audit_table.get_item(Key={"log_id": f"email_{ticket_id}"})
        item = resp.get("Item")
        return _from_dynamo(item) if item else None


def build_stadium_seat_map(event: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Build interactive stadium sections and seat rows for visual seat selection."""
    tiers = event.get("tiers", {})
    booked = set(event.get("booked_seats", []))
    section_defs = [
        ("VIP", "VIP", "VIP Courtside / Box", ["A", "B"], 10),
        ("Premium", "PRM", "Premium Lower Bowl", ["C", "D", "E"], 10),
        ("Standard", "STD", "Standard Upper Concourse", ["F", "G", "H", "I"], 10),
    ]
    sections = []
    for tier_key, prefix, label, rows, cols in section_defs:
        if tier_key not in tiers:
            continue
        tier_info = tiers[tier_key]
        row_list = []
        for r in rows:
            seats = []
            for c in range(1, cols + 1):
                seat_id = f"{prefix}-{r}{c}"
                seats.append({"id": seat_id, "label": f"{r}{c}", "booked": seat_id in booked})
            row_list.append({"row": r, "seats": seats})
        sections.append(
            {
                "tier": tier_key,
                "prefix": prefix,
                "label": label,
                "price": float(tier_info.get("price", 0.0)),
                "available": int(tier_info.get("available", 0)),
                "total": int(tier_info.get("total", 0)),
                "rows": row_list,
            }
        )
    return sections


def create_repository(config: Any) -> BaseRepository:
    """Factory that selects DynamoDB or LocalJSONRepository based on config mapping or object."""
    get_cfg = config.get if isinstance(config, dict) else lambda k, d=None: getattr(config, k, d)
    backend = str(get_cfg("STORAGE_BACKEND", "auto")).lower()
    use_aws = bool(get_cfg("USE_AWS", False))
    endpoint_url = get_cfg("DYNAMODB_ENDPOINT_URL", None)

    if backend == "dynamodb" or (backend == "auto" and (use_aws or endpoint_url)):
        return DynamoDBRepository(
            region_name=get_cfg("AWS_REGION", "us-east-1"),
            users_table=get_cfg("DYNAMODB_USERS_TABLE", "SportSphere_Users"),
            events_table=get_cfg("DYNAMODB_EVENTS_TABLE", "SportSphere_Events"),
            tickets_table=get_cfg("DYNAMODB_TICKETS_TABLE", "SportSphere_Tickets"),
            audit_table=get_cfg("DYNAMODB_AUDIT_TABLE", "SportSphere_AuditLogs"),
            payments_table=get_cfg("DYNAMODB_PAYMENTS_TABLE", "SportSphere_Payments"),
            notifications_table=get_cfg("DYNAMODB_NOTIFICATIONS_TABLE", "SportSphere_Notifications"),
            endpoint_url=endpoint_url,
        )

    return LocalJSONRepository(db_path=get_cfg("LOCAL_DB_PATH"))
