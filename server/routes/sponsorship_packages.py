# server/routes/sponsorship_packages.py

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Literal, Optional

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from pymongo import ReturnDocument

from routes.auth import get_current_user

router = APIRouter(prefix="/api/sponsorship-packages", tags=["Sponsorship Packages & Applications"])


def _dec(value) -> Decimal:
    try:
        return Decimal(str(value or "0")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError, TypeError):
        return Decimal("0.00")


def _norm_role(user: dict) -> str:
    return str(user.get("role") or "").strip().lower()


def _user_id(user: dict) -> str:
    return str(user.get("_id") or user.get("id") or "")


def _is_admin(user: dict) -> bool:
    return _norm_role(user) in {"admin", "administrator"}


def _is_organizer(user: dict) -> bool:
    return _norm_role(user) == "organizer"


def _serialize_package(doc: dict) -> dict:
    return {
        "id": str(doc["_id"]),
        "event_id": doc.get("event_id", ""),
        "name": doc.get("name", ""),
        "tier": doc.get("tier", "Custom"),
        "price": str(_dec(doc.get("price"))),
        "currency": doc.get("currency", "INR"),
        "benefits": doc.get("benefits", []),
        "total_slots": int(doc.get("total_slots") or 0),
        "available_slots": int(doc.get("available_slots") or 0),
        "status": doc.get("status", "DRAFT"),
    }


def _serialize_application(doc: dict) -> dict:
    return {
        "id": str(doc["_id"]),
        "package_id": doc.get("package_id", ""),
        "event_id": doc.get("event_id", ""),
        "organization_name": doc.get("organization_name", ""),
        "contact_person": doc.get("contact_person", ""),
        "email": doc.get("email", ""),
        "phone": doc.get("phone", ""),
        "website": doc.get("website", ""),
        "proposal_note": doc.get("proposal_note", ""),
        "status": doc.get("status", "PENDING"),
        "review_note": doc.get("review_note", ""),
    }


class PackageCreateRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    event_id: str
    name: str = Field(..., min_length=2, max_length=100)
    tier: Literal["Title", "Platinum", "Gold", "Silver", "Bronze", "Custom"] = "Custom"
    price: float = Field(..., ge=0)
    currency: str = Field(default="INR", min_length=3, max_length=3)
    benefits: list[str] = Field(default_factory=list)
    total_slots: int = Field(..., ge=1, le=1000)
    status: Literal["DRAFT", "PUBLISHED", "CLOSED"] = "PUBLISHED"


class SponsorApplicationCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    organization_name: str = Field(..., min_length=2, max_length=150)
    contact_person: str = Field(..., min_length=2, max_length=100)
    email: str = Field(..., min_length=5, max_length=150)
    phone: str = Field(default="", max_length=30)
    website: str = Field(default="", max_length=250)
    proposal_note: str = Field(default="", max_length=1500)


class ApplicationReviewRequest(BaseModel):
    decision: Literal["APPROVE", "REJECT"]
    note: str = Field(default="", max_length=500)


@router.get("/event/{event_id}")
def list_packages_for_event(
    request: Request,
    event_id: str,
    include_drafts: bool = False,
):
    db = request.app.state.db
    query = {"event_id": event_id}
    if not include_drafts:
        query["status"] = "PUBLISHED"
    docs = list(db["sponsorship_packages"].find(query).sort("created_at", -1))
    return {"success": True, "packages": [_serialize_package(d) for d in docs], "total": len(docs)}


@router.post("/", status_code=201)
def create_sponsorship_package(
    request: Request,
    payload: PackageCreateRequest,
    user: dict = Depends(get_current_user),
):
    if not (_is_admin(user) or _is_organizer(user)):
        raise HTTPException(status_code=403, detail="Only organizers and admins can create sponsorship packages.")
    if not ObjectId.is_valid(payload.event_id):
        raise HTTPException(status_code=400, detail="Invalid event ID.")
    db = request.app.state.db
    event = db["events"].find_one({"_id": ObjectId(payload.event_id)})
    if not event:
        raise HTTPException(status_code=404, detail="Event not found.")
    if not _is_admin(user):
        owner = str(event.get("organizer_id") or event.get("created_by") or "")
        if owner != _user_id(user):
            raise HTTPException(status_code=403, detail="You can only create packages for your own events.")

    now = datetime.now(timezone.utc)
    doc = {
        "event_id": payload.event_id,
        "name": payload.name,
        "tier": payload.tier,
        "price": str(_dec(payload.price)),
        "currency": payload.currency.upper(),
        "benefits": payload.benefits,
        "total_slots": payload.total_slots,
        "available_slots": payload.total_slots,
        "status": payload.status,
        "created_by": _user_id(user),
        "created_at": now,
        "updated_at": now,
    }
    res = db["sponsorship_packages"].insert_one(doc)
    doc["_id"] = res.inserted_id
    return {"success": True, "package": _serialize_package(doc)}


@router.post("/{package_id}/apply", status_code=201)
def apply_for_sponsorship(
    request: Request,
    package_id: str,
    payload: SponsorApplicationCreate,
    user: dict = Depends(get_current_user),
):
    if not ObjectId.is_valid(package_id):
        raise HTTPException(status_code=400, detail="Invalid package ID.")
    db = request.app.state.db
    pkg = db["sponsorship_packages"].find_one({"_id": ObjectId(package_id)})
    if not pkg or pkg.get("status") != "PUBLISHED":
        raise HTTPException(status_code=404, detail="Sponsorship package is not available.")
    if int(pkg.get("available_slots") or 0) <= 0:
        raise HTTPException(status_code=409, detail="No sponsorship slots remaining for this package.")

    uid = _user_id(user)
    if db["sponsorship_applications"].find_one(
        {"package_id": package_id, "applicant_id": uid, "status": {"$in": ["PENDING", "APPROVED"]}}
    ):
        raise HTTPException(status_code=409, detail="You have already applied for this package.")

    now = datetime.now(timezone.utc)
    doc = {
        "package_id": package_id,
        "event_id": pkg["event_id"],
        "applicant_id": uid,
        "organization_name": payload.organization_name,
        "contact_person": payload.contact_person,
        "email": payload.email.strip().lower(),
        "phone": payload.phone,
        "website": payload.website,
        "proposal_note": payload.proposal_note,
        "status": "PENDING",
        "review_note": "",
        "created_at": now,
        "updated_at": now,
    }
    res = db["sponsorship_applications"].insert_one(doc)
    doc["_id"] = res.inserted_id
    return {"success": True, "application": _serialize_application(doc)}


@router.get("/event/{event_id}/applications")
def list_event_applications(
    request: Request,
    event_id: str,
    user: dict = Depends(get_current_user),
):
    if not (_is_admin(user) or _is_organizer(user)):
        raise HTTPException(status_code=403, detail="Not authorized to view sponsor applications.")
    if not ObjectId.is_valid(event_id):
        raise HTTPException(status_code=400, detail="Invalid event ID.")
    db = request.app.state.db
    event = db["events"].find_one({"_id": ObjectId(event_id)})
    if not event:
        raise HTTPException(status_code=404, detail="Event not found.")
    if not _is_admin(user):
        owner = str(event.get("organizer_id") or event.get("created_by") or "")
        if owner != _user_id(user):
            raise HTTPException(status_code=403, detail="You can only view applications for your own events.")

    docs = list(db["sponsorship_applications"].find({"event_id": event_id}).sort("created_at", -1))
    return {"success": True, "applications": [_serialize_application(d) for d in docs], "total": len(docs)}


@router.patch("/applications/{application_id}/review")
def review_sponsor_application(
    request: Request,
    application_id: str,
    payload: ApplicationReviewRequest,
    user: dict = Depends(get_current_user),
):
    if not (_is_admin(user) or _is_organizer(user)):
        raise HTTPException(status_code=403, detail="Not authorized to review sponsor applications.")
    if not ObjectId.is_valid(application_id):
        raise HTTPException(status_code=400, detail="Invalid application ID.")
    db = request.app.state.db
    app_doc = db["sponsorship_applications"].find_one({"_id": ObjectId(application_id)})
    if not app_doc:
        raise HTTPException(status_code=404, detail="Application not found.")
    if app_doc.get("status") != "PENDING":
        raise HTTPException(status_code=409, detail="Application has already been reviewed.")

    event = db["events"].find_one({"_id": ObjectId(app_doc["event_id"])})
    if not _is_admin(user):
        owner = str((event or {}).get("organizer_id") or (event or {}).get("created_by") or "")
        if owner != _user_id(user):
            raise HTTPException(status_code=403, detail="You can only review applications for your own events.")

    if payload.decision == "APPROVE":
        # Atomically claim one sponsorship slot
        claimed = db["sponsorship_packages"].find_one_and_update(
            {"_id": ObjectId(app_doc["package_id"]), "available_slots": {"$gte": 1}},
            {"$inc": {"available_slots": -1}, "$set": {"updated_at": datetime.now(timezone.utc)}},
            return_document=ReturnDocument.AFTER,
        )
        if not claimed:
            raise HTTPException(status_code=409, detail="No sponsorship slots remaining.")
        next_status = "APPROVED"
    else:
        next_status = "REJECTED"

    now = datetime.now(timezone.utc)
    db["sponsorship_applications"].update_one(
        {"_id": app_doc["_id"]},
        {
            "$set": {
                "status": next_status,
                "review_note": payload.note,
                "reviewed_by": _user_id(user),
                "updated_at": now,
            }
        },
    )
    db["financial_audit_logs"].insert_one(
        {
            "action": f"SPONSOR_APPLICATION_{next_status}",
            "target_type": "sponsorship_application",
            "target_id": application_id,
            "actor_id": _user_id(user),
            "actor_role": user.get("role", ""),
            "details": {"event_id": app_doc["event_id"], "organization": app_doc.get("organization_name")},
            "created_at": now,
        }
    )
    return {
        "success": True,
        "application": _serialize_application(db["sponsorship_applications"].find_one({"_id": app_doc["_id"]})),
    }
