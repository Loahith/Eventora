# server/routes/feedback.py

from datetime import datetime, timezone
from typing import Literal, Optional

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from pymongo.errors import DuplicateKeyError

from routes.auth import get_current_user

router = APIRouter(prefix="/api/feedback", tags=["Feedback & Analytics"])

FeedbackStatus = Literal["PENDING", "APPROVED", "REJECTED", "FLAGGED"]


def _norm_role(user: dict) -> str:
    return str(user.get("role") or "").strip().lower()


def _user_id(user: dict) -> str:
    return str(user.get("_id") or user.get("id") or "")


def _is_admin(user: dict) -> bool:
    return _norm_role(user) in {"admin", "administrator"}


def _is_organizer(user: dict) -> bool:
    return _norm_role(user) == "organizer"


def _serialize_feedback(doc: dict, mask_author: bool = False) -> dict:
    anonymous = bool(doc.get("is_anonymous", False))
    return {
        "id": str(doc["_id"]),
        "event_id": doc.get("event_id", ""),
        "overall_rating": int(doc.get("overall_rating", 0)),
        "organization_rating": doc.get("organization_rating"),
        "venue_rating": doc.get("venue_rating"),
        "session_rating": doc.get("session_rating"),
        "speaker_rating": doc.get("speaker_rating"),
        "comment": doc.get("comment", ""),
        "suggestions": doc.get("suggestions", ""),
        "is_anonymous": anonymous,
        "author_name": "Anonymous" if (anonymous and mask_author) else doc.get("user_name", ""),
        "status": doc.get("status", "PENDING"),
        "moderation_note": doc.get("moderation_note", ""),
        "created_at": doc["created_at"].isoformat()
        if isinstance(doc.get("created_at"), datetime)
        else doc.get("created_at"),
    }


class FeedbackCreateRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    event_id: str
    overall_rating: int = Field(..., ge=1, le=5)
    organization_rating: Optional[int] = Field(default=None, ge=1, le=5)
    venue_rating: Optional[int] = Field(default=None, ge=1, le=5)
    session_rating: Optional[int] = Field(default=None, ge=1, le=5)
    speaker_rating: Optional[int] = Field(default=None, ge=1, le=5)
    comment: str = Field(default="", max_length=2000)
    suggestions: str = Field(default="", max_length=1000)
    is_anonymous: bool = False


class FeedbackUpdateRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    overall_rating: Optional[int] = Field(default=None, ge=1, le=5)
    comment: Optional[str] = Field(default=None, max_length=2000)
    suggestions: Optional[str] = Field(default=None, max_length=1000)


class ModerationRequest(BaseModel):
    status: FeedbackStatus
    note: str = Field(default="", max_length=500)


@router.post("/", status_code=201)
def submit_feedback(
    request: Request,
    payload: FeedbackCreateRequest,
    user: dict = Depends(get_current_user),
):
    if not ObjectId.is_valid(payload.event_id):
        raise HTTPException(status_code=400, detail="Invalid event ID.")
    db = request.app.state.db
    if not db["events"].find_one({"_id": ObjectId(payload.event_id)}):
        raise HTTPException(status_code=404, detail="Event not found.")

    uid = _user_id(user)
    if db["event_feedback"].find_one({"event_id": payload.event_id, "user_id": uid}):
        raise HTTPException(
            status_code=409,
            detail="You have already submitted feedback for this event.",
        )

    now = datetime.now(timezone.utc)
    doc = {
        "event_id": payload.event_id,
        "user_id": uid,
        "user_name": user.get("name", ""),
        "overall_rating": payload.overall_rating,
        "organization_rating": payload.organization_rating,
        "venue_rating": payload.venue_rating,
        "session_rating": payload.session_rating,
        "speaker_rating": payload.speaker_rating,
        "comment": payload.comment,
        "suggestions": payload.suggestions,
        "is_anonymous": payload.is_anonymous,
        "status": "PENDING",
        "moderation_note": "",
        "created_at": now,
        "updated_at": now,
    }
    try:
        res = db["event_feedback"].insert_one(doc)
    except DuplicateKeyError:
        raise HTTPException(
            status_code=409,
            detail="You have already submitted feedback for this event.",
        )
    doc["_id"] = res.inserted_id
    return {"success": True, "feedback": _serialize_feedback(doc)}


@router.get("/my")
def my_feedback(
    request: Request,
    user: dict = Depends(get_current_user),
):
    db = request.app.state.db
    docs = list(db["event_feedback"].find({"user_id": _user_id(user)}).sort("created_at", -1))
    return {"success": True, "feedback": [_serialize_feedback(d) for d in docs], "total": len(docs)}


