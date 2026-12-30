# server/routes/ticket_types.py

from datetime import datetime, timezone
from typing import Optional

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from pymongo import ReturnDocument

from routes.auth import get_current_user

router = APIRouter(prefix="/api/ticket-types", tags=["Ticket Types"])


class TicketTypeCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    event_id: str
    name: str = Field(..., min_length=2, max_length=80)
    description: str = Field(default="", max_length=500)
    price: float = Field(default=0, ge=0)
    total_quantity: int = Field(..., ge=1, le=1000000)
    sale_start: Optional[str] = None
    sale_end: Optional[str] = None
    min_quantity: int = Field(default=1, ge=1, le=100)
    max_quantity: int = Field(default=10, ge=1, le=100)
    is_active: bool = True
    is_refundable: bool = False


class TicketTypeUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: Optional[str] = Field(default=None, min_length=2, max_length=80)
    description: Optional[str] = Field(default=None, max_length=500)
    price: Optional[float] = Field(default=None, ge=0)
    total_quantity: Optional[int] = Field(default=None, ge=1, le=1000000)
    sale_start: Optional[str] = None
    sale_end: Optional[str] = None
    min_quantity: Optional[int] = Field(default=None, ge=1, le=100)
    max_quantity: Optional[int] = Field(default=None, ge=1, le=100)
    is_active: Optional[bool] = None
    is_refundable: Optional[bool] = None


class TicketTypeStatusToggle(BaseModel):
    is_active: bool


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
            detail="Only organizers and administrators can manage ticket types.",
        )
    owner = str(event.get("organizer_id") or event.get("created_by") or "")
    if owner != _user_id(user):
        raise HTTPException(
            status_code=403,
            detail="You can only manage ticket types for your own events.",
        )


def _find_event(db, event_id: str) -> dict:
    if not ObjectId.is_valid(event_id):
        raise HTTPException(status_code=400, detail="Invalid event ID.")
    event = db["events"].find_one({"_id": ObjectId(event_id)})
    if not event:
        raise HTTPException(status_code=404, detail="Event not found.")
    return event


def _find_ticket_type(db, ticket_type_id: str) -> dict:
    if not ObjectId.is_valid(ticket_type_id):
        raise HTTPException(status_code=400, detail="Invalid ticket type ID.")
    doc = db["ticket_types"].find_one({"_id": ObjectId(ticket_type_id)})
    if not doc:
        raise HTTPException(status_code=404, detail="Ticket type not found.")
    return doc


def _event_capacity(db, event: dict) -> int:
    try:
        cap = max(0, int(float(event.get("capacity") or 0)))
    except (TypeError, ValueError):
        cap = 0
    if cap > 0:
        return cap
    vid = str(event.get("venue_id") or "")
    if ObjectId.is_valid(vid):
        venue = db["venues"].find_one({"_id": ObjectId(vid)})
        if venue:
            try:
                return max(0, int(float(venue.get("capacity") or 0)))
            except (TypeError, ValueError):
                return 0
    return 0


def serialize_ticket_type(doc: dict) -> dict:
    return {
        "id": str(doc["_id"]),
        "event_id": str(doc.get("event_id", "")),
        "name": doc.get("name", ""),
        "description": doc.get("description", ""),
        "price": float(doc.get("price") or 0),
        "is_free": float(doc.get("price") or 0) == 0.0,
        "total_quantity": int(doc.get("total_quantity") or 0),
        "available_quantity": int(doc.get("available_quantity") or 0),
        "sold_quantity": int(doc.get("sold_quantity") or 0),
        "sale_start": doc.get("sale_start"),
        "sale_end": doc.get("sale_end"),
        "min_quantity": int(doc.get("min_quantity") or 1),
        "max_quantity": int(doc.get("max_quantity") or 10),
        "is_active": bool(doc.get("is_active", True)),
        "is_refundable": bool(doc.get("is_refundable", False)),
    }


