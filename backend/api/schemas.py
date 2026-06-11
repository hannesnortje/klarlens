from datetime import datetime
from typing import List, Optional, Dict, Any
from uuid import UUID
from pydantic import BaseModel, Field, EmailStr

# --- Email Schemas ---

class EmailRecipient(BaseModel):
    name: Optional[str] = None
    email: str

class CleanEmail(BaseModel):
    subject: str
    sender: str
    recipients: List[EmailRecipient]
    sent_at: datetime
    body: str
    thread_id: str
    message_id: Optional[str] = None
    attachments: List[Dict[str, Any]] = Field(default_factory=list)

# --- Stage B Structured LLM Output ---

class StageBEvaluation(BaseModel):
    category: str = Field(
        description="The primary business category (e.g. Sales, Support, Operations, Spam, Newsletter, RFQ, Legal)"
    )
    sender_intent: str = Field(
        description="Summarize what the sender is trying to achieve or ask for."
    )
    is_business_opportunity: bool = Field(
        description="True if this email is an active business opportunity, project request, lead, RFQ, or partnership offer. False for operations, newsletters, spam, support, etc."
    )
    urgency: int = Field(
        description="Urgency score from 1 to 5, where 1 is low priority/no action, and 5 is critical/immediate reply required.",
        ge=1,
        le=5
    )
    summary: str = Field(
        description="A concise one-sentence summary of the email contents."
    )
    suggested_action: str = Field(
        description="Suggested next action step for the operator (e.g., 'Send pricing info', 'Ignore', 'Clarify project scope')."
    )
    confidence: float = Field(
        description="The confidence rating of the model in its classification (between 0.0 and 1.0).",
        ge=0.0,
        le=1.0
    )

# --- Rubric Schemas ---

class RubricCategory(BaseModel):
    name: str = Field(description="Name of the category, e.g. 'Project Proposal'")
    description: str = Field(description="Guidelines for when to classify an email in this category")

class RubricCreate(BaseModel):
    name: str
    categories: List[RubricCategory]
    opportunity_definition: str = Field(
        description="Rules determining what specifically constitutes a business/project opportunity."
    )

class RubricResponse(BaseModel):
    id: UUID
    name: str
    categories: List[RubricCategory]
    opportunity_definition: str
    is_active: bool
    created_at: datetime

    class Config:
        from_attributes = True

# --- API Response/Request Schemas ---

class EmailSummaryResponse(BaseModel):
    id: UUID
    thread_id: str
    subject: str
    sender: str
    sent_at: datetime
    category: Optional[str]
    is_business_opportunity: bool
    urgency: Optional[int]
    summary: Optional[str]
    reviewed: bool

    class Config:
        from_attributes = True

class EmailDetailResponse(BaseModel):
    id: UUID
    raw_email_id: Optional[UUID]
    thread_id: str
    subject: str
    sender: str
    recipients: List[Dict[str, Any]]
    sent_at: datetime
    cleaned_body: str
    category: Optional[str]
    sender_intent: Optional[str]
    is_business_opportunity: bool
    urgency: Optional[int]
    summary: Optional[str]
    suggested_action: Optional[str]
    confidence: Optional[float]
    reviewed: bool
    created_at: datetime

    class Config:
        from_attributes = True

class EmailUpdate(BaseModel):
    reviewed: Optional[bool] = None
    category: Optional[str] = None
    is_business_opportunity: Optional[bool] = None
    urgency: Optional[int] = None


# --- Auth Schemas ---

class LoginRequest(BaseModel):
    # Plain str (not EmailStr) so reserved/internal domains like *.local remain valid
    # login identifiers; the credential check is the real gate.
    email: str
    password: str

class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"

class UserResponse(BaseModel):
    id: UUID
    email: str
    full_name: Optional[str] = None
    is_admin: bool

    class Config:
        from_attributes = True


# --- DataSourceConfig Schemas ---

class DataSourceConfigCreate(BaseModel):
    name: str
    source_type: str  # "gmail_api", "imap", "apple_mail"
    config: Dict[str, Any] = Field(default_factory=dict)
    credentials: Optional[Dict[str, Any]] = None

class DataSourceConfigResponse(BaseModel):
    id: UUID
    name: str
    source_type: str
    config: Dict[str, Any]
    is_active: bool
    last_sync_at: Optional[datetime]
    created_at: datetime
    # Raw-lake emails ingested but not yet run through the AI pipeline.
    unprocessed_count: int = 0

    class Config:
        from_attributes = True


class SyncTriggerRequest(BaseModel):
    """Optional body for POST /sources/{id}/sync.

    incremental (default): recent/new messages only, as before.
    backfill: stream the full mailbox history in batches; max_emails caps the
    import; analyze=False stores emails in the raw lake without AI processing.
    """
    mode: str = Field(default="incremental", pattern="^(incremental|backfill)$")
    max_emails: Optional[int] = Field(default=None, ge=1)
    analyze: bool = True
