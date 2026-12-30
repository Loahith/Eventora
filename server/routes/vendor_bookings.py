# server/routes/vendor_bookings.py

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Literal, Optional

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from routes.auth import get_current_user

router = APIRouter(prefix="/api/vendor-bookings", tags=["Vendor Bookings & Quotations"])

BOOKING_TRANSITIONS = {
    "REQUESTED": {"QUOTATION_SENT", "REJECTED", "CANCELLED"},
    "QUOTATION_SENT": {"ACCEPTED", "REJECTED", "CANCELLED", "EXPIRED"},
    "ACCEPTED": {"CONFIRMED", "CANCELLED"},
    "CONFIRMED": {"IN_PROGRESS", "COMPLETED", "CANCELLED"},
    "IN_PROGRESS": {"COMPLETED", "CANCELLED"},
    "COMPLETED": set(),
    "REJECTED": set(),
    "CANCELLED": set(),
    "EXPIRED": set(),
}


def _dec(value) -> Decimal:
    try:
        return Decimal(str(value or "0")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError, TypeError):
        return Decimal("0.00")


def _norm_role(user: dict) -> str:
    return str(user.get("role") or "").strip().lower()


def _user_id(user: dict) -> str:
    return str(user.get("_id") or user.get("id") or "")


def _is_admin(user: dict) -> bool:
    return _norm_role(user) in {"admin", "administrator"}


def _is_organizer(user: dict) -> bool:
    return _norm_role(user) == "organizer"


def _is_vendor(user: dict) -> bool:
    return _norm_role(user) == "vendor"


def _audit(db, user: dict, action: str, target_id: str, details: dict):
    db["financial_audit_logs"].insert_one(
        {
            "action": action,
            "target_type": "vendor_booking",
            "target_id": target_id,
            "actor_id": _user_id(user),
            "actor_role": user.get("role", ""),
            "details": details,
            "created_at": datetime.now(timezone.utc),
        }
    )


def _serialize_booking(doc: dict) -> dict:
    return {
        "id": str(doc["_id"]),
        "event_id": doc.get("event_id", ""),
        "event_name": doc.get("event_name", ""),
        "organizer_id": doc.get("organizer_id", ""),
        "vendor_id": doc.get("vendor_id", ""),
        "vendor_user_id": doc.get("vendor_user_id", ""),
        "vendor_name": doc.get("vendor_name", ""),
        "service_category": doc.get("service_category", ""),
        "event_date": doc.get("event_date", ""),
        "start_time": doc.get("start_time", "10:00"),
        "end_time": doc.get("end_time", "16:00"),
        "notes": doc.get("notes", ""),
        "status": doc.get("status", "REQUESTED"),
        "quoted_amount": str(_dec(doc.get("quoted_amount"))),
        "currency": doc.get("currency", "INR"),
        "quotation_notes": doc.get("quotation_notes", ""),
        "history": doc.get("history", []),
        "created_at": doc["created_at"].isoformat()
        if isinstance(doc.get("created_at"), datetime)
        else doc.get("created_at"),
    }


def _to_min(t: str) -> int:
    try:
        h, m = str(t or "00:00").split(":")[:2]
        return int(h) * 60 + int(m)
    except (ValueError, IndexError):
        return 0


class BookingCreateRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    event_id: str
    vendor_id: str
    service_category: str = Field(default="Other", max_length=100)
    event_date: Optional[str] = None
    start_time: str = "10:00"
    end_time: str = "16:00"
    notes: str = Field(default="", max_length=1000)


class QuotationRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    quoted_amount: float = Field(..., ge=0)
    currency: str = Field(default="INR", min_length=3, max_length=3)
    notes: str = Field(default="", max_length=1000)


class BookingRespondRequest(BaseModel):
    decision: Literal["ACCEPT", "REJECT"]
    note: str = Field(default="", max_length=500)


class BookingTransitionRequest(BaseModel):
    target_status: Literal["CONFIRMED", "IN_PROGRESS", "COMPLETED", "CANCELLED"]
    note: str = Field(default="", max_length=500)


class VendorReviewRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    rating: int = Field(..., ge=1, le=5)
    comment: str = Field(default="", max_length=1000)


def _find_booking(db, booking_id: str) -> dict:
    if not ObjectId.is_valid(booking_id):
        raise HTTPException(status_code=400, detail="Invalid booking ID.")
    doc = db["vendor_bookings"].find_one({"_id": ObjectId(booking_id)})
    if not doc:
        raise HTTPException(status_code=404, detail="Booking not found.")
    return doc


