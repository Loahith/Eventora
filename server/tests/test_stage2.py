from datetime import date, timedelta

import pytest
from bson import ObjectId


@pytest.fixture
def admin_headers():
    return {
        "X-Test-Role": "Admin",
        "X-Test-Email": "admin@example.com",
        "X-Test-User-ID": "65a000000000000000000099",
    }


@pytest.fixture
def other_organizer_headers():
    return {
        "X-Test-Role": "Organizer",
        "X-Test-Email": "other-org@example.com",
        "X-Test-User-ID": "65a000000000000000000088",
    }


def _seed_event(db, organizer_id="65a000000000000000000001", **overrides):
    future = (date.today() + timedelta(days=30)).isoformat()
    doc = {
        "name": "Stage 2 Summit",
        "event_type": "Conference",
        "category": "Tech",
        "category_slug": "tech",
        "description": "Annual engineering summit in Bengaluru",
        "event_date": future,
        "end_date": future,
        "start_time": "10:00",
        "end_time": "16:00",
        "city": "Bengaluru",
        "event_format": "in_person",
        "price": 500,
        "is_free": False,
        "capacity": 100,
        "attendee_count": 0,
        "status": "Scheduled",
        "lifecycle_status": "DRAFT",
        "organizer_id": organizer_id,
        "created_by": organizer_id,
        "is_featured": True,
        "is_archived": False,
    }
    doc.update(overrides)
    res = db["events"].insert_one(doc)
    return str(res.inserted_id)


def test_category_crud_and_delete_protection(client, db, admin_headers, organizer_headers):
    # Non-admin cannot create category
    assert client.post(
        "/api/categories/",
        json={"name": "Tech"},
        headers=organizer_headers,
    ).status_code == 403

    # Admin creates category
    create_res = client.post(
        "/api/categories/",
        json={"name": "Tech", "description": "Technology events", "icon": "Cpu"},
        headers=admin_headers,
    )
    assert create_res.status_code == 201
    cat_id = create_res.json()["category"]["id"]

    # Duplicate prevented
    dup_res = client.post(
        "/api/categories/",
        json={"name": "tech"},
        headers=admin_headers,
    )
    assert dup_res.status_code == 409

    # Referenced by event -> delete blocked
    _seed_event(db, category="Tech", category_slug="tech")
    del_res = client.delete(f"/api/categories/{cat_id}", headers=admin_headers)
    assert del_res.status_code == 409

    # Deactivate works
    patch_res = client.patch(
        f"/api/categories/{cat_id}/status",
        json={"is_active": False},
        headers=admin_headers,
    )
    assert patch_res.status_code == 200
    assert patch_res.json()["category"]["is_active"] is False

    # Inactive hidden from public list by default
    pub_list = client.get("/api/categories/").json()["categories"]
    assert all(c["id"] != cat_id for c in pub_list)


def test_full_event_lifecycle_and_rbac(
    client, db, organizer_headers, other_organizer_headers, admin_headers, attendee_headers
):
    event_id = _seed_event(db)

    # Unapproved draft is NOT publicly visible
    assert client.get(f"/api/marketplace/events/{event_id}").status_code == 404
    pub = client.get("/api/marketplace/events").json()["events"]
    assert all(e["id"] != event_id for e in pub)

    # IDOR: another organizer cannot submit
    assert client.post(
        f"/api/event-lifecycle/{event_id}/submit",
        headers=other_organizer_headers,
    ).status_code == 403

    # Attendee cannot submit or approve
    assert client.post(
        f"/api/event-lifecycle/{event_id}/submit",
        headers=attendee_headers,
    ).status_code == 403

    # Organizer submits
    assert client.post(
        f"/api/event-lifecycle/{event_id}/submit",
        json={"note": "Ready for review"},
        headers=organizer_headers,
    ).status_code == 200

    # Organizer cannot approve own event
    assert client.post(
        f"/api/event-lifecycle/{event_id}/approve",
        headers=organizer_headers,
    ).status_code == 403

    # Admin requests changes (mandatory reason enforced)
    assert client.post(
        f"/api/event-lifecycle/{event_id}/request-changes",
        json={"reason": ""},
        headers=admin_headers,
    ).status_code == 422

    assert client.post(
        f"/api/event-lifecycle/{event_id}/request-changes",
        json={"reason": "Add detailed agenda."},
        headers=admin_headers,
    ).status_code == 200

    # Organizer resubmits -> Admin approves -> Organizer publishes
    assert client.post(f"/api/event-lifecycle/{event_id}/submit", headers=organizer_headers).status_code == 200
    assert client.post(f"/api/event-lifecycle/{event_id}/approve", headers=admin_headers).status_code == 200
    pub_res = client.post(f"/api/event-lifecycle/{event_id}/publish", headers=organizer_headers)
    assert pub_res.status_code == 200
    assert pub_res.json()["event"]["lifecycle_status"] == "PUBLISHED"

    # Now publicly visible!
    assert client.get(f"/api/marketplace/events/{event_id}").status_code == 200

    # Transition PUBLISHED -> ONGOING -> COMPLETED -> ARCHIVE
    assert client.post(
        f"/api/event-lifecycle/{event_id}/transition",
        json={"target_status": "ONGOING"},
        headers=organizer_headers,
    ).status_code == 200
    assert client.post(
        f"/api/event-lifecycle/{event_id}/transition",
        json={"target_status": "COMPLETED"},
        headers=organizer_headers,
    ).status_code == 200
    assert client.post(
        f"/api/event-lifecycle/{event_id}/archive",
        headers=organizer_headers,
    ).status_code == 200

    # Duplicate creates a fresh DRAFT with 0 attendees
    dup = client.post(f"/api/event-lifecycle/{event_id}/duplicate", headers=organizer_headers)
    assert dup.status_code == 201
    assert dup.json()["event"]["lifecycle_status"] == "DRAFT"
    assert dup.json()["event"]["attendee_count"] == 0

    # History contains all transitions
    hist = client.get(f"/api/event-lifecycle/{event_id}/history", headers=organizer_headers)
    assert hist.status_code == 200
    assert len(hist.json()["history"]) >= 7


