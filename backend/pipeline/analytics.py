import os
import re
import sqlparse
from sqlparse.sql import Identifier, IdentifierList, Parenthesis
from typing import List, Dict, Any, Optional
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pipeline.triage import llm_provider

# Heuristic intent classifier as fallback
def _get_heuristics_intent(query: str) -> str:
    q = query.lower()
    analytics_keywords = [
        "count", "how many", "average", "avg", "total", "sum", "chart", "graph", "plot", "trend", 
        "over time", "received per", "deals per", "by stage", "by category", "by sender", "value of",
        "metrics", "statistics", "stats", "distribution", "history", "aggregate", "group by"
    ]
    if any(kw in q for kw in analytics_keywords):
        return "ANALYTICS"
    return "RETRIEVAL"

async def route_user_intent(query_text: str) -> str:
    """
    Classifies user intent as ANALYTICS or RETRIEVAL.
    """
    if not query_text.strip():
        return "RETRIEVAL"

    prompt = f"""
You are an intent classifier for a business intelligence application.
Classify the user's search query into one of two intents:
- ANALYTICS: Choose this if the query is asking for aggregates, counts, averages, trends, time-series, charts, graphs, or group-by operations (e.g. "how many deals in each stage?", "show emails over time", "average deal value").
- RETRIEVAL: Choose this if the query is asking to find/retrieve specific emails, deals, search for content details, or conversational questions about documents (e.g. "show me the email from Bob", "what did Alice say about the app?").

Output exactly one word: ANALYTICS or RETRIEVAL.

Query: {query_text}
Intent:
"""
    try:
        res = await llm_provider.generate_text(prompt)
        cleaned = res.strip().upper()
        if "ANALYTICS" in cleaned:
            return "ANALYTICS"
        if "RETRIEVAL" in cleaned:
            return "RETRIEVAL"
    except Exception as e:
        print(f"Error routing user intent via LLM: {e}. Falling back to heuristics.")

    return _get_heuristics_intent(query_text)

# Simulated SQL fallback for mock/simulation environments
def _get_simulated_sql(query_text: str) -> str:
    q = query_text.lower()
    if "email" in q and ("time" in q or "day" in q or "chart" in q or "trend" in q):
        return "SELECT DATE_TRUNC('day', sent_at) AS day, COUNT(*) AS count FROM pool.emails GROUP BY 1 ORDER BY 1 LIMIT 30;"
    if "deal" in q and ("stage" in q or "each" in q):
        return "SELECT deal_stage, COUNT(*) AS count, SUM(deal_value) AS total_value FROM pool.crm_deals GROUP BY deal_stage ORDER BY count DESC;"
    if "deal" in q and ("average" in q or "avg" in q or "value" in q or "total" in q):
        return "SELECT AVG(deal_value) AS avg_value, SUM(deal_value) AS total_value, COUNT(*) AS count FROM pool.crm_deals;"
    if "opportunity" in q or "opportunities" in q:
        return "SELECT is_business_opportunity, COUNT(*) AS count FROM pool.emails GROUP BY is_business_opportunity;"
    
    # Default fallback
    return "SELECT category, COUNT(*) AS count FROM pool.emails GROUP BY category ORDER BY count DESC;"