@router.post("/", status_code=201)
def create_booking_request(
    request: Request,
    payload: BookingCreateRequest,
    user: dict = Depends(get_current_user),
):
    if not (_is_admin(user) or _is_organizer(user)):
        raise HTTPException(status_code=403, detail="Only organizers and admins can request vendor bookings.")
    if not ObjectId.is_valid(payload.event_id) or not ObjectId.is_valid(payload.vendor_id):
        raise HTTPException(status_code=400, detail="Invalid event or vendor ID.")

    db = request.app.state.db
    event = db["events"].find_one({"_id": ObjectId(payload.event_id)})
    if not event:
        raise HTTPException(status_code=404, detail="Event not found.")
    if not _is_admin(user):
        owner = str(event.get("organizer_id") or event.get("created_by") or "")
        if owner != _user_id(user):
            raise HTTPException(status_code=403, detail="You can only book vendors for your own events.")

    vendor = db["vendors"].find_one({"_id": ObjectId(payload.vendor_id)})
    if not vendor:
        raise HTTPException(status_code=404, detail="Vendor not found.")

    ev_date = str(payload.event_date or event.get("event_date") or event.get("date") or "")[:10]
    now = datetime.now(timezone.utc)
    doc = {
        "event_id": payload.event_id,
        "event_name": event.get("name") or "Event",
        "organizer_id": _user_id(user),
        "vendor_id": payload.vendor_id,
        "vendor_user_id": str(vendor.get("user_id") or ""),
        "vendor_name": vendor.get("business_name") or vendor.get("name") or "Vendor",
        "service_category": payload.service_category or vendor.get("category") or "Other",
        "event_date": ev_date,
        "start_time": payload.start_time,
        "end_time": payload.end_time,
        "notes": payload.notes,
        "status": "REQUESTED",
        "quoted_amount": "0.00",
        "currency": "INR",
        "quotation_notes": "",
        "history": [
            {
                "action": "REQUESTED",
                "actor_id": _user_id(user),
                "timestamp": now.isoformat(),
                "note": payload.notes,
            }
        ],
        "created_at": now,
        "updated_at": now,
    }
    res = db["vendor_bookings"].insert_one(doc)
    doc["_id"] = res.inserted_id
    return {"success": True, "booking": _serialize_booking(doc)}


@router.get("/my")
def list_my_bookings(
    request: Request,
    user: dict = Depends(get_current_user),
):
    db = request.app.state.db
    uid = _user_id(user)
    if _is_admin(user):
        query = {}
    elif _is_organizer(user):
        query = {"organizer_id": uid}
    elif _is_vendor(user):
        query = {"vendor_user_id": uid}
    else:
        raise HTTPException(status_code=403, detail="Not authorized to view vendor bookings.")

    docs = list(db["vendor_bookings"].find(query).sort("created_at", -1))
    return {"success": True, "bookings": [_serialize_booking(d) for d in docs], "total": len(docs)}


@router.post("/{booking_id}/quote")
def submit_quotation(
    request: Request,
    booking_id: str,
    payload: QuotationRequest,
    user: dict = Depends(get_current_user),
):
    db = request.app.state.db
    booking = _find_booking(db, booking_id)
    if not _is_admin(user) and booking.get("vendor_user_id") != _user_id(user):
        raise HTTPException(status_code=403, detail="Only the assigned vendor can send a quotation.")
    if booking.get("status") != "REQUESTED":
        raise HTTPException(status_code=409, detail="Quotation can only be sent for REQUESTED bookings.")

    amount_str = str(_dec(payload.quoted_amount))
    now = datetime.now(timezone.utc)
    db["vendor_bookings"].update_one(
        {"_id": booking["_id"]},
        {
            "$set": {
                "status": "QUOTATION_SENT",
                "quoted_amount": amount_str,
                "currency": payload.currency.upper(),
                "quotation_notes": payload.notes,
                "updated_at": now,
            },
            "$push": {
                "history": {
                    "action": "QUOTATION_SENT",
                    "actor_id": _user_id(user),
                    "amount": amount_str,
                    "timestamp": now.isoformat(),
                    "note": payload.notes,
                }
            },
        },
    )
    _audit(db, user, "QUOTATION_SENT", booking_id, {"amount": amount_str, "currency": payload.currency.upper()})
    return {"success": True, "booking": _serialize_booking(db["vendor_bookings"].find_one({"_id": booking["_id"]}))}


@router.post("/{booking_id}/respond")
def respond_to_quotation(
    request: Request,
    booking_id: str,
    payload: BookingRespondRequest,
    user: dict = Depends(get_current_user),
):
    db = request.app.state.db
    booking = _find_booking(db, booking_id)
    if not _is_admin(user) and booking.get("organizer_id") != _user_id(user):
        raise HTTPException(status_code=403, detail="Only the owning organizer can respond to this quotation.")
    if booking.get("status") != "QUOTATION_SENT":
        raise HTTPException(status_code=409, detail="Booking does not have a pending quotation.")

    next_status = "ACCEPTED" if payload.decision == "ACCEPT" else "REJECTED"
    now = datetime.now(timezone.utc)
    db["vendor_bookings"].update_one(
        {"_id": booking["_id"]},
        {
            "$set": {"status": next_status, "updated_at": now},
            "$push": {
                "history": {
                    "action": next_status,
                    "actor_id": _user_id(user),
                    "timestamp": now.isoformat(),
                    "note": payload.note,
                }
            },
        },
    )
    _audit(db, user, f"BOOKING_{next_status}", booking_id, {"amount": booking.get("quoted_amount")})
    return {"success": True, "booking": _serialize_booking(db["vendor_bookings"].find_one({"_id": booking["_id"]}))}


