import pytest
import uuid
import os
from unittest.mock import AsyncMock, MagicMock, patch
from datetime import datetime
from sqlalchemy import select

from lake.models import DataSourceConfig, RawEmail, Email
from api.schemas import CleanEmail, EmailRecipient
from sources.connector import GmailAPIConnector, AppleMailConnector
from jobs.tasks import async_run_source_sync

@pytest.mark.asyncio
async def test_create_and_list_data_sources(async_client):
    # 1. Post to create a new source config (IMAP)
    create_payload = {
        "name": "My Business Mailbox",
        "source_type": "imap",
        "config": {
            "host": "imap.mail.com",
            "port": 993,
            "username": "biz@mail.com",
            "folder": "INBOX"
        },
        "credentials": {
            "password": "super-secret-password"
        }
    }
    
    response = await async_client.post("/api/v1/sources/", json=create_payload)
    assert response.status_code == 201
    data = response.json()
    assert data["name"] == "My Business Mailbox"
    assert data["source_type"] == "imap"
    assert data["config"]["host"] == "imap.mail.com"
    
    # 2. Get list of sources and check it exists
    list_response = await async_client.get("/api/v1/sources/")
    assert list_response.status_code == 200
    list_data = list_response.json()
    assert len(list_data) >= 1
    assert any(src["name"] == "My Business Mailbox" for src in list_data)

@pytest.mark.asyncio
async def test_delete_data_source(async_client, db_session):
    # Insert a dummy source config direct in DB
    source = DataSourceConfig(
        name="Delete Me",
        source_type="apple_mail",
        config={"mail_dir": "/tmp/deleted-mail-dir"},
        is_active=True
    )
    db_session.add(source)
    await db_session.commit()
    await db_session.refresh(source)
    
    # Delete via endpoint
    response = await async_client.delete(f"/api/v1/sources/{source.id}")
    assert response.status_code == 204
    
    # Query database and verify it is gone
    stmt = select(DataSourceConfig).where(DataSourceConfig.id == source.id)
    res = await db_session.execute(stmt)
    assert res.scalar_one_or_none() is None

@pytest.mark.asyncio
async def test_google_oauth_login_mock(async_client):
    # Trigger login endpoint
    response = await async_client.get("/api/v1/sources/oauth/google/login", follow_redirects=False)
    assert response.status_code == 307  # Redirect response
    # Verify that in mock mode it redirects to callback
    assert "/api/v1/sources/oauth/google/callback" in response.headers["location"]
    assert "code=mock_oauth_code_xyz" in response.headers["location"]

@pytest.mark.asyncio
async def test_google_oauth_callback_mock(async_client, db_session):
    # Trigger callback with mock code
    callback_url = "/api/v1/sources/oauth/google/callback?code=mock_oauth_code_xyz&state=mock_state"
    response = await async_client.get(callback_url, follow_redirects=False)
    assert response.status_code == 307
    # Redirects back to frontend
    assert "http://localhost:6173" in response.headers["location"]
    assert "sync=success" in response.headers["location"]

    # Verify a new gmail_api data source was inserted into the database
    stmt = select(DataSourceConfig).where(DataSourceConfig.source_type == "gmail_api")
    res = await db_session.execute(stmt)
    gmail_source = res.scalars().first()
    assert gmail_source is not None
    assert gmail_source.name == "Gmail Demo Sync"
    # Credentials are encrypted at rest; the raw column must not contain plaintext.
    assert "access_token" not in gmail_source.credentials
    from gateway.crypto import decrypt_json
    assert decrypt_json(gmail_source.credentials)["access_token"] == "mock_access_token_123"

@pytest.mark.asyncio
async def test_trigger_sync_endpoint(async_client, db_session):
    # Create a source config
    source = DataSourceConfig(
        name="Sync Ingestion Test",
        source_type="imap",
        config={"host": "imap.test.com", "username": "user@test.com"},
        is_active=True
    )
    db_session.add(source)
    await db_session.commit()
    await db_session.refresh(source)

    # Mock task_queue.enqueue
    with patch("api.router_sources.task_queue.enqueue") as mock_enqueue:
        response = await async_client.post(f"/api/v1/sources/{source.id}/sync")
        assert response.status_code == 202
        data = response.json()
        assert "job_id" in data
        assert data["status"] == "sync_enqueued"
        assert mock_enqueue.called

