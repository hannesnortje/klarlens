from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import text
from typing import List, Dict, Any

from lake.models import Email
from pipeline.triage import llm_provider

async def hybrid_retrieve_emails(
    query_text: str, 
    session: AsyncSession, 
    limit: int = 5
) -> List[Dict[str, Any]]:
    """
    Perform hybrid retrieval (pgvector dense cosine similarity + Postgres FTS).
    Returns list of dictionaries containing email records and source citations.
    """
    if not query_text.strip():
        return []

    # 1. Generate Query Vector Embedding
    query_vector = await llm_provider.get_embedding(query_text)
    
    dialect_name = session.bind.dialect.name
    
    if dialect_name == "postgresql":
        # Dense vector similarity + FTS ranking in Postgres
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
            "limit": limit
        }
        
        res = await session.execute(sql, params)
        rows = res.all()
        
        results = []
        for row in rows:
            results.append({
                "id": str(row.id),
                "subject": row.subject,
                "sender": row.sender,
                "sent_at": row.sent_at.isoformat() if row.sent_at else None,
                "cleaned_body": row.cleaned_body,
                "category": row.category,
                "vector_score": float(row.vector_score or 0.0),
                "fts_score": float(row.fts_score or 0.0)
            })
        return results
        
    else:
        # SQLite fallback for offline simulation / testing
        # uses standard pgvector distance and text matching
        sql = text("""
            SELECT id, subject, sender, sent_at, cleaned_body, is_business_opportunity, category
            FROM pool.emails
            WHERE is_business_opportunity = 1
            LIMIT 50
        """)
        
        res = await session.execute(sql)
        rows = res.all()
        
        # Calculate cosine similarity manually in Python to simulate pgvector in SQLite
        import numpy as np
        
        results = []
        q_vec = np.array(query_vector)
        q_norm = np.linalg.norm(q_vec)
        
        # We need to fetch the actual Email models to read raw embeddings
        for row in rows:
            # Re-query the model to get the embedding column if it's deferred or missing
            email_stmt = select(Email).where(Email.id == row.id)
            email_res = await session.execute(email_stmt)
            email_rec = email_res.scalar()
            
            if not email_rec or email_rec.embedding is None:
                continue
                
            e_vec = np.array(email_rec.embedding)
            e_norm = np.linalg.norm(e_vec)
            
            cosine_score = 0.0
            if q_norm > 0 and e_norm > 0:
                cosine_score = float(np.dot(q_vec, e_vec) / (q_norm * e_norm))
                
            # Simulate FTS score based on term occurrences
            fts_score = 0.0
            for term in query_text.lower().split():
                if term in email_rec.cleaned_body.lower() or term in email_rec.subject.lower():
                    fts_score += 1.0
                    
            results.append({
                "id": str(email_rec.id),
                "subject": email_rec.subject,
                "sender": email_rec.sender,
                "sent_at": email_rec.sent_at.isoformat() if email_rec.sent_at else None,
                "cleaned_body": email_rec.cleaned_body,
                "category": email_rec.category,
                "vector_score": cosine_score,
                "fts_score": fts_score
            })
            
        # Sort manually by combined score
        results.sort(
            key=lambda x: (x["vector_score"] * 0.6 + (x["fts_score"] / 10.0) * 0.4), 
            reverse=True
        )
        return results[:limit]

# Import select for SQLite fallback
from sqlalchemy import select
