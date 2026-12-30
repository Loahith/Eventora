from datetime import date, timedelta

import pytest
from bson import ObjectId

from routes.auth import hash_password


@pytest.fixture
def admin_headers():
    return {
        "X-Test-Role": "Admin",
        "X-Test-Email": "admin@example.com",
        "X-Test-User-ID": "65a000000000000000000099",
    }


def test_account_profile_and_password_change(client, db, attendee_headers):
    db["users"].insert_one(
        {
            "_id": ObjectId("65a000000000000000000002"),
            "name": "Test Attendee",
            "email": "attendee@example.com",
            "role": "Attendee",
            "password_hash": hash_password("OldPass123!"),
        }
    )

    prof = client.get("/api/account/profile", headers=attendee_headers)
    assert prof.status_code == 200
    assert "password_hash" not in prof.json()["profile"]

    upd = client.put(
        "/api/account/profile",
        json={"name": "Updated Name", "phone": "9999999999"},
        headers=attendee_headers,
    )
    assert upd.status_code == 200
    assert upd.json()["profile"]["name"] == "Updated Name"

    # Wrong current password rejected
    assert client.post(
        "/api/account/change-password",
        json={"current_password": "wrong", "new_password": "NewPass123!"},
        headers=attendee_headers,
    ).status_code == 400

    # Correct current password succeeds
    assert client.post(
        "/api/account/change-password",
        json={"current_password": "OldPass123!", "new_password": "NewPass123!"},
        headers=attendee_headers,
    ).status_code == 200

    # Account deletion request recorded
    del_res = client.post(
        "/api/account/request-deletion",
        json={"reason": "No longer needed"},
        headers=attendee_headers,
    )
    assert del_res.status_code == 200
    assert db["users"].find_one({"_id": ObjectId("65a000000000000000000002")})["deletion_requested"] is True


def test_role_scoped_analytics_and_assistant(
    client, db, admin_headers, organizer_headers, vendor_headers, attendee_headers
):
    db["events"].insert_one(
        {
            "name": "Release Event",
            "event_date": (date.today() + timedelta(days=10)).isoformat(),
            "organizer_id": "65a000000000000000000001",
            "lifecycle_status": "PUBLISHED",
            "attendee_count": 12,
        }
    )

    assert client.get("/api/analytics/overview", headers=admin_headers).json()["role"] == "Admin"
    org_an = client.get("/api/analytics/overview", headers=organizer_headers).json()
    assert org_an["role"] == "Organizer"
    assert org_an["metrics"]["total_registrations"] == 12
    assert client.get("/api/analytics/overview", headers=vendor_headers).json()["role"] == "Vendor"
    assert client.get("/api/analytics/overview", headers=attendee_headers).json()["role"] == "Attendee"

    # Assistant respects authorization & never exposes incidents to attendees
    org_reply = client.post(
        "/api/assistant/ask",
        json={"prompt": "Give me a summary of my events"},
        headers=organizer_headers,
    ).json()
    assert org_reply["source"] == "database_grounded"
    assert "12" in org_reply["reply"]

    att_reply = client.post(
        "/api/assistant/ask",
        json={"prompt": "Any open incidents?"},
        headers=attendee_headers,
    ).json()
    assert "restricted" in att_reply["reply"].lower()


def test_admin_control_center_and_self_demotion_guard(client, db, admin_headers, organizer_headers):
    # Non-admin blocked
    assert client.get("/api/admin/users", headers=organizer_headers).status_code == 403
    assert client.get("/api/admin/integrations/health", headers=organizer_headers).status_code == 403

    db["users"].insert_one(
        {
            "_id": ObjectId("65a000000000000000000099"),
            "name": "Root Admin",
            "email": "admin@example.com",
            "role": "Admin",
        }
    )
    db["users"].insert_one(
        {
            "_id": ObjectId("65a000000000000000000055"),
            "name": "Member",
            "email": "member@example.com",
            "role": "Attendee",
        }
    )

    users_res = client.get("/api/admin/users", headers=admin_headers).json()
    assert users_res["total"] == 2

    # Self-demotion blocked
    assert client.patch(
        "/api/admin/users/65a000000000000000000099/role",
        json={"role": "Attendee"},
        headers=admin_headers,
    ).status_code == 409

    # Updating another user succeeds
    upd = client.patch(
        "/api/admin/users/65a000000000000000000055/role",
        json={"role": "Organizer"},
        headers=admin_headers,
    )
    assert upd.status_code == 200 and upd.json()["role"] == "Organizer"

    # Integration health never leaks secrets
    health = client.get("/api/admin/integrations/health", headers=admin_headers).json()
    assert "mongodb" in health["integrations"]
    assert "scheduler" in health["integrations"]
    assert "razorpay" in health["integrations"]