@pytest.mark.asyncio
async def test_apple_mail_connector_parsing(tmp_path):
    # Create mock Apple Mail folder with an emlx file
    mail_dir = tmp_path / "Mail"
    inbox_dir = mail_dir / "INBOX.mbox"
    inbox_dir.mkdir(parents=True)
    
    # Construct a sample emlx content: length + raw email content + plist
    raw_email_content = (
        b"From: John Doe <john@doe.com>\n"
        b"To: Recipient <me@klarlens.com>\n"
        b"Subject: Test Apple Mail\n"
        b"Date: Thu, 04 Jun 2026 12:00:00 +0200\n"
        b"Message-ID: <apple-mail-msg-123>\n"
        b"\n"
        b"This is the body of the local Apple Mail email."
    )
    length = len(raw_email_content)
    emlx_payload = f"{length}\n".encode("ascii") + raw_email_content + b"\n<?xml plist...>"
    
    file_path = inbox_dir / "123.emlx"
    file_path.write_bytes(emlx_payload)
    
    # Initialize connector
    connector = AppleMailConnector(mail_dir=str(mail_dir))
    await connector.connect()
    assert connector.is_connected
    
    # Fetch recent emails
    clean_emails = await connector.fetch_recent(limit=10)
    await connector.disconnect()
    
    assert len(clean_emails) == 1
    email = clean_emails[0]
    assert email.subject == "Test Apple Mail"
    assert email.sender == "John Doe <john@doe.com>"
    assert email.body == "This is the body of the local Apple Mail email."
    assert email.message_id == "<apple-mail-msg-123>"

class MockSessionContext:
    def __init__(self, session):
        self.session = session
    async def __aenter__(self):
        return self.session
    async def __aexit__(self, exc_type, exc_val, exc_tb):
        pass


@pytest.mark.asyncio
@patch("jobs.tasks.publish_ws_message")
async def test_async_run_source_sync(mock_publish, db_session, tmp_path):
    # Setup mock Apple Mail files
    mail_dir = tmp_path / "AppleMail"
    inbox_dir = mail_dir / "INBOX"
    inbox_dir.mkdir(parents=True)
    
    raw_email_content = (
        b"From: Lead Customer <lead@biz.com>\n"
        b"To: me@klarlens.com\n"
        b"Subject: Request for Quotation: Web Storefront\n"
        b"Date: Thu, 04 Jun 2026 12:30:00 +0200\n"
        b"Message-ID: <rfq-web-999>\n"
        b"\n"
        b"We want to build a React storefront. Can you provide a price quote?"
    )
    length = len(raw_email_content)
    emlx_payload = f"{length}\n".encode("ascii") + raw_email_content + b"\n"
    (inbox_dir / "999.emlx").write_bytes(emlx_payload)

    # Insert Apple Mail source configuration
    source = DataSourceConfig(
        name="Local Inbox Sync",
        source_type="apple_mail",
        config={"mail_dir": str(mail_dir), "limit": 10},
        is_active=True
    )
    db_session.add(source)
    await db_session.commit()
    await db_session.refresh(source)

    # Execute synchronization task
    job_id = "test-sync-job-id"
    # Patch process_email_task to prevent actual RQ enqueueing during tests
    with patch("jobs.tasks.task_queue.enqueue") as mock_enqueue, \
         patch("jobs.tasks.AsyncSessionLocal", return_value=MockSessionContext(db_session)):
        await async_run_source_sync(job_id, str(source.id))
        
        # Verify raw email was created
        stmt = select(RawEmail).where(RawEmail.message_id == "<rfq-web-999>")
        res = await db_session.execute(stmt)
        raw_email = res.scalar_one_or_none()
        assert raw_email is not None
        assert raw_email.payload["subject"] == "Request for Quotation: Web Storefront"
        
        # Verify sync enqueued classification task
        assert mock_enqueue.called
        assert mock_enqueue.call_args[0][0].__name__ == "process_email_task"
        assert mock_enqueue.call_args[0][1] == str(raw_email.id)
        
        # Verify last_sync_at was updated on the source config
        stmt = select(DataSourceConfig).where(DataSourceConfig.id == source.id)
        res = await db_session.execute(stmt)
        db_source = res.scalar_one()
        assert db_source.last_sync_at is not None


# --- History backfill (P7) ---

def _write_emlx(directory, n: int, subject: str, msg_id: str):
    raw = (
        b"From: Sender <s@biz.com>\n"
        b"To: me@klarlens.com\n"
        + f"Subject: {subject}\n".encode()
        + b"Date: Thu, 04 Jun 2026 12:30:00 +0200\n"
        + f"Message-ID: <{msg_id}>\n".encode()
        + b"\n"
        + b"Body content."
    )
    payload = f"{len(raw)}\n".encode("ascii") + raw + b"\n"
    (directory / f"{n}.emlx").write_bytes(payload)


