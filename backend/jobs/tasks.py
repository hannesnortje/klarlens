import logging
import uuid
import asyncio
from datetime import datetime
from typing import List, Dict, Any
from sqlalchemy import select
from rq import Queue
from redis import Redis

from config import settings
from lake.database import AsyncSessionLocal
from lake.models import RawEmail
from sources.connector import IMAPConnector
from pipeline.triage import run_triage_pipeline
from api.websocket import publish_ws_message
from gateway.crypto import encrypt_json, decrypt_json

logger = logging.getLogger(__name__)

# Redis Connection for task enqueuing
redis_conn = Redis.from_url(settings.redis_url)
task_queue = Queue("backlog", connection=redis_conn)


async def async_process_email(raw_email_id: uuid.UUID):
    """Async wrapper to run pipeline and publish live updates on success."""
    async with AsyncSessionLocal() as session:
        success = await run_triage_pipeline(raw_email_id, session)
        if success:
            # Query pool email to check if it's a business opportunity
            from lake.models import Email
            stmt = select(Email).where(Email.raw_email_id == raw_email_id)
            res = await session.execute(stmt)
            pool_email = res.scalars().first()
            if pool_email and pool_email.is_business_opportunity:
                # Notify active frontends about new opportunity
                publish_ws_message("inbox", {
                    "event": "new_opportunity",
                    "email_id": str(pool_email.id),
                    "subject": pool_email.subject,
                    "sender": pool_email.sender,
                    "category": pool_email.category
                })


def process_email_task(raw_email_id_str: str):
    """
    RQ Task: Run the triage pipeline on a raw email.
    """
    raw_email_id = uuid.UUID(raw_email_id_str)
    try:
        asyncio.run(async_process_email(raw_email_id))
    except Exception:
        logger.exception("process_email_task failed for raw_email_id=%s", raw_email_id_str)
        raise


