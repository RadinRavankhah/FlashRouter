from __future__ import annotations

import asyncio

from flashrouter.storage.repository import Repository


def test_storage_status_starts_ok():
    repo = Repository(None)  # type: ignore[arg-type]
    assert repo.storage_status() == {
        "status": "ok",
        "failures": 0,
        "last_operation": None,
        "last_error": None,
        "last_error_at": None,
    }


def test_note_storage_failure_records_details():
    repo = Repository(None)  # type: ignore[arg-type]
    repo.note_storage_failure("finish_request", RuntimeError("database is locked"))

    status = repo.storage_status()
    assert status["status"] == "degraded"
    assert status["failures"] == 1
    assert status["last_operation"] == "finish_request"
    assert status["last_error"] == "database is locked"
    assert status["last_error_at"] is not None


def test_add_payload_swallows_write_failure_and_records_it():
    repo = Repository(None)  # type: ignore[arg-type]

    async def fail(*args, **kwargs):
        raise RuntimeError("disk is full")

    repo._write = fail  # type: ignore[method-assign]
    asyncio.run(
        repo.add_payload(request_id="req-1", kind="incoming", body="{}")
    )

    status = repo.storage_status()
    assert status["status"] == "degraded"
    assert status["failures"] == 1
    assert status["last_operation"] == "payload"
    assert status["last_error"] == "disk is full"
