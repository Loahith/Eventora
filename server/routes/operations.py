# server/routes/operations.py

from datetime import datetime, timezone
from typing import Literal, Optional

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from routes.auth import get_current_user

router = APIRouter(prefix="/api/operations", tags=["Event Operations & Incidents"])

TaskStatus = Literal["PENDING", "IN_PROGRESS", "BLOCKED", "COMPLETED", "CANCELLED"]
TaskPriority = Literal["LOW", "MEDIUM", "HIGH", "URGENT"]
IncidentSeverity = Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]
IncidentStatus = Literal["OPEN", "INVESTIGATING", "RESOLVED", "CLOSED"]


def _norm_role(user: dict) -> str:
    return str(user.get("role") or "").strip().lower()


def _user_id(user: dict) -> str:
    return str(user.get("_id") or user.get("id") or "")


def _is_admin(user: dict) -> bool:
    return _norm_role(user) in {"admin", "administrator"}


def _is_organizer(user: dict) -> bool:
    return _norm_role(user) == "organizer"


def _require_event_manager(db, event_id: str, user: dict) -> dict:
    if not ObjectId.is_valid(event_id):
        raise HTTPException(status_code=400, detail="Invalid event ID.")
    event = db["events"].find_one({"_id": ObjectId(event_id)})
    if not event:
        raise HTTPException(status_code=404, detail="Event not found.")
    if _is_admin(user):
        return event
    if not _is_organizer(user):
        raise HTTPException(
            status_code=403,
            detail="Only organizers and administrators can manage event operations.",
        )
    owner = str(event.get("organizer_id") or event.get("created_by") or "")
    if owner != _user_id(user):
        raise HTTPException(
            status_code=403,
            detail="You can only manage operations for your own events.",
        )
    return event


def _serialize_task(doc: dict) -> dict:
    return {
        "id": str(doc["_id"]),
        "event_id": doc.get("event_id", ""),
        "title": doc.get("title", ""),
        "description": doc.get("description", ""),
        "assigned_to": doc.get("assigned_to"),
        "priority": doc.get("priority", "MEDIUM"),
        "status": doc.get("status", "PENDING"),
        "deadline": doc.get("deadline"),
        "depends_on": doc.get("depends_on", []),
        "notes": doc.get("notes", ""),
        "history": doc.get("history", []),
        "created_at": doc["created_at"].isoformat()
        if isinstance(doc.get("created_at"), datetime)
        else doc.get("created_at"),
    }


def _serialize_incident(doc: dict) -> dict:
    return {
        "id": str(doc["_id"]),
        "event_id": doc.get("event_id", ""),
        "title": doc.get("title", ""),
        "description": doc.get("description", ""),
        "category": doc.get("category", "Operational"),
        "severity": doc.get("severity", "MEDIUM"),
        "status": doc.get("status", "OPEN"),
        "reported_by": doc.get("reported_by", ""),
        "assigned_to": doc.get("assigned_to"),
        "resolution_note": doc.get("resolution_note", ""),
        "linked_task_id": doc.get("linked_task_id"),
        "history": doc.get("history", []),
        "created_at": doc["created_at"].isoformat()
        if isinstance(doc.get("created_at"), datetime)
        else doc.get("created_at"),
    }


class TaskCreateRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    event_id: str
    title: str = Field(..., min_length=2, max_length=150)
    description: str = Field(default="", max_length=1000)
    assigned_to: Optional[str] = None
    priority: TaskPriority = "MEDIUM"
    deadline: Optional[str] = None
    depends_on: list[str] = Field(default_factory=list)
    notes: str = Field(default="", max_length=1000)


class TaskUpdateRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    title: Optional[str] = Field(default=None, min_length=2, max_length=150)
    description: Optional[str] = Field(default=None, max_length=1000)
    assigned_to: Optional[str] = None
    priority: Optional[TaskPriority] = None
    status: Optional[TaskStatus] = None
    deadline: Optional[str] = None
    notes: Optional[str] = Field(default=None, max_length=1000)


class IncidentCreateRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    event_id: str
    title: str = Field(..., min_length=2, max_length=150)
    description: str = Field(default="", max_length=1500)
    category: str = Field(default="Operational", max_length=80)
    severity: IncidentSeverity = "MEDIUM"
    linked_task_id: Optional[str] = None


class IncidentUpdateRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    status: Optional[IncidentStatus] = None
    severity: Optional[IncidentSeverity] = None
    assigned_to: Optional[str] = None
    resolution_note: Optional[str] = Field(default=None, max_length=1000)


@router.post("/tasks", status_code=201)
def create_task(
    request: Request,
    payload: TaskCreateRequest,
    user: dict = Depends(get_current_user),
):
    db = request.app.state.db
    _require_event_manager(db, payload.event_id, user)
    now = datetime.now(timezone.utc)
    doc = {
        "event_id": payload.event_id,
        "title": payload.title,
        "description": payload.description,
        "assigned_to": payload.assigned_to,
        "priority": payload.priority,
        "status": "PENDING",
        "deadline": payload.deadline,
        "depends_on": payload.depends_on,
        "notes": payload.notes,
        "created_by": _user_id(user),
        "history": [
            {"action": "CREATED", "actor_id": _user_id(user), "timestamp": now.isoformat()}
        ],
        "created_at": now,
        "updated_at": now,
    }
    res = db["operational_tasks"].insert_one(doc)
    doc["_id"] = res.inserted_id
    return {"success": True, "task": _serialize_task(doc)}


@router.get("/tasks")
def list_tasks(
    request: Request,
    event_id: Optional[str] = Query(default=None),
    status: Optional[str] = Query(default=None),
    priority: Optional[str] = Query(default=None),
    assigned_to: Optional[str] = Query(default=None),
    user: dict = Depends(get_current_user),
):
    if not (_is_admin(user) or _is_organizer(user)):
        raise HTTPException(status_code=403, detail="Only organizers and admins can view operational tasks.")
    db = request.app.state.db
    query = {}
    if event_id:
        _require_event_manager(db, event_id, user)
        query["event_id"] = event_id
    elif not _is_admin(user):
        ev_ids = [
            str(e["_id"])
            for e in db["events"].find(
                {"$or": [{"organizer_id": _user_id(user)}, {"created_by": _user_id(user)}]},
                {"_id": 1},
            )
        ]
        query["event_id"] = {"$in": ev_ids}

    if status:
        query["status"] = status.strip().upper()
    if priority:
        query["priority"] = priority.strip().upper()
    if assigned_to:
        query["assigned_to"] = assigned_to

    docs = list(db["operational_tasks"].find(query).sort("created_at", -1))
    return {"success": True, "tasks": [_serialize_task(d) for d in docs], "total": len(docs)}


@router.patch("/tasks/{task_id}")
def update_task(
    request: Request,
    task_id: str,
    payload: TaskUpdateRequest,
    user: dict = Depends(get_current_user),
):
    if not ObjectId.is_valid(task_id):
        raise HTTPException(status_code=400, detail="Invalid task ID.")
    db = request.app.state.db
    task = db["operational_tasks"].find_one({"_id": ObjectId(task_id)})
    if not task:
        raise HTTPException(status_code=404, detail="Task not found.")
    _require_event_manager(db, task["event_id"], user)

    now = datetime.now(timezone.utc)
    updates = {"updated_at": now}
    for field in ("title", "description", "assigned_to", "priority", "status", "deadline", "notes"):
        val = getattr(payload, field)
        if val is not None:
            updates[field] = val

    db["operational_tasks"].update_one(
        {"_id": task["_id"]},
        {
            "$set": updates,
            "$push": {
                "history": {
                    "action": "UPDATED",
                    "status": updates.get("status", task.get("status")),
                    "actor_id": _user_id(user),
                    "timestamp": now.isoformat(),
                }
            },
        },
    )
    return {"success": True, "task": _serialize_task(db["operational_tasks"].find_one({"_id": task["_id"]}))}


@router.delete("/tasks/{task_id}")
def delete_task(
    request: Request,
    task_id: str,
    user: dict = Depends(get_current_user),
):
    if not ObjectId.is_valid(task_id):
        raise HTTPException(status_code=400, detail="Invalid task ID.")
    db = request.app.state.db
    task = db["operational_tasks"].find_one({"_id": ObjectId(task_id)})
    if not task:
        raise HTTPException(status_code=404, detail="Task not found.")
    _require_event_manager(db, task["event_id"], user)
    db["operational_tasks"].delete_one({"_id": task["_id"]})
    return {"success": True, "message": "Task deleted."}


