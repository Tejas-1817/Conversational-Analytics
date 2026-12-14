"""
SQL Generator Agent for Agentic RAG (Phase 3)
Generates SQL via LLM using the domain's real schema + linked entity filters.
SAFE: Only called when feature flag is enabled.
"""
import re
import structlog

from app.agents.state import AnalyticsState
from app.chat_sql.llm_provider import LLMProvider

log = structlog.get_logger(__name__)

class SQLGeneratorAgent:
    """Generate SQL query grounded in the real schema."""

    def __init__(self):
        self.llm = LLMProvider()

    def generate(self, state: AnalyticsState) -> AnalyticsState:
        if not state["requires_database"]:
            state["sql_query"] = None
            log.info("sql_generation_skipped", reason="database_not_required")
            return state

        try:
            prompt = self._build_prompt(state)
            raw = self.llm.generate_text(prompt, max_tokens=1000)
            sql = self._extract_sql(raw)
            state["sql_query"] = sql
            log.info("sql_generated", query_length=len(sql or ""))
            return state
        except Exception as exc:
            log.error("sql_generation_failed", error=str(exc))
            state["error"] = f"SQL generation failed: {str(exc)}"
            return state

    def _build_prompt(self, state: AnalyticsState) -> str:
        schema = state.get("schema_context") or "(no schema available)"
        db_entities = state.get("db_entities") or {}

        # db_entities values look like "accounts:36" or "v_account_metrics:Futura Energy"
        filters = []
        for key, values in db_entities.items():
            for v in values or []:
                filters.append(f"{key}: {v}")

        filter_text = "\n".join(f"- {f}" for f in filters) or "- (none)"

        return f"""You are a PostgreSQL SQL generator. Generate ONE read-only SELECT query.

User query: {state["query"]}

Database schema (PostgreSQL):
{schema}

Linked entity filters found in documents (format "table_name:record_key"):
{filter_text}

CRITICAL RULES:
1. Use ONLY tables and columns that exist in the schema above.
2. If a filter references "table:key", add a WHERE condition:
   - If key looks like a number (e.g., "accounts:36"), match the primary key column.
   - If key looks like a name (e.g., "v_account_metrics:Futura Energy"), match the name-like column.
3. Always use proper table aliases to avoid ambiguity.
4. Use LIMIT 1000 for safety unless the user explicitly requests more.
5. Return ONLY the SQL query inside ```sql ... ``` fences. No explanation.

EXAMPLE:
Schema: TABLE accounts (id:integer [PK], name:varchar, revenue:numeric)
Query: "Show me top 10 customers by revenue"
Filters: accounts:36
Correct SQL:
```sql
SELECT id, name, revenue FROM accounts WHERE id = 36 ORDER BY revenue DESC LIMIT 10;"""

    @staticmethod
    def _extract_sql(text: str) -> str | None:
        text = (text or "").strip()
        m = re.search(r"```(?:sql)?\s*(.*?)```", text, re.DOTALL | re.IGNORECASE)
        if m:
            return m.group(1).strip()
        # fallback: grab from first SELECT to end
        i = text.upper().find("SELECT")
        return text[i:].strip() if i != -1 else None