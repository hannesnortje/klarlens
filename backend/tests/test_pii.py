import pytest
import uuid
from sqlalchemy import select
from gateway.pii import PIIGateway
from lake.models import PIIMapping

@pytest.mark.asyncio
async def test_pii_encrypt_decrypt():
    gateway = PIIGateway()
    raw_val = "Confidential Project Code 123"
    
    # Verify encryption changes the value
    encrypted = gateway.encrypt(raw_val)
    assert encrypted != raw_val
    assert isinstance(encrypted, str)
    
    # Verify decryption restores the exact original value
    decrypted = gateway.decrypt(encrypted)
    assert decrypted == raw_val

@pytest.mark.asyncio
async def test_pii_anonymize_deanonymize(db_session):
    from lake.models import Email
    from datetime import datetime
    gateway = PIIGateway()
    email_id = uuid.uuid4()
    
    # Create parent Email row to satisfy ForeignKey constraint
    email = Email(
        id=email_id,
        thread_id="test-thread-123",
        subject="Test Subject",
        sender="John Doe <john.doe@example.com>",
        recipients=[],
        sent_at=datetime.utcnow(),
        cleaned_body="Test body"
    )
    db_session.add(email)
    await db_session.flush()
    
    raw_text = (
        "My name is John Doe. "
        "Please email me at john.doe@example.com or call +49 176 1234567. "
        "Regards, John Doe."
    )
    
    # 1. Run anonymization
    masked_text = await gateway.anonymize(raw_text, email_id, db_session)
    
    # Verify PII is masked out
    assert "John Doe" not in masked_text
    assert "john.doe@example.com" not in masked_text
    assert "+49 176" not in masked_text
    
    # Verify replacement tokens are injected
    assert "[PERSON_1]" in masked_text
    assert "[EMAIL_1]" in masked_text
    assert "[PHONE_1]" in masked_text
    
    # Verify caching (reused tokens for same entity name)
    # John Doe appears twice, so both should map to [PERSON_1]
    assert masked_text.count("[PERSON_1]") == 2
    assert "[PERSON_2]" not in masked_text
    
    # 2. Verify mappings exist in database
    stmt = select(PIIMapping).where(PIIMapping.email_id == email_id)
    res = await db_session.execute(stmt)
    mappings = res.scalars().all()
    assert len(mappings) == 3 # PERSON, EMAIL, PHONE
    
    # Validate each mapping
    tokens = {m.token for m in mappings}
    assert "[PERSON_1]" in tokens
    assert "[EMAIL_1]" in tokens
    assert "[PHONE_1]" in tokens
    
    # 3. Test de-anonymization / re-hydration
    restored_text = await gateway.deanonymize(masked_text, email_id, db_session)
    assert restored_text == raw_text
