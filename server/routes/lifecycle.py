# server/routes/lifecycle.py

from datetime import datetime, timezone
from typing import Literal, Optional

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from routes.auth import get_current_user
from .events import normalize_event
from .notifications import create_notification

router = APIRouter(prefix="/api/event-lifecycle", tags=["Event Lifecycle"])

LIFECYCLE_STATES = {
    "DRAFT",
    "SUBMITTED",
    "CHANGES_REQUESTED",
    "APPROVED",
    "PUBLISHED",
    "ONGOING",
    "COMPLETED",
    "REJECTED",
    "CANCELLED",
}

ALLOWED_TRANSITIONS = {
    "DRAFT": {"SUBMITTED", "CANCELLED"},
    "SUBMITTED": {"APPROVED", "REJECTED", "CHANGES_REQUESTED", "CANCELLED"},
    "CHANGES_REQUESTED": {"SUBMITTED", "CANCELLED"},
    "REJECTED": {"SUBMITTED", "DRAFT", "CANCELLED"},
    "APPROVED": {"PUBLISHED", "CANCELLED"},
    "PUBLISHED": {"ONGOING", "COMPLETED", "CANCELLED"},
    "ONGOING": {"COMPLETED", "CANCELLED"},
    "COMPLETED": set(),
    "CANCELLED": set(),
}


