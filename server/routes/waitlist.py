# server/routes/waitlist.py

from datetime import datetime, timedelta, timezone
from typing import Optional

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError
from pydantic import BaseModel, ConfigDict, Field

from routes.auth import get_current_user
from .notifications import create_notification

router = APIRouter(prefix="/api/waitlist", tags=["Waitlist"])


class WaitlistJoinRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    event_id: str
    ticket_type_id: Optional[str] = None
    quantity: int = Field(default=1, ge=1, le=10)


class PromoteRequest(BaseModel):
    offer_hours: int = Field(default=24, ge=1, le=168)


def _norm_role(user: dict) -> str:
    return str(user.get("role") or "").strip().lower()


def _user_id(user: dict) -> str:
    return str(user.get("_id") or user.get("id") or "")


def _is_admin(user: dict) -> bool:
    return _norm_role(user) in {"admin", "administrator"}


def _require_event_manager(event: dict, user: dict):
    if _is_admin(user):
        return
    if _norm_role(user) != "organizer":
        raise HTTPException(
            status_code=403,
            detail="Only organizers and administrators can manage event waitlists.",
        )
    owner = str(event.get("organizer_id") or event.get("created_by") or "")
    if owner != _user_id(user):
        raise HTTPException(
            status_code=403,
            detail="You can only manage waitlists for your own events.",
        )


def _serialize_entry(doc: dict) -> dict:
    return {
        "id": str(doc["_id"]),
        "event_id": doc.get("event_id", ""),
        "event_name": doc.get("event_name", ""),
        "ticket_type_id": doc.get("ticket_type_id"),
        "user_id": doc.get("user_id", ""),
        "user_name": doc.get("user_name", ""),
        "user_email": doc.get("user_email", ""),
        "quantity": int(doc.get("quantity") or 1),
        "position": int(doc.get("position") or 0),
        "status": doc.get("status", "WAITING"),
        "joined_at": doc["joined_at"].isoformat()
        if isinstance(doc.get("joined_at"), datetime)
        else doc.get("joined_at"),
        "offer_expires_at": doc["offer_expires_at"].isoformat()
        if isinstance(doc.get("offer_expires_at"), datetime)
        else doc.get("offer_expires_at"),
    }


def _safe_notify(db, recipient_id: str, title: str, message: str, event_id: str):
    if not recipient_id:
        return
    try:
        create_notification(
            db,
            recipient_id=recipient_id,
            title=title,
            message=message,
            notification_type="waitlist",
            related_id=event_id,
        )
    except Exception:
        pass


@router.post("/join", status_code=201)
def join_waitlist(
    request: Request,
    payload: WaitlistJoinRequest,
    user: dict = Depends(get_current_user),
):
    if not ObjectId.is_valid(payload.event_id):
        raise HTTPException(status_code=400, detail="Invalid event ID.")
    db = request.app.state.db
    event = db["events"].find_one({"_id": ObjectId(payload.event_id)})
    if not event:
        raise HTTPException(status_code=404, detail="Event not found.")

    if str(event.get("lifecycle_status") or "").upper() == "CANCELLED":
        raise HTTPException(status_code=409, detail="Cannot join waitlist for a cancelled event.")

    uid = _user_id(user)
    col = db["waitlists"]
    if col.find_one(
        {
            "event_id": payload.event_id,
            "user_id": uid,
            "status": {"$in": ["WAITING", "OFFERED"]},
        }
    ):
        raise HTTPException(
            status_code=409,
            detail="You are already on the waitlist for this event.",
        )

    last = col.find_one(
        {"event_id": payload.event_id},
        sort=[("position", -1)],
    )
    next_position = int(last.get("position", 0)) + 1 if last else 1

    now = datetime.now(timezone.utc)
    doc = {
        "event_id": payload.event_id,
        "event_name": event.get("name") or "Event",
        "ticket_type_id": payload.ticket_type_id,
        "user_id": uid,
        "user_name": user.get("name", ""),
        "user_email": str(user.get("email", "")).strip().lower(),
        "quantity": payload.quantity,
        "position": next_position,
        "status": "WAITING",
        "joined_at": now,
        "offer_expires_at": None,
        "updated_at": now,
    }
    try:
        res = col.insert_one(doc)
    except DuplicateKeyError:
        raise HTTPException(
            status_code=409,
            detail="You are already on the waitlist for this event.",
        )
    doc["_id"] = res.inserted_id
    _safe_notify(
        db,
        uid,
        "Waitlist Joined",
        f"You joined the waitlist for '{doc['event_name']}' at position #{next_position}.",
        payload.event_id,
    )
    return {"success": True, "entry": _serialize_entry(doc)}


@router.get("/my")
def my_waitlist(
    request: Request,
    user: dict = Depends(get_current_user),
):
    db = request.app.state.db
    docs = list(
        db["waitlists"].find({"user_id": _user_id(user)}).sort("joined_at", -1)
    )
    return {
        "success": True,
        "entries": [_serialize_entry(d) for d in docs],
        "total": len(docs),
    }


@router.get("/event/{event_id}")
def list_event_waitlist(
    request: Request,
    event_id: str,
    user: dict = Depends(get_current_user),
):
    if not ObjectId.is_valid(event_id):
        raise HTTPException(status_code=400, detail="Invalid event ID.")
    db = request.app.state.db
    event = db["events"].find_one({"_id": ObjectId(event_id)})
    if not event:
        raise HTTPException(status_code=404, detail="Event not found.")
    _require_event_manager(event, user)

    docs = list(
        db["waitlists"].find({"event_id": event_id}).sort("position", 1)
    )
    return {
        "success": True,
        "entries": [_serialize_entry(d) for d in docs],
        "total": len(docs),
    }