@router.get("/readiness/{event_id}")
def event_readiness(
    request: Request,
    event_id: str,
    user: dict = Depends(get_current_user),
):
    db = request.app.state.db
    _require_event_manager(db, event_id, user)
    tasks = list(db["operational_tasks"].find({"event_id": event_id, "status": {"$ne": "CANCELLED"}}))
    total = len(tasks)
    completed = sum(1 for t in tasks if t.get("status") == "COMPLETED")
    blocked = sum(1 for t in tasks if t.get("status") == "BLOCKED")
    open_critical = db["incident_reports"].count_documents(
        {"event_id": event_id, "severity": "CRITICAL", "status": {"$in": ["OPEN", "INVESTIGATING"]}}
    )
    score = round((completed / total) * 100, 1) if total > 0 else 0.0
    return {
        "success": True,
        "event_id": event_id,
        "total_tasks": total,
        "completed_tasks": completed,
        "blocked_tasks": blocked,
        "open_critical_incidents": open_critical,
        "readiness_percent": score,
    }


@router.post("/incidents", status_code=201)
def report_incident(
    request: Request,
    payload: IncidentCreateRequest,
    user: dict = Depends(get_current_user),
):
    if not ObjectId.is_valid(payload.event_id):
        raise HTTPException(status_code=400, detail="Invalid event ID.")
    db = request.app.state.db
    if not db["events"].find_one({"_id": ObjectId(payload.event_id)}):
        raise HTTPException(status_code=404, detail="Event not found.")

    now = datetime.now(timezone.utc)
    doc = {
        "event_id": payload.event_id,
        "title": payload.title,
        "description": payload.description,
        "category": payload.category,
        "severity": payload.severity,
        "status": "OPEN",
        "reported_by": _user_id(user),
        "assigned_to": None,
        "resolution_note": "",
        "linked_task_id": payload.linked_task_id,
        "history": [
            {"action": "REPORTED", "actor_id": _user_id(user), "timestamp": now.isoformat()}
        ],
        "created_at": now,
        "updated_at": now,
    }
    res = db["incident_reports"].insert_one(doc)
    doc["_id"] = res.inserted_id
    return {"success": True, "incident": _serialize_incident(doc)}


@router.get("/incidents")
def list_incidents(
    request: Request,
    event_id: Optional[str] = Query(default=None),
    user: dict = Depends(get_current_user),
):
    db = request.app.state.db
    query = {}
    if _is_admin(user):
        if event_id:
            query["event_id"] = event_id
    elif _is_organizer(user):
        if event_id:
            _require_event_manager(db, event_id, user)
            query["event_id"] = event_id
        else:
            ev_ids = [
                str(e["_id"])
                for e in db["events"].find(
                    {"$or": [{"organizer_id": _user_id(user)}, {"created_by": _user_id(user)}]},
                    {"_id": 1},
                )
            ]
            query["event_id"] = {"$in": ev_ids}
    else:
        query["reported_by"] = _user_id(user)
        if event_id:
            query["event_id"] = event_id

    docs = list(db["incident_reports"].find(query).sort("created_at", -1))
    return {"success": True, "incidents": [_serialize_incident(d) for d in docs], "total": len(docs)}


@router.patch("/incidents/{incident_id}")
def update_incident(
    request: Request,
    incident_id: str,
    payload: IncidentUpdateRequest,
    user: dict = Depends(get_current_user),
):
    if not ObjectId.is_valid(incident_id):
        raise HTTPException(status_code=400, detail="Invalid incident ID.")
    db = request.app.state.db
    incident = db["incident_reports"].find_one({"_id": ObjectId(incident_id)})
    if not incident:
        raise HTTPException(status_code=404, detail="Incident not found.")
    _require_event_manager(db, incident["event_id"], user)

    now = datetime.now(timezone.utc)
    updates = {"updated_at": now}
    for field in ("status", "severity", "assigned_to", "resolution_note"):
        val = getattr(payload, field)
        if val is not None:
            updates[field] = val

    db["incident_reports"].update_one(
        {"_id": incident["_id"]},
        {
            "$set": updates,
            "$push": {
                "history": {
                    "action": "UPDATED",
                    "status": updates.get("status", incident.get("status")),
                    "actor_id": _user_id(user),
                    "timestamp": now.isoformat(),
                }
            },
        },
    )
    return {
        "success": True,
        "incident": _serialize_incident(db["incident_reports"].find_one({"_id": incident["_id"]})),
    }
