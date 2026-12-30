# server/routes/admin_control.py

import os
from typing import Literal

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from routes.auth import get_current_user
from scheduler.reminder_scheduler import is_reminder_scheduler_running

router = APIRouter(prefix="/api/admin", tags=["Admin Control Center"])


def require_admin(user: dict = Depends(get_current_user)) -> dict:
    if str(user.get("role") or "").strip().lower() not in {"admin", "administrator"}:
        raise HTTPException(
            status_code=403,
            detail="Administrator access required.",
        )
    return user


class RoleUpdatePayload(BaseModel):
    role: Literal["Admin", "Organizer", "Vendor", "Attendee"]


@router.get("/users")
def list_users(request: Request, _: dict = Depends(require_admin)):
    docs = list(request.app.state.db["users"].find({}, {"password_hash": 0}).sort("name", 1))
    return {
        "success": True,
        "users": [
            {
                "id": str(d["_id"]),
                "name": d.get("name", ""),
                "email": d.get("email", ""),
                "role": d.get("role", ""),
                "deletion_requested": bool(d.get("deletion_requested", False)),
            }
            for d in docs
        ],
        "total": len(docs),
    }


@router.patch("/users/{user_id}/role")
def update_user_role(
    request: Request,
    user_id: str,
    payload: RoleUpdatePayload,
    admin: dict = Depends(require_admin),
):
    if not ObjectId.is_valid(user_id):
        raise HTTPException(status_code=400, detail="Invalid user ID.")
    if str(admin.get("_id") or admin.get("id") or "") == user_id and payload.role != "Admin":
        raise HTTPException(status_code=409, detail="Administrators cannot demote their own account.")
    db = request.app.state.db
    target = db["users"].find_one({"_id": ObjectId(user_id)})
    if not target:
        raise HTTPException(status_code=404, detail="User not found.")

    db["users"].update_one({"_id": target["_id"]}, {"$set": {"role": payload.role}})
    return {"success": True, "id": user_id, "role": payload.role}


@router.get("/integrations/health")
def integrations_health(request: Request, _: dict = Depends(require_admin)):
    """Report configuration/health status of integrations without exposing secrets."""
    db_ok = False
    try:
        request.app.state.db.command("ping")
        db_ok = True
    except Exception:
        db_ok = False

    return {
        "success": True,
        "integrations": {
            "mongodb": {"configured": True, "connected": db_ok},
            "scheduler": {"running": is_reminder_scheduler_running()},
            "razorpay": {
                "configured": bool(os.getenv("RAZORPAY_KEY_ID") and os.getenv("RAZORPAY_KEY_SECRET"))
            },
            "smtp_email": {
                "configured": bool(os.getenv("SMTP_HOST") and os.getenv("SMTP_USER"))
            },
            "ai_provider": {
                "configured": bool(os.getenv("GEMINI_API_KEY") or os.getenv("OPENAI_API_KEY"))
            },
        },
    }
