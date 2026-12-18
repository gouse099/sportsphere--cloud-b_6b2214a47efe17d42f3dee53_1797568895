"""Razorpay Standard Checkout integration with HMAC-SHA256 verification and Test Simulation fallback."""

from __future__ import annotations

import hashlib
import hmac
import secrets
from typing import Any, Dict, Optional

import razorpay


class PaymentVerificationError(Exception):
    """Raised when Razorpay order creation, signature, or webhook verification fails."""


class RazorpayService:
    """Server-side Razorpay order creation, signature verification, and webhook validation."""

    def __init__(
        self,
        key_id: Optional[str] = None,
        key_secret: Optional[str] = None,
        webhook_secret: Optional[str] = None,
    ):
        self.key_id = (key_id or "").strip() or None
        self.key_secret = (key_secret or "").strip() or None
        self.webhook_secret = (webhook_secret or "").strip() or self.key_secret or "dev-razorpay-webhook-secret"
        self._sim_secret = "dev-razorpay-simulation-secret"
        self._client = None
        if self.key_id and self.key_secret:
            self._client = razorpay.Client(auth=(self.key_id, self.key_secret))

    @property
    def is_live_gateway(self) -> bool:
        return bool(self._client is not None)

    @property
    def active_secret(self) -> str:
        return self.key_secret or self._sim_secret

    @property
    def public_key_id(self) -> str:
        return self.key_id or "rzp_test_sportsphere_sim"

    def status_info(self) -> Dict[str, Any]:
        mode = "razorpay_api" if self.is_live_gateway else "razorpay_test_simulation"
        if self.is_live_gateway and self.key_id and self.key_id.startswith("rzp_test_"):
            mode = "razorpay_test_api"
        return {
            "mode": mode,
            "configured": self.is_live_gateway,
            "key_id_prefix": (self.key_id[:12] + "...") if self.key_id else "Test Simulation Mode",
        }

    def create_order(
        self,
        amount_inr: float,
        receipt: str,
        notes: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Create a Razorpay order on the server using server-calculated INR amount."""
        amount_paise = int(round(float(amount_inr) * 100))
        if amount_paise <= 0:
            raise PaymentVerificationError("Payment amount must be greater than zero.")

        order_notes = {str(k): str(v) for k, v in (notes or {}).items()}
        if self.is_live_gateway:
            try:
                order = self._client.order.create(
                    {
                        "amount": amount_paise,
                        "currency": "INR",
                        "receipt": receipt[:40],
                        "payment_capture": 1,
                        "notes": order_notes,
                    }
                )
                return {
                    "razorpay_order_id": order["id"],
                    "amount_paise": order["amount"],
                    "amount_inr": round(order["amount"] / 100.0, 2),
                    "currency": order["currency"],
                    "mode": "razorpay_api",
                    "key_id": self.public_key_id,
                }
            except Exception as exc:
                raise PaymentVerificationError(f"Razorpay order creation failed: {exc}") from exc

        # Safe local Test Simulation Order
        sim_order_id = f"order_sim_{secrets.token_hex(6)}"
        return {
            "razorpay_order_id": sim_order_id,
            "amount_paise": amount_paise,
            "amount_inr": round(amount_paise / 100.0, 2),
            "currency": "INR",
            "mode": "razorpay_test_simulation",
            "key_id": self.public_key_id,
        }

    def generate_signature(self, razorpay_order_id: str, razorpay_payment_id: str) -> str:
        """Compute expected HMAC-SHA256 signature for Razorpay checkout verification."""
        message = f"{razorpay_order_id}|{razorpay_payment_id}".encode("utf-8")
        return hmac.new(self.active_secret.encode("utf-8"), message, hashlib.sha256).hexdigest()

    def verify_payment_signature(
        self,
        razorpay_order_id: str,
        razorpay_payment_id: str,
        razorpay_signature: str,
    ) -> bool:
        """Verify Razorpay payment signature in constant time on the server."""
        if not razorpay_order_id or not razorpay_payment_id or not razorpay_signature:
            return False
        expected = self.generate_signature(razorpay_order_id, razorpay_payment_id)
        return hmac.compare_digest(expected, razorpay_signature.strip())

    def verify_webhook_signature(self, raw_body: bytes, received_signature: str) -> bool:
        """Verify Razorpay webhook X-Razorpay-Signature header using webhook secret."""
        if not raw_body or not received_signature:
            return False
        expected = hmac.new(self.webhook_secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, received_signature.strip())
