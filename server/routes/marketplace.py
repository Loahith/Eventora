# server/routes/marketplace.py

import math
import re
from datetime import date, datetime, timezone
from typing import Optional

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pymongo.errors import DuplicateKeyError

from routes.auth import get_current_user

router = APIRouter(prefix="/api/marketplace", tags=["Public Marketplace"])

PUBLIC_STATES = {"PUBLISHED", "ONGOING"}


def _safe_int(value, default=0) -> int:
    try:
        return max(0, int(float(value or 0)))
    except (TypeError, ValueError):
        return default


def _safe_float(value, default=0.0) -> float:
    try:
        return max(0.0, float(value or 0))
    except (TypeError, ValueError):
        return default


def _effective_price(event: dict) -> float:
    if event.get("is_free") is True:
        return 0.0
    tickets = event.get("ticket_types")
    if isinstance(tickets, list) and tickets:
        prices = [_safe_float(t.get("price")) for t in tickets if isinstance(t, dict)]
        if prices:
            return min(prices)
    return _safe_float(event.get("price"))


def _compute_availability(event: dict, venue_capacity: int = 0) -> dict:
    registered = _safe_int(event.get("attendee_count"))
    capacity = _safe_int(event.get("capacity")) or venue_capacity
    if capacity <= 0:
        return {
            "capacity": 0,
            "registered": registered,
            "available_seats": None,
            "availability_status": "available",
        }
    remaining = max(0, capacity - registered)
    if remaining == 0:
        status = "sold_out"
    elif remaining <= max(5, math.ceil(capacity * 0.15)):
        status = "limited"
    else:
        status = "available"
    return {
        "capacity": capacity,
        "registered": registered,
        "available_seats": remaining,
        "availability_status": status,
    }


def _serialize_public_event(
    event: dict,
    venue_map: dict,
    organizer_map: dict,
    bookmarked_ids: Optional[set[str]] = None,
) -> dict:
    event_id = str(event["_id"])
    venue_id = str(event.get("venue_id") or "")
    venue = venue_map.get(venue_id) if venue_id else None
    venue_capacity = _safe_int(venue.get("capacity")) if venue else 0
    organizer_id = str(event.get("organizer_id") or event.get("created_by") or "")
    organizer = organizer_map.get(organizer_id) if organizer_id else None

    price = _effective_price(event)
    availability = _compute_availability(event, venue_capacity)

    event_date_val = event.get("event_date") or event.get("date")
    if isinstance(event_date_val, datetime):
        event_date_str = event_date_val.date().isoformat()
    elif isinstance(event_date_val, date):
        event_date_str = event_date_val.isoformat()
    else:
        event_date_str = str(event_date_val or "")[:10]

    published_at = event.get("published_at") or event.get("created_at")
    published_str = (
        published_at.isoformat() if isinstance(published_at, datetime) else str(published_at or "")
    )

    deadline = event.get("registration_deadline")
    deadline_str = deadline.isoformat() if isinstance(deadline, (datetime, date)) else deadline

    return {
        "id": event_id,
        "name": event.get("name") or event.get("title") or "Untitled Event",
        "short_description": event.get("short_description") or "",
        "description": event.get("description") or "",
        "category": event.get("category") or event.get("event_type") or "Other",
        "category_slug": event.get("category_slug") or "",
        "event_type": event.get("event_type") or "Other",
        "event_format": event.get("event_format") or "in_person",
        "online_url": event.get("online_url") if event.get("event_format") in {"online", "hybrid"} else None,
        "event_date": event_date_str,
        "end_date": str(event.get("end_date") or event_date_str)[:10],
        "start_time": event.get("start_time") or "10:00",
        "end_time": event.get("end_time") or "16:00",
        "venue_id": venue_id or None,
        "venue_name": (venue.get("name") if venue else None)
        or event.get("venue_name")
        or event.get("venue")
        or ("Online Event" if event.get("event_format") == "online" else "TBA"),
        "location": event.get("location")
        or (venue.get("location") if venue else None)
        or (venue.get("city") if venue else None)
        or event.get("city")
        or "",
        "city": event.get("city") or (venue.get("city") if venue else "") or "",
        "organizer": {
            "id": organizer_id,
            "name": (organizer.get("name") if organizer else None)
            or event.get("organizer_name")
            or "Event Organizer",
        },
        "image_url": event.get("image_url"),
        "gallery_urls": event.get("gallery_urls") if isinstance(event.get("gallery_urls"), list) else [],
        "agenda": event.get("agenda") if isinstance(event.get("agenda"), list) else [],
        "ticket_types": event.get("ticket_types") if isinstance(event.get("ticket_types"), list) else [],
        "price": price,
        "is_free": price == 0.0,
        "is_featured": bool(event.get("is_featured", False)),
        "lifecycle_status": str(event.get("lifecycle_status") or "PUBLISHED").upper(),
        "registration_deadline": deadline_str,
        "terms_conditions": event.get("terms_conditions") or "",
        "published_at": published_str,
        "is_bookmarked": event_id in bookmarked_ids if bookmarked_ids else False,
        **availability,
    }


