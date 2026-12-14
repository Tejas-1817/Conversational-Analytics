"""
Query Parser Agent for Agentic RAG (Phase 3)
SAFE: Only called when feature flag is enabled.
"""
from app.chat_sql.llm_provider import LLMProvider
import json
from typing import Dict, Any
import structlog

from app.agents.state import AnalyticsState

log = structlog.get_logger(__name__)

class QueryParserAgent:
    """Parse user query to determine intent and extract filters."""
    
    def __init__(self):
        try:
            self.llm = LLMProvider()   # uses GEMINI_API_KEY / provider from settings
            log.info("query_parser_initialized")
        except Exception as exc:
            log.error("query_parser_init_failed", error=str(exc))
            raise
    
    def parse(self, state: AnalyticsState) -> AnalyticsState:
        """Parse query to determine intent and extract filters."""
        
        try:
            prompt = f"""
            Analyze this query and determine:
            1. Intent: Does it require documents, database, or both?
            2. Filters: What specific filters are mentioned?
            3. Entities: What entities are referenced?
            
            Query: {state["query"]}
            
            Return JSON:
            {{
              "intent": "cross_domain" | "db_only" | "doc_only",
              "requires_documents": true/false,
              "requires_database": true/false,
              "extracted_filters": {{
                "document_topic": "pricing complaints",
                "document_type": "support_tickets",
                "time_period": "last_6_months",
                "metric": "total_spend"
              }},
              "entities": ["customers", "spend", "complaints"]
            }}
            """
            
            raw = self.llm.generate_text(prompt, max_tokens=1000)
            json_str = self._extract_json(raw)

            try:
                parsed = json.loads(json_str)
            except json.JSONDecodeError as e:
                log.error("query_parser_json_decode_failed", error=str(e), raw=raw[:200])
                # Fallback to safe defaults
                parsed = {
                    "intent": "db_only",
                    "requires_documents": False,
                    "requires_database": True,
                    "extracted_filters": {},
                    "entities": []
                }

            # Validate required fields with defaults
            state["intent"] = parsed.get("intent", "db_only")
            state["requires_documents"] = bool(parsed.get("requires_documents", False))
            state["requires_database"] = bool(parsed.get("requires_database", True))
            state["extracted_filters"] = parsed.get("extracted_filters", {})
            
            log.info("query_parsed", 
                    intent=state["intent"],
                    requires_documents=state["requires_documents"],
                    requires_database=state["requires_database"])
            
            return state
            
        except Exception as exc:
            log.error("query_parsing_failed", error=str(exc))
            state["error"] = f"Query parsing failed: {str(exc)}"
            return state

    
    @staticmethod
    def _extract_json(text: str) -> str:
        """Strip markdown fences / prose around JSON output from the LLM."""
        text = text.strip()
        if "```" in text:
            # grab content between first ```json ... ``` or ``` ... ```
            parts = text.split("```")
            for p in parts:
                p = p.strip()
                if p.startswith("json"):
                    p = p[4:].strip()
                if p.startswith("{"):
                    return p
        start, end = text.find("{"), text.rfind("}")
        return text[start:end + 1] if start != -1 and end > start else text