@pytest.mark.asyncio
async def test_trigger_backfill_sync_endpoint(async_client, db_session):
    source = DataSourceConfig(
        name="Backfill Trigger Test",
        source_type="imap",
        config={"host": "imap.test.com", "username": "user@test.com"},
        is_active=True
    )
    db_session.add(source)
    await db_session.commit()
    await db_session.refresh(source)

    with patch("api.router_sources.task_queue.enqueue") as mock_enqueue:
        response = await async_client.post(
            f"/api/v1/sources/{source.id}/sync",
            json={"mode": "backfill", "max_emails": 500, "analyze": False},
        )
        assert response.status_code == 202
        data = response.json()
        assert data["mode"] == "backfill"

        args, kwargs = mock_enqueue.call_args
        # (task, job_id, source_id, mode, max_emails, analyze)
        assert args[3] == "backfill"
        assert args[4] == 500
        assert args[5] is False
        # Backfills get a long explicit timeout instead of RQ's 180s default.
        assert kwargs["job_timeout"] == 2 * 60 * 60


@pytest.mark.asyncio
@patch("jobs.tasks.is_job_cancelled", return_value=False)
@patch("jobs.tasks.publish_ws_message")
async def test_backfill_ingests_all_in_batches_and_dedups(mock_publish, mock_cancel, db_session, tmp_path):
    mail_dir = tmp_path / "HistoryMail"
    inbox_dir = mail_dir / "INBOX"
    inbox_dir.mkdir(parents=True)
    for i in range(7):
        _write_emlx(inbox_dir, i, f"History email {i}", f"hist-{i}")

    source = DataSourceConfig(
        name="History Import Test",
        source_type="apple_mail",
        config={"mail_dir": str(mail_dir), "batch_size": 3},
        is_active=True
    )
    db_session.add(source)
    await db_session.commit()
    await db_session.refresh(source)

    with patch("jobs.tasks.task_queue.enqueue") as mock_enqueue, \
         patch("jobs.tasks.AsyncSessionLocal", return_value=MockSessionContext(db_session)):
        # Import with AI analysis deferred
        await async_run_source_sync("bf-job-1", str(source.id), mode="backfill", analyze=False)

        stmt = select(RawEmail).where(RawEmail.message_id.like("<hist-%"))
        rows = (await db_session.execute(stmt)).scalars().all()
        assert len(rows) == 7
        assert all(r.status == "unprocessed" for r in rows)
        # analyze=False must not enqueue any pipeline work
        assert not mock_enqueue.called

        # Re-running the same import only finds duplicates
        await async_run_source_sync("bf-job-2", str(source.id), mode="backfill", analyze=True)
        rows = (await db_session.execute(stmt)).scalars().all()
        assert len(rows) == 7
        assert not mock_enqueue.called

        # max_emails caps the import (fresh mailbox dir, same source)
        for i in range(7, 10):
            _write_emlx(inbox_dir, i, f"History email {i}", f"hist-{i}")
        await async_run_source_sync("bf-job-3", str(source.id), mode="backfill", max_emails=2, analyze=False)
        rows = (await db_session.execute(stmt)).scalars().all()
        # Only the 2 newest files were fetched; both are new
        assert len(rows) == 9


@pytest.mark.asyncio
@patch("jobs.tasks.is_job_cancelled", return_value=True)
@patch("jobs.tasks.publish_ws_message")
async def test_backfill_cancel_stops_before_ingesting(mock_publish, mock_cancel, db_session, tmp_path):
    mail_dir = tmp_path / "CancelMail"
    inbox_dir = mail_dir / "INBOX"
    inbox_dir.mkdir(parents=True)
    for i in range(4):
        _write_emlx(inbox_dir, i, f"Cancel email {i}", f"cancel-{i}")

    source = DataSourceConfig(
        name="Cancel Import Test",
        source_type="apple_mail",
        config={"mail_dir": str(mail_dir), "batch_size": 2},
        is_active=True
    )
    db_session.add(source)
    await db_session.commit()
    await db_session.refresh(source)

    with patch("jobs.tasks.task_queue.enqueue") as mock_enqueue, \
         patch("jobs.tasks.AsyncSessionLocal", return_value=MockSessionContext(db_session)):
        await async_run_source_sync("bf-cancel", str(source.id), mode="backfill")

        # Cancelled before the first batch was ingested
        stmt = select(RawEmail).where(RawEmail.message_id.like("<cancel-%"))
        assert (await db_session.execute(stmt)).scalars().all() == []
        assert not mock_enqueue.called

        # last_sync_at must NOT advance on a cancelled run
        res = await db_session.execute(select(DataSourceConfig).where(DataSourceConfig.id == source.id))
        assert res.scalar_one().last_sync_at is None

        statuses = [call.args[1]["status"] for call in mock_publish.call_args_list]
        assert "cancelled" in statuses