def _load_lookup_maps(db, events: list[dict]):
    venue_ids = []
    organizer_ids = []
    for ev in events:
        vid = str(ev.get("venue_id") or "")
        if ObjectId.is_valid(vid):
            venue_ids.append(ObjectId(vid))
        oid = str(ev.get("organizer_id") or ev.get("created_by") or "")
        if ObjectId.is_valid(oid):
            organizer_ids.append(ObjectId(oid))

    venue_map = {}
    if venue_ids:
        for v in db["venues"].find({"_id": {"$in": list(set(venue_ids))}}):
            venue_map[str(v["_id"])] = v

    organizer_map = {}
    if organizer_ids:
        for u in db["users"].find(
            {"_id": {"$in": list(set(organizer_ids))}},
            {"name": 1, "role": 1},
        ):
            organizer_map[str(u["_id"])] = u

    return venue_map, organizer_map


def _public_filter() -> dict:
    return {
        "lifecycle_status": {"$in": list(PUBLIC_STATES)},
        "is_archived": {"$ne": True},
        "status": {"$nin": ["Cancelled", "Canceled", "cancelled", "canceled"]},
    }


@router.get("/highlights")
def marketplace_highlights(request: Request):
    db = request.app.state.db
    events = list(db["events"].find(_public_filter()))
    venue_map, organizer_map = _load_lookup_maps(db, events)
    serialized = [_serialize_public_event(e, venue_map, organizer_map) for e in events]

    today_str = datetime.now(timezone.utc).date().isoformat()

    featured = [e for e in serialized if e["is_featured"]][:6]
    upcoming = sorted(
        [e for e in serialized if (e["event_date"] or "") >= today_str],
        key=lambda e: e["event_date"] or "9999-99-99",
    )[:6]
    popular = sorted(serialized, key=lambda e: e["registered"], reverse=True)[:6]
    recent = sorted(serialized, key=lambda e: e["published_at"] or "", reverse=True)[:6]

    categories = list(db["categories"].find({"is_active": {"$ne": False}}).sort("name", 1))
    cities = sorted({e["city"] for e in serialized if e["city"]})

    return {
        "success": True,
        "featured": featured,
        "upcoming": upcoming,
        "popular": popular,
        "recent": recent,
        "categories": [
            {
                "id": str(c["_id"]),
                "name": c.get("name", ""),
                "slug": c.get("slug", ""),
                "icon": c.get("icon", "Tag"),
                "description": c.get("description", ""),
            }
            for c in categories
        ],
        "stats": {
            "published_events": len(serialized),
            "active_categories": len(categories),
            "cities_covered": len(cities),
        },
    }


