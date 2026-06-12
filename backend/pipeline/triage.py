import uuid
import re
from datetime import datetime
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lake.models import RawEmail, Email, Rubric
from gateway.pii import PIIGateway
from providers.llm import get_llm_provider, get_llm_mode
from api.schemas import CleanEmail, StageBEvaluation

# Initialize Gateway & Provider
pii_gateway = PIIGateway()
llm_provider = get_llm_provider()

# Regex rules for Stage A automated email filtering
AUTOMATED_SENDERS = [
    r"no-?reply@",
    r"noreply@",
    r"newsletter@",
    r"news@",
    r"info@",
    r"mailer-daemon@",
    r"notification@",
    r"auto-confirm@",
    r"support@"
]

AUTOMATED_SUBJECTS = [
    r"automatische antwort",
    r"out of office",
    r"abwesenheitsnotiz",
    r"undelivered mail",
    r"delivery status notification",
    r"newsletter",
    r"weekly digest",
    r"receipt for your payment",
    r"invoice"
]

def is_automated_email(sender: str, subject: str) -> bool:
    """
    Check if email headers match common automated/spam patterns.
    """
    sender_clean = sender.lower()
    subject_clean = subject.lower()

    for pattern in AUTOMATED_SENDERS:
        if re.search(pattern, sender_clean):
            return True
            
    for pattern in AUTOMATED_SUBJECTS:
        if re.search(pattern, subject_clean):
            return True
            
    return False


async def run_triage_pipeline(raw_email_id: uuid.UUID, db_session: AsyncSession) -> bool:
    """
    Core Pipeline Orchestrator.
    Loads raw email -> Stage A (Filter / Embed) -> Stage B (PII anonymize -> LLM score -> Rehydrate) -> Writes to Pool.
    """
    # 1. Fetch raw email
    stmt = select(RawEmail).where(RawEmail.id == raw_email_id)
    res = await db_session.execute(stmt)
    raw_email = res.scalars().first()

    if not raw_email:
        print(f"Error: RawEmail ID {raw_email_id} not found.")
        return False

    if raw_email.status in ["processed", "filtered"]:
        print(f"Email {raw_email_id} already processed. Skipping.")
        return True

    # Set status to processing
    raw_email.status = "processing"
    await db_session.flush()

    try:
        payload = raw_email.payload
        subject = payload.get("subject", "")
        sender = payload.get("sender", "")
        body = payload.get("body", "")
        sent_at_str = payload.get("sent_at")
        sent_at = datetime.fromisoformat(sent_at_str) if sent_at_str else raw_email.received_at
        if sent_at and sent_at.tzinfo is not None:
            sent_at = sent_at.replace(tzinfo=None)
        thread_id = payload.get("thread_id", str(raw_email_id))
        recipients = payload.get("recipients", [])

        # Fetch active rubric
        rubric_stmt = select(Rubric).where(Rubric.is_active == True)
        rubric_res = await db_session.execute(rubric_stmt)
        active_rubric = rubric_res.scalars().first()

        if not active_rubric:
            raise RuntimeError("No active rubric found in database. Cannot run Stage B evaluation.")

        # STAGE A: Rule-Based Pre-filter
        is_auto = is_automated_email(sender, subject)
        
        # Initialize pool email object
        pool_email = Email(
            id=uuid.uuid4(),
            raw_email_id=raw_email.id,
            thread_id=thread_id,
            subject=subject,
            sender=sender,
            recipients=recipients,
            sent_at=sent_at,
            cleaned_body=body,
            reviewed=False
        )

        if is_auto:
            # Stage A Filtered: Mark and write to pool immediately to save LLM cost
            pool_email.category = "Automated / Filtered"
            pool_email.sender_intent = "Automated notification, receipt or newsletter."
            pool_email.is_business_opportunity = False
            pool_email.urgency = 1
            pool_email.summary = f"Automated email from {sender} filtered by rules."
            pool_email.suggested_action = "None / Archive"
            pool_email.confidence = 1.0
            
            db_session.add(pool_email)
            raw_email.status = "filtered"
            await db_session.commit()
            print(f"Email {raw_email.id} filtered in Stage A (automated sender/subject).")
            return True

        # Add pool_email to the session before anonymisation: the PII mapping
        # rows reference its id, and SQLAlchemy's unit of work orders the
        # inserts correctly only if the parent is pending in the same session.
        db_session.add(pool_email)

        # STAGE B: Reversible PII Anonymization — BEFORE the embedding call, so
        # no raw PII ever reaches the embedding API in online/hybrid mode.
        llm_mode = get_llm_mode()
        if llm_mode == "local":
            anonymized_body = body
        else:
            anonymized_body = await pii_gateway.anonymize(body, pool_email.id, db_session)

        # STAGE A: Generate Vector Embedding (of the anonymised text in
        # online/hybrid mode; placeholders cost a little name-matching quality
        # but keep the vector API free of personal data)
        embedding = await llm_provider.get_embedding(anonymized_body)
        pool_email.embedding = embedding

        # Build rubric instructions prompt
        categories_desc = "\n".join([f"- {cat['name']}: {cat['description']}" for cat in active_rubric.categories])
        rubric_prompt = f"""
Evaluate the email against these categories:
{categories_desc}

Rule for determining if it is a project opportunity:
{active_rubric.opportunity_definition}
"""

        # STAGE B: Structured LLM Evaluation
        evaluation: StageBEvaluation = await llm_provider.evaluate_email(
            email_body=anonymized_body,
            rubric_prompt=rubric_prompt
        )

        # STAGE B: Re-hydration (only if not local-only)
        if llm_mode == "local":
            de_summary = evaluation.summary
            de_action = evaluation.suggested_action
            de_intent = evaluation.sender_intent
        else:
            de_summary = await pii_gateway.deanonymize(evaluation.summary, pool_email.id, db_session)
            de_action = await pii_gateway.deanonymize(evaluation.suggested_action, pool_email.id, db_session)
            de_intent = await pii_gateway.deanonymize(evaluation.sender_intent, pool_email.id, db_session)

        # Populate Pool Model
        pool_email.category = evaluation.category
        pool_email.sender_intent = de_intent
        pool_email.is_business_opportunity = evaluation.is_business_opportunity
        pool_email.urgency = evaluation.urgency
        pool_email.summary = de_summary
        pool_email.suggested_action = de_action
        pool_email.confidence = evaluation.confidence

        db_session.add(pool_email)
        raw_email.status = "processed"
        await db_session.commit()
        print(f"Email {raw_email.id} successfully processed through Stage A & B.")
        return True

    except Exception as e:
        await db_session.rollback()
        raw_email.status = "failed"
        raw_email.error_message = str(e)
        await db_session.commit()
        print(f"Triage Pipeline failed for Email {raw_email_id}: {e}")
        return False