def reserve_ticket_inventory(db, ticket_type_id: str, quantity: int) -> dict:
    """Atomically reserve ticket inventory to prevent overselling."""
    if quantity < 1:
        raise HTTPException(status_code=400, detail="Quantity must be at least 1.")
    if not ObjectId.is_valid(ticket_type_id):
        raise HTTPException(status_code=400, detail="Invalid ticket type ID.")

    updated = db["ticket_types"].find_one_and_update(
        {
            "_id": ObjectId(ticket_type_id),
            "is_active": True,
            "available_quantity": {"$gte": quantity},
        },
        {
            "$inc": {
                "available_quantity": -quantity,
                "sold_quantity": quantity,
            },
            "$set": {"updated_at": datetime.now(timezone.utc)},
        },
        return_document=ReturnDocument.AFTER,
    )
    if not updated:
        raise HTTPException(
            status_code=409,
            detail="Insufficient ticket inventory or ticket type is inactive.",
        )
    return updated


def release_ticket_inventory(db, ticket_type_id: str, quantity: int) -> None:
    """Safely release reserved ticket inventory on cancellation or rollback."""
    if quantity < 1 or not ObjectId.is_valid(ticket_type_id):
        return
    db["ticket_types"].update_one(
        {
            "_id": ObjectId(ticket_type_id),
            "sold_quantity": {"$gte": quantity},
        },
        {
            "$inc": {
                "available_quantity": quantity,
                "sold_quantity": -quantity,
            },
            "$set": {"updated_at": datetime.now(timezone.utc)},
        },
    )


@router.get("/event/{event_id}")
def list_ticket_types_for_event(
    request: Request,
    event_id: str,
    include_inactive: bool = False,
):
    db = request.app.state.db
    _find_event(db, event_id)
    query = {"event_id": event_id}
    if not include_inactive:
        query["is_active"] = True
    docs = list(db["ticket_types"].find(query).sort("price", 1))
    return {
        "success": True,
        "ticket_types": [serialize_ticket_type(d) for d in docs],
        "total": len(docs),
    }


@router.post("/", status_code=201)
def create_ticket_type(
    request: Request,
    payload: TicketTypeCreate,
    user: dict = Depends(get_current_user),
):
    db = request.app.state.db
    event = _find_event(db, payload.event_id)
    _require_event_manager(event, user)

    if payload.min_quantity > payload.max_quantity:
        raise HTTPException(
            status_code=400,
            detail="Minimum purchase quantity cannot exceed maximum purchase quantity.",
        )

    # Prevent duplicate ticket names within the same event
    existing_dup = db["ticket_types"].find_one(
        {
            "event_id": payload.event_id,
            "name_lower": payload.name.lower(),
        }
    )
    if existing_dup:
        raise HTTPException(
            status_code=409,
            detail=f"Ticket type '{payload.name}' already exists for this event.",
        )

    # Enforce total ticket inventory <= event/venue capacity when capacity is set
    cap = _event_capacity(db, event)
    if cap > 0:
        allocated = sum(
            int(t.get("total_quantity") or 0)
            for t in db["ticket_types"].find({"event_id": payload.event_id})
        )
        if allocated + payload.total_quantity > cap:
            raise HTTPException(
                status_code=409,
                detail=(
                    f"Total ticket inventory ({allocated + payload.total_quantity}) "
                    f"exceeds event capacity ({cap})."
                ),
            )

    now = datetime.now(timezone.utc)
    doc = {
        "event_id": payload.event_id,
        "name": payload.name,
        "name_lower": payload.name.lower(),
        "description": payload.description,
        "price": round(float(payload.price), 2),
        "total_quantity": payload.total_quantity,
        "available_quantity": payload.total_quantity,
        "sold_quantity": 0,
        "sale_start": payload.sale_start,
        "sale_end": payload.sale_end,
        "min_quantity": payload.min_quantity,
        "max_quantity": payload.max_quantity,
        "is_active": payload.is_active,
        "is_refundable": payload.is_refundable,
        "created_by": _user_id(user),
        "created_at": now,
        "updated_at": now,
    }
    res = db["ticket_types"].insert_one(doc)
    doc["_id"] = res.inserted_id
    return {"success": True, "ticket_type": serialize_ticket_type(doc)}


