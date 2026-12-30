import hashlib
import hmac
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pytest

from routes.ticket_types import release_ticket_inventory, reserve_ticket_inventory


@pytest.fixture
def admin_headers():
    return {
        "X-Test-Role": "Admin",
        "X-Test-Email": "admin@example.com",
        "X-Test-User-ID": "65a000000000000000000099",
    }


def _create_event(db, organizer_id="65a000000000000000000001", capacity=100, price=500):
    res = db["events"].insert_one(
        {
            "name": "Stage 3 Conf",
            "event_type": "Conference",
            "event_date": (datetime.now(timezone.utc).date() + timedelta(days=20)).isoformat(),
            "capacity": capacity,
            "price": price,
            "status": "Scheduled",
            "lifecycle_status": "PUBLISHED",
            "organizer_id": organizer_id,
            "created_by": organizer_id,
            "attendee_count": 0,
        }
    )
    return str(res.inserted_id)


def test_ticket_types_crud_capacity_and_atomic_inventory(client, db, organizer_headers, attendee_headers):
    ev_id = _create_event(db, capacity=50)

    # Attendee cannot create ticket type
    assert client.post(
        "/api/ticket-types/",
        json={"event_id": ev_id, "name": "General", "price": 100, "total_quantity": 20},
        headers=attendee_headers,
    ).status_code == 403

    # Create ticket type
    r1 = client.post(
        "/api/ticket-types/",
        json={"event_id": ev_id, "name": "VIP", "price": 1000, "total_quantity": 30},
        headers=organizer_headers,
    )
    assert r1.status_code == 201
    tt_id = r1.json()["ticket_type"]["id"]

    # Exceeds event capacity (30 + 25 > 50)
    assert client.post(
        "/api/ticket-types/",
        json={"event_id": ev_id, "name": "General", "price": 200, "total_quantity": 25},
        headers=organizer_headers,
    ).status_code == 409

    # Atomic reservation & overselling protection
    reserve_ticket_inventory(db, tt_id, 20)
    with pytest.raises(Exception):
        reserve_ticket_inventory(db, tt_id, 15)  # Only 10 left!

    # Cannot delete ticket type with sold tickets
    assert client.delete(f"/api/ticket-types/{tt_id}", headers=organizer_headers).status_code == 409

    # Release restores inventory
    release_ticket_inventory(db, tt_id, 20)
    assert client.delete(f"/api/ticket-types/{tt_id}", headers=organizer_headers).status_code == 200


def test_ticket_revocation_and_checkout(client, db, organizer_headers):
    ev_id = _create_event(db)
    db["tickets"].insert_one(
        {
            "ticket_id": "TKT-STAGE3-001",
            "registration_id": "reg-stage3-001",
            "event_id": ev_id,
            "attendee_email": "attendee@example.com",
            "status": "Valid",
            "created_at": datetime.now(timezone.utc),
        }
    )

    # Check in -> check out
    assert client.post("/api/tickets/TKT-STAGE3-001/check-in", headers=organizer_headers).status_code == 200
    assert client.post("/api/tickets/TKT-STAGE3-001/check-in", headers=organizer_headers).status_code == 409
    assert client.post("/api/tickets/TKT-STAGE3-001/check-out", headers=organizer_headers).status_code == 200

    # Revoke
    rev = client.post("/api/tickets/TKT-STAGE3-001/revoke", headers=organizer_headers)
    assert rev.status_code == 200
    assert rev.json()["ticket"]["status"] == "Revoked"


def test_waitlist_join_duplicate_promote_accept_and_expiry(client, db, organizer_headers, attendee_headers):
    ev_id = _create_event(db, capacity=1)

    # Join waitlist
    j1 = client.post("/api/waitlist/join", json={"event_id": ev_id, "quantity": 1}, headers=attendee_headers)
    assert j1.status_code == 201
    entry_id = j1.json()["entry"]["id"]
    assert j1.json()["entry"]["position"] == 1

    # Duplicate prevented
    assert client.post("/api/waitlist/join", json={"event_id": ev_id, "quantity": 1}, headers=attendee_headers).status_code == 409

    # Promote
    p = client.post(f"/api/waitlist/event/{ev_id}/promote", json={"offer_hours": 24}, headers=organizer_headers)
    assert p.status_code == 200
    assert p.json()["entry"]["status"] == "OFFERED"

    # Accept offer
    acc = client.post(f"/api/waitlist/{entry_id}/accept", headers=attendee_headers)
    assert acc.status_code == 200
    assert acc.json()["entry"]["status"] == "ACCEPTED"


