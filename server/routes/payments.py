# server/routes/payments.py

import hashlib
import hmac
import os
import secrets
from datetime import datetime, timezone
from typing import Literal, Optional

from bson import ObjectId
from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from pymongo.errors import DuplicateKeyError

from routes.auth import get_current_user

router = APIRouter(prefix="/api/payments", tags=["Payments & Refunds"])


class OrderCreateRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    event_id: str
    ticket_type_id: Optional[str] = None
    quantity: int = Field(default=1, ge=1, le=20)
    idempotency_key: Optional[str] = Field(default=None, max_length=120)


class PaymentVerifyRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    order_id: str
    razorpay_order_id: str
    razorpay_payment_id: str
    razorpay_signature: str


class RefundRequestCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    payment_id: str
    reason: str = Field(..., min_length=3, max_length=500)


class RefundReviewRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    decision: Literal["APPROVE", "REJECT"]
    note: str = Field(default="", max_length=500)


def _norm_role(user: dict) -> str:
    return str(user.get("role") or "").strip().lower()


def _user_id(user: dict) -> str:
    return str(user.get("_id") or user.get("id") or "")


def _is_admin(user: dict) -> bool:
    return _norm_role(user) in {"admin", "administrator"}


def _razorpay_configured() -> bool:
    return bool(os.getenv("RAZORPAY_KEY_ID") and os.getenv("RAZORPAY_KEY_SECRET"))


def _serialize_payment(doc: dict) -> dict:
    return {
        "id": str(doc["_id"]),
        "order_id": doc.get("order_id", ""),
        "event_id": doc.get("event_id", ""),
        "ticket_type_id": doc.get("ticket_type_id"),
        "user_id": doc.get("user_id", ""),
        "quantity": int(doc.get("quantity") or 1),
        "amount": float(doc.get("amount") or 0),
        "currency": doc.get("currency", "INR"),
        "provider": doc.get("provider", "razorpay"),
        "status": doc.get("status", "PENDING"),
        "razorpay_order_id": doc.get("razorpay_order_id"),
        "razorpay_payment_id": doc.get("razorpay_payment_id"),
        "created_at": doc["created_at"].isoformat()
        if isinstance(doc.get("created_at"), datetime)
        else doc.get("created_at"),
    }


def _serialize_refund(doc: dict) -> dict:
    return {
        "id": str(doc["_id"]),
        "payment_id": doc.get("payment_id", ""),
        "event_id": doc.get("event_id", ""),
        "user_id": doc.get("user_id", ""),
        "amount": float(doc.get("amount") or 0),
        "reason": doc.get("reason", ""),
        "status": doc.get("status", "PENDING_REVIEW"),
        "review_note": doc.get("review_note", ""),
        "created_at": doc["created_at"].isoformat()
        if isinstance(doc.get("created_at"), datetime)
        else doc.get("created_at"),
    }


def verify_razorpay_signature(order_id: str, payment_id: str, signature: str, secret: str) -> bool:
    """Verify Razorpay HMAC-SHA256 payment signature securely."""
    if not (order_id and payment_id and signature and secret):
        return False
    message = f"{order_id}|{payment_id}".encode("utf-8")
    expected = hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)


@router.get("/config")
def payment_config():
    """Report provider readiness without ever exposing secrets."""
    configured = _razorpay_configured()
    return {
        "success": True,
        "provider": "razorpay",
        "configured": configured,
        "mode": "test_or_live" if configured else "unconfigured",
        "message": (
            "Razorpay credentials are configured."
            if configured
            else "Set RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET, and RAZORPAY_WEBHOOK_SECRET in server/.env to enable live/test payments."
        ),
    }