@router.get("/events")
def search_marketplace_events(
    request: Request,
    q: str = Query(default="", max_length=150),
    category: str = Query(default=""),
    city: str = Query(default=""),
    event_format: str = Query(default=""),
    price_type: str = Query(default="all"),
    availability: str = Query(default="all"),
    date_from: Optional[str] = Query(default=None),
    date_to: Optional[str] = Query(default=None),
    sort: str = Query(default="date_asc"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=12, ge=1, le=48),
):
    db = request.app.state.db
    events = list(db["events"].find(_public_filter()))
    venue_map, organizer_map = _load_lookup_maps(db, events)
    items = [_serialize_public_event(e, venue_map, organizer_map) for e in events]

    # Search across title, description, category, organizer, venue, location
    needle = q.strip().lower()
    if needle:
        items = [
            e
            for e in items
            if needle in e["name"].lower()
            or needle in e["description"].lower()
            or needle in e["short_description"].lower()
            or needle in e["category"].lower()
            or needle in e["organizer"]["name"].lower()
            or needle in e["venue_name"].lower()
            or needle in e["location"].lower()
            or needle in e["city"].lower()
        ]

    if category.strip():
        cat = category.strip().lower()
        items = [
            e
            for e in items
            if e["category"].lower() == cat
            or e["category_slug"].lower() == cat
            or e["event_type"].lower() == cat
        ]

    if city.strip():
        city_needle = city.strip().lower()
        items = [
            e
            for e in items
            if city_needle in e["city"].lower() or city_needle in e["location"].lower()
        ]

    if event_format.strip() and event_format.strip().lower() != "all":
        fmt = event_format.strip().lower()
        items = [e for e in items if e["event_format"].lower() == fmt]

    pt = price_type.strip().lower()
    if pt == "free":
        items = [e for e in items if e["is_free"]]
    elif pt == "paid":
        items = [e for e in items if not e["is_free"]]

    av = availability.strip().lower()
    if av in {"available", "limited", "sold_out"}:
        items = [e for e in items if e["availability_status"] == av]

    if date_from:
        items = [e for e in items if e["event_date"] and e["event_date"] >= date_from[:10]]
    if date_to:
        items = [e for e in items if e["event_date"] and e["event_date"] <= date_to[:10]]

    # Sorting
    sort_key = sort.strip().lower()
    if sort_key == "date_desc":
        items.sort(key=lambda e: e["event_date"] or "", reverse=True)
    elif sort_key == "popular":
        items.sort(key=lambda e: e["registered"], reverse=True)
    elif sort_key == "newest":
        items.sort(key=lambda e: e["published_at"] or "", reverse=True)
    elif sort_key == "price_asc":
        items.sort(key=lambda e: e["price"])
    elif sort_key == "price_desc":
        items.sort(key=lambda e: e["price"], reverse=True)
    else:
        items.sort(key=lambda e: e["event_date"] or "9999-99-99")

    total = len(items)
    total_pages = max(1, math.ceil(total / page_size))
    start = (page - 1) * page_size
    page_items = items[start : start + page_size]

    return {
        "success": True,
        "events": page_items,
        "pagination": {
            "page": page,
            "page_size": page_size,
            "total": total,
            "total_pages": total_pages,
        },
    }


@router.get("/events/{event_id}")
def get_public_event_detail(request: Request, event_id: str):
    if not ObjectId.is_valid(event_id):
        raise HTTPException(status_code=400, detail="Invalid event ID.")
    db = request.app.state.db
    event = db["events"].find_one({"_id": ObjectId(event_id)})
    if not event:
        raise HTTPException(status_code=404, detail="Event not found.")

    state = str(event.get("lifecycle_status") or "").upper()
    if state not in PUBLIC_STATES or event.get("is_archived"):
        raise HTTPException(status_code=404, detail="Event is not publicly available.")

    venue_map, organizer_map = _load_lookup_maps(db, [event])
    detail = _serialize_public_event(event, venue_map, organizer_map)

    # Related events from the same category
    related_query = {
        **_public_filter(),
        "_id": {"$ne": event["_id"]},
        "$or": [
            {"category": detail["category"]},
            {"event_type": detail["event_type"]},
        ],
    }
    related_docs = list(db["events"].find(related_query).limit(4))
    rv_map, ro_map = _load_lookup_maps(db, related_docs)
    related = [_serialize_public_event(r, rv_map, ro_map) for r in related_docs]

    return {"success": True, "event": detail, "related_events": related}


@router.post("/events/{event_id}/bookmark")
def toggle_event_bookmark(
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

    user_id = str(user.get("_id") or user.get("id") or "")
    bookmarks = db["event_bookmarks"]
    existing = bookmarks.find_one({"user_id": user_id, "event_id": event_id})
    if existing:
        bookmarks.delete_one({"_id": existing["_id"]})
        return {"success": True, "bookmarked": False}

    try:
        bookmarks.insert_one(
            {
                "user_id": user_id,
                "event_id": event_id,
                "created_at": datetime.now(timezone.utc),
            }
        )
    except DuplicateKeyError:
        pass
    return {"success": True, "bookmarked": True}


@router.get("/bookmarks")
def list_user_bookmarks(
    request: Request,
    user: dict = Depends(get_current_user),
):
    db = request.app.state.db
    user_id = str(user.get("_id") or user.get("id") or "")
    rows = list(db["event_bookmarks"].find({"user_id": user_id}).sort("created_at", -1))
    event_ids = [ObjectId(r["event_id"]) for r in rows if ObjectId.is_valid(r.get("event_id", ""))]
    if not event_ids:
        return {"success": True, "events": [], "total": 0}

    docs = list(db["events"].find({"_id": {"$in": event_ids}, **_public_filter()}))
    venue_map, organizer_map = _load_lookup_maps(db, docs)
    bookmarked_set = {str(d["_id"]) for d in docs}
    items = [
        _serialize_public_event(d, venue_map, organizer_map, bookmarked_set)
        for d in docs
    ]
    return {"success": True, "events": items, "total": len(items)}
