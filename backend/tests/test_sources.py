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
