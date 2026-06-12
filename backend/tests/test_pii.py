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

    # 4. Regression: anonymising the same record again must reuse the stored
    # mappings (no duplicate rows, no conflicting token numbering)
    masked_again = await gateway.anonymize(raw_text, email_id, db_session)
    assert masked_again == masked_text
    res = await db_session.execute(select(PIIMapping).where(PIIMapping.email_id == email_id))
    assert len(res.scalars().all()) == 3  # still exactly PERSON, EMAIL, PHONE

    # A new value in a later call gets the next free token, never a reused one
    masked_new = await gateway.anonymize("Please also inform Jane Smith.", email_id, db_session)
    assert "Jane Smith" not in masked_new
    assert "[PERSON_2]" in masked_new
    res = await db_session.execute(select(PIIMapping).where(PIIMapping.email_id == email_id))
    mappings = res.scalars().all()
    assert len(mappings) == 4
    person_tokens = sorted(m.token for m in mappings if m.entity_type == "PERSON")
    assert person_tokens == ["[PERSON_1]", "[PERSON_2]"]


def test_ephemeral_scope_shared_tokens_and_roundtrip():
    from gateway.pii import EphemeralPIIScope

    gateway = PIIGateway()
    scope = EphemeralPIIScope(gateway)

    a = scope.anonymize("My name is John Doe.")
    b = scope.anonymize("My name is Jane Smith. My name is John Doe. Email me at jane.smith@example.com.")

    assert "John Doe" not in a and "John Doe" not in b
    assert "Jane Smith" not in b
    assert "jane.smith@example.com" not in b
    # Same person gets the same token across texts in one scope
    assert "[PERSON_1]" in a and "[PERSON_1]" in b
    # A different person gets the next token, never a colliding one
    assert "[PERSON_2]" in b
    assert "[EMAIL_1]" in b

    restored = scope.deanonymize(b)
    assert "John Doe" in restored
    assert "Jane Smith" in restored
    assert "jane.smith@example.com" in restored


@pytest.mark.asyncio
async def test_rehydrate_stream_handles_split_tokens():
    from gateway.pii import EphemeralPIIScope

    # No detection needed here — seed the in-memory map directly
    scope = EphemeralPIIScope(gateway=None)
    scope._token_to_value["[PERSON_1]"] = "John Doe"

    async def chunks():
        # token split across chunk boundary + a citation marker [1] that must
        # pass through untouched + a trailing partial that never completes
        for piece in ["Hello [PER", "SON_1], see [1] for", " details [PERSO"]:
            yield piece

    out = []
    async for piece in scope.rehydrate_stream(chunks()):
        out.append(piece)

    assert "".join(out) == "Hello John Doe, see [1] for details [PERSO"
    # No emitted piece ever contained a complete un-rehydrated token
    assert all("[PERSON_1]" not in piece for piece in out)
