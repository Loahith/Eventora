# server/routes/communication.py

from datetime import datetime, timezone
from typing import Literal, Optional

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from routes.auth import get_current_user

router = APIRouter(prefix="/api/communication", tags=["Sessions, Announcements & Preferences"])

AnnouncementType = Literal[
    "GENERAL", "IMPORTANT", "SCHEDULE_UPDATE", "VENUE_UPDATE", "EMERGENCY", "REMINDER"
]
TargetAudience = Literal["ALL", "ATTENDEES", "VENDORS", "ORGANIZERS"]
AnnouncementStatus = Literal["DRAFT", "SCHEDULED", "PUBLISHED", "CANCELLED"]


def _norm_role(user: dict) -> str:
    return str(user.get("role") or "").strip().lower()


def _user_id(user: dict) -> str:
    return str(user.get("_id") or user.get("id") or "")


def _is_admin(user: dict) -> bool:
    return _norm_role(user) in {"admin", "administrator"}


def _is_organizer(user: dict) -> bool:
    return _norm_role(user) == "organizer"


def _require_event_manager(db, event_id: str, user: dict):
    if not ObjectId.is_valid(event_id):
        raise HTTPException(status_code=400, detail="Invalid event ID.")
    event = db["events"].find_one({"_id": ObjectId(event_id)})
    if not event:
        raise HTTPException(status_code=404, detail="Event not found.")
    if _is_admin(user):
        return event
    if not _is_organizer(user):
        raise HTTPException(status_code=403, detail="Only organizers and admins can manage this resource.")
    owner = str(event.get("organizer_id") or event.get("created_by") or "")
    if owner != _user_id(user):
        raise HTTPException(status_code=403, detail="You can only manage your own events.")
    return event


def _to_min(t: str) -> int:
    try:
        h, m = str(t or "00:00").split(":")[:2]
        return int(h) * 60 + int(m)
    except (ValueError, IndexError):
        return 0


def _serialize_session(doc: dict) -> dict:
    return {
        "id": str(doc["_id"]),
        "event_id": doc.get("event_id", ""),
        "title": doc.get("title", ""),
        "description": doc.get("description", ""),
        "session_date": doc.get("session_date", ""),
        "start_time": doc.get("start_time", ""),
        "end_time": doc.get("end_time", ""),
        "room": doc.get("room", ""),
        "speaker": doc.get("speaker", ""),
        "capacity": int(doc.get("capacity") or 0),
    }


def _serialize_announcement(doc: dict) -> dict:
    return {
        "id": str(doc["_id"]),
        "event_id": doc.get("event_id", ""),
        "title": doc.get("title", ""),
        "message": doc.get("message", ""),
        "announcement_type": doc.get("announcement_type", "GENERAL"),
        "target_audience": doc.get("target_audience", "ALL"),
        "status": doc.get("status", "PUBLISHED"),
        "scheduled_for": doc.get("scheduled_for"),
        "created_at": doc["created_at"].isoformat()
        if isinstance(doc.get("created_at"), datetime)
        else doc.get("created_at"),
    }


class SessionCreateRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    event_id: str
    title: str = Field(..., min_length=2, max_length=150)
    description: str = Field(default="", max_length=1000)
    session_date: str
    start_time: str
    end_time: str
    room: str = Field(..., min_length=1, max_length=100)
    speaker: str = Field(default="", max_length=150)
    capacity: int = Field(default=0, ge=0)


class AnnouncementCreateRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    event_id: str
    title: str = Field(..., min_length=2, max_length=150)
    message: str = Field(..., min_length=2, max_length=2000)
    announcement_type: AnnouncementType = "GENERAL"
    target_audience: TargetAudience = "ALL"
    status: AnnouncementStatus = "PUBLISHED"
    scheduled_for: Optional[str] = None


class AnnouncementStatusUpdate(BaseModel):
    status: AnnouncementStatus


class NotificationPrefsUpdate(BaseModel):
    in_app_enabled: bool = True
    email_enabled: bool = True
    event_reminders: bool = True
    schedule_updates: bool = True
    announcements: bool = True
    booking_updates: bool = True
    payment_updates: bool = True


@router.post("/sessions", status_code=201)
def create_session(
    request: Request,
    payload: SessionCreateRequest,
    user: dict = Depends(get_current_user),
):
    db = request.app.state.db
    _require_event_manager(db, payload.event_id, user)

    s_min = _to_min(payload.start_time)
    e_min = _to_min(payload.end_time)
    if s_min >= e_min:
        raise HTTPException(status_code=400, detail="Session end_time must be after start_time.")

    # Prevent overlapping sessions in the same room on the same date
    for existing in db["event_sessions"].find(
        {
            "event_id": payload.event_id,
            "session_date": payload.session_date[:10],
            "room_lower": payload.room.lower(),
        }
    ):
        es_min = _to_min(existing.get("start_time"))
        ee_min = _to_min(existing.get("end_time"))
        if s_min < ee_min and e_min > es_min:
            raise HTTPException(
                status_code=409,
                detail=f"Room '{payload.room}' already has an overlapping session ({existing.get('title')}).",
            )

    now = datetime.now(timezone.utc)
    doc = {
        "event_id": payload.event_id,
        "title": payload.title,
        "description": payload.description,
        "session_date": payload.session_date[:10],
        "start_time": payload.start_time,
        "end_time": payload.end_time,
        "room": payload.room,
        "room_lower": payload.room.lower(),
        "speaker": payload.speaker,
        "capacity": payload.capacity,
        "created_by": _user_id(user),
        "created_at": now,
    }
    res = db["event_sessions"].insert_one(doc)
    doc["_id"] = res.inserted_id
    return {"success": True, "session": _serialize_session(doc)}


