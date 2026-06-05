from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import text
from typing import List, Dict, Any

from pipeline.triage import llm_provider


async def hybrid_retrieve_emails(
    query_text: str,
    session: AsyncSession,
    limit: int = 5,
) -> List[Dict[str, Any]]:
    """
    Perform hybrid retrieval (pgvector dense cosine similarity + Postgres FTS).
    Returns list of dictionaries containing email records and source citations.
    """
    if not query_text.strip():
        return []

    # 1. Generate query vector embedding
    query_vector = await llm_provider.get_embedding(query_text)

    # 2. Dense vector similarity + bilingual FTS ranking in Postgres (pgvector)
    sql = text("""
        SELECT id, subject, sender, sent_at, cleaned_body, is_business_opportunity, category,
               1 - (embedding <=> :query_vector) AS vector_score,
               ts_rank_cd(
                   to_tsvector('english', cleaned_body) || to_tsvector('german', cleaned_body),
                   plainto_tsquery('english', :query_text) || plainto_tsquery('german', :query_text)
               ) AS fts_score
        FROM pool.emails
        WHERE is_business_opportunity = TRUE
        ORDER BY
            (1 - (embedding <=> :query_vector)) * 0.6 +
            COALESCE(
                ts_rank_cd(
                    to_tsvector('english', cleaned_body) || to_tsvector('german', cleaned_body),
                    plainto_tsquery('english', :query_text) || plainto_tsquery('german', :query_text)
                ),
                0
            ) * 0.4 DESC
        LIMIT :limit
    """)

    params = {
        "query_vector": str(query_vector),
        "query_text": query_text,
        "limit": limit,
    }

    res = await session.execute(sql, params)
    rows = res.all()

    return [
        {
            "id": str(row.id),
            "subject": row.subject,
            "sender": row.sender,
            "sent_at": row.sent_at.isoformat() if row.sent_at else None,
            "cleaned_body": row.cleaned_body,
            "category": row.category,
            "vector_score": float(row.vector_score or 0.0),
            "fts_score": float(row.fts_score or 0.0),
        }
        for row in rows
    ]
