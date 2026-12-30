
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pymongo.errors import PyMongoError

from database import connect_mongodb, client

# ---------------------------------------------------------
# ROUTE IMPORTS
# ---------------------------------------------------------

from routes.auth import router as auth_router
from routes.events import router as events_router
from routes.venues import router as venues_router
from routes.resources import router as resources_router
from routes.attendees import router as attendees_router
from routes.tickets import router as tickets_router
from routes.vendors import router as vendors_router
from routes.budgets import router as budgets_router
from routes.sponsorships import router as sponsorships_router
from routes.notifications import router as notifications_router
from routes.resource_optimization import (
    router as resource_optimization_router,
)
from routes.testing import router as testing_router
from routes.forecasting import router as forecasting_router
from routes.forecasting_v2 import router as forecasting_v2_router
from routes.categories import router as categories_router
from routes.lifecycle import router as lifecycle_router
from routes.marketplace import router as marketplace_router
from routes.ticket_types import router as ticket_types_router
from routes.waitlist import router as waitlist_router
from routes.payments import router as payments_router
from routes.vendor_bookings import router as vendor_bookings_router
from routes.finance import router as finance_router
from routes.sponsorship_packages import router as sponsorship_packages_router
from routes.operations import router as operations_router
from routes.communication import router as communication_router
from routes.feedback import router as feedback_router
from routes.account import router as account_router
from routes.analytics import router as analytics_router
from routes.assistant import router as assistant_router
from routes.admin_control import router as admin_control_router


# ---------------------------------------------------------
# SCHEDULER IMPORTS
# ---------------------------------------------------------

from scheduler.reminder_scheduler import (
    start_reminder_scheduler,
    stop_reminder_scheduler,
)


# =========================================================
# APPLICATION LIFESPAN
# =========================================================

