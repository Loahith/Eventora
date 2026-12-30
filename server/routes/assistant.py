# server/routes/assistant.py

import os
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field

from routes.auth import get_current_user

router = APIRouter(prefix="/api/assistant", tags=["Eventora Assistant"])


class AssistantQuery(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    prompt: str = Field(..., min_length=2, max_length=1000)


def _norm_role(user: dict) -> str:
    return str(user.get("role") or "").strip().lower()


def _user_id(user: dict) -> str:
    return str(user.get("_id") or user.get("id") or "")


@router.get("/status")
def assistant_status():
    ai_key_configured = bool(os.getenv("GEMINI_API_KEY") or os.getenv("OPENAI_API_KEY"))
    return {
        "success": True,
        "external_llm_configured": ai_key_configured,
        "mode": "llm_plus_db" if ai_key_configured else "db_grounded_rules",
    }


@router.post("/ask")
def ask_assistant(
    request: Request,
    payload: AssistantQuery,
    user: dict = Depends(get_current_user),
):
    """
    Authorized, database-grounded Eventora assistant.
    Never fabricates database facts and strictly enforces user role & ownership.
    """
    db = request.app.state.db
    role = _norm_role(user)
    uid = _user_id(user)
    q = payload.prompt.lower()

    if role in {"admin", "administrator"}:
        ev_filter = {}
    elif role == "organizer":
        ev_filter = {"$or": [{"organizer_id": uid}, {"created_by": uid}]}
    else:
        ev_filter = {"lifecycle_status": {"$in": ["PUBLISHED", "ONGOING"]}}

    events = list(db["events"].find(ev_filter))
    ev_ids = [str(e["_id"]) for e in events]

    facts = []
    if "incident" in q or "issue" in q:
        if role in {"admin", "administrator", "organizer"}:
            open_inc = db["incident_reports"].count_documents(
                {"event_id": {"$in": ev_ids}, "status": {"$in": ["OPEN", "INVESTIGATING"]}}
            ) if ev_ids else 0
            reply = f"You currently have {open_inc} open or investigating incident(s) across {len(events)} accessible event(s)."
            facts.append({"label": "open_incidents", "value": open_inc})
        else:
            reply = "Incident summaries are restricted to organizers and administrators."
    elif "feedback" in q or "rating" in q:
        if role in {"admin", "administrator", "organizer"} and ev_ids:
            fb = list(db["event_feedback"].find({"event_id": {"$in": ev_ids}}))
            avg = round(sum(int(x.get("overall_rating", 0)) for x in fb) / len(fb), 2) if fb else 0.0
            reply = f"Across {len(fb)} feedback submission(s), the average overall rating is {avg}/5."
            facts.extend([{"label": "feedback_count", "value": len(fb)}, {"label": "average_rating", "value": avg}])
        else:
            reply = "No feedback analytics are available for your current role or event scope."
    elif "checklist" in q or "prepare" in q:
        reply = (
            "Suggested event preparation checklist: 1) Confirm venue & conflict check, "
            "2) Configure ticket types and capacity, 3) Assign vendor bookings, "
            "4) Publish schedule sessions without room overlaps, 5) Submit & publish event, "
            "6) Track operational tasks and readiness score."
        )
        facts.append({"label": "type", "value": "suggestion"})
    else:
        total_regs = sum(max(0, int(float(e.get("attendee_count") or 0))) for e in events)
        reply = (
            f"Authorized summary for your {user.get('role', 'user')} account: "
            f"{len(events)} accessible event(s) with {total_regs} total registration(s)."
        )
        facts.extend([
            {"label": "accessible_events", "value": len(events)},
            {"label": "total_registrations", "value": total_regs},
        ])

    return {
        "success": True,
        "reply": reply,
        "source": "database_grounded",
        "external_llm_used": False,
        "facts": facts,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }
