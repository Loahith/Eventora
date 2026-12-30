# server/routes/categories.py

import re
from datetime import datetime, timezone
from typing import Optional

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from pymongo.errors import DuplicateKeyError

from routes.auth import get_current_user

router = APIRouter(prefix="/api/categories", tags=["Categories"])


class CategoryCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(..., min_length=2, max_length=80)
    description: str = Field(default="", max_length=500)
    icon: str = Field(default="Tag", max_length=60)
    image_url: Optional[str] = Field(default=None, max_length=500)
    is_active: bool = True


class CategoryUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: Optional[str] = Field(default=None, min_length=2, max_length=80)
    description: Optional[str] = Field(default=None, max_length=500)
    icon: Optional[str] = Field(default=None, max_length=60)
    image_url: Optional[str] = Field(default=None, max_length=500)
    is_active: Optional[bool] = None


class CategoryStatusUpdate(BaseModel):
    is_active: bool


def slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", str(value or "").strip().lower()).strip("-")
    return slug or "category"


def require_admin(user: dict = Depends(get_current_user)) -> dict:
    role = str(user.get("role") or "").strip().lower()
    if role not in {"admin", "administrator"}:
        raise HTTPException(
            status_code=403,
            detail="Only administrators can manage event categories.",
        )
    return user


def serialize_category(doc: dict, event_count: int = 0) -> dict:
    return {
        "id": str(doc["_id"]),
        "name": doc.get("name", ""),
        "slug": doc.get("slug", ""),
        "description": doc.get("description", ""),
        "icon": doc.get("icon", "Tag"),
        "image_url": doc.get("image_url"),
        "is_active": bool(doc.get("is_active", True)),
        "event_count": event_count,
        "created_at": doc.get("created_at").isoformat()
        if isinstance(doc.get("created_at"), datetime)
        else doc.get("created_at"),
        "updated_at": doc.get("updated_at").isoformat()
        if isinstance(doc.get("updated_at"), datetime)
        else doc.get("updated_at"),
    }


def _find_category(col, category_id: str) -> dict:
    if ObjectId.is_valid(category_id):
        doc = col.find_one({"_id": ObjectId(category_id)})
        if doc:
            return doc
    doc = col.find_one({"slug": category_id.strip().lower()})
    if not doc:
        raise HTTPException(status_code=404, detail="Category not found.")
    return doc


def _count_category_events(db, doc: dict) -> int:
    slug = doc.get("slug", "")
    name = doc.get("name", "")
    return db["events"].count_documents(
        {
            "$or": [
                {"category_slug": slug},
                {"category": {"$regex": f"^{re.escape(name)}$", "$options": "i"}},
                {"event_type": {"$regex": f"^{re.escape(name)}$", "$options": "i"}},
            ]
        }
    )


@router.get("/")
def list_categories(
    request: Request,
    include_inactive: bool = Query(default=False),
):
    db = request.app.state.db
    query = {} if include_inactive else {"is_active": {"$ne": False}}
    docs = list(db["categories"].find(query).sort("name", 1))
    items = [serialize_category(doc, _count_category_events(db, doc)) for doc in docs]
    return {"success": True, "categories": items, "total": len(items)}


@router.get("/{category_id}")
def get_category(request: Request, category_id: str):
    db = request.app.state.db
    doc = _find_category(db["categories"], category_id)
    return {
        "success": True,
        "category": serialize_category(doc, _count_category_events(db, doc)),
    }


@router.post("/", status_code=201)
def create_category(
    request: Request,
    payload: CategoryCreate,
    admin: dict = Depends(require_admin),
):
    db = request.app.state.db
    col = db["categories"]
    slug = slugify(payload.name)

    if col.find_one({"slug": slug}):
        raise HTTPException(
            status_code=409,
            detail=f"Category '{payload.name}' already exists.",
        )

    now = datetime.now(timezone.utc)
    doc = {
        "name": payload.name,
        "slug": slug,
        "description": payload.description,
        "icon": payload.icon or "Tag",
        "image_url": payload.image_url,
        "is_active": payload.is_active,
        "created_by": str(admin.get("_id") or admin.get("id") or ""),
        "created_at": now,
        "updated_at": now,
    }

    try:
        res = col.insert_one(doc)
    except DuplicateKeyError:
        raise HTTPException(
            status_code=409,
            detail=f"Category '{payload.name}' already exists.",
        )

    doc["_id"] = res.inserted_id
    return {"success": True, "category": serialize_category(doc, 0)}


@router.put("/{category_id}")
def update_category(
    request: Request,
    category_id: str,
    payload: CategoryUpdate,
    _: dict = Depends(require_admin),
):
    db = request.app.state.db
    col = db["categories"]
    existing = _find_category(col, category_id)

    updates = {"updated_at": datetime.now(timezone.utc)}

    if payload.name is not None:
        new_slug = slugify(payload.name)
        dup = col.find_one({"slug": new_slug, "_id": {"$ne": existing["_id"]}})
        if dup:
            raise HTTPException(
                status_code=409,
                detail=f"Category '{payload.name}' already exists.",
            )
        updates["name"] = payload.name
        updates["slug"] = new_slug

    if payload.description is not None:
        updates["description"] = payload.description
    if payload.icon is not None:
        updates["icon"] = payload.icon
    if payload.image_url is not None:
        updates["image_url"] = payload.image_url
    if payload.is_active is not None:
        updates["is_active"] = payload.is_active

    col.update_one({"_id": existing["_id"]}, {"$set": updates})
    updated = col.find_one({"_id": existing["_id"]})
    return {
        "success": True,
        "category": serialize_category(updated, _count_category_events(db, updated)),
    }


@router.patch("/{category_id}/status")
def toggle_category_status(
    request: Request,
    category_id: str,
    payload: CategoryStatusUpdate,
    _: dict = Depends(require_admin),
):
    db = request.app.state.db
    col = db["categories"]
    existing = _find_category(col, category_id)

    col.update_one(
        {"_id": existing["_id"]},
        {"$set": {"is_active": payload.is_active, "updated_at": datetime.now(timezone.utc)}},
    )
    updated = col.find_one({"_id": existing["_id"]})
    return {
        "success": True,
        "category": serialize_category(updated, _count_category_events(db, updated)),
    }


@router.delete("/{category_id}")
def delete_category(
    request: Request,
    category_id: str,
    _: dict = Depends(require_admin),
):
    db = request.app.state.db
    col = db["categories"]
    existing = _find_category(col, category_id)

    event_count = _count_category_events(db, existing)
    if event_count > 0:
        raise HTTPException(
            status_code=409,
            detail=(
                f"Cannot delete category '{existing.get('name')}' because "
                f"{event_count} event(s) reference it. Deactivate it instead."
            ),
        )

    col.delete_one({"_id": existing["_id"]})
    return {"success": True, "message": "Category deleted successfully."}