class ReasonPayload(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    reason: str = Field(..., min_length=3, max_length=1000)


class OptionalNotePayload(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    note: str = Field(default="", max_length=1000)


class TransitionPayload(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    target_status: Literal["ONGOING", "COMPLETED"]
    note: str = Field(default="", max_length=1000)


def _norm_role(user: dict) -> str:
    return str(user.get("role") or "").strip().lower()


def _is_admin(user: dict) -> bool:
    return _norm_role(user) in {"admin", "administrator"}


def _is_organizer(user: dict) -> bool:
    return _norm_role(user) == "organizer"


def _user_id(user: dict) -> str:
    return str(user.get("_id") or user.get("id") or "")


def _find_event(db, event_id: str) -> dict:
    if not ObjectId.is_valid(event_id):
        raise HTTPException(status_code=400, detail="Invalid event ID.")
    doc = db["events"].find_one({"_id": ObjectId(event_id)})
    if not doc:
        raise HTTPException(status_code=404, detail="Event not found.")
    return doc


def _require_owner_or_admin(event: dict, user: dict):
    if _is_admin(user):
        return
    if not _is_organizer(user):
        raise HTTPException(
            status_code=403,
            detail="Only organizers and administrators can manage event lifecycle.",
        )
    owner_id = str(event.get("organizer_id") or event.get("created_by") or "")
    if owner_id != _user_id(user):
        raise HTTPException(
            status_code=403,
            detail="You can only manage your own events.",
        )


def _require_admin(user: dict):
    if not _is_admin(user):
        raise HTTPException(
            status_code=403,
            detail="Only administrators can perform approval actions.",
        )


def _current_state(event: dict) -> str:
    state = str(event.get("lifecycle_status") or "").strip().upper()
    if state in LIFECYCLE_STATES:
        return state
    legacy = str(event.get("status") or "").strip().lower()
    if legacy in {"cancelled", "canceled"}:
        return "CANCELLED"
    if legacy == "completed":
        return "COMPLETED"
    if legacy == "ongoing":
        return "ONGOING"
    return "DRAFT"


def _history_entry(user: dict, action: str, prev_state: str, next_state: str, reason: str = "") -> dict:
    return {
        "action": action,
        "from_status": prev_state,
        "to_status": next_state,
        "actor_id": _user_id(user),
        "actor_name": user.get("name", ""),
        "actor_role": user.get("role", ""),
        "reason": reason,
        "timestamp": datetime.now(timezone.utc).isoformat(),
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
            notification_type="event_lifecycle",
            related_id=event_id,
        )
    except Exception:
        pass


def _apply_transition(
    db,
    event: dict,
    user: dict,
    next_state: str,
    action: str,
    reason: str = "",
    extra_fields: Optional[dict] = None,
) -> dict:
    prev_state = _current_state(event)
    if next_state not in ALLOWED_TRANSITIONS.get(prev_state, set()):
        raise HTTPException(
            status_code=409,
            detail=f"Cannot transition event from {prev_state} to {next_state}.",
        )

    now = datetime.now(timezone.utc)
    updates = {
        "lifecycle_status": next_state,
        "updated_at": now,
    }
    if next_state == "PUBLISHED":
        updates["published_at"] = now
        updates["status"] = "Scheduled"
    elif next_state == "ONGOING":
        updates["status"] = "Ongoing"
    elif next_state == "COMPLETED":
        updates["status"] = "Completed"
    elif next_state == "CANCELLED":
        updates["status"] = "Cancelled"
        updates["cancelled_at"] = now
    elif next_state == "REJECTED":
        updates["rejection_reason"] = reason
    elif next_state == "CHANGES_REQUESTED":
        updates["changes_requested_reason"] = reason
    elif next_state == "SUBMITTED":
        updates["submitted_at"] = now
        updates["rejection_reason"] = None
        updates["changes_requested_reason"] = None
    elif next_state == "APPROVED":
        updates["approved_at"] = now
        updates["approved_by"] = _user_id(user)

    if extra_fields:
        updates.update(extra_fields)

    entry = _history_entry(user, action, prev_state, next_state, reason)
    db["events"].update_one(
        {"_id": event["_id"]},
        {"$set": updates, "$push": {"approval_history": entry}},
    )
    updated = db["events"].find_one({"_id": event["_id"]})
    return normalize_event(updated)


@router.get("/organizer/stats")
def organizer_lifecycle_stats(
    request: Request,
    user: dict = Depends(get_current_user),
):
    if not (_is_admin(user) or _is_organizer(user)):
        raise HTTPException(
            status_code=403,
            detail="Only organizers and administrators can view lifecycle stats.",
        )

    db = request.app.state.db
    query = {} if _is_admin(user) else {
        "$or": [
            {"organizer_id": _user_id(user)},
            {"created_by": _user_id(user)},
        ]
    }
    events = list(db["events"].find(query))
    counts = {state: 0 for state in sorted(LIFECYCLE_STATES)}
    total_registrations = 0
    total_budget = 0.0
    archived_count = 0

    for ev in events:
        state = _current_state(ev)
        counts[state] = counts.get(state, 0) + 1
        total_registrations += max(0, int(float(ev.get("attendee_count") or 0)))
        total_budget += max(0.0, float(ev.get("budget") or 0))
        if ev.get("is_archived"):
            archived_count += 1

    return {
        "success": True,
        "total_events": len(events),
        "archived_events": archived_count,
        "total_registrations": total_registrations,
        "total_budget": round(total_budget, 2),
        "by_status": counts,
    }


@router.get("/admin/queue")
def admin_approval_queue(
    request: Request,
    status: str = Query(default="SUBMITTED"),
    user: dict = Depends(get_current_user),
):
    _require_admin(user)
    db = request.app.state.db

    status_upper = status.strip().upper()
    if status_upper == "ALL":
        query = {}
    else:
        query = {"lifecycle_status": status_upper}

    docs = list(db["events"].find(query).sort("updated_at", -1))
    return {
        "success": True,
        "events": [normalize_event(doc) for doc in docs],
        "total": len(docs),
    }


@router.get("/{event_id}/history")
def get_lifecycle_history(
    request: Request,
    event_id: str,
    user: dict = Depends(get_current_user),
):
    db = request.app.state.db
    event = _find_event(db, event_id)
    _require_owner_or_admin(event, user)
    return {
        "success": True,
        "event_id": str(event["_id"]),
        "lifecycle_status": _current_state(event),
        "history": event.get("approval_history") or [],
    }


@router.post("/{event_id}/submit")
def submit_event_for_approval(
    request: Request,
    event_id: str,
    payload: OptionalNotePayload = OptionalNotePayload(),
    user: dict = Depends(get_current_user),
):
    db = request.app.state.db
    event = _find_event(db, event_id)
    _require_owner_or_admin(event, user)

    updated = _apply_transition(
        db,
        event,
        user,
        next_state="SUBMITTED",
        action="SUBMITTED_FOR_APPROVAL",
        reason=payload.note,
    )
    return {"success": True, "event": updated}


@router.post("/{event_id}/approve")
def approve_event(
    request: Request,
    event_id: str,
    payload: OptionalNotePayload = OptionalNotePayload(),
    user: dict = Depends(get_current_user),
):
    _require_admin(user)
    db = request.app.state.db
    event = _find_event(db, event_id)

    updated = _apply_transition(
        db,
        event,
        user,
        next_state="APPROVED",
        action="APPROVED",
        reason=payload.note,
    )
    _safe_notify(
        db,
        str(event.get("organizer_id") or event.get("created_by") or ""),
        "Event Approved",
        f"Your event '{event.get('name', 'Event')}' has been approved and can now be published.",
        str(event["_id"]),
    )
    return {"success": True, "event": updated}


@router.post("/{event_id}/reject")
def reject_event(
    request: Request,
    event_id: str,
    payload: ReasonPayload,
    user: dict = Depends(get_current_user),
):
    _require_admin(user)
    db = request.app.state.db
    event = _find_event(db, event_id)

    updated = _apply_transition(
        db,
        event,
        user,
        next_state="REJECTED",
        action="REJECTED",
        reason=payload.reason,
    )
    _safe_notify(
        db,
        str(event.get("organizer_id") or event.get("created_by") or ""),
        "Event Rejected",
        f"Your event '{event.get('name', 'Event')}' was rejected: {payload.reason}",
        str(event["_id"]),
    )
    return {"success": True, "event": updated}


@router.post("/{event_id}/request-changes")
def request_event_changes(
    request: Request,
    event_id: str,
    payload: ReasonPayload,
    user: dict = Depends(get_current_user),
):
    _require_admin(user)
    db = request.app.state.db
    event = _find_event(db, event_id)

    updated = _apply_transition(
        db,
        event,
        user,
        next_state="CHANGES_REQUESTED",
        action="CHANGES_REQUESTED",
        reason=payload.reason,
    )
    _safe_notify(
        db,
        str(event.get("organizer_id") or event.get("created_by") or ""),
        "Changes Requested",
        f"Changes were requested for '{event.get('name', 'Event')}': {payload.reason}",
        str(event["_id"]),
    )
    return {"success": True, "event": updated}


@router.post("/{event_id}/publish")
def publish_event(
    request: Request,
    event_id: str,
    payload: OptionalNotePayload = OptionalNotePayload(),
    user: dict = Depends(get_current_user),
):
    db = request.app.state.db
    event = _find_event(db, event_id)
    _require_owner_or_admin(event, user)

    updated = _apply_transition(
        db,
        event,
        user,
        next_state="PUBLISHED",
        action="PUBLISHED",
        reason=payload.note,
    )
    return {"success": True, "event": updated}


@router.post("/{event_id}/transition")
def transition_event_status(
    request: Request,
    event_id: str,
    payload: TransitionPayload,
    user: dict = Depends(get_current_user),
):
    db = request.app.state.db
    event = _find_event(db, event_id)
    _require_owner_or_admin(event, user)

    updated = _apply_transition(
        db,
        event,
        user,
        next_state=payload.target_status,
        action=f"MARKED_{payload.target_status}",
        reason=payload.note,
    )
    return {"success": True, "event": updated}


@router.post("/{event_id}/cancel")
def cancel_event(
    request: Request,
    event_id: str,
    payload: OptionalNotePayload = OptionalNotePayload(),
    user: dict = Depends(get_current_user),
):
    db = request.app.state.db
    event = _find_event(db, event_id)
    _require_owner_or_admin(event, user)

    updated = _apply_transition(
        db,
        event,
        user,
        next_state="CANCELLED",
        action="CANCELLED",
        reason=payload.note,
    )
    return {"success": True, "event": updated}


@router.post("/{event_id}/archive")
def archive_event(
    request: Request,
    event_id: str,
    user: dict = Depends(get_current_user),
):
    db = request.app.state.db
    event = _find_event(db, event_id)
    _require_owner_or_admin(event, user)

    state = _current_state(event)
    if state not in {"COMPLETED", "CANCELLED"}:
        raise HTTPException(
            status_code=409,
            detail="Only COMPLETED or CANCELLED events can be archived.",
        )

    now = datetime.now(timezone.utc)
    entry = _history_entry(user, "ARCHIVED", state, state, "")
    db["events"].update_one(
        {"_id": event["_id"]},
        {
            "$set": {"is_archived": True, "archived_at": now, "updated_at": now},
            "$push": {"approval_history": entry},
        },
    )
    return {"success": True, "event": normalize_event(db["events"].find_one({"_id": event["_id"]}))}


@router.post("/{event_id}/duplicate", status_code=201)
def duplicate_event(
    request: Request,
    event_id: str,
    user: dict = Depends(get_current_user),
):
    db = request.app.state.db
    source = _find_event(db, event_id)
    _require_owner_or_admin(source, user)

    now = datetime.now(timezone.utc)
    copy_doc = {
        k: v
        for k, v in source.items()
        if k
        not in {
            "_id",
            "attendee_count",
            "approval_history",
            "submitted_at",
            "approved_at",
            "approved_by",
            "published_at",
            "cancelled_at",
            "archived_at",
            "rejection_reason",
            "changes_requested_reason",
            "is_archived",
        }
    }
    copy_doc["name"] = f"{source.get('name', 'Event')} (Copy)"
    copy_doc["lifecycle_status"] = "DRAFT"
    copy_doc["status"] = "Scheduled"
    copy_doc["attendee_count"] = 0
    copy_doc["is_archived"] = False
    copy_doc["is_featured"] = False
    copy_doc["organizer_id"] = _user_id(user)
    copy_doc["created_by"] = _user_id(user)
    copy_doc["created_at"] = now
    copy_doc["updated_at"] = now
    copy_doc["approval_history"] = [
        _history_entry(user, "DUPLICATED_FROM_EVENT", _current_state(source), "DRAFT", f"Copied from {event_id}")
    ]

    result = db["events"].insert_one(copy_doc)
    copy_doc["_id"] = result.inserted_id
    return {"success": True, "event": normalize_event(copy_doc)}