@router.post("/{booking_id}/transition")
def transition_booking(
    request: Request,
    booking_id: str,
    payload: BookingTransitionRequest,
    user: dict = Depends(get_current_user),
):
    db = request.app.state.db
    booking = _find_booking(db, booking_id)
    uid = _user_id(user)
    if not (_is_admin(user) or booking.get("organizer_id") == uid or booking.get("vendor_user_id") == uid):
        raise HTTPException(status_code=403, detail="Not authorized to update this booking.")

    current = booking.get("status", "REQUESTED")
    if payload.target_status not in BOOKING_TRANSITIONS.get(current, set()):
        raise HTTPException(
            status_code=409,
            detail=f"Cannot transition booking from {current} to {payload.target_status}.",
        )

    # Prevent overlapping CONFIRMED bookings for the same vendor
    if payload.target_status == "CONFIRMED" and booking.get("event_date"):
        s_min = _to_min(booking.get("start_time"))
        e_min = _to_min(booking.get("end_time"))
        for other in db["vendor_bookings"].find(
            {
                "vendor_id": booking["vendor_id"],
                "event_date": booking["event_date"],
                "status": {"$in": ["CONFIRMED", "IN_PROGRESS"]},
                "_id": {"$ne": booking["_id"]},
            }
        ):
            os_min = _to_min(other.get("start_time"))
            oe_min = _to_min(other.get("end_time"))
            if s_min < oe_min and e_min > os_min:
                raise HTTPException(
                    status_code=409,
                    detail="Vendor already has an overlapping confirmed booking on this date and time.",
                )

    now = datetime.now(timezone.utc)
    db["vendor_bookings"].update_one(
        {"_id": booking["_id"]},
        {
            "$set": {"status": payload.target_status, "updated_at": now},
            "$push": {
                "history": {
                    "action": payload.target_status,
                    "actor_id": uid,
                    "timestamp": now.isoformat(),
                    "note": payload.note,
                }
            },
        },
    )
    _audit(db, user, f"BOOKING_{payload.target_status}", booking_id, {"from": current})
    return {"success": True, "booking": _serialize_booking(db["vendor_bookings"].find_one({"_id": booking["_id"]}))}


@router.post("/vendors/{vendor_id}/reviews", status_code=201)
def submit_vendor_review(
    request: Request,
    vendor_id: str,
    payload: VendorReviewRequest,
    user: dict = Depends(get_current_user),
):
    if not (_is_admin(user) or _is_organizer(user)):
        raise HTTPException(status_code=403, detail="Only organizers and admins can review vendors.")
    if not ObjectId.is_valid(vendor_id):
        raise HTTPException(status_code=400, detail="Invalid vendor ID.")
    db = request.app.state.db
    if not db["vendors"].find_one({"_id": ObjectId(vendor_id)}):
        raise HTTPException(status_code=404, detail="Vendor not found.")

    doc = {
        "vendor_id": vendor_id,
        "reviewer_id": _user_id(user),
        "reviewer_name": user.get("name", ""),
        "rating": payload.rating,
        "comment": payload.comment,
        "created_at": datetime.now(timezone.utc),
    }
    res = db["vendor_reviews"].insert_one(doc)
    doc["_id"] = res.inserted_id
    return {
        "success": True,
        "review": {
            "id": str(doc["_id"]),
            "vendor_id": vendor_id,
            "reviewer_name": doc["reviewer_name"],
            "rating": doc["rating"],
            "comment": doc["comment"],
        },
    }


@router.get("/vendors/{vendor_id}/reviews")
def list_vendor_reviews(request: Request, vendor_id: str):
    db = request.app.state.db
    docs = list(db["vendor_reviews"].find({"vendor_id": vendor_id}).sort("created_at", -1))
    avg = round(sum(d.get("rating", 0) for d in docs) / len(docs), 2) if docs else 0.0
    return {
        "success": True,
        "average_rating": avg,
        "count": len(docs),
        "reviews": [
            {
                "id": str(d["_id"]),
                "reviewer_name": d.get("reviewer_name", ""),
                "rating": int(d.get("rating", 0)),
                "comment": d.get("comment", ""),
            }
            for d in docs
        ],
    }
