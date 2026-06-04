import uuid
from datetime import datetime
from sqlalchemy import Column, String, DateTime, Boolean, Integer, Float, Text, ForeignKey, func
from sqlalchemy.dialects.postgresql import UUID, JSONB
from pgvector.sqlalchemy import Vector
from sqlalchemy.orm import relationship

from .database import Base

# Schema Names
RAW_SCHEMA = "raw"
POOL_SCHEMA = "pool"

class RawEmail(Base):
    """
    Lake Layer: Raw, schema-less (NoSQL style) representation of ingested emails.
    """
    __tablename__ = "raw_emails"
    __table_args__ = {"schema": RAW_SCHEMA}

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    source_id = Column(String(100), nullable=False, index=True) # e.g. "boss_imap"
    message_id = Column(String(500), nullable=True, index=True) # IMAP / SMTP Message-ID
    received_at = Column(DateTime, nullable=False, index=True)
    payload = Column(JSONB, nullable=False) # Untransformed parsed JSON representing headers, parts, metadata
    status = Column(String(50), nullable=False, default="unprocessed", index=True) # unprocessed, processing, processed, failed, filtered
    error_message = Column(Text, nullable=True)
    created_at = Column(DateTime, server_default=func.now())

    # Relationship to processed emails in the pool
    pool_email = relationship("Email", back_populates="raw_email", uselist=False)


class Email(Base):
    """
    Pool Layer: Structured, typed, vectorized database of emails partitioned by source.
    """
    __tablename__ = "emails"
    __table_args__ = {"schema": POOL_SCHEMA}

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    raw_email_id = Column(UUID(as_uuid=True), ForeignKey(f"{RAW_SCHEMA}.raw_emails.id", ondelete="SET NULL"), nullable=True)
    
    # Threading and metadata
    thread_id = Column(String(500), nullable=False, index=True)
    subject = Column(String(1000), nullable=False)
    sender = Column(String(500), nullable=False, index=True)
    recipients = Column(JSONB, nullable=False) # list of recipient addresses
    sent_at = Column(DateTime, nullable=False, index=True)
    cleaned_body = Column(Text, nullable=False) # Signatures and quoted text stripped
    
    # Classification and structured intelligence (Stage B results)
    category = Column(String(100), nullable=True, index=True)
    sender_intent = Column(Text, nullable=True)
    is_business_opportunity = Column(Boolean, nullable=False, default=False, index=True)
    urgency = Column(Integer, nullable=True) # Scale 1-5
    summary = Column(Text, nullable=True)
    suggested_action = Column(Text, nullable=True)
    confidence = Column(Float, nullable=True)
    
    # RAG / Search embeddings (384 dimensions for paraphrase-multilingual-MiniLM-L12-v2 / e5-small)
    embedding = Column(Vector(384), nullable=True)
    
    # User interaction
    reviewed = Column(Boolean, nullable=False, default=False, index=True)
    
    created_at = Column(DateTime, server_default=func.now())

    # Relationships
    raw_email = relationship("RawEmail", back_populates="pool_email")
    pii_mappings = relationship("PIIMapping", back_populates="email", cascade="all, delete-orphan")


class PIIMapping(Base):
    """
    Reversible PII Anonymization Token Mapping Store.
    Values are stored encrypted using AES key.
    """
    __tablename__ = "pii_mappings"
    __table_args__ = {"schema": POOL_SCHEMA}

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email_id = Column(UUID(as_uuid=True), ForeignKey(f"{POOL_SCHEMA}.emails.id", ondelete="CASCADE"), nullable=False)
    
    token = Column(String(100), nullable=False, index=True) # e.g. [PERSON_1]
    encrypted_value = Column(Text, nullable=False) # AES-256 encrypted original value
    entity_type = Column(String(100), nullable=False) # e.g. PERSON, EMAIL, PHONE, ADDRESS
    
    created_at = Column(DateTime, server_default=func.now())

    # Relationships
    email = relationship("Email", back_populates="pii_mappings")


class Rubric(Base):
    """
    User-managed classification rubric defining categories and what makes a project opportunity.
    """
    __tablename__ = "rubrics"
    __table_args__ = {"schema": POOL_SCHEMA}

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name = Column(String(200), nullable=False, unique=True)
    categories = Column(JSONB, nullable=False) # List of category definition objects
    opportunity_definition = Column(Text, nullable=False) # Prompt rules defining an "opportunity"
    is_active = Column(Boolean, nullable=False, default=False, index=True)
    
    created_at = Column(DateTime, server_default=func.now())
