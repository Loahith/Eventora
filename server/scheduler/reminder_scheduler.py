# scheduler/reminder_scheduler.py

import logging
import os
import socket
import uuid
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

from services.notification_service import process_event_reminders


logger = logging.getLogger(__name__)

IST = ZoneInfo("Asia/Kolkata")

REMINDER_JOB_ID = "eventora_event_reminders"

REMINDER_INTERVAL_MINUTES = 30

SCHEDULER_LOCK_COLLECTION = "scheduler_locks"

DEFAULT_LOCK_TTL_SECONDS = 1500  # 25 minutes (< 30 min interval)

INSTANCE_ID = f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:8]}"


def _is_scheduler_enabled() -> bool:
    raw = os.getenv("ENABLE_SCHEDULER", "true").strip().lower()
    return raw not in {"0", "false", "no", "off"}


def _get_lock_ttl_seconds() -> int:
    try:
        ttl = int(os.getenv("SCHEDULER_LOCK_TTL_SECONDS", str(DEFAULT_LOCK_TTL_SECONDS)))
        return max(60, ttl)
    except (TypeError, ValueError):
        return DEFAULT_LOCK_TTL_SECONDS


def acquire_scheduler_lock(
    db,
    lock_id: str = REMINDER_JOB_ID,
    ttl_seconds: int | None = None,
    owner: str | None = None,
) -> bool:
    """
    Atomically acquire a MongoDB-backed lease lock so reminder jobs
    cannot execute concurrently across multiple workers/replicas.
    """
    now = datetime.now(timezone.utc)
    lease_seconds = ttl_seconds if ttl_seconds is not None else _get_lock_ttl_seconds()
    expires_at = now + timedelta(seconds=lease_seconds)
    lock_owner = owner or INSTANCE_ID

    locks = db[SCHEDULER_LOCK_COLLECTION]

    try:
        doc = locks.find_one_and_update(
            {
                "_id": lock_id,
                "$or": [
                    {"expires_at": {"$lte": now}},
                    {"owner": lock_owner},
                ],
            },
            {
                "$set": {
                    "owner": lock_owner,
                    "acquired_at": now,
                    "expires_at": expires_at,
                }
            },
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )
        return bool(doc and doc.get("owner") == lock_owner)
    except DuplicateKeyError:
        return False


def renew_scheduler_lock(
    db,
    lock_id: str = REMINDER_JOB_ID,
    ttl_seconds: int | None = None,
    owner: str | None = None,
) -> bool:
    """
    Extend an active lease only if the caller still owns it.
    Prevents a stale worker from extending a lock stolen by another worker.
    """
    now = datetime.now(timezone.utc)
    lease_seconds = ttl_seconds if ttl_seconds is not None else _get_lock_ttl_seconds()
    expires_at = now + timedelta(seconds=lease_seconds)
    lock_owner = owner or INSTANCE_ID

    result = db[SCHEDULER_LOCK_COLLECTION].update_one(
        {
            "_id": lock_id,
            "owner": lock_owner,
            "expires_at": {"$gt": now},
        },
        {
            "$set": {
                "expires_at": expires_at,
                "renewed_at": now,
            }
        },
    )
    return result.matched_count == 1


def release_scheduler_lock(
    db,
    lock_id: str = REMINDER_JOB_ID,
    owner: str | None = None,
) -> bool:
    """
    Conditionally release a lease lock only if the caller still owns it.
    An expired or stolen lease cannot be released by its previous owner.
    """
    lock_owner = owner or INSTANCE_ID
    result = db[SCHEDULER_LOCK_COLLECTION].delete_one(
        {
            "_id": lock_id,
            "owner": lock_owner,
        }
    )
    return result.deleted_count == 1


# ---------------------------------------------------------
# SCHEDULER INSTANCE
# ---------------------------------------------------------

scheduler = AsyncIOScheduler(
    timezone=IST,
)


# ---------------------------------------------------------
# REMINDER JOB
# ---------------------------------------------------------

