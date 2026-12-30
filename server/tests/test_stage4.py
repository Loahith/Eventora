from datetime import date, timedelta

import pytest


@pytest.fixture
def admin_headers():
    return {
        "X-Test-Role": "Admin",
        "X-Test-Email": "admin@example.com",
        "X-Test-User-ID": "65a000000000000000000099",
    }


def _seed_event(db, organizer_id="65a000000000000000000001", budget=10000):
    future = (date.today() + timedelta(days=20)).isoformat()
    res = db["events"].insert_one(
        {
            "name": "Stage 4 Gala",
            "event_type": "Gala",
            "event_date": future,
            "budget": budget,
            "organizer_id": organizer_id,
            "created_by": organizer_id,
            "status": "Scheduled",
        }
    )
    return str(res.inserted_id), future


def test_vendor_booking_quotation_conflict_and_review(
    client, db, organizer_headers, vendor_headers, attendee_headers
):
    ev_id, ev_date = _seed_event(db)
    vendor_id = str(
        db["vendors"].insert_one(
            {
                "business_name": "Star Catering",
                "user_id": "65a000000000000000000003",
                "category": "Catering",
                "status": "Approved",
            }
        ).inserted_id
    )

    # Attendee cannot book vendor
    assert client.post(
        "/api/vendor-bookings/",
        json={"event_id": ev_id, "vendor_id": vendor_id},
        headers=attendee_headers,
    ).status_code == 403

    # Organizer requests booking
    b1 = client.post(
        "/api/vendor-bookings/",
        json={"event_id": ev_id, "vendor_id": vendor_id, "event_date": ev_date, "start_time": "10:00", "end_time": "14:00"},
        headers=organizer_headers,
    )
    assert b1.status_code == 201
    b1_id = b1.json()["booking"]["id"]

    # Vendor sends quotation
    q1 = client.post(
        f"/api/vendor-bookings/{b1_id}/quote",
        json={"quoted_amount": 2500.50, "currency": "INR", "notes": "Full menu"},
        headers=vendor_headers,
    )
    assert q1.status_code == 200
    assert q1.json()["booking"]["quoted_amount"] == "2500.50"

    # Organizer accepts and confirms
    assert client.post(f"/api/vendor-bookings/{b1_id}/respond", json={"decision": "ACCEPT"}, headers=organizer_headers).status_code == 200
    assert client.post(f"/api/vendor-bookings/{b1_id}/transition", json={"target_status": "CONFIRMED"}, headers=organizer_headers).status_code == 200

    # Overlapping second booking cannot be CONFIRMED
    b2_id = client.post(
        "/api/vendor-bookings/",
        json={"event_id": ev_id, "vendor_id": vendor_id, "event_date": ev_date, "start_time": "12:00", "end_time": "16:00"},
        headers=organizer_headers,
    ).json()["booking"]["id"]
    client.post(f"/api/vendor-bookings/{b2_id}/quote", json={"quoted_amount": 1000}, headers=vendor_headers)
    client.post(f"/api/vendor-bookings/{b2_id}/respond", json={"decision": "ACCEPT"}, headers=organizer_headers)
    assert client.post(
        f"/api/vendor-bookings/{b2_id}/transition",
        json={"target_status": "CONFIRMED"},
        headers=organizer_headers,
    ).status_code == 409

    # Review vendor
    rev = client.post(
        f"/api/vendor-bookings/vendors/{vendor_id}/reviews",
        json={"rating": 5, "comment": "Excellent service"},
        headers=organizer_headers,
    )
    assert rev.status_code == 201
    reviews = client.get(f"/api/vendor-bookings/vendors/{vendor_id}/reviews").json()
    assert reviews["average_rating"] == 5.0


def test_exact_decimal_financial_overview_and_documents(
    client, db, organizer_headers, admin_headers, attendee_headers
):
    ev_id, _ = _seed_event(db, budget=10000)
    db["payments"].insert_many(
        [
            {"order_id": "ORD-T1", "event_id": ev_id, "amount": 1500.10, "status": "VERIFIED"},
            {"order_id": "ORD-T2", "event_id": ev_id, "amount": 500.20, "status": "VERIFIED"},
            {"order_id": "ORD-T3", "event_id": ev_id, "amount": 999.00, "status": "PENDING"},  # Must NOT count as collected!
        ]
    )
    db["refunds"].insert_one({"event_id": ev_id, "amount": 200.05, "status": "COMPLETED"})
    db["expenses"].insert_many(
        [
            {"event_id": ev_id, "category": "Venue", "amount": 1000.00, "status": "Approved"},
            {"event_id": ev_id, "category": "Catering", "amount": 500.00, "status": "Pending"},
        ]
    )

    # Attendee blocked
    assert client.get("/api/finance/overview", headers=attendee_headers).status_code == 403

    ov = client.get(f"/api/finance/overview?event_id={ev_id}", headers=organizer_headers).json()
    assert ov["gross_revenue"] == "2000.30"
    assert ov["pending_revenue"] == "999.00"
    assert ov["refunded_total"] == "200.05"
    assert ov["net_revenue"] == "1800.25"
    assert ov["actual_expenses"] == "1000.00"
    assert ov["pending_expenses"] == "500.00"
    assert ov["net_balance"] == "800.25"
    assert ov["budget_utilization_percent"] == 10.0

    # Protected documents
    doc = client.post(
        "/api/finance/documents",
        json={
            "event_id": ev_id,
            "title": "Venue Contract",
            "document_type": "VENDOR_AGREEMENT",
            "file_name": "contract.pdf",
            "size_bytes": 12345,
        },
        headers=organizer_headers,
    )
    assert doc.status_code == 201
    # Attendee cannot see organizer's document
    assert len(client.get("/api/finance/documents", headers=attendee_headers).json()["documents"]) == 0
    # Admin can see audit logs
    assert client.get("/api/finance/audit-logs", headers=admin_headers).status_code == 200
    assert client.get("/api/finance/audit-logs", headers=organizer_headers).status_code == 403


def test_sponsorship_packages_applications_and_slots(
    client, db, organizer_headers, attendee_headers
):
    ev_id, _ = _seed_event(db)
    pkg = client.post(
        "/api/sponsorship-packages/",
        json={"event_id": ev_id, "name": "Gold Partner", "tier": "Gold", "price": 50000, "total_slots": 1, "benefits": ["Booth", "Stage logo"]},
        headers=organizer_headers,
    )
    assert pkg.status_code == 201
    pkg_id = pkg.json()["package"]["id"]

    # Sponsor applies
    app_res = client.post(
        f"/api/sponsorship-packages/{pkg_id}/apply",
        json={"organization_name": "Acme Corp", "contact_person": "Jane", "email": "jane@acme.com"},
        headers=attendee_headers,
    )
    assert app_res.status_code == 201
    app_id = app_res.json()["application"]["id"]

    # Duplicate blocked
    assert client.post(
        f"/api/sponsorship-packages/{pkg_id}/apply",
        json={"organization_name": "Acme Corp", "contact_person": "Jane", "email": "jane@acme.com"},
        headers=attendee_headers,
    ).status_code == 409

    # Organizer approves -> slot decrements to 0
    rev = client.patch(
        f"/api/sponsorship-packages/applications/{app_id}/review",
        json={"decision": "APPROVE", "note": "Welcome aboard"},
        headers=organizer_headers,
    )
    assert rev.status_code == 200
    assert rev.json()["application"]["status"] == "APPROVED"

    pkgs = client.get(f"/api/sponsorship-packages/event/{ev_id}").json()["packages"]
    assert pkgs[0]["available_slots"] == 0