async def generate_sql_query(query_text: str) -> str:
    """
    Generates a PostgreSQL SELECT statement based on user query and schema description.
    """
    prompt = f"""
You are a PostgreSQL expert database assistant.
Given a user query, write a valid PostgreSQL SELECT query to answer it using the following schema.

We have two tables:
1. pool.emails:
   - id (UUID, primary key)
   - thread_id (VARCHAR)
   - subject (VARCHAR)
   - sender (VARCHAR)
   - sent_at (TIMESTAMP)
   - cleaned_body (TEXT)
   - category (VARCHAR)
   - is_business_opportunity (BOOLEAN)
   - urgency (INTEGER)
   - summary (TEXT)
   - suggested_action (TEXT)
   - confidence (FLOAT)
   - created_at (TIMESTAMP)

2. pool.crm_deals:
   - id (UUID, primary key)
   - title (VARCHAR)
   - company (VARCHAR)
   - contact_name (VARCHAR)
   - deal_value (FLOAT)
   - deal_stage (VARCHAR)
   - notes (TEXT)
   - category (VARCHAR)
   - sender_intent (TEXT)
   - is_business_opportunity (BOOLEAN)
   - urgency (INTEGER)
   - summary (TEXT)
   - suggested_action (TEXT)
   - confidence (FLOAT)
   - created_at (TIMESTAMP)

RULES:
- Respond ONLY with the raw SQL query. Do not wrap in markdown blocks, do not include any explanation.
- The query MUST be a single read-only SELECT statement.
- Only reference pool.emails or pool.crm_deals (or emails, crm_deals).
- For date/time series queries, sent_at (for emails) or created_at (for crm_deals) can be truncated (e.g., DATE_TRUNC('day', sent_at) or DATE_TRUNC('month', sent_at)).
- Make sure to use appropriate group by, order by, limit clauses.
- Limit query results to 100 rows maximum to avoid performance issues.

User query: {query_text}
SQL:
"""
    try:
        sql = await llm_provider.generate_text(prompt)
        cleaned = sql.strip()
        # Remove any markdown code fence if present
        if cleaned.startswith("```"):
            lines = cleaned.splitlines()
            if lines[0].startswith("```"):
                lines = lines[1:]
            if lines[-1].startswith("```"):
                lines = lines[:-1]
            cleaned = "\n".join(lines).strip()
        
        # Clean trailing semicolon
        if cleaned.endswith(";"):
            # Leave semicolon, sqlparse handles it fine, but make sure it has no extra text
            pass
            
        if cleaned:
            return cleaned
    except Exception as e:
        print(f"Error generating SQL via LLM: {e}. Falling back to simulation.")

    return _get_simulated_sql(query_text)

def get_tables_recursive(token_group) -> List[str]:
    """
    Recursively extracts all table names referenced after FROM/JOIN in a SQL AST.
    """
    tables = []
    from_seen = False
    for token in token_group.tokens:
        if token.is_group:
            if isinstance(token, Parenthesis):
                tables.extend(get_tables_recursive(token))
            elif isinstance(token, Identifier) and hasattr(token, 'tokens'):
                has_paren = any(isinstance(t, Parenthesis) for t in token.tokens)
                if has_paren:
                    tables.extend(get_tables_recursive(token))
                else:
                    if from_seen:
                        real_name = token.get_real_name()
                        parent_name = token.get_parent_name()
                        if parent_name:
                            tables.append(f"{parent_name}.{real_name}")
                        elif real_name:
                            tables.append(real_name)
                        else:
                            tables.append(token.value.strip())
            elif isinstance(token, IdentifierList):
                if from_seen:
                    for identifier in token.get_identifiers():
                        real_name = identifier.get_real_name()
                        parent_name = identifier.get_parent_name()
                        if parent_name:
                            tables.append(f"{parent_name}.{real_name}")
                        elif real_name:
                            tables.append(real_name)
                        else:
                            tables.append(identifier.value.strip())
            else:
                tables.extend(get_tables_recursive(token))
        
        if token.ttype is sqlparse.tokens.Keyword and token.value.upper() in ['FROM', 'JOIN']:
            from_seen = True
        elif from_seen and not token.is_whitespace and not isinstance(token, sqlparse.sql.Comment):
            if not token.is_group and token.value.upper() not in ['FROM', 'JOIN']:
                from_seen = False
            elif token.is_group:
                from_seen = False
    return tables

