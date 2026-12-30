
from datetime import datetime, timezone, timedelta
import re
from typing import Optional

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from pymongo.errors import DuplicateKeyError

from routes.auth import get_current_user


router = APIRouter(prefix="/api/venues", tags=["Venues"])


# ---------------------------------------------------------
# REQUEST MODEL
# ---------------------------------------------------------

class VenueData(BaseModel):
    model_config = ConfigDict(
        str_strip_whitespace=True,
        extra="ignore",
    )

    name: str = Field(..., min_length=1, max_length=150)
    address: str = ""
    city: str = ""
    state: str = ""
    country: str = ""
    postal_code: str = ""
    capacity: int = Field(default=0, ge=0)
    cost_per_day: float = Field(
        default=0,
        ge=0,
        allow_inf_nan=False,
    )


# ---------------------------------------------------------
# AUTHORIZATION
# ---------------------------------------------------------

def require_admin_or_organizer(
    user: dict = Depends(get_current_user),
) -> dict:
    if user.get("role") not in ("Admin", "Organizer"):
        raise HTTPException(
            status_code=403,
            detail="You are not allowed to perform this action.",
        )

    return user


# ---------------------------------------------------------
# DATABASE HELPERS
# ---------------------------------------------------------

def get_venues_collection(request: Request):
    return request.app.state.db["venues"]


def get_events_collection(request: Request):
    return request.app.state.db["events"]


# ---------------------------------------------------------
# SERIALIZATION
# ---------------------------------------------------------

def serialize_venue(venue: dict) -> dict:
    result = dict(venue)

    venue_id = result.pop("_id", result.get("id"))

    result["id"] = (
        str(venue_id)
        if venue_id is not None
        else None
    )

    for field in ("created_at", "updated_at"):
        value = result.get(field)

        if isinstance(value, datetime):
            result[field] = value.isoformat()

    return result


# ---------------------------------------------------------
# VENUE LOOKUP
# ---------------------------------------------------------

def get_venue_or_404(collection, venue_id: str) -> dict:
    if not ObjectId.is_valid(venue_id):
        raise HTTPException(
            status_code=400,
            detail="Invalid venue ID.",
        )

    venue = collection.find_one(
        {"_id": ObjectId(venue_id)}
    )

    if not venue:
        raise HTTPException(
            status_code=404,
            detail="Venue not found.",
        )

    return venue


# ---------------------------------------------------------
# VENUE BOOKING STATUS
# ---------------------------------------------------------

def get_booked_venue_ids(request: Request) -> set[str]:
    """
    Calculate booked venues from actual event records.

    A venue is booked when it has at least one event that:
    1. Is not cancelled.
    2. Is not explicitly completed.
    3. Has not reached its end date and time.

    All event dates and times are interpreted in IST.
    """

    events_collection = get_events_collection(request)

    # India Standard Time (UTC + 05:30).
    ist = timezone(timedelta(hours=5, minutes=30))

    now = datetime.now(ist).replace(tzinfo=None)

    booked_venue_ids = set()

    events = events_collection.find(
        {},
        {
            "venue_id": 1,
            "event_date": 1,
            "date": 1,
            "end_date": 1,
            "end_time": 1,
            "status": 1,
        },
    )

    for event in events:

        venue_id = event.get("venue_id")

        if venue_id is None:
            continue

        venue_id = str(venue_id).strip()

        if not venue_id:
            continue

        status = str(
            event.get("status") or "Scheduled"
        ).strip().lower()

        # Cancelled and completed events do not reserve venues.
        if status in {
            "cancelled",
            "canceled",
            "completed",
        }:
            continue

        event_date = (
            event.get("event_date")
            or event.get("date")
        )

        end_date = (
            event.get("end_date")
            or event_date
        )

        end_time = event.get("end_time") or "16:00"

        try:
            event_end = datetime.strptime(
                f"{end_date} {end_time}",
                "%Y-%m-%d %H:%M",
            )

        except (ValueError, TypeError):
            # Ignore malformed legacy event records.
            continue

        # Future and currently running events reserve the venue.
        if event_end > now:
            booked_venue_ids.add(venue_id)

    return booked_venue_ids