@router.post("/orders", status_code=201)
def create_payment_order(
    request: Request,
    payload: OrderCreateRequest,
    user: dict = Depends(get_current_user),
):
    """
    Create a server-calculated payment order.
    Never trusts frontend amounts and never simulates payment success.
    """
    if not ObjectId.is_valid(payload.event_id):
        raise HTTPException(status_code=400, detail="Invalid event ID.")
    db = request.app.state.db
    event = db["events"].find_one({"_id": ObjectId(payload.event_id)})
    if not event:
        raise HTTPException(status_code=404, detail="Event not found.")

    uid = _user_id(user)
    if payload.idempotency_key:
        existing = db["payments"].find_one(
            {"user_id": uid, "idempotency_key": payload.idempotency_key}
        )
        if existing:
            return {"success": True, "payment": _serialize_payment(existing), "idempotent_replay": True}

    # Authoritative server-side price calculation
    unit_price = 0.0
    if payload.ticket_type_id:
        if not ObjectId.is_valid(payload.ticket_type_id):
            raise HTTPException(status_code=400, detail="Invalid ticket type ID.")
        tt = db["ticket_types"].find_one({"_id": ObjectId(payload.ticket_type_id)})
        if not tt or tt.get("event_id") != payload.event_id:
            raise HTTPException(status_code=404, detail="Ticket type not found for this event.")
        unit_price = max(0.0, float(tt.get("price") or 0))
    else:
        unit_price = max(0.0, float(event.get("price") or 0))

    total_amount = round(unit_price * payload.quantity, 2)
    order_id = f"ORD-{secrets.token_hex(8).upper()}"
    now = datetime.now(timezone.utc)

    doc = {
        "order_id": order_id,
        "event_id": payload.event_id,
        "ticket_type_id": payload.ticket_type_id,
        "user_id": uid,
        "quantity": payload.quantity,
        "amount": total_amount,
        "currency": "INR",
        "provider": "razorpay",
        "status": "PENDING" if _razorpay_configured() else "AWAITING_PROVIDER_CONFIG",
        "idempotency_key": payload.idempotency_key,
        "razorpay_order_id": None,
        "razorpay_payment_id": None,
        "created_at": now,
        "updated_at": now,
    }
    res = db["payments"].insert_one(doc)
    doc["_id"] = res.inserted_id
    return {
        "success": True,
        "payment": _serialize_payment(doc),
        "provider_configured": _razorpay_configured(),
    }


@router.post("/verify")
def verify_payment(
    request: Request,
    payload: PaymentVerifyRequest,
    user: dict = Depends(get_current_user),
):
    secret = os.getenv("RAZORPAY_KEY_SECRET", "")
    if not secret:
        raise HTTPException(
            status_code=503,
            detail="Payment verification unavailable: RAZORPAY_KEY_SECRET is not configured.",
        )

    db = request.app.state.db
    payment = db["payments"].find_one({"order_id": payload.order_id})
    if not payment:
        raise HTTPException(status_code=404, detail="Payment order not found.")
    if payment.get("user_id") != _user_id(user) and not _is_admin(user):
        raise HTTPException(status_code=403, detail="Not authorized to verify this payment.")

    if payment.get("status") == "VERIFIED":
        return {"success": True, "payment": _serialize_payment(payment), "already_verified": True}

    if not verify_razorpay_signature(
        payload.razorpay_order_id,
        payload.razorpay_payment_id,
        payload.razorpay_signature,
        secret,
    ):
        db["payments"].update_one(
            {"_id": payment["_id"]},
            {"$set": {"status": "FAILED", "updated_at": datetime.now(timezone.utc)}},
        )
        raise HTTPException(status_code=400, detail="Invalid payment signature.")

    now = datetime.now(timezone.utc)
    db["payments"].update_one(
        {"_id": payment["_id"]},
        {
            "$set": {
                "status": "VERIFIED",
                "razorpay_order_id": payload.razorpay_order_id,
                "razorpay_payment_id": payload.razorpay_payment_id,
                "verified_at": now,
                "updated_at": now,
            }
        },
    )
    updated = db["payments"].find_one({"_id": payment["_id"]})
    return {"success": True, "payment": _serialize_payment(updated)}