@router.put("/{ticket_type_id}")
def update_ticket_type(
    request: Request,
    ticket_type_id: str,
    payload: TicketTypeUpdate,
    user: dict = Depends(get_current_user),
):
    db = request.app.state.db
    existing = _find_ticket_type(db, ticket_type_id)
    event = _find_event(db, existing["event_id"])
    _require_event_manager(event, user)

    updates = {"updated_at": datetime.now(timezone.utc)}
    if payload.name is not None:
        dup = db["ticket_types"].find_one(
            {
                "event_id": existing["event_id"],
                "name_lower": payload.name.lower(),
                "_id": {"$ne": existing["_id"]},
            }
        )
        if dup:
            raise HTTPException(status_code=409, detail="Ticket type name already exists.")
        updates["name"] = payload.name
        updates["name_lower"] = payload.name.lower()

    if payload.description is not None:
        updates["description"] = payload.description
    if payload.price is not None:
        updates["price"] = round(float(payload.price), 2)
    if payload.sale_start is not None:
        updates["sale_start"] = payload.sale_start
    if payload.sale_end is not None:
        updates["sale_end"] = payload.sale_end
    if payload.is_active is not None:
        updates["is_active"] = payload.is_active
    if payload.is_refundable is not None:
        updates["is_refundable"] = payload.is_refundable

    min_q = payload.min_quantity if payload.min_quantity is not None else existing.get("min_quantity", 1)
    max_q = payload.max_quantity if payload.max_quantity is not None else existing.get("max_quantity", 10)
    if min_q > max_q:
        raise HTTPException(status_code=400, detail="min_quantity cannot exceed max_quantity.")
    updates["min_quantity"] = min_q
    updates["max_quantity"] = max_q

    if payload.total_quantity is not None:
        sold = int(existing.get("sold_quantity") or 0)
        if payload.total_quantity < sold:
            raise HTTPException(
                status_code=409,
                detail=f"total_quantity ({payload.total_quantity}) cannot be less than sold tickets ({sold}).",
            )
        cap = _event_capacity(db, event)
        if cap > 0:
            other_total = sum(
                int(t.get("total_quantity") or 0)
                for t in db["ticket_types"].find(
                    {"event_id": existing["event_id"], "_id": {"$ne": existing["_id"]}}
                )
            )
            if other_total + payload.total_quantity > cap:
                raise HTTPException(
                    status_code=409,
                    detail="Updated ticket inventory exceeds event capacity.",
                )
        updates["total_quantity"] = payload.total_quantity
        updates["available_quantity"] = payload.total_quantity - sold

    db["ticket_types"].update_one({"_id": existing["_id"]}, {"$set": updates})
    return {
        "success": True,
        "ticket_type": serialize_ticket_type(db["ticket_types"].find_one({"_id": existing["_id"]})),
    }


@router.patch("/{ticket_type_id}/status")
def toggle_ticket_type_status(
    request: Request,
    ticket_type_id: str,
    payload: TicketTypeStatusToggle,
    user: dict = Depends(get_current_user),
):
    db = request.app.state.db
    existing = _find_ticket_type(db, ticket_type_id)
    event = _find_event(db, existing["event_id"])
    _require_event_manager(event, user)

    db["ticket_types"].update_one(
        {"_id": existing["_id"]},
        {"$set": {"is_active": payload.is_active, "updated_at": datetime.now(timezone.utc)}},
    )
    return {
        "success": True,
        "ticket_type": serialize_ticket_type(db["ticket_types"].find_one({"_id": existing["_id"]})),
    }


@router.delete("/{ticket_type_id}")
def delete_ticket_type(
    request: Request,
    ticket_type_id: str,
    user: dict = Depends(get_current_user),
):
    db = request.app.state.db
    existing = _find_ticket_type(db, ticket_type_id)
    event = _find_event(db, existing["event_id"])
    _require_event_manager(event, user)

    if int(existing.get("sold_quantity") or 0) > 0:
        raise HTTPException(
            status_code=409,
            detail="Cannot delete a ticket type that already has sold tickets. Deactivate it instead.",
        )

    db["ticket_types"].delete_one({"_id": existing["_id"]})
    return {"success": True, "message": "Ticket type deleted."}
