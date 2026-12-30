from datetime import date, timedelta

import pytest


@pytest.fixture
def admin_headers():
    return {
        "X-Test-Role": "Admin",
        "X-Test-Email": "admin@example.com",
        "X-Test-User-ID": "65a000000000000000000099",
    }


def _seed_event(db, organizer_id="65a000000000000000000001", attendee_count=4):
    future = (date.today() + timedelta(days=15)).isoformat()
    res = db["events"].insert_one(
        {
            "name": "Stage 5 Summit",
            "event_type": "Conference",
            "event_date": future,
            "organizer_id": organizer_id,
            "created_by": organizer_id,
            "attendee_count": attendee_count,
            "status": "Scheduled",
        }
    )
    return str(res.inserted_id), future


def test_operational_tasks_readiness_and_incidents(
    client, db, organizer_headers, attendee_headers
):
    ev_id, _ = _seed_event(db)

    # Attendee cannot create task
    assert client.post(
        "/api/operations/tasks",
        json={"event_id": ev_id, "title": "Setup AV"},
        headers=attendee_headers,
    ).status_code == 403

    t1 = client.post(
        "/api/operations/tasks",
        json={"event_id": ev_id, "title": "Setup AV", "priority": "HIGH"},
        headers=organizer_headers,
    ).json()["task"]
    t2 = client.post(
        "/api/operations/tasks",
        json={"event_id": ev_id, "title": "Print badges", "priority": "MEDIUM"},
        headers=organizer_headers,
    ).json()["task"]

    # Complete 1 of 2 -> readiness 50%
    client.patch(f"/api/operations/tasks/{t1['id']}", json={"status": "COMPLETED"}, headers=organizer_headers)
    ready = client.get(f"/api/operations/readiness/{ev_id}", headers=organizer_headers).json()
    assert ready["readiness_percent"] == 50.0
    assert ready["completed_tasks"] == 1
    assert ready["total_tasks"] == 2

    # Attendee reports incident
    inc = client.post(
        "/api/operations/incidents",
        json={"event_id": ev_id, "title": "Mic static", "severity": "CRITICAL", "linked_task_id": t2["id"]},
        headers=attendee_headers,
    )
    assert inc.status_code == 201
    inc_id = inc.json()["incident"]["id"]

    ready2 = client.get(f"/api/operations/readiness/{ev_id}", headers=organizer_headers).json()
    assert ready2["open_critical_incidents"] == 1

    # Organizer resolves incident
    upd = client.patch(
        f"/api/operations/incidents/{inc_id}",
        json={"status": "RESOLVED", "resolution_note": "Replaced battery"},
        headers=organizer_headers,
    )
    assert upd.status_code == 200
    assert upd.json()["incident"]["status"] == "RESOLVED"


def test_sessions_overlap_announcements_and_prefs(
    client, db, organizer_headers, attendee_headers
):
    ev_id, ev_date = _seed_event(db)

    # Create session
    s1 = client.post(
        "/api/communication/sessions",
        json={
            "event_id": ev_id,
            "title": "Opening Keynote",
            "session_date": ev_date,
            "start_time": "09:00",
            "end_time": "10:30",
            "room": "Hall A",
            "speaker": "Dr. Rao",
        },
        headers=organizer_headers,
    )
    assert s1.status_code == 201

    # Overlapping session in same room rejected
    assert client.post(
        "/api/communication/sessions",
        json={
            "event_id": ev_id,
            "title": "Clash Talk",
            "session_date": ev_date,
            "start_time": "10:00",
            "end_time": "11:00",
            "room": "hall a",
        },
        headers=organizer_headers,
    ).status_code == 409

    # Announcements
    ann = client.post(
        "/api/communication/announcements",
        json={
            "event_id": ev_id,
            "title": "Doors Open",
            "message": "Check-in starts at 8:30 AM",
            "announcement_type": "SCHEDULE_UPDATE",
        },
        headers=organizer_headers,
    )
    assert ann.status_code == 201
    assert client.post(
        "/api/communication/announcements",
        json={"event_id": ev_id, "title": "Spam", "message": "No"},
        headers=attendee_headers,
    ).status_code == 403

    # Notification preferences
    put_res = client.put(
        "/api/communication/preferences",
        json={"email_enabled": False, "in_app_enabled": True},
        headers=attendee_headers,
    )
    assert put_res.status_code == 200
    assert put_res.json()["preferences"]["email_enabled"] is False


def test_feedback_duplicate_anonymity_moderation_and_analytics(
    client, db, organizer_headers, attendee_headers, admin_headers
):
    ev_id, _ = _seed_event(db, attendee_count=4)

    fb = client.post(
        "/api/feedback/",
        json={
            "event_id": ev_id,
            "overall_rating": 5,
            "venue_rating": 4,
            "organization_rating": 5,
            "comment": "Great event!",
            "is_anonymous": True,
        },
        headers=attendee_headers,
    )
    assert fb.status_code == 201
    fb_id = fb.json()["feedback"]["id"]

    # Duplicate blocked
    assert client.post(
        "/api/feedback/",
        json={"event_id": ev_id, "overall_rating": 4},
        headers=attendee_headers,
    ).status_code == 409

    # Organizer sees "Anonymous" masked author
    ev_fb = client.get(f"/api/feedback/event/{ev_id}", headers=organizer_headers).json()["feedback"]
    assert ev_fb[0]["author_name"] == "Anonymous"

    # Real analytics
    stats = client.get(f"/api/feedback/event/{ev_id}/analytics", headers=organizer_headers).json()
    assert stats["total_submissions"] == 1
    assert stats["average_overall_rating"] == 5.0
    assert stats["participation_rate_percent"] == 25.0

    # Moderation is Admin only
    assert client.patch(
        f"/api/feedback/{fb_id}/moderate",
        json={"status": "APPROVED"},
        headers=organizer_headers,
    ).status_code == 403
    assert client.patch(
        f"/api/feedback/{fb_id}/moderate",
        json={"status": "APPROVED", "note": "Looks good"},
        headers=admin_headers,
    ).status_code == 200