@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Application startup and shutdown lifecycle.

    Startup:
        1. Connect to MongoDB.
        2. Verify database connectivity.
        3. Create required indexes.
        4. Start automatic event reminder scheduler.

    Shutdown:
        1. Stop the reminder scheduler.
        2. Close MongoDB connection.
    """

    scheduler_started = False

    try:
        # -------------------------------------------------
        # MONGODB CONNECTION
        # -------------------------------------------------

        db = connect_mongodb()

        app.state.db = db

        # Verify MongoDB connectivity.
        db.command("ping")

        print(f"MongoDB connected successfully: {db.name}")

        # -------------------------------------------------
        # DIGITAL TICKET INDEXES
        # -------------------------------------------------

        # Every ticket must have a unique ticket ID.
        db["tickets"].create_index(
            [("ticket_id", 1)],
            unique=True,
            name="unique_ticket_id",
        )

        # Each registration can have only one digital ticket.
        db["tickets"].create_index(
            [("registration_id", 1)],
            unique=True,
            name="unique_ticket_registration",
        )

        print("Digital ticket indexes are ready.")

        # -------------------------------------------------
        # NOTIFICATION INDEXES
        # -------------------------------------------------

        # Efficient notification retrieval.
        db["notifications"].create_index(
            [
                ("recipient_id", 1),
                ("created_at", -1),
            ],
            name="notification_recipient_created",
        )

        # Efficient unread notification filtering.
        db["notifications"].create_index(
            [
                ("recipient_id", 1),
                ("is_read", 1),
            ],
            name="notification_recipient_read",
        )

        # Prevent duplicate reminder notifications.
        db["notifications"].create_index(
            [
                ("recipient_id", 1),
                ("dedupe_key", 1),
            ],
            unique=True,
            partialFilterExpression={
                "dedupe_key": {
                    "$type": "string"
                }
            },
            name="unique_notification_dedupe",
        )

        print("Notification indexes are ready.")

        # -------------------------------------------------
        # VENDOR INDEXES
        # -------------------------------------------------

        # One vendor profile per user account.
        db["vendors"].create_index(
            [("user_id", 1)],
            unique=True,
            name="unique_vendor_user_id",
        )

        # Efficient filtering of approved vendor profiles.
        db["vendors"].create_index(
            [
                ("status", 1),
                ("category", 1),
            ],
            name="vendor_status_category",
        )

        # Efficient vendor directory filtering by city.
        db["vendors"].create_index(
            [
                ("status", 1),
                ("city", 1),
            ],
            name="vendor_status_city",
        )

        print("Vendor indexes are ready.")

        # -------------------------------------------------
        # STAGE 2: CATEGORIES, BOOKMARKS & LIFECYCLE INDEXES
        # -------------------------------------------------

        db["categories"].create_index(
            [("slug", 1)],
            unique=True,
            name="unique_category_slug",
        )

        db["event_bookmarks"].create_index(
            [("user_id", 1), ("event_id", 1)],
            unique=True,
            name="unique_user_event_bookmark",
        )

        db["events"].create_index(
            [("lifecycle_status", 1), ("event_date", 1)],
            name="events_lifecycle_date",
        )

        db["events"].create_index(
            [("category_slug", 1), ("lifecycle_status", 1)],
            name="events_category_lifecycle",
        )

        print("Stage 2 marketplace & lifecycle indexes are ready.")

        # -------------------------------------------------
        # STAGE 3: TICKET TYPES, WAITLIST & PAYMENTS INDEXES
        # -------------------------------------------------

        db["ticket_types"].create_index(
            [("event_id", 1), ("name_lower", 1)],
            unique=True,
            name="unique_event_ticket_type_name",
        )

        db["waitlists"].create_index(
            [("event_id", 1), ("position", 1)],
            name="waitlist_event_position",
        )

        db["waitlists"].create_index(
            [("event_id", 1), ("user_id", 1)],
            unique=True,
            partialFilterExpression={"status": {"$in": ["WAITING", "OFFERED"]}},
            name="unique_active_waitlist_entry",
        )

        db["payments"].create_index(
            [("order_id", 1)],
            unique=True,
            name="unique_payment_order_id",
        )

        db["payment_webhook_events"].create_index(
            [("event_id", 1)],
            unique=True,
            name="unique_payment_webhook_event",
        )

        print("Stage 3 ticketing, waitlist & payment indexes are ready.")

        # -------------------------------------------------
        # STAGE 4: VENDOR BOOKINGS, FINANCE & SPONSORSHIP PACKAGES
        # -------------------------------------------------

        db["vendor_bookings"].create_index(
            [("vendor_id", 1), ("event_date", 1), ("status", 1)],
            name="vendor_booking_availability",
        )

        db["financial_audit_logs"].create_index(
            [("created_at", -1)],
            name="financial_audit_created",
        )

        db["sponsorship_applications"].create_index(
            [("package_id", 1), ("applicant_id", 1)],
            name="sponsor_application_unique_lookup",
        )

        print("Stage 4 vendor, finance & sponsorship indexes are ready.")

        # -------------------------------------------------
        # STAGE 5: OPERATIONS, COMMUNICATION & FEEDBACK
        # -------------------------------------------------

        db["operational_tasks"].create_index(
            [("event_id", 1), ("status", 1), ("priority", 1)],
            name="operational_tasks_filter",
        )

        db["event_sessions"].create_index(
            [("event_id", 1), ("session_date", 1), ("room_lower", 1)],
            name="event_sessions_room_schedule",
        )

        db["event_feedback"].create_index(
            [("event_id", 1), ("user_id", 1)],
            unique=True,
            name="unique_event_user_feedback",
        )

        db["notification_preferences"].create_index(
            [("user_id", 1)],
            unique=True,
            name="unique_notification_prefs_user",
        )

        print("Stage 5 operations, communication & feedback indexes are ready.")

        # -------------------------------------------------
        # START EVENT REMINDER SCHEDULER
        # -------------------------------------------------

        # Reminder execution is guarded by a MongoDB lease lock
        # (scheduler_locks) and can also be disabled per worker via
        # ENABLE_SCHEDULER=false.

        enable_scheduler = os.getenv(
            "ENABLE_SCHEDULER", "true"
        ).strip().lower() not in {"0", "false", "no", "off"}

        if enable_scheduler:
            start_reminder_scheduler(db)
            scheduler_started = True
            print("Event reminder scheduler started successfully.")
        else:
            print("Event reminder scheduler disabled (ENABLE_SCHEDULER=false).")

        # -------------------------------------------------
        # APPLICATION READY
        # -------------------------------------------------

        print("--------------------------------------------")
        print("Eventora API is ready.")
        print(f"Database : {db.name}")
        print(f"Scheduler: {'Active' if scheduler_started else 'Disabled'}")
        print("--------------------------------------------")

        yield

    except Exception as exc:
        print(
            "Application startup/runtime failed: "
            f"{type(exc).__name__}: {exc}"
        )

        raise

    finally:
        # -------------------------------------------------
        # STOP SCHEDULER
        # -------------------------------------------------

        if scheduler_started:
            try:
                stop_reminder_scheduler()

                print("Event reminder scheduler stopped.")

            except Exception as exc:
                print(
                    "Scheduler shutdown failed: "
                    f"{type(exc).__name__}: {exc}"
                )

        # -------------------------------------------------
        # CLOSE MONGODB CONNECTION
        # -------------------------------------------------

        try:
            client.close()

            print("MongoDB connection closed.")

        except Exception as exc:
            print(
                "MongoDB shutdown failed: "
                f"{type(exc).__name__}: {exc}"
            )


# =========================================================
# FASTAPI APPLICATION
# =========================================================

app = FastAPI(
    title="Eventora API",
    description=(
        "Event management backend built with Python and MongoDB Atlas, "
        "including digital tickets, QR-code verification, "
        "vendor management, notifications, and automated event reminders."
    ),
    version="1.3.0",
    lifespan=lifespan,
)


# =========================================================
# CORS CONFIGURATION
# =========================================================

# Read allowed frontend origins from environment variables.
#
# Example:
# ALLOWED_ORIGINS=http://localhost:5173,https://your-frontend.vercel.app

allowed_origins = [
    origin.strip().rstrip("/")
    for origin in os.getenv(
        "ALLOWED_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173",
    ).split(",")
    if origin.strip()
]
print("CORS ALLOWED ORIGINS:", allowed_origins)
app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# =========================================================
# API ROUTERS
# =========================================================

app.include_router(auth_router)
app.include_router(events_router)
app.include_router(venues_router)
app.include_router(resources_router)
app.include_router(attendees_router)
app.include_router(tickets_router)
app.include_router(vendors_router)
app.include_router(budgets_router)
app.include_router(sponsorships_router)
app.include_router(notifications_router)
app.include_router(resource_optimization_router)
app.include_router(forecasting_router)
app.include_router(forecasting_v2_router)
app.include_router(categories_router)
app.include_router(lifecycle_router)
app.include_router(marketplace_router)
app.include_router(ticket_types_router)
app.include_router(waitlist_router)
app.include_router(payments_router)
app.include_router(vendor_bookings_router)
app.include_router(finance_router)
app.include_router(sponsorship_packages_router)
app.include_router(operations_router)
app.include_router(communication_router)
app.include_router(feedback_router)
app.include_router(account_router)
app.include_router(analytics_router)
app.include_router(assistant_router)
app.include_router(admin_control_router)
app.include_router(testing_router)


# =========================================================
# ROOT ENDPOINT
# GET /
# =========================================================

@app.get("/", tags=["Health"])
def root():
    return {
        "success": True,
        "message": "Welcome to Eventora Python API!",
    }


# =========================================================
# API HEALTH CHECK
# GET /api/health
# =========================================================

@app.get("/api/health", tags=["Health"])
def api_health():
    return {
        "success": True,
        "status": "healthy",
        "message": "Eventora API is running.",
    }


# =========================================================
# DATABASE HEALTH CHECK
# GET /api/db-health
# =========================================================

@app.get("/api/db-health", tags=["Health"])
def database_health():
    try:
        db = app.state.db
        db.command("ping")

        return {
            "success": True,
            "message": "MongoDB Atlas is connected!",
            "database": db.name,
            "status": "connected",
        }

    except PyMongoError as exc:
        return {
            "success": False,
            "message": "MongoDB connection check failed.",
            "status": "disconnected",
            "error_type": type(exc).__name__,
        }

    except Exception as exc:
        return {
            "success": False,
            "message": "Database health check failed.",
            "status": "error",
            "error_type": type(exc).__name__,
        }