def add_venue_availability(
    venue: dict,
    booked_venue_ids: set[str],
) -> dict:
    """
    Attach availability fields to the serialized venue.
    """

    serialized = serialize_venue(venue)

    venue_id = serialized.get("id")

    availability = (
        "Booked"
        if str(venue_id) in booked_venue_ids
        else "Available"
    )

    serialized["availability"] = availability
    serialized["availability_status"] = availability

    return serialized


# ---------------------------------------------------------
# VALIDATION
# ---------------------------------------------------------

def validate_venue(data: VenueData) -> dict:
    venue = data.model_dump()

    if not venue["name"].strip():
        raise HTTPException(
            status_code=400,
            detail="Venue name is required.",
        )

    text_fields = [
        ("address", "Address"),
        ("city", "City"),
        ("state", "State"),
        ("country", "Country"),
        ("postal_code", "Postal code"),
    ]

    for field, label in text_fields:
        value = venue[field]

        if not isinstance(value, str):
            raise HTTPException(
                status_code=400,
                detail=f"{label} must be text.",
            )

        venue[field] = value.strip()

    venue["name"] = venue["name"].strip()

    if venue["capacity"] < 0:
        raise HTTPException(
            status_code=400,
            detail="Capacity must be a non-negative whole number.",
        )

    if venue["cost_per_day"] < 0:
        raise HTTPException(
            status_code=400,
            detail="Venue cost must be a non-negative number.",
        )

    return venue


# ---------------------------------------------------------
# DUPLICATE VENUE VALIDATION
# ---------------------------------------------------------

def ensure_unique_venue_name(
    collection,
    name: str,
    exclude_id: ObjectId | None = None,
) -> None:

    query = {
        "name": {
            "$regex": f"^{re.escape(name)}$",
            "$options": "i",
        }
    }

    if exclude_id is not None:
        query["_id"] = {"$ne": exclude_id}

    if collection.find_one(query):
        raise HTTPException(
            status_code=409,
            detail="A venue with this name already exists.",
        )


# ---------------------------------------------------------
# GET ALL VENUES
# GET /api/venues/
# ---------------------------------------------------------

@router.get("/")
def get_venues(
    request: Request,
    user: dict = Depends(get_current_user),
):

    collection = get_venues_collection(request)

    booked_venue_ids = get_booked_venue_ids(request)

    venues = collection.find().sort("name", 1)

    return [
        add_venue_availability(
            venue,
            booked_venue_ids,
        )
        for venue in venues
    ]


# ---------------------------------------------------------
# CHECK VENUE AVAILABILITY FOR DATE/TIME SLOT
# GET /api/venues/availability
# ---------------------------------------------------------

@router.get("/availability")
def check_venue_availability_slot(
    request: Request,
    venue_id: str,
    event_date: str,
    end_date: Optional[str] = None,
    start_time: str = "10:00",
    end_time: str = "16:00",
    exclude_event_id: Optional[str] = None,
    user: dict = Depends(get_current_user),
):
    """Check whether a venue is available for a specific date/time range."""
    collection = get_venues_collection(request)
    venue = get_venue_or_404(collection, venue_id)

    events_col = get_events_collection(request)
    req_start_date = str(event_date or "")[:10]
    req_end_date = str(end_date or req_start_date)[:10]

    def _to_min(t: str) -> int:
        parts = str(t or "00:00").split(":")
        try:
            return int(parts[0]) * 60 + int(parts[1])
        except (ValueError, IndexError):
            return 0

    req_start_min = _to_min(start_time)
    req_end_min = _to_min(end_time)

    conflicts = []
    for ev in events_col.find({"venue_id": str(venue["_id"])}):
        if exclude_event_id and str(ev.get("_id")) == str(exclude_event_id):
            continue
        status = str(ev.get("status") or "").strip().lower()
        lifecycle = str(ev.get("lifecycle_status") or "").strip().upper()
        if status in {"cancelled", "canceled"} or lifecycle == "CANCELLED":
            continue
        ev_start_date = str(ev.get("event_date") or ev.get("date") or "")[:10]
        ev_end_date = str(ev.get("end_date") or ev_start_date)[:10]
        if not ev_start_date:
            continue
        # Date overlap check
        if req_end_date < ev_start_date or req_start_date > ev_end_date:
            continue
        # Time overlap check
        ev_start_min = _to_min(ev.get("start_time") or "10:00")
        ev_end_min = _to_min(ev.get("end_time") or "16:00")
        if req_start_min < ev_end_min and req_end_min > ev_start_min:
            conflicts.append(
                {
                    "event_id": str(ev["_id"]),
                    "name": ev.get("name") or "Untitled Event",
                    "event_date": ev_start_date,
                    "end_date": ev_end_date,
                    "start_time": ev.get("start_time") or "10:00",
                    "end_time": ev.get("end_time") or "16:00",
                }
            )

    return {
        "success": True,
        "venue_id": str(venue["_id"]),
        "venue_name": venue.get("name") or venue.get("venue_name") or "",
        "capacity": int(venue.get("capacity") or 0),
        "available": len(conflicts) == 0,
        "conflicts": conflicts,
    }


