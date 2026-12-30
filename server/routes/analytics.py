# server/routes/analytics.py

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from fastapi import APIRouter, Depends, Request

from routes.auth import get_current_user

router = APIRouter(prefix="/api/analytics", tags=["Analytics & BI"])


def _dec(v) -> Decimal:
    try:
        return Decimal(str(v or "0")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError, TypeError):
        return Decimal("0.00")


def _norm_role(user: dict) -> str:
    return str(user.get("role") or "").strip().lower()


def _user_id(user: dict) -> str:
    return str(user.get("_id") or user.get("id") or "")


@router.get("/overview")
def analytics_overview(request: Request, user: dict = Depends(get_current_user)):
    """Role-scoped real MongoDB analytics overview."""
    db = request.app.state.db
    role = _norm_role(user)
    uid = _user_id(user)

    if role in {"admin", "administrator"}:
        total_users = db["users"].count_documents({})
        events = list(db["events"].find({}))
        pending_approvals = sum(
            1 for e in events if str(e.get("lifecycle_status") or "").upper() == "SUBMITTED"
        )
        total_registrations = sum(max(0, int(float(e.get("attendee_count") or 0))) for e in events)
        verified_rev = sum(
            (_dec(p.get("amount")) for p in db["payments"].find({"status": "VERIFIED"})),
            Decimal("0.00"),
        )
        refunded = sum(
            (_dec(r.get("amount")) for r in db["refunds"].find({"status": "COMPLETED"})),
            Decimal("0.00"),
        )
        return {
            "success": True,
            "role": "Admin",
            "metrics": {
                "total_users": total_users,
                "total_events": len(events),
                "pending_approvals": pending_approvals,
                "total_registrations": total_registrations,
                "verified_revenue": str(verified_rev),
                "refunded_total": str(refunded),
                "active_vendors": db["vendors"].count_documents({"status": "Approved"}),
                "open_incidents": db["incident_reports"].count_documents(
                    {"status": {"$in": ["OPEN", "INVESTIGATING"]}}
                ),
            },
        }

    if role == "organizer":
        events = list(db["events"].find({"$or": [{"organizer_id": uid}, {"created_by": uid}]}))
        ev_ids = [str(e["_id"]) for e in events]
        total_regs = sum(max(0, int(float(e.get("attendee_count") or 0))) for e in events)
        checked_in = (
            db["tickets"].count_documents({"event_id": {"$in": ev_ids}, "status": "Used"})
            if ev_ids
            else 0
        )
        rev = sum(
            (_dec(p.get("amount")) for p in db["payments"].find({"event_id": {"$in": ev_ids}, "status": "VERIFIED"})),
            Decimal("0.00"),
        ) if ev_ids else Decimal("0.00")
        fb_docs = list(db["event_feedback"].find({"event_id": {"$in": ev_ids}})) if ev_ids else []
        avg_rating = (
            round(sum(int(d.get("overall_rating", 0)) for d in fb_docs) / len(fb_docs), 2)
            if fb_docs
            else 0.0
        )
        return {
            "success": True,
            "role": "Organizer",
            "metrics": {
                "my_events": len(events),
                "total_registrations": total_regs,
                "checked_in": checked_in,
                "verified_revenue": str(rev),
                "feedback_count": len(fb_docs),
                "average_rating": avg_rating,
            },
        }

    if role == "vendor":
        bookings = list(db["vendor_bookings"].find({"vendor_user_id": uid}))
        completed = sum(1 for b in bookings if b.get("status") == "COMPLETED")
        accepted = sum(1 for b in bookings if b.get("status") in {"ACCEPTED", "CONFIRMED", "IN_PROGRESS"})
        committed = sum(
            (_dec(b.get("quoted_amount")) for b in bookings if b.get("status") in {"ACCEPTED", "CONFIRMED", "IN_PROGRESS", "COMPLETED"}),
            Decimal("0.00"),
        )
        return {
            "success": True,
            "role": "Vendor",
            "metrics": {
                "total_requests": len(bookings),
                "accepted_bookings": accepted,
                "completed_bookings": completed,
                "committed_amount": str(committed),
            },
        }

    # Attendee
    email = str(user.get("email") or "").strip().lower()
    regs = db["attendees"].count_documents({"email": email}) if email else 0
    tickets_used = db["tickets"].count_documents({"attendee_email": email, "status": "Used"}) if email else 0
    spent = sum(
        (_dec(p.get("amount")) for p in db["payments"].find({"user_id": uid, "status": "VERIFIED"})),
        Decimal("0.00"),
    )
    waitlists = db["waitlists"].count_documents({"user_id": uid, "status": {"$in": ["WAITING", "OFFERED"]}})
    return {
        "success": True,
        "role": "Attendee",
        "metrics": {
            "registered_events": regs,
            "events_attended": tickets_used,
            "verified_spending": str(spent),
            "active_waitlists": waitlists,
        },
    }