@router.put("/{feedback_id}")
def update_feedback(
    request: Request,
    feedback_id: str,
    payload: FeedbackUpdateRequest,
    user: dict = Depends(get_current_user),
):
    if not ObjectId.is_valid(feedback_id):
        raise HTTPException(status_code=400, detail="Invalid feedback ID.")
    db = request.app.state.db
    doc = db["event_feedback"].find_one({"_id": ObjectId(feedback_id)})
    if not doc:
        raise HTTPException(status_code=404, detail="Feedback not found.")
    if doc.get("user_id") != _user_id(user) and not _is_admin(user):
        raise HTTPException(status_code=403, detail="You can only edit your own feedback.")

    updates = {"updated_at": datetime.now(timezone.utc)}
    for field in ("overall_rating", "comment", "suggestions"):
        val = getattr(payload, field)
        if val is not None:
            updates[field] = val

    db["event_feedback"].update_one({"_id": doc["_id"]}, {"$set": updates})
    return {"success": True, "feedback": _serialize_feedback(db["event_feedback"].find_one({"_id": doc["_id"]}))}


@router.get("/event/{event_id}")
def list_event_feedback(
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
    if not (_is_admin(user) or (_is_organizer(user) and str(event.get("organizer_id") or event.get("created_by") or "") == _user_id(user))):
        raise HTTPException(status_code=403, detail="Only the event organizer or admin can view feedback.")

    docs = list(db["event_feedback"].find({"event_id": event_id}).sort("created_at", -1))
    return {
        "success": True,
        "feedback": [_serialize_feedback(d, mask_author=not _is_admin(user)) for d in docs],
        "total": len(docs),
    }


@router.patch("/{feedback_id}/moderate")
def moderate_feedback(
    request: Request,
    feedback_id: str,
    payload: ModerationRequest,
    user: dict = Depends(get_current_user),
):
    if not _is_admin(user):
        raise HTTPException(status_code=403, detail="Only administrators can moderate feedback.")
    if not ObjectId.is_valid(feedback_id):
        raise HTTPException(status_code=400, detail="Invalid feedback ID.")
    db = request.app.state.db
    doc = db["event_feedback"].find_one({"_id": ObjectId(feedback_id)})
    if not doc:
        raise HTTPException(status_code=404, detail="Feedback not found.")

    db["event_feedback"].update_one(
        {"_id": doc["_id"]},
        {
            "$set": {
                "status": payload.status,
                "moderation_note": payload.note,
                "moderated_by": _user_id(user),
                "updated_at": datetime.now(timezone.utc),
            }
        },
    )
    return {"success": True, "feedback": _serialize_feedback(db["event_feedback"].find_one({"_id": doc["_id"]}))}


@router.post("/{feedback_id}/flag")
def flag_feedback(
    request: Request,
    feedback_id: str,
    _: dict = Depends(get_current_user),
):
    if not ObjectId.is_valid(feedback_id):
        raise HTTPException(status_code=400, detail="Invalid feedback ID.")
    db = request.app.state.db
    doc = db["event_feedback"].find_one({"_id": ObjectId(feedback_id)})
    if not doc:
        raise HTTPException(status_code=404, detail="Feedback not found.")
    db["event_feedback"].update_one(
        {"_id": doc["_id"]},
        {"$set": {"status": "FLAGGED", "updated_at": datetime.now(timezone.utc)}},
    )
    return {"success": True, "status": "FLAGGED"}


@router.get("/event/{event_id}/analytics")
def feedback_analytics(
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
    if not (_is_admin(user) or (_is_organizer(user) and str(event.get("organizer_id") or event.get("created_by") or "") == _user_id(user))):
        raise HTTPException(status_code=403, detail="Only the event organizer or admin can view analytics.")

    docs = list(db["event_feedback"].find({"event_id": event_id, "status": {"$ne": "REJECTED"}}))
    total = len(docs)
    distribution = {str(i): 0 for i in range(1, 6)}

    def _avg(key):
        vals = [d[key] for d in docs if isinstance(d.get(key), (int, float))]
        return round(sum(vals) / len(vals), 2) if vals else 0.0

    for d in docs:
        r = str(int(d.get("overall_rating", 0)))
        if r in distribution:
            distribution[r] += 1

    attendees = max(0, int(float(event.get("attendee_count") or 0)))
    participation = round((total / attendees) * 100, 1) if attendees > 0 else 0.0

    return {
        "success": True,
        "event_id": event_id,
        "total_submissions": total,
        "registered_attendees": attendees,
        "participation_rate_percent": participation,
        "average_overall_rating": _avg("overall_rating"),
        "average_organization_rating": _avg("organization_rating"),
        "average_venue_rating": _avg("venue_rating"),
        "average_session_rating": _avg("session_rating"),
        "average_speaker_rating": _avg("speaker_rating"),
        "rating_distribution": distribution,
    }