@router.delete("/{entry_id}")
def leave_waitlist(
    request: Request,
    entry_id: str,
    user: dict = Depends(get_current_user),
):
    if not ObjectId.is_valid(entry_id):
        raise HTTPException(status_code=400, detail="Invalid waitlist entry ID.")
    db = request.app.state.db
    entry = db["waitlists"].find_one({"_id": ObjectId(entry_id)})
    if not entry:
        raise HTTPException(status_code=404, detail="Waitlist entry not found.")

    if entry.get("user_id") != _user_id(user) and not _is_admin(user):
        raise HTTPException(status_code=403, detail="You can only remove your own waitlist entry.")

    db["waitlists"].delete_one({"_id": entry["_id"]})
    return {"success": True, "message": "Removed from waitlist."}


@router.post("/event/{event_id}/promote")
def promote_next_waitlisted(
    request: Request,
    event_id: str,
    payload: PromoteRequest = PromoteRequest(),
    user: dict = Depends(get_current_user),
):
    """Atomically promote the next WAITING attendee to OFFERED with a deadline."""
    if not ObjectId.is_valid(event_id):
        raise HTTPException(status_code=400, detail="Invalid event ID.")
    db = request.app.state.db
    event = db["events"].find_one({"_id": ObjectId(event_id)})
    if not event:
        raise HTTPException(status_code=404, detail="Event not found.")
    _require_event_manager(event, user)

    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(hours=payload.offer_hours)

    # Atomic conditional update prevents concurrent duplicate promotion
    promoted = db["waitlists"].find_one_and_update(
        {"event_id": event_id, "status": "WAITING"},
        {
            "$set": {
                "status": "OFFERED",
                "offered_at": now,
                "offer_expires_at": expires_at,
                "updated_at": now,
            }
        },
        sort=[("position", 1)],
        return_document=ReturnDocument.AFTER,
    )
    if not promoted:
        raise HTTPException(status_code=404, detail="No waiting attendees left in queue.")

    _safe_notify(
        db,
        promoted["user_id"],
        "Waitlist Ticket Offer",
        f"A spot opened for '{promoted.get('event_name', 'Event')}'. Accept before {expires_at.isoformat()}.",
        event_id,
    )
    return {"success": True, "entry": _serialize_entry(promoted)}


@router.post("/{entry_id}/accept")
def accept_waitlist_offer(
    request: Request,
    entry_id: str,
    user: dict = Depends(get_current_user),
):
    if not ObjectId.is_valid(entry_id):
        raise HTTPException(status_code=400, detail="Invalid waitlist entry ID.")
    db = request.app.state.db
    entry = db["waitlists"].find_one({"_id": ObjectId(entry_id)})
    if not entry:
        raise HTTPException(status_code=404, detail="Waitlist entry not found.")
    if entry.get("user_id") != _user_id(user):
        raise HTTPException(status_code=403, detail="Not authorized to accept this offer.")
    if entry.get("status") != "OFFERED":
        raise HTTPException(status_code=409, detail="This waitlist entry does not have an active offer.")

    now = datetime.now(timezone.utc)
    expires_at = entry.get("offer_expires_at")
    if isinstance(expires_at, datetime):
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        if now > expires_at:
            db["waitlists"].update_one(
                {"_id": entry["_id"]},
                {"$set": {"status": "EXPIRED", "updated_at": now}},
            )
            raise HTTPException(status_code=409, detail="This waitlist offer has expired.")

    updated = db["waitlists"].find_one_and_update(
        {"_id": entry["_id"], "status": "OFFERED"},
        {"$set": {"status": "ACCEPTED", "accepted_at": now, "updated_at": now}},
        return_document=ReturnDocument.AFTER,
    )
    if not updated:
        raise HTTPException(status_code=409, detail="Offer is no longer available.")
    return {"success": True, "entry": _serialize_entry(updated)}


@router.post("/event/{event_id}/expire-offers")
def expire_overdue_offers(
    request: Request,
    event_id: str,
    auto_promote: bool = Query(default=False),
    user: dict = Depends(get_current_user),
):
    if not ObjectId.is_valid(event_id):
        raise HTTPException(status_code=400, detail="Invalid event ID.")
    db = request.app.state.db
    event = db["events"].find_one({"_id": ObjectId(event_id)})
    if not event:
        raise HTTPException(status_code=404, detail="Event not found.")
    _require_event_manager(event, user)

    now = datetime.now(timezone.utc)
    res = db["waitlists"].update_many(
        {
            "event_id": event_id,
            "status": "OFFERED",
            "offer_expires_at": {"$lte": now},
        },
        {"$set": {"status": "EXPIRED", "updated_at": now}},
    )

    promoted_entry = None
    if auto_promote and res.modified_count > 0:
        promoted = db["waitlists"].find_one_and_update(
            {"event_id": event_id, "status": "WAITING"},
            {
                "$set": {
                    "status": "OFFERED",
                    "offered_at": now,
                    "offer_expires_at": now + timedelta(hours=24),
                    "updated_at": now,
                }
            },
            sort=[("position", 1)],
            return_document=ReturnDocument.AFTER,
        )
        if promoted:
            promoted_entry = _serialize_entry(promoted)

    return {
        "success": True,
        "expired_count": res.modified_count,
        "promoted": promoted_entry,
    }