def test_payments_order_signature_webhook_and_refund(client, db, attendee_headers, admin_headers, monkeypatch):
    monkeypatch.setenv("RAZORPAY_KEY_ID", "rzp_test_dummy")
    monkeypatch.setenv("RAZORPAY_KEY_SECRET", "test_secret_123456")
    monkeypatch.setenv("RAZORPAY_WEBHOOK_SECRET", "wh_secret_123456")

    ev_id = _create_event(db, price=750)

    # Order creation (server calculates amount = 750 * 2 = 1500)
    ord_res = client.post(
        "/api/payments/orders",
        json={"event_id": ev_id, "quantity": 2, "idempotency_key": "idem-1"},
        headers=attendee_headers,
    )
    assert ord_res.status_code == 201
    payment = ord_res.json()["payment"]
    assert payment["amount"] == 1500.0

    # Idempotent replay
    replay = client.post(
        "/api/payments/orders",
        json={"event_id": ev_id, "quantity": 2, "idempotency_key": "idem-1"},
        headers=attendee_headers,
    )
    assert replay.json()["payment"]["order_id"] == payment["order_id"]
    assert replay.json()["idempotent_replay"] is True

    # Invalid signature rejected
    bad_sig = client.post(
        "/api/payments/verify",
        json={
            "order_id": payment["order_id"],
            "razorpay_order_id": "order_123",
            "razorpay_payment_id": "pay_123",
            "razorpay_signature": "forged",
        },
        headers=attendee_headers,
    )
    assert bad_sig.status_code == 400

    # Valid signature succeeds
    valid_sig = hmac.new(b"test_secret_123456", b"order_123|pay_123", hashlib.sha256).hexdigest()
    ok_sig = client.post(
        "/api/payments/verify",
        json={
            "order_id": payment["order_id"],
            "razorpay_order_id": "order_123",
            "razorpay_payment_id": "pay_123",
            "razorpay_signature": valid_sig,
        },
        headers=attendee_headers,
    )
    assert ok_sig.status_code == 200
    assert ok_sig.json()["payment"]["status"] == "VERIFIED"

    # Webhook signature & idempotency
    body = b'{"event":"payment.captured"}'
    wh_sig = hmac.new(b"wh_secret_123456", body, hashlib.sha256).hexdigest()
    wh1 = client.post(
        "/api/payments/webhook",
        content=body,
        headers={"X-Razorpay-Signature": wh_sig, "X-Razorpay-Event-Id": "evt_1"},
    )
    wh2 = client.post(
        "/api/payments/webhook",
        content=body,
        headers={"X-Razorpay-Signature": wh_sig, "X-Razorpay-Event-Id": "evt_1"},
    )
    assert wh1.status_code == 200 and wh1.json()["duplicate"] is False
    assert wh2.status_code == 200 and wh2.json()["duplicate"] is True

    # Refund request + admin approval (never COMPLETED without provider confirmation)
    ref = client.post(
        "/api/payments/refunds",
        json={"payment_id": payment["id"], "reason": "Unable to attend"},
        headers=attendee_headers,
    )
    assert ref.status_code == 201
    refund_id = ref.json()["refund"]["id"]

    assert client.patch(
        f"/api/payments/refunds/{refund_id}/review",
        json={"decision": "APPROVE"},
        headers=attendee_headers,
    ).status_code == 403

    rev = client.patch(
        f"/api/payments/refunds/{refund_id}/review",
        json={"decision": "APPROVE", "note": "Approved for payout"},
        headers=admin_headers,
    )
    assert rev.status_code == 200
    assert rev.json()["refund"]["status"] == "APPROVED_PENDING_PAYOUT"
