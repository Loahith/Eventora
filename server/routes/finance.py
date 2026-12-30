# server/routes/finance.py

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Literal, Optional

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from routes.auth import get_current_user

router = APIRouter(prefix="/api/finance", tags=["Financial Overview & Documents"])

ALLOWED_DOC_TYPES = {
    "VENDOR_AGREEMENT",
    "SPONSORSHIP_AGREEMENT",
    "QUOTATION",
    "INVOICE",
    "RECEIPT",
    "SUPPORTING_DOCUMENT",
}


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


class DocumentCreateRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    event_id: str
    title: str = Field(..., min_length=2, max_length=150)
    document_type: Literal[
        "VENDOR_AGREEMENT",
        "SPONSORSHIP_AGREEMENT",
        "QUOTATION",
        "INVOICE",
        "RECEIPT",
        "SUPPORTING_DOCUMENT",
    ]
    file_name: str = Field(..., min_length=1, max_length=200)
    mime_type: str = Field(default="application/pdf", max_length=100)
    size_bytes: int = Field(..., ge=1, le=10 * 1024 * 1024)  # max 10 MB
    related_id: Optional[str] = None


@router.get("/overview")
def financial_overview(
    request: Request,
    event_id: Optional[str] = Query(default=None),
    user: dict = Depends(get_current_user),
):
    """
    Exact Decimal financial overview calculated strictly from backend MongoDB records.
    Clearly separates gross verified revenue, pending revenue, refunded amounts,
    net revenue, actual expenses, pending expenses, and net event balance.
    """
    if not (_is_admin(user) or _is_organizer(user)):
        raise HTTPException(
            status_code=403,
            detail="Only organizers and administrators can access financial overviews.",
        )

    db = request.app.state.db
    uid = _user_id(user)

    if event_id:
        if not ObjectId.is_valid(event_id):
            raise HTTPException(status_code=400, detail="Invalid event ID.")
        ev = db["events"].find_one({"_id": ObjectId(event_id)})
        if not ev:
            raise HTTPException(status_code=404, detail="Event not found.")
        if not _is_admin(user):
            owner = str(ev.get("organizer_id") or ev.get("created_by") or "")
            if owner != uid:
                raise HTTPException(status_code=403, detail="Not authorized to view this event's finances.")
        event_ids = [event_id]
        event_budgets = [_dec(ev.get("budget"))]
    else:
        ev_query = {} if _is_admin(user) else {
            "$or": [{"organizer_id": uid}, {"created_by": uid}]
        }
        evs = list(db["events"].find(ev_query))
        event_ids = [str(e["_id"]) for e in evs]
        event_budgets = [_dec(e.get("budget")) for e in evs]

    id_filter = {"event_id": {"$in": event_ids}} if event_ids else {"event_id": "__none__"}

    # Ticket payments (never count PENDING as collected revenue!)
    gross_ticket_revenue = Decimal("0.00")
    pending_revenue = Decimal("0.00")
    for p in db["payments"].find(id_filter):
        amt = _dec(p.get("amount"))
        status = str(p.get("status") or "").upper()
        if status == "VERIFIED":
            gross_ticket_revenue += amt
        elif status in {"PENDING", "AWAITING_PROVIDER_CONFIG"}:
            pending_revenue += amt

    # Refunds (completed vs pending)
    refunded_total = Decimal("0.00")
    pending_refunds = Decimal("0.00")
    for r in db["refunds"].find(id_filter):
        amt = _dec(r.get("amount"))
        status = str(r.get("status") or "").upper()
        if status == "COMPLETED":
            refunded_total += amt
        elif status in {"PENDING_REVIEW", "APPROVED_PENDING_PAYOUT"}:
            pending_refunds += amt

    # Sponsorship revenue
    sponsorship_revenue = Decimal("0.00")
    for s in db["sponsorships"].find(id_filter):
        sponsorship_revenue += _dec(s.get("amount"))

    # Expenses (approved/paid vs pending)
    actual_expenses = Decimal("0.00")
    pending_expenses = Decimal("0.00")
    category_breakdown: dict[str, Decimal] = {}
    for ex in db["expenses"].find(id_filter):
        amt = _dec(ex.get("amount"))
        status = str(ex.get("status") or "").strip().lower()
        cat = str(ex.get("category") or "Miscellaneous")
        if status in {"approved", "paid"}:
            actual_expenses += amt
            category_breakdown[cat] = category_breakdown.get(cat, Decimal("0.00")) + amt
        elif status in {"pending", "submitted", "under review"}:
            pending_expenses += amt

    # Vendor commitments from CONFIRMED/IN_PROGRESS/COMPLETED bookings
    vendor_commitments = Decimal("0.00")
    for vb in db["vendor_bookings"].find(
        {**id_filter, "status": {"$in": ["ACCEPTED", "CONFIRMED", "IN_PROGRESS", "COMPLETED"]}}
    ):
        vendor_commitments += _dec(vb.get("quoted_amount"))

    total_budget = sum(event_budgets, Decimal("0.00"))
    gross_revenue = gross_ticket_revenue + sponsorship_revenue
    net_revenue = gross_revenue - refunded_total
    net_balance = net_revenue - actual_expenses
    utilization = (
        float((actual_expenses / total_budget * Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
        if total_budget > 0
        else 0.0
    )

    return {
        "success": True,
        "currency": "INR",
        "scope_event_count": len(event_ids),
        "gross_ticket_revenue": str(gross_ticket_revenue),
        "sponsorship_revenue": str(sponsorship_revenue),
        "gross_revenue": str(gross_revenue),
        "pending_revenue": str(pending_revenue),
        "refunded_total": str(refunded_total),
        "pending_refunds": str(pending_refunds),
        "net_revenue": str(net_revenue),
        "total_allocated_budget": str(total_budget),
        "actual_expenses": str(actual_expenses),
        "pending_expenses": str(pending_expenses),
        "vendor_commitments": str(vendor_commitments),
        "net_balance": str(net_balance),
        "budget_utilization_percent": utilization,
        "expense_by_category": {k: str(v) for k, v in sorted(category_breakdown.items())},
    }


@router.get("/audit-logs")
def get_financial_audit_logs(
    request: Request,
    limit: int = Query(default=50, ge=1, le=200),
    user: dict = Depends(get_current_user),
):
    if not _is_admin(user):
        raise HTTPException(status_code=403, detail="Only administrators can view financial audit logs.")
    db = request.app.state.db
    docs = list(db["financial_audit_logs"].find({}).sort("created_at", -1).limit(limit))
    return {
        "success": True,
        "logs": [
            {
                "id": str(d["_id"]),
                "action": d.get("action", ""),
                "target_type": d.get("target_type", ""),
                "target_id": d.get("target_id", ""),
                "actor_id": d.get("actor_id", ""),
                "actor_role": d.get("actor_role", ""),
                "details": d.get("details", {}),
                "created_at": d["created_at"].isoformat()
                if isinstance(d.get("created_at"), datetime)
                else d.get("created_at"),
            }
            for d in docs
        ],
    }


@router.post("/documents", status_code=201)
def register_document_metadata(
    request: Request,
    payload: DocumentCreateRequest,
    user: dict = Depends(get_current_user),
):
    if not (_is_admin(user) or _is_organizer(user) or _norm_role(user) == "vendor"):
        raise HTTPException(status_code=403, detail="Not authorized to upload document records.")
    if payload.document_type not in ALLOWED_DOC_TYPES:
        raise HTTPException(status_code=400, detail="Unsupported document type.")
    if not ObjectId.is_valid(payload.event_id):
        raise HTTPException(status_code=400, detail="Invalid event ID.")

    db = request.app.state.db
    now = datetime.now(timezone.utc)
    doc = {
        "event_id": payload.event_id,
        "title": payload.title,
        "document_type": payload.document_type,
        "file_name": payload.file_name,
        "mime_type": payload.mime_type,
        "size_bytes": payload.size_bytes,
        "related_id": payload.related_id,
        "uploaded_by": _user_id(user),
        "uploaded_by_role": user.get("role", ""),
        "status": "ACTIVE",
        "created_at": now,
    }
    res = db["financial_documents"].insert_one(doc)
    doc["_id"] = res.inserted_id
    return {
        "success": True,
        "document": {
            "id": str(doc["_id"]),
            "event_id": doc["event_id"],
            "title": doc["title"],
            "document_type": doc["document_type"],
            "file_name": doc["file_name"],
            "size_bytes": doc["size_bytes"],
            "status": doc["status"],
        },
    }


@router.get("/documents")
def list_documents(
    request: Request,
    event_id: Optional[str] = Query(default=None),
    user: dict = Depends(get_current_user),
):
    db = request.app.state.db
    query = {}
    if event_id:
        query["event_id"] = event_id
    if not _is_admin(user):
        query["uploaded_by"] = _user_id(user)

    docs = list(db["financial_documents"].find(query).sort("created_at", -1))
    return {
        "success": True,
        "documents": [
            {
                "id": str(d["_id"]),
                "event_id": d.get("event_id", ""),
                "title": d.get("title", ""),
                "document_type": d.get("document_type", ""),
                "file_name": d.get("file_name", ""),
                "size_bytes": int(d.get("size_bytes") or 0),
                "status": d.get("status", "ACTIVE"),
            }
            for d in docs
        ],
    }