@router.get("/sessions/event/{event_id}")
def list_event_sessions(request: Request, event_id: str):
    db = request.app.state.db
    docs = list(
        db["event_sessions"].find({"event_id": event_id}).sort([("session_date", 1), ("start_time", 1)])
    )
    return {"success": True, "sessions": [_serialize_session(d) for d in docs], "total": len(docs)}


@router.delete("/sessions/{session_id}")
def delete_session(
    request: Request,
    session_id: str,
    user: dict = Depends(get_current_user),
):
    if not ObjectId.is_valid(session_id):
        raise HTTPException(status_code=400, detail="Invalid session ID.")
    db = request.app.state.db
    session = db["event_sessions"].find_one({"_id": ObjectId(session_id)})
    if not session:
        raise HTTPException(status_code=404, detail="Session not found.")
    _require_event_manager(db, session["event_id"], user)
    db["event_sessions"].delete_one({"_id": session["_id"]})
    return {"success": True, "message": "Session deleted."}


@router.post("/announcements", status_code=201)
def create_announcement(
    request: Request,
    payload: AnnouncementCreateRequest,
    user: dict = Depends(get_current_user),
):
    db = request.app.state.db
    _require_event_manager(db, payload.event_id, user)
    now = datetime.now(timezone.utc)
    doc = {
        "event_id": payload.event_id,
        "title": payload.title,
        "message": payload.message,
        "announcement_type": payload.announcement_type,
        "target_audience": payload.target_audience,
        "status": payload.status,
        "scheduled_for": payload.scheduled_for,
        "created_by": _user_id(user),
        "created_at": now,
        "updated_at": now,
    }
    res = db["announcements"].insert_one(doc)
    doc["_id"] = res.inserted_id
    return {"success": True, "announcement": _serialize_announcement(doc)}


@router.get("/announcements")
def list_announcements(
    request: Request,
    event_id: Optional[str] = Query(default=None),
    status: Optional[str] = Query(default="PUBLISHED"),
):
    db = request.app.state.db
    query = {}
    if event_id:
        query["event_id"] = event_id
    if status and status.upper() != "ALL":
        query["status"] = status.upper()
    docs = list(db["announcements"].find(query).sort("created_at", -1))
    return {"success": True, "announcements": [_serialize_announcement(d) for d in docs], "total": len(docs)}


@router.patch("/announcements/{announcement_id}/status")
def update_announcement_status(
    request: Request,
    announcement_id: str,
    payload: AnnouncementStatusUpdate,
    user: dict = Depends(get_current_user),
):
    if not ObjectId.is_valid(announcement_id):
        raise HTTPException(status_code=400, detail="Invalid announcement ID.")
    db = request.app.state.db
    ann = db["announcements"].find_one({"_id": ObjectId(announcement_id)})
    if not ann:
        raise HTTPException(status_code=404, detail="Announcement not found.")
    _require_event_manager(db, ann["event_id"], user)
    db["announcements"].update_one(
        {"_id": ann["_id"]},
        {"$set": {"status": payload.status, "updated_at": datetime.now(timezone.utc)}},
    )
    return {
        "success": True,
        "announcement": _serialize_announcement(db["announcements"].find_one({"_id": ann["_id"]})),
    }


@router.get("/preferences")
def get_notification_preferences(
    request: Request,
    user: dict = Depends(get_current_user),
):
    db = request.app.state.db
    doc = db["notification_preferences"].find_one({"user_id": _user_id(user)})
    defaults = {
        "in_app_enabled": True,
        "email_enabled": True,
        "event_reminders": True,
        "schedule_updates": True,
        "announcements": True,
        "booking_updates": True,
        "payment_updates": True,
    }
    if doc:
        for k in defaults:
            if k in doc:
                defaults[k] = bool(doc[k])
    return {"success": True, "preferences": defaults}


@router.put("/preferences")
def update_notification_preferences(
    request: Request,
    payload: NotificationPrefsUpdate,
    user: dict = Depends(get_current_user),
):
    db = request.app.state.db
    uid = _user_id(user)
    prefs = payload.model_dump()
    db["notification_preferences"].update_one(
        {"user_id": uid},
        {"$set": {**prefs, "user_id": uid, "updated_at": datetime.now(timezone.utc)}},
        upsert=True,
    )
    return {"success": True, "preferences": prefs}
