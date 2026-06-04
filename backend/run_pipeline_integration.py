import asyncio
import os
import uuid
import sys
from datetime import datetime
from sqlalchemy import select

# Add parent directory to path
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from lake.database import engine, AsyncSessionLocal
from lake.models import RawEmail, Email, PIIMapping, Rubric
from pipeline.triage import run_triage_pipeline, llm_provider, pii_gateway

async def test_pipeline():
    print("=== STARTING INTEGRATION TEST ===")
    
    # 1. Check/Setup Environment Mocking if GEMINI_API_KEY is not configured
    api_key = os.getenv("GEMINI_API_KEY", "your-gemini-api-key-here")
    is_mocked = api_key == "your-gemini-api-key-here" or not api_key

    if is_mocked:
        print("SIMULATION MODE: GEMINI_API_KEY is not set. Mocking Gemini API calls.")
        # Mock get_embedding
        async def mock_get_embedding(text):
            print("[Mock LLM] Generating 384-dimensional vector embedding...")
            return [0.1] * 384
        llm_provider.get_embedding = mock_get_embedding

        # Mock evaluate_email
        from api.schemas import StageBEvaluation
        async def mock_evaluate_email(email_body, rubric_prompt):
            print("[Mock LLM] Evaluating email against rubric using structured output schema...")
            print(f"[Mock LLM] Received text: {email_body}")
            # Simulate Gemini returning structure with PII tokens
            return StageBEvaluation(
                category="Project Proposal / Lead",
                sender_intent="Wants to develop a mobile application for Acme Corp and requests a quote.",
                is_business_opportunity=True,
                urgency=4,
                summary="[PERSON_3] is asking for a mobile application development quote for Acme Corp.",
                suggested_action="Schedule a project scope discovery meeting with [PERSON_3] at [EMAIL_1].",
                confidence=0.95
            )
        llm_provider.evaluate_email = mock_evaluate_email
    else:
        print("LIVE MODE: Using active Gemini API Key for embedding and structured outputs.")

    # 2. Insert mock raw email into Lake
    async with AsyncSessionLocal() as session:
        mock_raw_id = uuid.uuid4()
        
        # Test content with obvious PII (names, emails, phones)
        test_payload = {
            "subject": "Inquiry: Mobile app development project quote",
            "sender": "John Doe <john.doe@example.com>",
            "recipients": [{"name": "Sales Team", "email": "sales@klarlens.com"}],
            "sent_at": datetime.utcnow().isoformat(),
            "body": """
Hello Sales Team,

My name is John Doe (Manager at Acme Corp). I'm writing to you because we need a professional vendor to build a custom mobile app for our logistics team.
Can you send us a general price quote or set up a meeting next week?
You can reach me at john.doe@example.com or on my mobile: +49 176 1234567.

Best regards,
John Doe
Acme Corp
            """,
            "thread_id": f"thread-{uuid.uuid4()}",
            "message_id": f"msg-{uuid.uuid4()}"
        }

        raw_email = RawEmail(
            id=mock_raw_id,
            source_id="test_manual_input",
            message_id=test_payload["message_id"],
            received_at=datetime.utcnow(),
            payload=test_payload,
            status="unprocessed"
        )
        
        session.add(raw_email)
        await session.commit()
        print(f"Mock raw email inserted into lake.raw_emails (ID: {mock_raw_id})")

    # 3. Run Pipeline
    async with AsyncSessionLocal() as session:
        print("Running triage pipeline...")
        success = await run_triage_pipeline(mock_raw_id, session)
        print(f"Pipeline finished with success status: {success}")
        assert success, "Pipeline failed to run."

    # 4. Verify results in pool
    async with AsyncSessionLocal() as session:
        # Check raw email status
        raw_stmt = select(RawEmail).where(RawEmail.id == mock_raw_id)
        raw_res = await session.execute(raw_stmt)
        raw_email = raw_res.scalars().first()
        print(f"RawEmail Status: {raw_email.status}")
        assert raw_email.status == "processed", f"Expected status 'processed', got {raw_email.status}"

        # Check pool email
        pool_stmt = select(Email).where(Email.raw_email_id == mock_raw_id)
        pool_res = await session.execute(pool_stmt)
        pool_email = pool_res.scalars().first()
        
        assert pool_email is not None, "No pool email record created."
        print("\n--- Verified pool.emails record details: ---")
        print(f"Subject:                 {pool_email.subject}")
        print(f"Sender:                  {pool_email.sender}")
        print(f"Category:                {pool_email.category}")
        print(f"Is Business Opportunity: {pool_email.is_business_opportunity}")
        print(f"Urgency:                 {pool_email.urgency}/5")
        print(f"Embedding length:        {len(pool_email.embedding) if pool_email.embedding is not None else None} dims")
        print(f"Raw Cleaned Body:\n{pool_email.cleaned_body}")
        
        print("\n--- Re-hydrated LLM Results (PII restored): ---")
        print(f"Sender Intent:           {pool_email.sender_intent}")
        print(f"Summary:                 {pool_email.summary}")
        print(f"Suggested Action:        {pool_email.suggested_action}")
        
        # Check PII Mappings
        pii_stmt = select(PIIMapping).where(PIIMapping.email_id == pool_email.id)
        pii_res = await session.execute(pii_stmt)
        mappings = pii_res.scalars().all()
        print(f"\nCreated {len(mappings)} PII mappings in database.")
        for m in mappings:
            decrypted = pii_gateway.decrypt(m.encrypted_value)
            print(f"  Token: {m.token} -> Encrypted Value: {m.encrypted_value[:20]}... -> Decrypted: {decrypted}")

        # Assert that re-hydrated fields do NOT contain tokens
        assert "[PERSON_1]" not in pool_email.summary, "Summary re-hydration failed: token [PERSON_1] remains."
        assert "[EMAIL_1]" not in pool_email.suggested_action, "Suggested Action re-hydration failed: token [EMAIL_1] remains."
        assert "John Doe" in pool_email.summary or "John Doe" in pool_email.suggested_action, "Re-hydration failed: actual PII values missing from re-hydrated fields."
        
        print("\n=== INTEGRATION TEST PASSED SUCCESSFULLY ===")

if __name__ == "__main__":
    asyncio.run(test_pipeline())