def test_marketplace_search_filter_pagination_and_bookmark(client, db, attendee_headers):
    pub_paid = _seed_event(db, name="AI Conf", city="Bengaluru", price=999, is_free=False, lifecycle_status="PUBLISHED")
    pub_free = _seed_event(
        db,
        name="Open Source Meetup",
        description="Community meetup in Chennai",
        city="Chennai",
        price=0,
        is_free=True,
        lifecycle_status="PUBLISHED",
    )
    _seed_event(db, name="Hidden Draft", lifecycle_status="DRAFT")
    _seed_event(db, name="Cancelled Event", lifecycle_status="CANCELLED", status="Cancelled")

    # Only 2 published events visible
    all_res = client.get("/api/marketplace/events").json()
    assert all_res["pagination"]["total"] == 2

    # Free filter
    free_res = client.get("/api/marketplace/events?price_type=free").json()
    assert free_res["pagination"]["total"] == 1
    assert free_res["events"][0]["id"] == pub_free

    # Search by city/title
    search_res = client.get("/api/marketplace/events?q=bengaluru").json()
    assert search_res["pagination"]["total"] == 1
    assert search_res["events"][0]["id"] == pub_paid

    # Bookmark toggle
    bm1 = client.post(f"/api/marketplace/events/{pub_paid}/bookmark", headers=attendee_headers)
    assert bm1.status_code == 200 and bm1.json()["bookmarked"] is True
    bm_list = client.get("/api/marketplace/bookmarks", headers=attendee_headers).json()
    assert bm_list["total"] == 1
    bm2 = client.post(f"/api/marketplace/events/{pub_paid}/bookmark", headers=attendee_headers)
    assert bm2.json()["bookmarked"] is False


def test_venue_availability_conflict_detection(client, db, organizer_headers):
    venue_id = str(db["venues"].insert_one({"name": "Main Hall", "capacity": 200}).inserted_id)
    ev_date = (date.today() + timedelta(days=15)).isoformat()
    ev_id = _seed_event(
        db,
        venue_id=venue_id,
        event_date=ev_date,
        end_date=ev_date,
        start_time="10:00",
        end_time="14:00",
    )

    # Overlapping slot -> conflict
    res_conflict = client.get(
        f"/api/venues/availability?venue_id={venue_id}&event_date={ev_date}&start_time=12:00&end_time=16:00",
        headers=organizer_headers,
    ).json()
    assert res_conflict["available"] is False
    assert len(res_conflict["conflicts"]) == 1

    # Non-overlapping slot -> available
    res_free = client.get(
        f"/api/venues/availability?venue_id={venue_id}&event_date={ev_date}&start_time=15:00&end_time=18:00",
        headers=organizer_headers,
    ).json()
    assert res_free["available"] is True

    # Excluding the event itself -> available
    res_self = client.get(
        f"/api/venues/availability?venue_id={venue_id}&event_date={ev_date}&start_time=10:00&end_time=14:00&exclude_event_id={ev_id}",
        headers=organizer_headers,
    ).json()
    assert res_self["available"] is True


def test_registration_enforces_deadline_capacity_and_cancelled(client, db, attendee_headers):
    # 1. Cancelled via lifecycle_status
    cancelled_id = _seed_event(db, name="Lifecycle Cancelled", lifecycle_status="CANCELLED", status="Scheduled")
    res_cancel = client.post(
        "/api/attendees/register",
        json={"name": "Test Attendee", "email": "attendee@example.com", "phone": "9876543210", "event_id": cancelled_id, "category": "General"},
        headers=attendee_headers,
    )
    assert res_cancel.status_code == 409

    # 2. Past registration deadline
    past_deadline = (date.today() - timedelta(days=2)).isoformat()
    deadline_id = _seed_event(db, name="Deadline Passed", lifecycle_status="PUBLISHED", registration_deadline=past_deadline)
    res_deadline = client.post(
        "/api/attendees/register",
        json={"name": "Test Attendee", "email": "attendee@example.com", "phone": "9876543210", "event_id": deadline_id, "category": "General"},
        headers=attendee_headers,
    )
    assert res_deadline.status_code == 409

    # 3. Full capacity
    full_id = _seed_event(db, name="Sold Out Event", lifecycle_status="PUBLISHED", capacity=10, attendee_count=10)
    res_full = client.post(
        "/api/attendees/register",
        json={"name": "Test Attendee", "email": "attendee@example.com", "phone": "9876543210", "event_id": full_id, "category": "General"},
        headers=attendee_headers,
    )
    assert res_full.status_code == 409
