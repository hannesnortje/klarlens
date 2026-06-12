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


class RawCRMDeal(Base):
    """
    Lake Layer: Raw, schema-less representation of ingested CRM deals/leads.
    """
    __tablename__ = "raw_crm_deals"
    __table_args__ = {"schema": RAW_SCHEMA}

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    source_id = Column(String(100), nullable=False, index=True) # e.g. "hubspot_sync"
    deal_id = Column(String(500), nullable=True, index=True) # external CRM ID
    received_at = Column(DateTime, nullable=False, index=True)
    payload = Column(JSONB, nullable=False) # Untransformed JSON (deal title, description, company, value, contacts)
    status = Column(String(50), nullable=False, default="unprocessed", index=True) # unprocessed, processed, failed, filtered
    error_message = Column(Text, nullable=True)
    created_at = Column(DateTime, server_default=func.now())

    pool_deal = relationship("CRMDeal", back_populates="raw_deal", uselist=False)


class CRMDeal(Base):
    """
    Pool Layer: Structured, typed, vectorized database of CRM deals.
    """
    __tablename__ = "crm_deals"
    __table_args__ = {"schema": POOL_SCHEMA}

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    raw_crm_deal_id = Column(UUID(as_uuid=True), ForeignKey(f"{RAW_SCHEMA}.raw_crm_deals.id", ondelete="SET NULL"), nullable=True)
    
    # Typed fields
    title = Column(String(1000), nullable=False)
    company = Column(String(500), nullable=False, index=True)
    contact_name = Column(String(500), nullable=True)
    deal_value = Column(Float, nullable=True) # in EUR/USD
    deal_stage = Column(String(100), nullable=True, index=True) # Lead, Proposal, Negotiation
    notes = Column(Text, nullable=False) # raw customer/deal notes
    
    # Classification & triage (Stage B results)
    category = Column(String(100), nullable=True, index=True)
    sender_intent = Column(Text, nullable=True) # customer intent
    is_business_opportunity = Column(Boolean, nullable=False, default=False, index=True)
    urgency = Column(Integer, nullable=True)
    summary = Column(Text, nullable=True)
    suggested_action = Column(Text, nullable=True)
    confidence = Column(Float, nullable=True)
    
    # Vector embedding of notes for similarity search
    embedding = Column(Vector(384), nullable=True)
    
    reviewed = Column(Boolean, nullable=False, default=False, index=True)
    
    created_at = Column(DateTime, server_default=func.now())

    raw_deal = relationship("RawCRMDeal", back_populates="pool_deal")
    # PII mapping for CRM deals
    pii_mappings = relationship("CRMPIIMapping", back_populates="deal", cascade="all, delete-orphan")


class CRMPIIMapping(Base):
    """
    Reversible PII mapping store for CRM Deal notes.
    """
    __tablename__ = "crm_pii_mappings"
    __table_args__ = {"schema": POOL_SCHEMA}

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    crm_deal_id = Column(UUID(as_uuid=True), ForeignKey(f"{POOL_SCHEMA}.crm_deals.id", ondelete="CASCADE"), nullable=False)
    
    token = Column(String(100), nullable=False, index=True)
    encrypted_value = Column(Text, nullable=False)
    entity_type = Column(String(100), nullable=False)
    
    created_at = Column(DateTime, server_default=func.now())

    deal = relationship("CRMDeal", back_populates="pii_mappings")


class User(Base):
    """
    Application user account for JWT authentication.
    """
    __tablename__ = "users"
    __table_args__ = {"schema": POOL_SCHEMA}

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email = Column(String(320), nullable=False, unique=True, index=True)
    hashed_password = Column(String(255), nullable=False)
    full_name = Column(String(200), nullable=True)
    is_active = Column(Boolean, nullable=False, default=True)
    is_admin = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime, server_default=func.now())


class DataSourceConfig(Base):
    """
    Pool Layer: Configurations and credentials for active ingestion data sources.
    """
    __tablename__ = "data_source_configs"
    __table_args__ = {"schema": POOL_SCHEMA}

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name = Column(String(200), nullable=False)
    source_type = Column(String(100), nullable=False)  # "gmail_api", "imap", "apple_mail"
    config = Column(JSONB, nullable=False, default=dict)  # e.g. folder name, directory target path
    credentials = Column(JSONB, nullable=True)  # encrypted or raw OAuth credentials/passwords
    is_active = Column(Boolean, nullable=False, default=True)
    last_sync_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, server_default=func.now())


class AppSetting(Base):
    """
    Pool Layer: Runtime application settings managed via the dashboard
    (e.g. the "llm" row: mode, provider, models, encrypted API keys).
    Secrets inside `value` are encrypted with gateway.crypto before storage.
    """
    __tablename__ = "app_settings"
    __table_args__ = {"schema": POOL_SCHEMA}

    key = Column(String(100), primary_key=True)
    value = Column(JSONB, nullable=False, default=dict)
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())