async def async_ingest_emails(
    job_id: str, 
    limit: int, 
    host: str, 
    port: int, 
    username: str, 
    password: str
):
    """
    Ingest emails from IMAP or simulate mock emails.
    """
    is_simulation = not host or "example" in host or "your-" in host
    raw_emails_to_process: List[RawEmail] = []

    publish_ws_message(f"job_{job_id}", {
        "status": "started",
        "progress": 0,
        "message": "Starting ingestion connection..."
    })

    if is_simulation:
        logger.info("[Simulated Ingestion] Generating mock emails for backlog triage...")
        await asyncio.sleep(1.0)
        
        # 10 mock emails with varying PII and categories
        mock_payloads = [
            {
                "subject": "Request for quotation: iOS & Android Delivery App",
                "sender": "Alice Mueller <alice.mueller@mueller-logistics.de>",
                "body": "Guten Tag, my name is Alice Mueller. We need a quote for an iOS and Android mobile app to track our local delivery trucks. Can we schedule a call next week? Best, Alice. Phone: +49 89 123456.",
                "thread_id": "thread-mock-1",
                "message_id": "msg-mock-1"
            },
            {
                "subject": "Weekly Newsletter: AI and Robotics in Europe",
                "sender": "European Tech Digest <newsletter@europeantech.eu>",
                "body": "Hello Reader, here is your weekly tech digest. Today we cover robotic process automation in Berlin. Click here to unsubscribe.",
                "thread_id": "thread-mock-2",
                "message_id": "msg-mock-2"
            },
            {
                "subject": "Re: Invoice #2026-9812",
                "sender": "Finance Department <billing@cloudhost.com>",
                "body": "Dear customer, find attached your invoice for May 2026. The amount of EUR 450.00 will be debited from your account.",
                "thread_id": "thread-mock-3",
                "message_id": "msg-mock-3"
            },
            {
                "subject": "URGENT: Software project proposal inquiry",
                "sender": "Marc Dupont <m.dupont@dupont-consulting.fr>",
                "body": "Dear team, my name is Marc Dupont. We have an active client looking to rebuild their legacy web portal (React/Python). We need an experienced development team to partner with. Please contact me at m.dupont@dupont-consulting.fr.",
                "thread_id": "thread-mock-4",
                "message_id": "msg-mock-4"
            },
            {
                "subject": "Automatische Antwort: Abwesenheitsnotiz",
                "sender": "Dr. Stefan Weber <stefan.weber@clinic-web.de>",
                "body": "Ich bin bis zum 15. Juni im Urlaub. Ihre E-Mail wird nicht weitergeleitet.",
                "thread_id": "thread-mock-5",
                "message_id": "msg-mock-5"
            },
            {
                "subject": "Partnership inquiry - Cerulean Circle",
                "sender": "Julia Sommer <julia.sommer@sommer-ventures.com>",
                "body": "Hello, my name is Julia Sommer from Sommer Ventures. We are very interested in partnering with Cerulean Circle for custom software development projects. Can we hop on a brief call? Warm regards, Julia.",
                "thread_id": "thread-mock-6",
                "message_id": "msg-mock-6"
            },
            {
                "subject": "Undelivered Mail Returned to Sender",
                "sender": "Mailer-Daemon <mailer-daemon@googlemail.com>",
                "body": "This is the mail system at host mail.google.com. Your message to invalid-user@google.com could not be delivered.",
                "thread_id": "thread-mock-7",
                "message_id": "msg-mock-7"
            },
            {
                "subject": "Quote for office renovation project",
                "sender": "Bauunternehmung Kraft <info@kraft-bau.de>",
                "body": "Sehr geehrte Damen und Herren, anbei senden wir Ihnen unser Angebot für den Umbau Ihrer Büroräume in Frankfurt. Bitte lassen Sie uns wissen ob Sie Fragen haben.",
                "thread_id": "thread-mock-8",
                "message_id": "msg-mock-8"
            },
            {
                "subject": "Meeting scheduling regarding new eCommerce shop",
                "sender": "Sarah Connor <s.connor@connor-fitness.com>",
                "body": "Hi there! I am Sarah Connor, owner of Connor Fitness. We want to build a new shopify webstore to sell our workout gear. Are you available for a video call on Thursday at 2 PM? Best, Sarah Connor. Tel: +49 151 5550293.",
                "thread_id": "thread-mock-9",
                "message_id": "msg-mock-9"
            },
            {
                "subject": "Cold Outreach: Increase your sales by 10x!",
                "sender": "Sales Master <leads@salesmaster-agency.com>",
                "body": "Hey, do you want to find more B2B clients? We guarantee 100 leads per month. Reply yes to book a demo.",
                "thread_id": "thread-mock-10",
                "message_id": "msg-mock-10"
            }
        ]

        # Slice to requested limit
        mock_payloads = mock_payloads[:limit]
        
        async with AsyncSessionLocal() as session:
            for idx, payload in enumerate(mock_payloads):
                raw_id = uuid.uuid4()
                raw_email = RawEmail(
                    id=raw_id,
                    source_id="mock_simulation",
                    message_id=payload["message_id"],
                    received_at=datetime.utcnow(),
                    payload={
                        "subject": payload["subject"],
                        "sender": payload["sender"],
                        "recipients": [{"name": "Receiver", "email": "me@klarlens.com"}],
                        "sent_at": datetime.utcnow().isoformat(),
                        "body": payload["body"],
                        "thread_id": payload["thread_id"],
                        "message_id": payload["message_id"]
                    },
                    status="unprocessed"
                )
                session.add(raw_email)
                raw_emails_to_process.append(raw_email)
                
            await session.commit()
            logger.info("[Simulated Ingestion] Wrote %d mock emails to lake.", len(raw_emails_to_process))
            
    else:
        # Live IMAP connector path
        try:
            connector = IMAPConnector(host, port, username, password)
            await connector.connect()
            
            publish_ws_message(f"job_{job_id}", {
                "status": "running",
                "progress": 20,
                "message": f"Fetching up to {limit} emails from folder..."
            })
            
            clean_emails = await connector.fetch_recent(limit=limit)
            await connector.disconnect()
            
            async with AsyncSessionLocal() as session:
                for ce in clean_emails:
                    # Check if message already exists in lake
                    dup_stmt = select(RawEmail).where(RawEmail.message_id == ce.message_id)
                    dup_res = await session.execute(dup_stmt)
                    if dup_res.scalars().first():
                        continue # Skip duplicates
                        
                    raw_id = uuid.uuid4()
                    raw_email = RawEmail(
                        id=raw_id,
                        source_id="imap_connector",
                        message_id=ce.message_id,
                        received_at=datetime.utcnow(),
                        payload={
                            "subject": ce.subject,
                            "sender": ce.sender,
                            "recipients": [{"name": r.name, "email": r.email} for r in ce.recipients],
                            "sent_at": ce.sent_at.isoformat(),
                            "body": ce.body,
                            "thread_id": ce.thread_id,
                            "message_id": ce.message_id
                        },
                        status="unprocessed"
                    )
                    session.add(raw_email)
                    raw_emails_to_process.append(raw_email)
                await session.commit()
                logger.info("[IMAP Ingestion] Loaded %d new emails into lake.", len(raw_emails_to_process))
                
        except Exception as e:
            import traceback
            traceback.print_exc()
            publish_ws_message(f"job_{job_id}", {
                "status": "failed",
                "progress": 0,
                "message": f"IMAP Ingestion failed: {str(e)}"
            })
            raise e

    # Enqueue pipeline tasks
    total_emails = len(raw_emails_to_process)
    if total_emails == 0:
        publish_ws_message(f"job_{job_id}", {
            "status": "completed",
            "progress": 100,
            "message": "Ingestion completed. No new emails found."
        })
        return

    publish_ws_message(f"job_{job_id}", {
        "status": "running",
        "progress": 40,
        "message": f"Enqueuing {total_emails} emails for classification..."
    })

    # Enqueue tasks in RQ
    for idx, re_email in enumerate(raw_emails_to_process):
        # Enqueue the processing task
        task_queue.enqueue(process_email_task, str(re_email.id))
        
        # Stream progress bar updates
        progress_percentage = 40 + int((idx + 1) / total_emails * 60)
        publish_ws_message(f"job_{job_id}", {
            "status": "running",
            "progress": progress_percentage,
            "message": f"Processing email {idx + 1} of {total_emails}..."
        })
        # Add slight delay in simulation mode so user can see it processing in real-time
        if is_simulation:
            await asyncio.sleep(0.5)

    publish_ws_message(f"job_{job_id}", {
        "status": "completed",
        "progress": 100,
        "message": f"Backlog processing complete. Enqueued {total_emails} classification tasks."
    })