def is_sql_safe(sql: str) -> bool:
    """
    Validates a SQL query for safety.
    Must be a single statement, start with SELECT, have no forbidden write keywords,
    and only reference the emails and crm_deals tables.
    """
    if not sql or not sql.strip():
        return False

    try:
        parsed = sqlparse.parse(sql)
        if len(parsed) != 1:
            return False
        
        stmt = parsed[0]
        if stmt.get_type() != 'SELECT':
            return False
        
        forbidden_keywords = {
            "INSERT", "UPDATE", "DELETE", "DROP", "TRUNCATE", "ALTER", "CREATE",
            "REPLACE", "INTO", "MERGE", "GRANT", "REVOKE", "EXECUTE", "COPY"
        }
        
        # Check all flat tokens for forbidden DML/DDL operations
        for token in stmt.flatten():
            val_upper = token.value.upper()
            if token.ttype in sqlparse.tokens.Keyword or token.ttype in sqlparse.tokens.DML or token.ttype in sqlparse.tokens.DDL:
                if val_upper in forbidden_keywords:
                    return False
            # Fallback check for raw text matching forbidden commands
            if val_upper in forbidden_keywords:
                if not (token.ttype in sqlparse.tokens.String or token.ttype in sqlparse.tokens.String.Single or token.ttype in sqlparse.tokens.String.Symbol):
                    return False

        # Extract table references and verify
        tables = get_tables_recursive(stmt)
        allowed_tables = {
            "pool.emails", "pool.crm_deals", "emails", "crm_deals",
            "raw.emails", "raw.crm_deals", "raw_emails", "raw_crm_deals"
        }
        
        for table in tables:
            # Strip quotes if any (e.g. "pool"."emails" -> pool.emails)
            clean_table = table.replace('"', '').replace('`', '').strip()
            if clean_table not in allowed_tables:
                return False
                
        return True
    except Exception as e:
        print(f"SQL AST safety validation failed: {e}")
        return False

async def execute_readonly_query(sql: str, db_session: AsyncSession) -> List[Dict[str, Any]]:
    """
    Executes a validated read-only SQL query and returns row records.
    """
    # Double validation check
    if not is_sql_safe(sql):
        raise ValueError("Security violation: SQL query is unsafe or references restricted tables.")

    # SQLite conversion check: if testing with SQLite, strip schema prefixes
    dialect_name = db_session.bind.dialect.name
    final_sql = sql
    if dialect_name != "postgresql":
        # Strip schema prefixes pool. and raw. for sqlite compatibility in tests
        final_sql = re.sub(r'\bpool\.', '', final_sql, flags=re.IGNORECASE)
        final_sql = re.sub(r'\braw\.', '', final_sql, flags=re.IGNORECASE)
        
        # DATE_TRUNC doesn't exist in sqlite, map it to strftime or format in sqlite
        # For simplicity, we can do a basic regex replace for DATE_TRUNC('day', sent_at) -> strftime('%Y-%m-%d', sent_at)
        final_sql = re.sub(
            r"date_trunc\('day',\s*sent_at\)", 
            "strftime('%Y-%m-%d', sent_at)", 
            final_sql, 
            flags=re.IGNORECASE
        )
        final_sql = re.sub(
            r"date_trunc\('day',\s*created_at\)", 
            "strftime('%Y-%m-%d', created_at)", 
            final_sql, 
            flags=re.IGNORECASE
        )

    try:
        res = await db_session.execute(text(final_sql))
        rows = [dict(row) for row in res.mappings().all()]
        await db_session.rollback() # Ensure transaction is clean and no changes remain
        return rows
    except Exception as e:
        await db_session.rollback()
        raise e

