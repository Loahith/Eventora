from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from scheduler.reminder_scheduler import (
    SCHEDULER_LOCK_COLLECTION,
    acquire_scheduler_lock,
    release_scheduler_lock,
    renew_scheduler_lock,
    run_reminder_job,
)


def test_scheduler_lock_blocks_second_worker(db):
    assert acquire_scheduler_lock(
        db,
        lock_id="test_job",
        ttl_seconds=300,
        owner="worker-1",
    ) is True

    # Second worker cannot acquire an active lease.
    assert acquire_scheduler_lock(
        db,
        lock_id="test_job",
        ttl_seconds=300,
        owner="worker-2",
    ) is False

    # Same worker can renew its own lease.
    assert renew_scheduler_lock(
        db,
        lock_id="test_job",
        ttl_seconds=300,
        owner="worker-1",
    ) is True


def test_scheduler_lock_simultaneous_worker_attempts(db):
    def try_lock(worker_id):
        return acquire_scheduler_lock(
            db,
            lock_id="race_job",
            ttl_seconds=300,
            owner=f"worker-{worker_id}",
        )

    with ThreadPoolExecutor(max_workers=6) as executor:
        results = list(executor.map(try_lock, range(6)))

    assert results.count(True) == 1
    assert results.count(False) == 5


def test_scheduler_lock_allows_takeover_after_expiry(db):
    expired_at = datetime.now(timezone.utc) - timedelta(seconds=10)
    db[SCHEDULER_LOCK_COLLECTION].insert_one(
        {
            "_id": "expired_job",
            "owner": "worker-old",
            "acquired_at": expired_at - timedelta(minutes=10),
            "expires_at": expired_at,
        }
    )

    assert acquire_scheduler_lock(
        db,
        lock_id="expired_job",
        ttl_seconds=300,
        owner="worker-new",
    ) is True

    # Previous owner cannot release or renew a stolen/expired lease.
    assert release_scheduler_lock(db, lock_id="expired_job", owner="worker-old") is False
    assert renew_scheduler_lock(db, lock_id="expired_job", ttl_seconds=300, owner="worker-old") is False

    # Current owner can safely release it.
    assert release_scheduler_lock(db, lock_id="expired_job", owner="worker-new") is True
    assert db[SCHEDULER_LOCK_COLLECTION].find_one({"_id": "expired_job"}) is None


def test_scheduler_lock_worker_crash_recovery(db):
    # Simulate a crashed worker whose lease has expired without release.
    crashed_expiry = datetime.now(timezone.utc) - timedelta(seconds=1)
    db[SCHEDULER_LOCK_COLLECTION].insert_one(
        {
            "_id": "crash_job",
            "owner": "crashed-worker",
            "acquired_at": crashed_expiry - timedelta(minutes=25),
            "expires_at": crashed_expiry,
        }
    )

    assert acquire_scheduler_lock(
        db,
        lock_id="crash_job",
        ttl_seconds=300,
        owner="recovery-worker",
    ) is True


def test_run_reminder_job_skips_when_locked(db):
    future_expiry = datetime.now(timezone.utc) + timedelta(minutes=15)
    db[SCHEDULER_LOCK_COLLECTION].insert_one(
        {
            "_id": "eventora_event_reminders",
            "owner": "other-worker",
            "acquired_at": datetime.now(timezone.utc),
            "expires_at": future_expiry,
        }
    )

    result = run_reminder_job(db)
    assert result["success"] is True
    assert result.get("lock_skipped") is True
    # Lock belonging to other-worker must remain intact.
    lock_doc = db[SCHEDULER_LOCK_COLLECTION].find_one({"_id": "eventora_event_reminders"})
    assert lock_doc is not None
    assert lock_doc["owner"] == "other-worker"
