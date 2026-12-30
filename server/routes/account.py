# server/routes/account.py

from datetime import datetime, timezone
from typing import Optional

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from routes.auth import get_current_user, hash_password, verify_password

router = APIRouter(prefix="/api/account", tags=["Account & Profile"])


def _user_id(user: dict) -> str:
    return str(user.get("_id") or user.get("id") or "")


def _safe_user(doc: dict) -> dict:
    return {
        "id": str(doc["_id"]),
        "name": doc.get("name", ""),
        "email": doc.get("email", ""),
        "role": doc.get("role", ""),
        "phone": doc.get("phone", ""),
        "avatar_url": doc.get("avatar_url"),
        "deletion_requested": bool(doc.get("deletion_requested", False)),
    }


class ProfileUpdateRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: Optional[str] = Field(default=None, min_length=1, max_length=100)
    phone: Optional[str] = Field(default=None, max_length=30)
    avatar_url: Optional[str] = Field(default=None, max_length=500)


class PasswordChangeRequest(BaseModel):
    current_password: str = Field(..., min_length=1, max_length=128)
    new_password: str = Field(..., min_length=8, max_length=128)


class DeletionRequestPayload(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    reason: str = Field(default="", max_length=500)


@router.get("/profile")
def get_profile(request: Request, user: dict = Depends(get_current_user)):
    uid = _user_id(user)
    if not ObjectId.is_valid(uid):
        raise HTTPException(status_code=400, detail="Invalid user ID.")
    doc = request.app.state.db["users"].find_one({"_id": ObjectId(uid)})
    if not doc:
        return {"success": True, "profile": {
            "id": uid,
            "name": user.get("name", ""),
            "email": user.get("email", ""),
            "role": user.get("role", ""),
            "phone": user.get("phone", ""),
            "avatar_url": user.get("avatar_url"),
            "deletion_requested": False,
        }}
    return {"success": True, "profile": _safe_user(doc)}


@router.put("/profile")
def update_profile(
    request: Request,
    payload: ProfileUpdateRequest,
    user: dict = Depends(get_current_user),
):
    uid = _user_id(user)
    if not ObjectId.is_valid(uid):
        raise HTTPException(status_code=400, detail="Invalid user ID.")
    db = request.app.state.db
    existing = db["users"].find_one({"_id": ObjectId(uid)})
    if not existing:
        raise HTTPException(status_code=404, detail="User not found.")

    updates = {"updated_at": datetime.now(timezone.utc)}
    if payload.name is not None:
        updates["name"] = payload.name
    if payload.phone is not None:
        updates["phone"] = payload.phone
    if payload.avatar_url is not None:
        updates["avatar_url"] = payload.avatar_url

    db["users"].update_one({"_id": existing["_id"]}, {"$set": updates})
    return {"success": True, "profile": _safe_user(db["users"].find_one({"_id": existing["_id"]}))}


@router.post("/change-password")
def change_password(
    request: Request,
    payload: PasswordChangeRequest,
    user: dict = Depends(get_current_user),
):
    uid = _user_id(user)
    if not ObjectId.is_valid(uid):
        raise HTTPException(status_code=400, detail="Invalid user ID.")
    db = request.app.state.db
    existing = db["users"].find_one({"_id": ObjectId(uid)})
    if not existing:
        raise HTTPException(status_code=404, detail="User not found.")

    if not verify_password(payload.current_password, existing.get("password_hash", "")):
        raise HTTPException(status_code=400, detail="Current password is incorrect.")

    db["users"].update_one(
        {"_id": existing["_id"]},
        {
            "$set": {
                "password_hash": hash_password(payload.new_password),
                "password_changed_at": datetime.now(timezone.utc),
            }
        },
    )
    return {"success": True, "message": "Password updated successfully."}


@router.post("/request-deletion")
def request_account_deletion(
    request: Request,
    payload: DeletionRequestPayload,
    user: dict = Depends(get_current_user),
):
    uid = _user_id(user)
    if not ObjectId.is_valid(uid):
        raise HTTPException(status_code=400, detail="Invalid user ID.")
    db = request.app.state.db
    db["users"].update_one(
        {"_id": ObjectId(uid)},
        {
            "$set": {
                "deletion_requested": True,
                "deletion_reason": payload.reason,
                "deletion_requested_at": datetime.now(timezone.utc),
            }
        },
    )
    return {"success": True, "message": "Account deletion request recorded."}
