"""
Idempotent Eventora demonstration data seeder.
Safe to re-run: removes previously seeded demo records tagged with demo_seed=True
before re-inserting, leaving real accounts (like admin@eventora.com) untouched.
"""

from datetime import date, datetime, timedelta, timezone

from bson import ObjectId

from database import client, db
from routes.auth import hash_password


def _month_date(months_offset: int, day: int = 12) -> str:
    today = date.today().replace(day=1)
    y = today.year
    m = today.month + months_offset
    while m <= 0:
        m += 12
        y -= 1
    while m > 12:
        m -= 12
        y += 1
    return date(y, m, min(day, 28)).isoformat()


def seed():
    now = datetime.now(timezone.utc)

    # Clear only previous demo-seeded documents
    for col_name in (
        "categories",
        "venues",
        "events",
        "ticket_types",
        "vendors",
        "vendor_bookings",
        "vendor_reviews",
        "sponsorships",
        "sponsorship_packages",
        "expenses",
        "payments",
        "refunds",
        "operational_tasks",
        "event_sessions",
        "announcements",
        "incident_reports",
        "event_feedback",
        "waitlists",
    ):
        db[col_name].delete_many({"demo_seed": True})

    # Find Admin account as organizer fallback
    admin = db["users"].find_one({"role": {"$regex": "^admin", "$options": "i"}})
    owner_id = str(admin["_id"]) if admin else str(ObjectId())

    # Demo Vendor & Attendee users (idempotent)
    def ensure_user(email: str, name: str, role: str, password: str) -> str:
        existing = db["users"].find_one({"email": email})
        if existing:
            return str(existing["_id"])
        res = db["users"].insert_one(
            {
                "name": name,
                "email": email,
                "role": role,
                "password_hash": hash_password(password),
                "demo_seed": True,
                "created_at": now,
            }
        )
        return str(res.inserted_id)

    vendor_user_id = ensure_user("vendor.demo@eventora.com", "Aarav Catering", "Vendor", "DemoPass123!")
    attendee_user_id = ensure_user("attendee.demo@eventora.com", "Priya Nair", "Attendee", "DemoPass123!")

    # 1. Categories
    cat_specs = [
        ("Technology", "technology", "Cpu", "Conferences, hackathons, and developer summits"),
        ("Business & Startups", "business-startups", "Briefcase", "Pitch days, leadership forums, and networking"),
        ("Music & Concerts", "music-concerts", "Music", "Live performances, festivals, and acoustic nights"),
        ("Design & UX", "design-ux", "Palette", "Design sprints, creative showcases, and workshops"),
        ("Education", "education", "BookOpen", "Seminars, bootcamps, and academic symposiums"),
    ]
    for name, slug, icon, desc in cat_specs:
        db["categories"].update_one(
            {"slug": slug},
            {
                "$set": {
                    "name": name,
                    "slug": slug,
                    "icon": icon,
                    "description": desc,
                    "is_active": True,
                    "demo_seed": True,
                    "updated_at": now,
                },
                "$setOnInsert": {"created_at": now},
            },
            upsert=True,
        )

    # 2. Venues
    venue_specs = [
        ("Grand Convention Hall", "Bengaluru", "MG Road, Bengaluru", 500),
        ("Marina Bay Pavilion", "Chennai", "ECR Road, Chennai", 350),
        ("Skyview Terrace", "Hyderabad", "HITEC City, Hyderabad", 200),
        ("Innovation Auditorium", "Mumbai", "BKC, Mumbai", 280),
    ]
    venue_ids = []
    for name, city, loc, cap in venue_specs:
        res = db["venues"].insert_one(
            {
                "name": name,
                "city": city,
                "location": loc,
                "capacity": cap,
                "status": "Available",
                "demo_seed": True,
                "created_at": now,
            }
        )
        venue_ids.append((str(res.inserted_id), name, city, loc))

    # 3. Events (4 past months for Forecasting v2 + 4 upcoming/lifecycle states!)
    event_specs = [
        ("Cloud Builders Conf", "Technology", "technology", _month_date(-4, 14), 180, 120000, "Completed", "COMPLETED", False, venue_ids[0], 0),
        ("Startup Founders Mixer", "Business & Startups", "business-startups", _month_date(-3, 18), 220, 95000, "Completed", "COMPLETED", False, venue_ids[1], 499),
        ("Design Systems Day", "Design & UX", "design-ux", _month_date(-2, 11), 260, 110000, "Completed", "COMPLETED", False, venue_ids[2], 799),
        ("AI Engineering Summit", "Technology", "technology", _month_date(-1, 20), 310, 150000, "Completed", "COMPLETED", False, venue_ids[3], 1299),
        ("Eventora Tech Expo 2027", "Technology", "technology", _month_date(0, 26), 240, 250000, "Scheduled", "PUBLISHED", True, venue_ids[0], 999),
        ("Indie Music Night", "Music & Concerts", "music-concerts", _month_date(1, 8), 165, 180000, "Scheduled", "PUBLISHED", True, venue_ids[1], 699),
        ("Future Leaders Forum", "Business & Startups", "business-startups", _month_date(1, 19), 90, 140000, "Scheduled", "PUBLISHED", False, venue_ids[2], 0),
        ("UX Research Bootcamp", "Education", "education", _month_date(2, 5), 0, 80000, "Pending", "SUBMITTED", False, venue_ids[3], 499),
    ]
    event_ids = []
    for name, cat, slug, ev_date, att_count, budget, status, lifecycle, featured, v_info, price in event_specs:
        vid, vname, city, loc = v_info
        res = db["events"].insert_one(
            {
                "name": name,
                "event_type": cat,
                "category": cat,
                "category_slug": slug,
                "short_description": f"Premier {cat.lower()} gathering hosted in {city}.",
                "description": f"Join industry leaders, practitioners, and enthusiasts at {name} at {vname}, {loc}.",
                "event_date": ev_date,
                "end_date": ev_date,
                "start_time": "10:00",
                "end_time": "17:00",
                "venue_id": vid,
                "venue_name": vname,
                "city": city,
                "location": loc,
                "event_format": "in_person",
                "capacity": 400,
                "attendee_count": att_count,
                "budget": budget,
                "price": price,
                "is_free": price == 0,
                "status": status,
                "lifecycle_status": lifecycle,
                "is_featured": featured,
                "is_archived": False,
                "organizer_id": owner_id,
                "created_by": owner_id,
                "published_at": now if lifecycle == "PUBLISHED" else None,
                "demo_seed": True,
                "created_at": now,
                "updated_at": now,
            }
        )
        event_ids.append((str(res.inserted_id), name, ev_date))

    upcoming_ev_id, upcoming_ev_name, upcoming_ev_date = event_ids[4]

    # 4. Ticket Types
    tt_specs = [
        ("Early Bird", 699, 100, 75),
        ("General Admission", 999, 200, 125),
        ("VIP Pass", 2499, 60, 40),
    ]
    for name, price, total, sold in tt_specs:
        db["ticket_types"].update_one(
            {"event_id": upcoming_ev_id, "name_lower": name.lower()},
            {
                "$set": {
                    "event_id": upcoming_ev_id,
                    "name": name,
                    "name_lower": name.lower(),
                    "price": price,
                    "total_quantity": total,
                    "available_quantity": total - sold,
                    "sold_quantity": sold,
                    "is_active": True,
                    "is_refundable": name != "Early Bird",
                    "demo_seed": True,
                    "updated_at": now,
                }
            },
            upsert=True,
        )

    # 5. Vendors & Bookings
    v_res = db["vendors"].update_one(
        {"user_id": vendor_user_id},
        {
            "$set": {
                "user_id": vendor_user_id,
                "business_name": "Aarav Royal Catering",
                "category": "Catering",
                "city": "Bengaluru",
                "status": "Approved",
                "email": "vendor.demo@eventora.com",
                "phone": "9876543210",
                "demo_seed": True,
                "updated_at": now,
            }
        },
        upsert=True,
    )
    v_doc = db["vendors"].find_one({"user_id": vendor_user_id})
    vendor_id = str(v_doc["_id"])

    db["vendor_bookings"].insert_one(
        {
            "event_id": upcoming_ev_id,
            "event_name": upcoming_ev_name,
            "organizer_id": owner_id,
            "vendor_id": vendor_id,
            "vendor_user_id": vendor_user_id,
            "vendor_name": "Aarav Royal Catering",
            "service_category": "Catering",
            "event_date": upcoming_ev_date,
            "start_time": "09:00",
            "end_time": "17:00",
            "status": "CONFIRMED",
            "quoted_amount": "65000.00",
            "currency": "INR",
            "demo_seed": True,
            "created_at": now,
        }
    )

    # 6. Sponsorships & Packages
    sponsor_rows = [
        (upcoming_ev_id, "NovaCloud Systems", "Title", 150000),
        (event_ids[5][0], "Pulse Audio", "Platinum", 85000),
        (event_ids[6][0], "Vertex Capital", "Gold", 60000),
    ]
    for ev_id, s_name, tier, amt in sponsor_rows:
        db["sponsorships"].insert_one(
            {
                "event_id": ev_id,
                "sponsor_name": s_name,
                "tier": tier,
                "amount": amt,
                "status": "Confirmed",
                "demo_seed": True,
                "created_at": now,
            }
        )

    db["sponsorship_packages"].insert_many(
        [
            {"event_id": upcoming_ev_id, "name": "Gold Partner", "tier": "Gold", "price": "75000.00", "currency": "INR", "benefits": ["Keynote mention", "Expo booth"], "total_slots": 3, "available_slots": 2, "status": "PUBLISHED", "demo_seed": True, "created_at": now},
            {"event_id": upcoming_ev_id, "name": "Silver Partner", "tier": "Silver", "price": "40000.00", "currency": "INR", "benefits": ["Website logo", "2 VIP passes"], "total_slots": 5, "available_slots": 4, "status": "PUBLISHED", "demo_seed": True, "created_at": now},
        ]
    )

    # 7. Expenses
    exp_rows = [
        (upcoming_ev_id, "Venue", "Convention Hall Booking", 85000, "Approved"),
        (upcoming_ev_id, "Catering", "Lunch & Coffee Break Deposit", 42000, "Approved"),
        (upcoming_ev_id, "Marketing", "Social & Banner Ads", 28000, "Pending"),
        (event_ids[5][0], "Equipment", "Stage Lighting & Sound", 54000, "Approved"),
        (event_ids[5][0], "Security", "Event Security Team", 19000, "Pending"),
    ]
    for ev_id, cat, title, amt, status in exp_rows:
        db["expenses"].insert_one(
            {
                "event_id": ev_id,
                "category": cat,
                "title": title,
                "description": title,
                "amount": amt,
                "status": status,
                "demo_seed": True,
                "created_at": now,
            }
        )

    # 8. Payments & Refunds
    db["payments"].insert_many(
        [
            {"order_id": "ORD-DEMO-001", "event_id": upcoming_ev_id, "user_id": attendee_user_id, "quantity": 2, "amount": 1998.0, "currency": "INR", "status": "VERIFIED", "demo_seed": True, "created_at": now},
            {"order_id": "ORD-DEMO-002", "event_id": upcoming_ev_id, "user_id": attendee_user_id, "quantity": 1, "amount": 2499.0, "currency": "INR", "status": "VERIFIED", "demo_seed": True, "created_at": now},
            {"order_id": "ORD-DEMO-003", "event_id": event_ids[5][0], "user_id": attendee_user_id, "quantity": 1, "amount": 699.0, "currency": "INR", "status": "PENDING", "demo_seed": True, "created_at": now},
        ]
    )

    # 9. Operations: Tasks, Sessions, Announcements, Incidents, Feedback
    db["operational_tasks"].insert_many(
        [
            {"event_id": upcoming_ev_id, "title": "Confirm AV & stage lighting", "priority": "HIGH", "status": "COMPLETED", "demo_seed": True, "created_at": now},
            {"event_id": upcoming_ev_id, "title": "Print attendee QR badges", "priority": "MEDIUM", "status": "COMPLETED", "demo_seed": True, "created_at": now},
            {"event_id": upcoming_ev_id, "title": "Finalize catering headcount", "priority": "URGENT", "status": "IN_PROGRESS", "demo_seed": True, "created_at": now},
        ]
    )

    db["event_sessions"].insert_many(
        [
            {"event_id": upcoming_ev_id, "title": "Opening Keynote: Building at Scale", "session_date": upcoming_ev_date, "start_time": "10:00", "end_time": "11:00", "room": "Main Stage", "room_lower": "main stage", "speaker": "Dr. Meera Iyer", "capacity": 400, "demo_seed": True, "created_at": now},
            {"event_id": upcoming_ev_id, "title": "Hands-on FastAPI & MongoDB Lab", "session_date": upcoming_ev_date, "start_time": "11:30", "end_time": "13:00", "room": "Workshop Room B", "room_lower": "workshop room b", "speaker": "Karthik Menon", "capacity": 120, "demo_seed": True, "created_at": now},
        ]
    )

    db["announcements"].insert_one(
        {
            "event_id": upcoming_ev_id,
            "title": "Doors open at 9:00 AM",
            "message": "Please keep your Eventora QR ticket ready at Gate A for fast check-in.",
            "announcement_type": "SCHEDULE_UPDATE",
            "target_audience": "ALL",
            "status": "PUBLISHED",
            "demo_seed": True,
            "created_at": now,
        }
    )

    db["incident_reports"].insert_one(
        {
            "event_id": upcoming_ev_id,
            "title": "Check-in Wi-Fi backup check",
            "description": "Verify secondary LTE router at Registration Desk B.",
            "category": "Equipment",
            "severity": "MEDIUM",
            "status": "OPEN",
            "reported_by": owner_id,
            "demo_seed": True,
            "created_at": now,
        }
    )

    db["event_feedback"].insert_many(
        [
            {"event_id": upcoming_ev_id, "user_id": attendee_user_id, "user_name": "Priya Nair", "overall_rating": 5, "venue_rating": 5, "organization_rating": 5, "comment": "Super smooth check-in and great speakers!", "is_anonymous": False, "status": "APPROVED", "demo_seed": True, "created_at": now},
            {"event_id": upcoming_ev_id, "user_id": f"{owner_id}-demo-2", "user_name": "Rohan Das", "overall_rating": 4, "venue_rating": 4, "organization_rating": 5, "comment": "Loved the workshops; coffee line was slightly long.", "is_anonymous": True, "status": "APPROVED", "demo_seed": True, "created_at": now},
        ]
    )

    print("Demo data seeded successfully!")
    print(f"  Categories: {len(cat_specs)}")
    print(f"  Venues: {len(venue_ids)}")
    print(f"  Events: {len(event_ids)} (4 past months + 4 upcoming/submitted)")
    print(f"  Sponsors: {len(sponsor_rows)} | Expenses: {len(exp_rows)} | Tasks: 3 | Sessions: 2")


if __name__ == "__main__":
    try:
        seed()
    finally:
        client.close()
