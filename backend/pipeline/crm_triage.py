import uuid
from datetime import datetime
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lake.models import RawCRMDeal, CRMDeal, CRMPIIMapping, Rubric
from gateway.pii import PIIGateway
from providers.llm import get_llm_provider, get_llm_mode
from api.schemas import StageBEvaluation

pii_gateway = PIIGateway()
llm_provider = get_llm_provider()

async def run_crm_triage_pipeline(raw_deal_id: uuid.UUID, db_session: AsyncSession) -> bool:
    """
    CRM Pipeline Orchestrator.
    Loads raw CRM deal -> Generates Vector Embeddings -> Runs Stage B Evaluation (with PII mapping) -> Writes to Pool.
    """
    # 1. Fetch raw deal
    stmt = select(RawCRMDeal).where(RawCRMDeal.id == raw_deal_id)
    res = await db_session.execute(stmt)
    raw_deal = res.scalars().first()

    if not raw_deal:
        print(f"Error: RawCRMDeal ID {raw_deal_id} not found.")
        return False

    if raw_deal.status in ["processed", "filtered"]:
        print(f"CRM Deal {raw_deal_id} already processed. Skipping.")
        return True

    # Set status to processing
    raw_deal.status = "processing"
    await db_session.flush()

    try:
        payload = raw_deal.payload
        title = payload.get("title", "")
        company = payload.get("company", "")
        contact_name = payload.get("contact_name", "")
        deal_value = float(payload.get("deal_value", 0.0))
        deal_stage = payload.get("deal_stage", "Lead")
        notes = payload.get("notes", "")

        # Fetch active rubric
        rubric_stmt = select(Rubric).where(Rubric.is_active == True)
        rubric_res = await db_session.execute(rubric_stmt)
        active_rubric = rubric_res.scalars().first()

        if not active_rubric:
            raise RuntimeError("No active rubric found in database. Cannot run Stage B evaluation.")

        # Initialize pool deal object
        pool_deal = CRMDeal(
            id=uuid.uuid4(),
            raw_crm_deal_id=raw_deal.id,
            title=title,
            company=company,
            contact_name=contact_name,
            deal_value=deal_value,
            deal_stage=deal_stage,
            notes=notes,
            reviewed=False
        )

        # STAGE A: Generate Vector Embedding for Deal Notes
        embedding = await llm_provider.get_embedding(notes)
        pool_deal.embedding = embedding

        # Add pool_deal to session first
        db_session.add(pool_deal)

        # STAGE B: Reversible PII Anonymization (only if not local-only)
        llm_mode = get_llm_mode()
        if llm_mode == "local":
            anonymized_notes = notes
        else:
            # Scrub PII in customer notes using CRMPIIMapping
            anonymized_notes = await pii_gateway.anonymize(
                notes, pool_deal.id, db_session, mapping_model=CRMPIIMapping
            )

        # Build rubric instructions prompt
        categories_desc = "\n".join([f"- {cat['name']}: {cat['description']}" for cat in active_rubric.categories])
        rubric_prompt = f"""
        Evaluate this CRM Deal against the business categories:
        {categories_desc}

        Rule for determining if it is a project opportunity:
        {active_rubric.opportunity_definition}
        """

        # STAGE B: Structured LLM Evaluation
        evaluation: StageBEvaluation = await llm_provider.evaluate_email(
            email_body=anonymized_notes,
            rubric_prompt=rubric_prompt
        )

        # STAGE B: Re-hydration (only if not local-only)
        if llm_mode == "local":
            de_summary = evaluation.summary
            de_action = evaluation.suggested_action
            de_intent = evaluation.sender_intent
        else:
            de_summary = await pii_gateway.deanonymize(
                evaluation.summary, pool_deal.id, db_session, mapping_model=CRMPIIMapping
            )
            de_action = await pii_gateway.deanonymize(
                evaluation.suggested_action, pool_deal.id, db_session, mapping_model=CRMPIIMapping
            )
            de_intent = await pii_gateway.deanonymize(
                evaluation.sender_intent, pool_deal.id, db_session, mapping_model=CRMPIIMapping
            )

        # Populate Pool Model
        pool_deal.category = evaluation.category
        pool_deal.sender_intent = de_intent
        pool_deal.is_business_opportunity = evaluation.is_business_opportunity
        pool_deal.urgency = evaluation.urgency
        pool_deal.summary = de_summary
        pool_deal.suggested_action = de_action
        pool_deal.confidence = evaluation.confidence

        db_session.add(pool_deal)
        raw_deal.status = "processed"
        await db_session.commit()
        print(f"CRM Deal {raw_deal.id} successfully processed through Stage A & B.")
        return True

    except Exception as e:
        await db_session.rollback()
        raw_deal.status = "failed"
        raw_deal.error_message = str(e)
        await db_session.commit()
        print(f"CRM Triage Pipeline failed for CRM Deal {raw_deal_id}: {e}")
        return False