@router.post("/webhook")
async def payment_webhook(
    request: Request,
    x_razorpay_signature: Optional[str] = Header(default=None),
    x_razorpay_event_id: Optional[str] = Header(default=None),
):
    secret = os.getenv("RAZORPAY_WEBHOOK_SECRET", "")
    if not secret:
        raise HTTPException(status_code=503, detail="Webhook secret is not configured.")

    raw_body = await request.body()
    expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    if not x_razorpay_signature or not hmac.compare_digest(expected, x_razorpay_signature):
        raise HTTPException(status_code=401, detail="Invalid webhook signature.")

    db = request.app.state.db
    event_key = x_razorpay_event_id or hashlib.sha256(raw_body).hexdigest()
    try:
        db["payment_webhook_events"].insert_one(
            {"event_id": event_key, "received_at": datetime.now(timezone.utc)}
        )
    except DuplicateKeyError:
        return {"success": True, "duplicate": True}

    return {"success": True, "duplicate": False}


@router.get("/my")
def my_payments(
    request: Request,
    user: dict = Depends(get_current_user),
):
    db = request.app.state.db
    docs = list(db["payments"].find({"user_id": _user_id(user)}).sort("created_at", -1))
    return {"success": True, "payments": [_serialize_payment(d) for d in docs], "total": len(docs)}


@router.post("/refunds", status_code=201)
def request_refund(
    request: Request,
    payload: RefundRequestCreate,
    user: dict = Depends(get_current_user),
):
    if not ObjectId.is_valid(payload.payment_id):
        raise HTTPException(status_code=400, detail="Invalid payment ID.")
    db = request.app.state.db
    payment = db["payments"].find_one({"_id": ObjectId(payload.payment_id)})
    if not payment:
        raise HTTPException(status_code=404, detail="Payment not found.")
    if payment.get("user_id") != _user_id(user) and not _is_admin(user):
        raise HTTPException(status_code=403, detail="Not authorized to request a refund for this payment.")
    if payment.get("status") != "VERIFIED":
        raise HTTPException(status_code=409, detail="Only verified payments are eligible for refunds.")

    if db["refunds"].find_one({"payment_id": payload.payment_id, "status": {"$in": ["PENDING_REVIEW", "APPROVED_PENDING_PAYOUT", "COMPLETED"]}}):
        raise HTTPException(status_code=409, detail="A refund request already exists for this payment.")

    now = datetime.now(timezone.utc)
    doc = {
        "payment_id": payload.payment_id,
        "event_id": payment.get("event_id", ""),
        "user_id": payment.get("user_id", ""),
        "amount": float(payment.get("amount") or 0),
        "reason": payload.reason,
        "status": "PENDING_REVIEW",
        "review_note": "",
        "created_at": now,
        "updated_at": now,
    }
    res = db["refunds"].insert_one(doc)
    doc["_id"] = res.inserted_id
    return {"success": True, "refund": _serialize_refund(doc)}


@router.get("/refunds/my")
def my_refunds(
    request: Request,
    user: dict = Depends(get_current_user),
):
    db = request.app.state.db
    docs = list(db["refunds"].find({"user_id": _user_id(user)}).sort("created_at", -1))
    return {"success": True, "refunds": [_serialize_refund(d) for d in docs], "total": len(docs)}


@router.patch("/refunds/{refund_id}/review")
def review_refund(
    request: Request,
    refund_id: str,
    payload: RefundReviewRequest,
    user: dict = Depends(get_current_user),
):
    if not _is_admin(user):
        raise HTTPException(status_code=403, detail="Only administrators can review refund requests.")
    if not ObjectId.is_valid(refund_id):
        raise HTTPException(status_code=400, detail="Invalid refund ID.")

    db = request.app.state.db
    refund = db["refunds"].find_one({"_id": ObjectId(refund_id)})
    if not refund:
        raise HTTPException(status_code=404, detail="Refund request not found.")
    if refund.get("status") != "PENDING_REVIEW":
        raise HTTPException(status_code=409, detail="Refund request has already been reviewed.")

    # Never mark COMPLETED without real provider confirmation.
    next_status = "APPROVED_PENDING_PAYOUT" if payload.decision == "APPROVE" else "REJECTED"
    now = datetime.now(timezone.utc)
    db["refunds"].update_one(
        {"_id": refund["_id"]},
        {
            "$set": {
                "status": next_status,
                "review_note": payload.note,
                "reviewed_by": _user_id(user),
                "updated_at": now,
            }
        },
    )
    return {
        "success": True,
        "refund": _serialize_refund(db["refunds"].find_one({"_id": refund["_id"]})),
    }