# ---------------------------------------------------------
# GET ONE VENUE
# GET /api/venues/{venue_id}
# ---------------------------------------------------------

@router.get("/{venue_id}")
def get_venue(
    venue_id: str,
    request: Request,
    user: dict = Depends(get_current_user),
):

    collection = get_venues_collection(request)

    venue = get_venue_or_404(
        collection,
        venue_id,
    )

    booked_venue_ids = get_booked_venue_ids(request)

    return add_venue_availability(
        venue,
        booked_venue_ids,
    )


# ---------------------------------------------------------
# CREATE VENUE
# POST /api/venues/
# ---------------------------------------------------------

@router.post("/", status_code=201)
def create_venue(
    data: VenueData,
    request: Request,
    user: dict = Depends(require_admin_or_organizer),
):

    collection = get_venues_collection(request)

    venue = validate_venue(data)

    ensure_unique_venue_name(
        collection,
        venue["name"],
    )

    venue["created_at"] = datetime.now(timezone.utc)

    try:
        result = collection.insert_one(venue)

    except DuplicateKeyError:
        raise HTTPException(
            status_code=409,
            detail="A venue with this name already exists.",
        )

    return {
        "message": "Venue created successfully.",
        "id": str(result.inserted_id),
    }


# ---------------------------------------------------------
# UPDATE VENUE
# PUT /api/venues/{venue_id}
# ---------------------------------------------------------

@router.put("/{venue_id}")
def update_venue(
    venue_id: str,
    data: VenueData,
    request: Request,
    user: dict = Depends(require_admin_or_organizer),
):

    collection = get_venues_collection(request)

    existing = get_venue_or_404(
        collection,
        venue_id,
    )

    venue = validate_venue(data)

    ensure_unique_venue_name(
        collection,
        venue["name"],
        exclude_id=existing["_id"],
    )

    venue["updated_at"] = datetime.now(timezone.utc)

    if existing.get("created_at") is not None:
        venue["created_at"] = existing["created_at"]

    try:
        collection.update_one(
            {"_id": existing["_id"]},
            {"$set": venue},
        )

    except DuplicateKeyError:
        raise HTTPException(
            status_code=409,
            detail="A venue with this name already exists.",
        )

    return {
        "message": "Venue updated successfully.",
    }


# ---------------------------------------------------------
# DELETE VENUE
# DELETE /api/venues/{venue_id}
# ---------------------------------------------------------

@router.delete("/{venue_id}")
def delete_venue(
    venue_id: str,
    request: Request,
    user: dict = Depends(require_admin_or_organizer),
):

    collection = get_venues_collection(request)

    existing = get_venue_or_404(
        collection,
        venue_id,
    )

    # Protect venues assigned to active/upcoming events.
    booked_venue_ids = get_booked_venue_ids(request)

    if str(venue_id) in booked_venue_ids:
        raise HTTPException(
            status_code=409,
            detail=(
                "This venue cannot be deleted because it is "
                "assigned to an active or upcoming event."
            ),
        )

    result = collection.delete_one(
        {"_id": existing["_id"]}
    )

    if result.deleted_count == 0:
        raise HTTPException(
            status_code=404,
            detail="Venue not found.",
        )

    return {
        "message": "Venue deleted successfully.",
    }