@pytest.mark.asyncio
async def test_process_unprocessed_is_tracked_batch(async_client, db_session):
    from jobs.tasks import redis_conn

    source = DataSourceConfig(
        name="Process Batch Test",
        source_type="apple_mail",
        config={"mail_dir": "/tmp/none"},
        is_active=True
    )
    db_session.add(source)
    await db_session.commit()
    await db_session.refresh(source)

    raw_ids = []
    for i in range(3):
        raw = RawEmail(
            id=uuid.uuid4(),
            source_id=str(source.id),
            message_id=f"<proc-batch-{i}-{source.id}>",
            received_at=datetime.utcnow(),
            payload={"subject": f"P{i}", "sender": "s@b.com", "body": "x",
                     "recipients": [], "sent_at": datetime.utcnow().isoformat(),
                     "thread_id": "t", "message_id": f"<proc-batch-{i}-{source.id}>"},
            status="unprocessed"
        )
        db_session.add(raw)
        raw_ids.append(raw.id)
    await db_session.commit()

    with patch("api.router_sources.task_queue.enqueue") as mock_enqueue, \
         patch("api.router_sources.publish_ws_message", create=True):
        response = await async_client.post(f"/api/v1/sources/{source.id}/process-unprocessed")
        assert response.status_code == 202
        data = response.json()
        assert data["enqueued"] == 3
        job_id = data["job_id"]

        # Each task is tagged with the batch job id (the cancel handle)
        assert mock_enqueue.call_count == 3
        for call in mock_enqueue.call_args_list:
            assert call.args[2] == job_id
        # And the batch total is registered for worker-side progress counters
        assert int(redis_conn.get(f"job_total_{job_id}")) == 3
        redis_conn.delete(f"job_total_{job_id}")


def test_process_email_task_skips_when_batch_cancelled():
    from jobs.tasks import process_email_task, redis_conn

    job_id = f"test-cancel-batch-{uuid.uuid4()}"
    redis_conn.setex(f"job_total_{job_id}", 60, 2)
    redis_conn.setex(f"job_cancel_{job_id}", 60, 1)

    try:
        with patch("jobs.tasks.async_process_email") as mock_process, \
             patch("jobs.tasks.publish_ws_message") as mock_publish:
            process_email_task(str(uuid.uuid4()), job_id)
            process_email_task(str(uuid.uuid4()), job_id)

            # Pipeline never ran; emails stay 'unprocessed' for a later retry
            assert not mock_process.called

            # The task completing the batch publishes the cancelled summary
            final = mock_publish.call_args_list[-1].args[1]
            assert final["status"] == "cancelled"
            assert "2 skipped" in final["message"]
    finally:
        for key in ("job_total", "job_cancel", "job_done", "job_skipped"):
            redis_conn.delete(f"{key}_{job_id}")


@pytest.mark.asyncio
async def test_gmail_fetch_since_paginates_past_500():
    """Regression: fetch_since once stopped at 500 emails while still advancing
    last_sync_at, silently losing everything beyond the cap."""
    import base64 as b64

    raw = (
        b"From: Pager <p@biz.com>\n"
        b"To: me@klarlens.com\n"
        b"Subject: Paged email\n"
        b"Date: Thu, 04 Jun 2026 12:30:00 +0200\n"
        b"Message-ID: <paged-1>\n"
        b"\n"
        b"Body."
    )
    encoded = b64.urlsafe_b64encode(raw).decode()

    pages = [
        {"messages": [{"id": f"m{p}-{i}"} for i in range(200)],
         "nextPageToken": f"tok{p+1}" if p < 2 else None}
        for p in range(3)
    ]
    if pages[-1]["nextPageToken"] is None:
        del pages[-1]["nextPageToken"]

    class FakeExec:
        def __init__(self, value):
            self._value = value
        def execute(self):
            return self._value

    class FakeMessages:
        def list(self, userId, maxResults, q=None, pageToken=None):
            idx = int(pageToken[3:]) if pageToken else 0
            return FakeExec(pages[idx])
        def get(self, userId, id, format):
            return FakeExec({"raw": encoded})

    class FakeUsers:
        def messages(self):
            return FakeMessages()

    class FakeService:
        def users(self):
            return FakeUsers()

    connector = GmailAPIConnector(token_info={})
    connector.service = FakeService()

    total = 0
    batches = 0
    async for batch in connector.fetch_since(since_date=datetime(2020, 1, 1), batch_size=200):
        total += len(batch)
        batches += 1

    # All 600 messages across 3 pages are consumed — no 500 cap.
    assert total == 600
    assert batches == 3