def ingest_emails_task(
    job_id: str, 
    limit: int, 
    host: str, 
    port: int, 
    username: str, 
    password: str
):
    """
    RQ Task: Run email ingestion and classification orchestration.
    """
    try:
        asyncio.run(async_ingest_emails(job_id, limit, host, port, username, password))
    except Exception as e:
        logger.exception("ingest_emails_task failed for job_id=%s", job_id)
        publish_ws_message(f"job_{job_id}", {
            "status": "failed",
            "progress": 0,
            "message": f"Ingestion job failed: {e}",
        })
        raise


async def async_run_source_sync(job_id: str, source_config_id_str: str):
    from lake.models import DataSourceConfig, RawEmail
    from sources.connector import IMAPConnector, GmailAPIConnector, AppleMailConnector
    import uuid

    source_config_id = uuid.UUID(source_config_id_str)
    
    publish_ws_message(f"job_{job_id}", {
        "status": "started",
        "progress": 0,
        "message": "Initializing source connection..."
    })

    async with AsyncSessionLocal() as session:
        stmt = select(DataSourceConfig).where(DataSourceConfig.id == source_config_id)
        res = await session.execute(stmt)
        source = res.scalar_one_or_none()
        if not source:
            publish_ws_message(f"job_{job_id}", {
                "status": "failed",
                "progress": 0,
                "message": "Data source configuration not found."
            })
            return

        if not source.is_active:
            publish_ws_message(f"job_{job_id}", {
                "status": "failed",
                "progress": 0,
                "message": "Data source is inactive."
            })
            return

        source_type = source.source_type
        config = source.config or {}
        # Credentials are stored encrypted at rest; decrypt for use.
        credentials = decrypt_json(source.credentials)
        source_name = source.name

    try:
        # Resolve connector
        connector = None
        if source_type == "imap":
            connector = IMAPConnector(
                host=config.get("host"),
                port=config.get("port", 993),
                username=config.get("username"),
                password=credentials.get("password") or config.get("password"),
                folder=config.get("folder", "INBOX")
            )
        elif source_type == "gmail_api":
            connector = GmailAPIConnector(token_info=credentials)
        elif source_type == "apple_mail":
            connector = AppleMailConnector(mail_dir=config.get("mail_dir"))
        else:
            raise ValueError(f"Unknown source type: {source_type}")

        # Connect
        await connector.connect()
        
        # If Gmail API, update refreshed credentials in DB
        if source_type == "gmail_api" and connector.token_info:
            async with AsyncSessionLocal() as session:
                update_stmt = select(DataSourceConfig).where(DataSourceConfig.id == source_config_id)
                res = await session.execute(update_stmt)
                db_source = res.scalar_one()
                # Re-encrypt refreshed OAuth tokens before persisting.
                db_source.credentials = encrypt_json(connector.token_info)
                await session.commit()

        publish_ws_message(f"job_{job_id}", {
            "status": "running",
            "progress": 20,
            "message": f"Fetching recent messages from {source_name}..."
        })

        limit = config.get("limit", 100)
        last_sync = source.last_sync_at
        
        if last_sync:
            clean_emails = await connector.fetch_since(since_date=last_sync)
        else:
            clean_emails = await connector.fetch_recent(limit=limit)

        await connector.disconnect()

        publish_ws_message(f"job_{job_id}", {
            "status": "running",
            "progress": 50,
            "message": f"Saving {len(clean_emails)} messages to Raw Lake..."
        })

        raw_emails_to_process = []
        async with AsyncSessionLocal() as session:
            for ce in clean_emails:
                dup_stmt = select(RawEmail).where(RawEmail.message_id == ce.message_id)
                dup_res = await session.execute(dup_stmt)
                if dup_res.scalars().first():
                    continue

                raw_id = uuid.uuid4()
                raw_email = RawEmail(
                    id=raw_id,
                    source_id=str(source_config_id),
                    message_id=ce.message_id,
                    received_at=ce.sent_at.replace(tzinfo=None) if ce.sent_at else datetime.utcnow(),
                    payload={
                        "subject": ce.subject,
                        "sender": ce.sender,
                        "recipients": [{"name": r.name, "email": r.email} for r in ce.recipients],
                        "sent_at": ce.sent_at.isoformat() if ce.sent_at else datetime.utcnow().isoformat(),
                        "body": ce.body,
                        "thread_id": ce.thread_id,
                        "message_id": ce.message_id
                    },
                    status="unprocessed"
                )
                session.add(raw_email)
                raw_emails_to_process.append(raw_email)
            
            update_sync_stmt = select(DataSourceConfig).where(DataSourceConfig.id == source_config_id)
            res = await session.execute(update_sync_stmt)
            db_source = res.scalar_one()
            db_source.last_sync_at = datetime.utcnow()
            
            await session.commit()

        total_emails = len(raw_emails_to_process)
        if total_emails == 0:
            publish_ws_message(f"job_{job_id}", {
                "status": "completed",
                "progress": 100,
                "message": f"Ingestion completed. No new messages found for {source_name}."
            })
            return

        publish_ws_message(f"job_{job_id}", {
            "status": "running",
            "progress": 60,
            "message": f"Enqueuing {total_emails} messages for classification..."
        })

        for idx, re_email in enumerate(raw_emails_to_process):
            task_queue.enqueue(process_email_task, str(re_email.id))
            progress_percentage = 60 + int((idx + 1) / total_emails * 40)
            publish_ws_message(f"job_{job_id}", {
                "status": "running",
                "progress": progress_percentage,
                "message": f"Processing message {idx + 1} of {total_emails}..."
            })

        publish_ws_message(f"job_{job_id}", {
            "status": "completed",
            "progress": 100,
            "message": f"Sync complete for {source_name}. Enqueued {total_emails} classification tasks."
        })

    except Exception as e:
        import traceback
        traceback.print_exc()
        publish_ws_message(f"job_{job_id}", {
            "status": "failed",
            "progress": 0,
            "message": f"Sync failed: {str(e)}"
        })


def run_source_sync_task(job_id: str, source_config_id_str: str):
    """
    RQ Task: Ingest and process messages from a specified DataSourceConfig.
    """
    try:
        asyncio.run(async_run_source_sync(job_id, source_config_id_str))
    except Exception as e:
        logger.exception("run_source_sync_task failed for job_id=%s", job_id)
        publish_ws_message(f"job_{job_id}", {
            "status": "failed",
            "progress": 0,
            "message": f"Sync job failed: {e}",
        })
        raise