def run_reminder_job(db):
    """
    Execute the event reminder service.

    This function is called:
        1. Immediately when the scheduler starts.
        2. Every 30 minutes afterwards.

    Errors are logged instead of crashing the scheduler.
    """

    run_owner = f"{INSTANCE_ID}:{uuid.uuid4().hex[:8]}"
    acquired = False

    try:
        acquired = acquire_scheduler_lock(db, owner=run_owner)
        if not acquired:
            logger.info(
                "Skipping Eventora reminder job: another worker holds an active lease lock."
            )
            return {
                "processed": 0,
                "created": 0,
                "skipped": 0,
                "lock_skipped": True,
                "success": True,
            }

        logger.info(
            "Starting Eventora reminder job at %s",
            datetime.now(IST).isoformat(),
        )

        result = process_event_reminders(db)

        logger.info(
            "Eventora reminder job completed successfully: %s",
            result,
        )

        return result

    except Exception:
        logger.exception(
            "Eventora reminder job failed."
        )

        return {
            "processed": 0,
            "created": 0,
            "skipped": 0,
            "success": False,
        }

    finally:
        if acquired:
            try:
                release_scheduler_lock(db, owner=run_owner)
            except Exception:
                logger.exception(
                    "Failed to release Eventora reminder scheduler lock."
                )


# ---------------------------------------------------------
# START SCHEDULER
# ---------------------------------------------------------

def start_reminder_scheduler(db):
    """
    Start the automatic event reminder scheduler.

    Execution:
        - First execution: Immediately at startup.
        - Subsequent executions: Every 30 minutes.

    The scheduler uses the MongoDB connection supplied
    by the FastAPI application.
    """

    if db is None:
        raise ValueError(
            "MongoDB database instance is required "
            "to start the reminder scheduler."
        )

    if not _is_scheduler_enabled():
        logger.info(
            "Eventora reminder scheduler disabled via ENABLE_SCHEDULER=false."
        )
        return

    # Prevent multiple scheduler instances/jobs.
    if scheduler.running:
        existing_job = scheduler.get_job(
            REMINDER_JOB_ID
        )

        if existing_job:
            logger.info(
                "Eventora reminder scheduler is already running."
            )
            return

    # Remove an old job if it exists.
    existing_job = scheduler.get_job(
        REMINDER_JOB_ID
    )

    if existing_job:
        scheduler.remove_job(
            REMINDER_JOB_ID
        )

    # Register the reminder job.
    scheduler.add_job(
        run_reminder_job,
        trigger=IntervalTrigger(
            minutes=REMINDER_INTERVAL_MINUTES,
            timezone=IST,
        ),
        args=[db],
        id=REMINDER_JOB_ID,
        name="Eventora Event Reminders",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=900,
        next_run_time=datetime.now(IST),
    )

    # Start scheduler only after registering the job.
    if not scheduler.running:
        scheduler.start()

    logger.info(
        "Eventora reminder scheduler started. "
        "First execution: immediate. "
        "Next executions: every %s minutes. "
        "Timezone: Asia/Kolkata.",
        REMINDER_INTERVAL_MINUTES,
    )


# ---------------------------------------------------------
# STOP SCHEDULER
# ---------------------------------------------------------

def stop_reminder_scheduler():
    """
    Stop the scheduler during FastAPI shutdown.
    """

    if not scheduler.running:
        logger.info(
            "Eventora reminder scheduler is not running."
        )
        return

    try:
        scheduler.shutdown(
            wait=False,
        )

        logger.info(
            "Eventora reminder scheduler stopped successfully."
        )

    except Exception:
        logger.exception(
            "Failed to stop Eventora reminder scheduler."
        )


# ---------------------------------------------------------
# SCHEDULER STATUS
# ---------------------------------------------------------

def is_reminder_scheduler_running() -> bool:
    """Return whether the reminder scheduler is active."""

    return scheduler.running