def determine_visualization_rules(query_text: str, columns: List[str], rows: List[dict]) -> dict:
    """
    Rule-based visualization classifier.
    """
    num_rows = len(rows)
    num_cols = len(columns)
    
    config = {
        "title": "Query Results",
        "columns": columns
    }
    
    if num_rows == 0:
        return {"type": "table", "config": config}
        
    # Single value metric display
    if num_rows == 1 and num_cols == 1:
        val_key = columns[0]
        config["valueKey"] = val_key
        config["label"] = val_key.replace("_", " ").title()
        return {"type": "metric_value", "config": config}
        
    # Time-series line chart
    date_cols = [c for c in columns if any(x in c.lower() for x in ["date", "time", "day", "month", "year", "sent_at", "created_at"])]
    num_cols_list = [c for c in columns if c not in date_cols and c != "id"]
    
    if date_cols and num_cols_list:
        config["xKey"] = date_cols[0]
        config["yKey"] = num_cols_list[0]
        config["title"] = f"Trend of {num_cols_list[0].replace('_', ' ').title()} over Time"
        return {"type": "chart_line", "config": config}
        
    # Categorical bar chart
    cat_cols = [c for c in columns if any(x in c.lower() for x in ["stage", "category", "status", "sender", "company", "label"])]
    if cat_cols and num_cols_list:
        config["xKey"] = cat_cols[0]
        config["yKey"] = num_cols_list[0]
        config["title"] = f"{num_cols_list[0].replace('_', ' ').title()} by {cat_cols[0].replace('_', ' ').title()}"
        return {"type": "chart_bar", "config": config}
        
    # Fallback to bar chart if there is a numeric column and count of rows is low
    numeric_cols = [c for c in columns if any(x in c.lower() for x in ["count", "total", "value", "sum", "avg", "amount"])]
    if numeric_cols and num_rows <= 15:
        non_num = [c for c in columns if c not in numeric_cols]
        x_key = non_num[0] if non_num else columns[0]
        config["xKey"] = x_key
        config["yKey"] = numeric_cols[0]
        config["title"] = f"{numeric_cols[0].replace('_', ' ').title()} by {x_key.replace('_', ' ').title()}"
        return {"type": "chart_bar", "config": config}
        
    return {"type": "table", "config": config}

async def determine_visualization(query_text: str, columns: List[str], rows: List[dict]) -> dict:
    """
    Determines visualization layout using LLM, falling back to rule-based classification.
    """
    fallback = determine_visualization_rules(query_text, columns, rows)
    if not rows:
        return fallback

    prompt = f"""
You are a UX and Business Intelligence layout assistant.
Given a user query and the resulting database columns/sample data, determine the most beautiful and logical visualization layout for the chat interface.

Available Layouts:
- chart_line: Use this ONLY if the data represents a time-series or trend over time (e.g. date, time, days, months on the x-axis).
- chart_bar: Use this for comparisons across categories, stages, status, senders (e.g. stage or category on the x-axis, count or sum on the y-axis).
- table: Use this for listing multiple items (e.g. multiple deals with name, company, value, notes, etc.) or when neither chart fits.
- metric_value: Use this ONLY if the query results in a single numeric key/value (e.g. a single count, average, or total).

### USER QUERY:
{query_text}

### DATABASE COLUMNS:
{columns}

### SAMPLE DATA (Up to 3 rows):
{rows[:3]}

### OUTPUT FORMAT:
Respond with a JSON object matching this schema:
{{
  "type": "chart_line" | "chart_bar" | "table" | "metric_value",
  "config": {{
    "title": "A descriptive title for the chart/widget",
    "xKey": "the column name to use on X axis (for chart_line/chart_bar)",
    "yKey": "the column name to use on Y axis (for chart_line/chart_bar)",
    "valueKey": "the column name for the metric value (for metric_value)",
    "label": "a short text label (for metric_value)",
    "columns": ["list", "of", "columns", "to", "display" (for table)]
  }}
}}

JSON:
"""
    try:
        raw_res = await llm_provider.generate_text(prompt)
        if raw_res.strip():
            import json
            cleaned = raw_res.strip()
            if cleaned.startswith("```"):
                lines = cleaned.splitlines()
                if lines[0].startswith("```"):
                    lines = lines[1:]
                if lines[-1].startswith("```"):
                    lines = lines[:-1]
                cleaned = "\n".join(lines).strip()
            parsed = json.loads(cleaned)
            if "type" in parsed and "config" in parsed:
                if parsed["type"] in ["chart_line", "chart_bar", "table", "metric_value"]:
                    return parsed
    except Exception as e:
        print(f"Error determining visualization via LLM: {e}. Falling back to rules.")
        
    return fallback
