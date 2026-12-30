"""Chat Service.

Orchestrates SchemaProvider, PromptBuilder, LLMProvider, and SQLValidator
to handle Text-to-SQL requests.
"""
import hashlib
import json
import re
import threading
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Literal

import structlog
from sqlalchemy.orm import selectinload

from app.chat_sql.answer_synthesizer import AnswerSynthesizer
from app.chat_sql.chat_recommender import ChatRecommender
from app.chat_sql.llm_provider import (
    LLMProvider,
    LLMProviderError,
    LLMTimeoutError,
    LLMUnavailableError,
)
from app.chat_sql.prompt_builder import PromptBuilder
from app.chat_sql.schema_provider import SchemaProvider
from app.chat_sql.sql_executor import SQLExecutor
from app.chat_sql.sql_validator import SQLValidator
from app.config import get_settings
from app.engine.retrieval_service import RetrievalService
from app.models import (
    Conversation,
    ConversationMessage,
    DataSource,
    Domain,
    DomainTerm,
    TableMeta,
)
from app.strategy import StrategyService

log = structlog.get_logger(__name__)
# MAX_FULL_SCHEMA_CHARS = 18_000

def _build_table_schema_block(table: TableMeta) -> str:
    """Build compact SQL-generation context for one physical table."""

    lines = [
        f"TABLE: {table.schema_name}.{table.table_name}",
    ]

    if table.business_name:
        lines.append(f"Business name: {table.business_name}")

    if table.description:
        lines.append(f"Description: {table.description}")

    lines.append("COLUMNS:")

    active_columns = sorted(
        (
            column
            for column in table.columns
            if column.is_active
        ),
        key=lambda column: column.ordinal_position or 0,
    )

    for column in active_columns:
        flags: list[str] = []
        if column.is_primary_key:
            flags.append("PRIMARY KEY")
        if not column.is_nullable:
            flags.append("NOT NULL")
        suffix = f" [{', '.join(flags)}]" if flags else ""

        profile_dict = column.profile if isinstance(column.profile, dict) else {}
        distinct_cnt = profile_dict.get("distinct_count_sampled")
        sample_vals = profile_dict.get("sample_values") or []
        val_hint = ""
        if (
            sample_vals
            and distinct_cnt is not None
            and distinct_cnt <= 25
            and not column.is_primary_key
            and not column.column_name.lower().endswith("_id")
        ):
            safe_vals = [repr(str(v)[:40]) for v in sample_vals[:10] if v is not None]
            if safe_vals:
                val_hint = f" -- Values: [{', '.join(safe_vals)}]"

        lines.append(f"- {column.column_name} ({column.data_type}){suffix}{val_hint}")

    return "\n".join(lines)

ResolvedIntent = Literal[
    "data",
    "strategy",
    "hybrid",
    "schema_analytics_overview",
]

RequestMode = Literal[
    "auto",
    "data",
    "strategy",
    "hybrid",
    "schema_analytics_overview",
]


class SourceNotFoundError(RuntimeError):
    """Raised when the requested source is unavailable to the current tenant."""


class GenerationCancelled(Exception):
    """Raised when query generation is cancelled cooperatively."""


@dataclass(frozen=True, slots=True)
class IntentDecision:
    intent: ResolvedIntent
    reason: str


class IntentRouter:
    STRATEGY_TERMS = (
        "improve",
        "strategy",
        "strategies",
        "recommend",
        "recommendation",
        "opportunity",
        "opportunities",
        "risk",
        "risks",
        "grow",
        "growth",
        "increase",
        "reduce",
        "optimize",
        "business advice",
        "what should we do",
        "unusual",
        "anomaly",
        "anomalies",
        "suspicious",
        "what might",
        "indicate",
        "investigate",
        "major factors",
        "factors",
        "drivers",
        "replicate",
        "differently",
        "root cause",
        "insights",
    )

    DATA_TERMS = (
        "revenue",
        "sales",
        "profit",
        "margin",
        "cost",
        "orders",
        "customers",
        "products",
        "inventory",
        "returns",
        "conversion",
        "price",
        "performance",
        "trend",
        "monthly",
        "quarterly",
        "yearly",
        "customer",
        "transaction",
        "transactions",
        "payment",
        "fraud",
    )

    SCHEMA_OVERVIEW_PHRASES = (
        "what analytics can we build",
        "what can we analyze",
        "what can i analyze",
        "what insights can we get",
        "what insights are available",
        "what can this data tell us",
        "what can this excel file tell us",
        "analytics overview",
        "data overview",
        "schema overview",
    )

    DATA_REQUEST_PATTERNS = (
        r"\bshow\s+(me\s+)?(all\s+)?\d+\s+",      # "show me all 40..."
        r"\blist\s+(all\s+)?\d+\s+",               # "list all 40..."
        r"\btop\s+\d+\s+",                          # "top 10..."
        r"\branked\s+by\b",                         # "ranked by..."
        r"\bsorted\s+by\b",                         # "sorted by..."
        r"\border\s+by\b",                          # "order by..."
        r"\bwhich\s+\w+\s+(are|is)\s+(the\s+)?(top|best|worst|highest|lowest)\b",  # "which accounts are the top..."
    )

    @classmethod
    def classify(
        cls,
        question: str,
        requested_mode: RequestMode = "auto",
    ) -> IntentDecision:
        if requested_mode != "auto":
            return IntentDecision(
                intent=requested_mode,
                reason="The caller explicitly selected the processing mode.",
            )

        normalized = " ".join(question.lower().split())

        if any(phrase in normalized for phrase in cls.SCHEMA_OVERVIEW_PHRASES):
            return IntentDecision(
                intent="schema_analytics_overview",
                reason=(
                    "The question explicitly asks which analyses the selected "
                    "data source can support."
                ),
            )
        has_strategy = any(
            re.search(rf"\b{re.escape(term)}\b", normalized)
            for term in cls.STRATEGY_TERMS
        )
        has_data = any(
            re.search(rf"\b{re.escape(term)}\b", normalized)
            for term in cls.DATA_TERMS
        )

        if has_strategy and has_data:
            return IntentDecision(
                intent="hybrid",
                reason="The question requests advice based on measurable data.",
            )

        if has_strategy:
            return IntentDecision(
                intent="strategy",
                reason="The question requests general strategic guidance.",
            )

        return IntentDecision(
            intent="data",
            reason="The question requests a factual database result.",
        )

def _schema_text_from_rag_v2(question, conversation_context, user, active_source, db_session, max_schema_chars) -> str:
        settings = get_settings()
        if not settings.rag_pipeline_v2:
            return ""
        try:
            from app.rag.pipeline import RetrievalScope, retrieve
            chunks = retrieve(
                question=question,
                scope=RetrievalScope(
                    tenant_id=str(user.tenant_id),
                    source_id=str(active_source.id),
                    object_types=["schema_parent", "schema_child"],
                ),
                db=db_session,
                conversation_context=conversation_context or "",
            )
            if not chunks:
                return ""
            return "\n\n".join(chunk.text for chunk in chunks)[:max_schema_chars]
        except Exception as exc:
            log.warning("rag_v2_schema_retrieval_failed", error=str(exc))
            return ""

class ChatService:
    """Text-to-SQL & Analytics Chat Service."""

    def __init__(self):
        self.schema_provider = SchemaProvider()
        self.prompt_builder = PromptBuilder()
        self.llm_provider = LLMProvider()
        self.sql_validator = SQLValidator()
        self.sql_executor = SQLExecutor()
        self.answer_synthesizer = AnswerSynthesizer()
        # Redis Query Cache Client (Wrapped in try-except for zero-downtime safety)
        try:
            import redis
            self.redis_client = redis.from_url(
                get_settings().redis_url,
                socket_connect_timeout=2,
                socket_timeout=2,
                decode_responses=True,
            )
        except Exception as exc:
            log.warning("redis_cache_init_failed", error=str(exc))
            self.redis_client = None


    def _persist_exchange(
        self,
        *,
        db_session: Any,
        user: Any,
        conversation_id: uuid.UUID | str | None,
        source_id: uuid.UUID | str | None = None,
        domain_id: uuid.UUID | str | None = None,
        question: str,
        answer: str,
        title: str,
        intent: str,
        sql: str | None = None,
        rows: list[dict[str, Any]] | None = None,
        columns: list[str] | None = None,
        column_types: dict[str, Any] | None = None,
        visualization: str = "text",
        follow_up_questions: list[str] | None = None,
        row_count: int | None = None,
        data_truncated: bool = False,
        execution_time_ms: float = 0.0,
    ) -> str:
        """Persist one complete user/assistant exchange."""

        saved_rows = rows or []
        saved_columns = columns or []
        saved_column_types = column_types or {}
        saved_follow_ups = follow_up_questions or []
        saved_row_count = (
            row_count
            if row_count is not None
            else len(saved_rows)
        )

        parsed_source_id = None
        if source_id:
            try:
                parsed_source_id = uuid.UUID(str(source_id))
            except (TypeError, ValueError):
                parsed_source_id = None

        parsed_domain_id = None
        if domain_id:
            try:
                parsed_domain_id = uuid.UUID(str(domain_id))
            except (TypeError, ValueError):
                parsed_domain_id = None

        def _make_json_safe(obj: Any) -> Any:
            if obj is None or isinstance(obj, (int, float, str, bool)):
                return obj
            if isinstance(obj, Decimal):
                return int(obj) if obj % 1 == 0 else float(obj)
            if isinstance(obj, (datetime, date)):
                return obj.isoformat()
            if isinstance(obj, uuid.UUID):
                return str(obj)
            if isinstance(obj, dict):
                return {str(k): _make_json_safe(v) for k, v in obj.items()}
            if isinstance(obj, (list, tuple, set)):
                return [_make_json_safe(x) for x in obj]
            return str(obj)

        safe_result_data = _make_json_safe({
            "rows": saved_rows,
            "columns": saved_columns,
            "row_count": saved_row_count,
            "column_types": saved_column_types,
            "visualization": visualization,
            "data_truncated": data_truncated,
            "follow_up_questions": saved_follow_ups,
            "title": title,
            "intent": intent,
        })

        try:
            conversation = None

            if conversation_id:
                try:
                    parsed_conversation_id = uuid.UUID(
                        str(conversation_id)
                    )
                except (TypeError, ValueError) as exc:
                    raise ValueError(
                        "Invalid conversation ID."
                    ) from exc

                conversation = (
                    db_session.query(Conversation)
                    .filter(
                        Conversation.id == parsed_conversation_id,
                        Conversation.tenant_id == user.tenant_id,
                        Conversation.user_id == user.id,
                    )
                    .one_or_none()
                )

                if conversation is None:
                    raise ValueError(
                        "Conversation was not found."
                    )

                if parsed_source_id:
                    conversation.source_id = parsed_source_id
                if parsed_domain_id is not None:
                    conversation.domain_id = parsed_domain_id

            else:
                conversation = Conversation(
                    tenant_id=user.tenant_id,
                    user_id=user.id,
                    title=title,
                    source_id=parsed_source_id,
                    domain_id=parsed_domain_id,
                )
                db_session.add(conversation)
                db_session.flush()

            if (
                not conversation.title
                or conversation.title == "New Conversation"
            ):
                conversation.title = title

            now_time = datetime.now(timezone.utc)
            user_time = now_time - timedelta(milliseconds=100)
            asst_time = now_time

            conversation.updated_at = asst_time

            existing_user_msg = (
                db_session.query(ConversationMessage)
                .filter(
                    ConversationMessage.conversation_id == conversation.id,
                    ConversationMessage.role == "user",
                    ConversationMessage.content == question,
                )
                .order_by(ConversationMessage.created_at.desc())
                .first()
            )
            if existing_user_msg is None:
                user_message = ConversationMessage(
                    conversation_id=conversation.id,
                    role="user",
                    content=question,
                    route=intent,
                    intent={"type": intent},
                    status="complete",
                    created_at=user_time,
                )
                db_session.add(user_message)
            else:
                user_message = existing_user_msg

            assistant_message = ConversationMessage(
                conversation_id=conversation.id,
                role="assistant",
                content=answer,
                route=intent,
                intent={"type": intent},
                generated_sql=sql,
                result_data=safe_result_data,
                chart_recommendation=visualization,
                execution_time_ms=int(execution_time_ms),
                status="complete",
                created_at=asst_time,
            )
            # user_message added conditionally above if not existing
            db_session.add(assistant_message)
            db_session.commit()

            return str(conversation.id)

        except Exception as exc:
            log.warning("failed_to_persist_exchange", error=str(exc))
            try:
                db_session.rollback()
            except Exception:
                log.debug("rollback_after_failure_failed")
            return str(conversation_id) if conversation_id else ""


    def process_text_to_sql(
        self,
        question: str,
        source_id: uuid.UUID,
        conversation_id: uuid.UUID | None = None,
        domain_id: uuid.UUID | None = None,
        requested_mode: RequestMode = "auto",
        db_session: Any | None = None,
        user: Any | None = None,
        cancel_event: threading.Event | None = None,
    ) -> dict[str, Any]:
        """Load schema, prompt LLM, execute SQL, synthesize answer,
        persist messages, and return DTO."""
        # 1. Validate request context and resolve the selected source
        if db_session is None or user is None:
            raise ValueError(
                "Database session and authenticated user are required."
            )

        def _check_cancelled() -> None:
            if cancel_event is not None and cancel_event.is_set():
                raise GenerationCancelled("Generation cancelled by user or client disconnect.")

        _check_cancelled()

        source_query = db_session.query(DataSource).filter(
            DataSource.id == source_id,
            DataSource.status == "connected",
        )
        if getattr(user, "role", "") != "ADMIN":
            source_query = source_query.filter(DataSource.tenant_id == user.tenant_id)
        active_source = source_query.one_or_none()

        if active_source is None:
            raise SourceNotFoundError(
                "The selected connected data source was not found."
            )

        decision = IntentRouter.classify(
            question=question,
            requested_mode=requested_mode,
        )

        log.info(
            "chat_intent_resolved",
            intent=decision.intent,
            reason=decision.reason,
            source_id=str(active_source.id),
        )

        conversation_context = ""

        if conversation_id:
            conversation = (
                db_session.query(Conversation)
                .filter(
                    Conversation.id == conversation_id,
                    Conversation.tenant_id == user.tenant_id,
                    Conversation.user_id == user.id,
                )
                .one_or_none()
            )

            if conversation is None:
                raise ValueError("Conversation was not found.")

            previous_messages = (
                db_session.query(ConversationMessage)
                .filter(ConversationMessage.conversation_id == conversation.id)
                .order_by(ConversationMessage.created_at.desc())
                .limit(8)
                .all()
            )

            ordered_messages = list(reversed(previous_messages))
            last_non_empty_idx: int | None = None
            for idx, msg in enumerate(ordered_messages):
                if (
                    msg.role == "assistant"
                    and getattr(msg, "generated_sql", None)
                    and msg.generated_sql != "UNANSWERABLE"
                ):
                    raw_rd = getattr(msg, "result_data", None)
                    rows_check = raw_rd.get("rows") if isinstance(raw_rd, dict) else raw_rd
                    if isinstance(rows_check, list) and rows_check:
                        last_non_empty_idx = idx

            context_parts: list[str] = []
            turn_num = 0
            for idx, message in enumerate(ordered_messages):
                if not message.content:
                    continue
                if message.role == "user":
                    turn_num += 1
                    entry = f"[Turn {turn_num}] user: {message.content}"
                else:
                    label = (
                        "[LATEST NON-EMPTY RESULT] "
                        if idx == last_non_empty_idx
                        else ""
                    )
                    entry = f"{label}assistant: {message.content}"
                    if (
                        getattr(message, "generated_sql", None)
                        and message.generated_sql != "UNANSWERABLE"
                    ):
                        entry += f"\n[Previous SQL]: {message.generated_sql}"
                        raw_result_data = getattr(message, "result_data", None)
                        result_rows = (
                            raw_result_data.get("rows")
                            if isinstance(raw_result_data, dict)
                            else raw_result_data
                        )
                        if isinstance(result_rows, list) and result_rows:
                            sample_rows = result_rows[:10]
                            sample_json = json.dumps(sample_rows, default=str)[:1200]
                            entry += (
                                f"\n[Previous Result Sample (first {len(sample_rows)} rows)]: "
                                f"{sample_json}"
                            )
                context_parts.append(entry)

            conversation_context = "\n\n".join(context_parts)[-6_000:]

        # Multi-Tenant Safe Cache Key (Incorporating tenant_id, source_id, and domain_id)
        normalized_q = " ".join(question.strip().lower().split())
        q_hash = hashlib.sha256(normalized_q.encode("utf-8")).hexdigest()
        cache_domain = str(domain_id) if domain_id else "no_domain"
        cache_key = f"cache:analytics:{user.tenant_id}:{source_id}:{cache_domain}:{q_hash}"

        # 1b. Check Redis Cache for standalone root queries (sub-second response)
        if getattr(self, "redis_client", None) and not conversation_context:
            try:
                cached_str = self.redis_client.get(cache_key)
                if cached_str:
                    cached_data = json.loads(cached_str)
                    log.info("chat_sql_cache_hit", key=cache_key)

                    # Persist the exchange so conversation history and audit logs are fully preserved
                    _check_cancelled()
                    res_conv_id = self._persist_exchange(
                        db_session=db_session,
                        user=user,
                        conversation_id=conversation_id,
                        source_id=source_id,
                        domain_id=domain_id,
                        question=question,
                        answer=cached_data.get("answer", ""),
                        title=cached_data.get("title", "Cached Query Result"),
                        intent=cached_data.get("intent", "data"),
                        sql=cached_data.get("sql"),
                        rows=cached_data.get("rows", []),
                        columns=cached_data.get("columns", []),
                        column_types=cached_data.get("column_types", {}),
                        visualization=cached_data.get("visualization", "table"),
                        follow_up_questions=cached_data.get("follow_up_questions", []),
                        row_count=cached_data.get("row_count", 0),
                        data_truncated=cached_data.get("data_truncated", False),
                        execution_time_ms=5.0,  # Served in ~5ms from RAM
                    )
                    cached_data["conversation_id"] = res_conv_id
                    cached_data["generated_at"] = datetime.now(timezone.utc).isoformat()
                    return cached_data
            except Exception as exc:
                log.warning("redis_cache_read_failed", error=str(exc))

        # 2. Load full schema or retrieve relevant schema sections
        db_name, full_schema_text = (
            self.schema_provider.get_connected_schema(
                db_session=db_session,
                user=user,
                source=active_source,
            )
        )

        if not full_schema_text.strip():
            raise ValueError(
                "No active schema is available for the selected data source."
            )
        settings = get_settings()
        max_schema_chars = settings.chat_sql_max_schema_chars

        source_tables = (
            db_session.query(TableMeta)
            .options(selectinload(TableMeta.columns))
            .filter(
                TableMeta.source_id == active_source.id,
                TableMeta.is_active.is_(True),
            )
            .order_by(
                TableMeta.schema_name,
                TableMeta.table_name,
            )
            .all()
        )

        from app.api.deps import get_user_permitted_table_ids
        permitted_table_ids = (
            get_user_permitted_table_ids(db_session, user, active_source.id)
            if (user and getattr(user, "role", "") != "ADMIN")
            else None
        )
        if permitted_table_ids is not None:
            source_tables = [t for t in source_tables if t.id in permitted_table_ids]

        if not source_tables:
            if permitted_table_ids is not None:
                denied_msg = (
                    "Access Denied: You do not have permission to query any tables "
                    "in this data source. Contact your enterprise administrator."
                )
                _check_cancelled()
                res_conv_id = self._persist_exchange(
                    db_session=db_session,
                    user=user,
                    conversation_id=conversation_id,
                    source_id=source_id,
                    domain_id=domain_id,
                    question=question,
                    answer=denied_msg,
                    title="Access Denied",
                    intent="data",
                )
                return {
                    "answer": denied_msg,
                    "conversation_id": res_conv_id,
                    "sql": None,
                    "data": [],
                    "columns": [],
                    "visualization": "text",
                    "title": "Access Denied",
                    "statistics": {"row_count": 0, "column_count": 0, "execution_time_ms": 0},
                    "recommended_visualization": {"visualization": "text", "title": "Access Denied"},
                    "follow_up_questions": [],
                    "execution_time_ms": 0,
                    "generated_at": datetime.now(timezone.utc).isoformat(),
                    "database": db_name,
                    "column_types": {},
                }

        if not source_tables:
            not_ingested_msg = (
                "I can provide an analytics overview after this file has been connected and its "
                "columns have been ingested. Select the data source and try again."
            )
            res_conv_id = self._persist_exchange(
                db_session=db_session,
                user=user,
                conversation_id=conversation_id,
                source_id=source_id,
                domain_id=domain_id,
                question=question,
                answer=not_ingested_msg,
                title="Data Source Not Ready",
                intent="data",
            )
            return {
                "success": True,
                "answer": not_ingested_msg,
                "summary": not_ingested_msg,
                "conversation_id": res_conv_id,
                "sql": None,
                "data": [],
                "columns": [],
                "visualization": "text",
                "title": "Data Source Not Ready",
                "statistics": {"row_count": 0, "column_count": 0, "execution_time_ms": 0},
                "recommended_visualization": {"visualization": "text", "title": "Data Source Not Ready"},
                "follow_up_questions": [],
                "execution_time_ms": 0,
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "database": db_name,
                "column_types": {},
            }

        if decision.intent == "schema_analytics_overview":
            overview_lines = [
                f"Available analytics for **{db_name}** are based on these tables:",
            ]

            for table in source_tables[:12]:
                active_columns = [
                    column.column_name
                    for column in table.columns
                    if column.is_active
                ]
                column_preview = ", ".join(active_columns[:15])

                if len(active_columns) > 15:
                    column_preview += ", …"

                overview_lines.append(
                    f"- **{table.schema_name}.{table.table_name}**: "
                    f"{column_preview}"
                )

            if len(source_tables) > 12:
                overview_lines.append(
                    f"- …and {len(source_tables) - 12} additional table(s)."
                )

            overview_answer = "\n".join(overview_lines)

            res_conv_id = self._persist_exchange(
                db_session=db_session,
                user=user,
                conversation_id=conversation_id,
                source_id=source_id,
                domain_id=domain_id,
                question=question,
                answer=overview_answer,
                title="Available Analytics Overview",
                intent="schema_analytics_overview",
                sql=None,
                rows=[],
                columns=[],
                column_types={},
                visualization="text",
                follow_up_questions=[],
                row_count=0,
                data_truncated=False,
                execution_time_ms=0.0,
            )

            return {
                "success": True,
                "intent": "schema_analytics_overview",
                "conversation_id": res_conv_id,
                "question": question,
                "answer": overview_answer,
                "answer_markdown": overview_answer,
                "summary": overview_answer,
                "sql": None,
                "data": [],
                "rows": [],
                "result_data": [],
                "columns": [],
                "column_types": {},
                "row_count": 0,
                "column_count": 0,
                "data_truncated": False,
                "visualization": "text",
                "title": "Available Analytics Overview",
                "recommended_visualization": {
                    "visualization": "text",
                    "title": "Available Analytics Overview",
                },
                "follow_up_questions": [],
                "execution_time_ms": 0.0,
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "database": db_name,
            }

        # Build the validation catalog for every execution path.
        catalog: dict[str, set[str]] = {}

        for table in source_tables:
            columns = {
                column.column_name
                for column in table.columns
                if column.is_active
            }

            catalog[
                f"{table.schema_name}.{table.table_name}"
            ] = columns

            catalog[table.table_name] = columns

        if permitted_table_ids is not None:
            schema_text = "\n\n".join([_build_table_schema_block(t) for t in source_tables])
        elif len(full_schema_text) <= max_schema_chars:
            schema_text = full_schema_text
        else:
            schema_text = _schema_text_from_rag_v2(
                question,
                conversation_context,
                user,
                active_source,
                db_session,
                max_schema_chars,
            )
            if not schema_text:
                retrieval_query = question

                if conversation_context:
                    retrieval_query = (
                        f"CURRENT QUESTION:\n{question}\n\n"
                        f"RECENT CONVERSATION:\n"
                        f"{conversation_context[-2_000:]}"
                    )

                retrieval = RetrievalService.retrieve(
                    query_text=retrieval_query,
                    tenant_id=user.tenant_id,
                    db=db_session,
                    source_id=active_source.id,
                    object_types=[
                        "table",
                        "schema_chunk",
                        "relationship",
                        "approved_example",
                        "metric",
                    ],
                    top_k=settings.chat_sql_rag_top_k,
                    distance_threshold=settings.chat_sql_rag_distance_threshold,
                )

                table_chunks: list[str] = []

                # Keep complete schema chunks produced during schema ingestion.
                # Use a case-insensitive comparison for TABLE:/Table:.
                for result in retrieval.raw_results:
                    object_type = str(
                        result.metadata.get("object_type", "")
                    ).strip().lower()
                    result_text = (result.text or "").strip()

                    if not result_text:
                        continue

                    # Accept actual table objects and schema blocks containing TABLE:.
                    if (
                        object_type in {
                            "table",
                            "schema_chunk",
                            "relationship",
                        }
                        or "TABLE:" in result_text.upper()
                    ):
                        table_chunks.append(result_text)

                # Hydrated table results contain authoritative physical columns.
                for table, _distance in retrieval.tables:
                    table_chunks.append(
                        _build_table_schema_block(table)
                    )

                # Remove duplicate chunks without changing their order.
                table_chunks = list(dict.fromkeys(table_chunks))

                if table_chunks:
                    selected_chunks: list[str] = []
                    selected_length = 0

                    for chunk in table_chunks:
                        additional_length = len(chunk) + 2

                        if (
                            selected_chunks
                            and selected_length + additional_length
                            > max_schema_chars
                        ):
                            continue

                        selected_chunks.append(chunk)
                        selected_length += additional_length

                    schema_text = "\n\n".join(selected_chunks)

                else:
                    log.warning(
                        "schema_retrieval_empty_using_compact_fallback",
                        source_id=str(active_source.id),
                        used_rag=retrieval.used_rag,
                        threshold=retrieval.threshold,
                        question=question[:200],
                    )

                    fallback_blocks: list[str] = []
                    fallback_length = 0

                    for table in source_tables:
                        block = _build_table_schema_block(table)
                        additional_length = len(block) + 2

                        if (
                            fallback_blocks
                            and fallback_length + additional_length > max_schema_chars
                        ):
                            break

                        fallback_blocks.append(block)
                        fallback_length += additional_length

                    if not fallback_blocks:
                        raise ValueError(
                            "No active table metadata is available for schema fallback."
                        )

                    schema_text = "\n\n".join(fallback_blocks)

        # 3. Assemble Unified Context Layer (Data, Business, Governance)
        context_layer_str = ""
        try:
            from app.context_layer.engine import ContextLayerEngine

            # Extract names of tables retrieved for this query
            relevant_tbl_names = [t.table_name for t in (source_tables or [])]

            ctx_package = ContextLayerEngine.assemble_context(
                db=db_session,
                tenant_id=user.tenant_id,
                source_id=active_source.id,
                question=question,
                user_role=getattr(user, "role", "analyst"),
                relevant_tables=relevant_tbl_names,
            )
            context_layer_str = ctx_package["formatted_text"]

        except Exception as ctx_err:
            # SAFEGUARD: Graceful degradation if Context Layer encounters an unexpected error
            log.warning("context_layer_assembly_warning", error=str(ctx_err))
            try:
                db_session.rollback()
            except Exception:
                log.debug("rollback_after_context_layer_failure_failed")
            context_layer_str = "None"


        domain_rag_sections: list[str] = []
        if domain_id:
            try:
                parsed_did = uuid.UUID(str(domain_id))
                domain_obj = (
                    db_session.query(Domain)
                    .filter(Domain.id == parsed_did, Domain.tenant_id == user.tenant_id)
                    .first()
                )
                if domain_obj:
                    d_terms = (
                        db_session.query(DomainTerm)
                        .filter(DomainTerm.domain_id == domain_obj.id)
                        .limit(25)
                        .all()
                    )
                    if d_terms:
                        term_lines = [f"- {t.term}: {t.definition}" for t in d_terms]
                        domain_rag_sections.append(
                            f"DOMAIN GLOSSARY ({domain_obj.name}):\n" + "\n".join(term_lines)
                        )

                    doc_snippets: list[str] = []
                    if settings.rag_pipeline_v2:
                        from app.rag.pipeline import RetrievalScope, retrieve
                        v2_chunks = retrieve(
                            question=question,
                            scope=RetrievalScope(
                                tenant_id=str(user.tenant_id),
                                source_id=str(domain_obj.source_id) if domain_obj.source_id else None,
                                domain_id=str(domain_obj.id),
                                object_types=["domain_child"],
                            ),
                            db=db_session,
                            conversation_context=conversation_context or "",
                        )
                        for ch in v2_chunks[:6]:
                            doc_snippets.append(
                                f"[Doc: {ch.file_name or 'DomainFile'} | "
                                f"{ch.section_path or 'Section'}]\n{ch.text.strip()}"
                            )
                    else:
                        from app.embeddings.chroma_store import ChromaStore
                        from app.embeddings.registry import get_embedding_provider
                        q_vec = get_embedding_provider().embed([question])[0]
                        hits = ChromaStore().query(
                            tenant_id=user.tenant_id,
                            query_embedding=q_vec,
                            n_results=8,
                            source_id=domain_obj.source_id,
                            object_types=["domain_document", "domain_knowledge", "domain_term"],
                        )
                        for h in hits:
                            hit_did = str(h.metadata.get("domain_id", "")).strip()
                            if not hit_did or hit_did == str(domain_obj.id):
                                txt = (h.text or "").strip()
                                if txt:
                                    fname = h.metadata.get("file_name", "DomainFile")
                                    doc_snippets.append(f"[Doc: {fname}]\n{txt}")

                    if doc_snippets:
                        domain_rag_sections.append(
                            "VERIFIED UPLOADED DOMAIN DOCUMENTS:\n" + "\n\n".join(doc_snippets[:6])
                        )
            except Exception as dom_err:
                log.warning("domain_context_retrieval_failed", domain_id=str(domain_id), error=str(dom_err))

        if domain_rag_sections:
            base_ctx = "" if context_layer_str in ("", "None") else context_layer_str + "\n\n"
            context_layer_str = base_ctx + "\n\n".join(domain_rag_sections)

        domain_context_str = context_layer_str
        schema_inventory = "\n".join(
            f"- {table.schema_name}.{table.table_name}: "
            + ", ".join(
                column.column_name
                for column in table.columns
                if column.is_active
            )
            for table in source_tables
        )

        if decision.intent == "strategy":
            if not get_settings().enable_strategy_intent:
                disabled_answer = self.answer_synthesizer.synthesize_strategy(
                    question=question,
                    schema_inventory=schema_inventory,
                    domain_context=domain_context_str,
                    conversation_context=conversation_context,
                )
                return {
                    "success": True,
                    "intent": decision.intent,
                    "conversation_id": None,
                    "question": question,
                    "summary": disabled_answer,
                    "answer": disabled_answer,
                    "answer_markdown": disabled_answer,
                    "sql": None,
                    "rows": [],
                    "columns": [],
                    "row_count": 0,
                    "visualization": "text",
                    "follow_up_questions": [],
                    "database": db_name,
                    "generated_at": datetime.now(timezone.utc).isoformat(),
                }

            strategy_response = None
            try:
                _check_cancelled()
                strategy_response = StrategyService.generate_insights(
                    source_id=source_id,
                    question=question,
                    user=user,
                    db=db_session,
                )
            except Exception as strat_err:
                log.warning("strategy_service_failed", error=str(strat_err))

            if strategy_response and strategy_response.data_summary:
                answer_parts = [strategy_response.summary]
                answer_parts.extend(f"- {insight}" for insight in strategy_response.insights)

                if strategy_response.charts:
                    answer_parts.append("Recommended charts:")
                    answer_parts.extend(
                        f"- {chart.get('type', 'chart')}: {chart.get('title', '')}"
                        for chart in strategy_response.charts
                    )

                answer = "\n\n".join(part for part in answer_parts if part)
                title = "Strategy Insights"
                vis_type = "text"
                charts = strategy_response.charts
            else:
                _check_cancelled()
                answer = self.answer_synthesizer.synthesize_strategy(
                    question=question,
                    schema_inventory=schema_inventory,
                    domain_context=domain_context_str,
                    conversation_context=conversation_context,
                )
                title = "Business Strategy & Roadmap"
                vis_type = "text"
                charts = []

            follow_ups = ChatRecommender.recommend(
                intent="strategy",
                question=question,
                columns=[],
                schema_inventory=schema_inventory,
            )

            generated_at = datetime.now(timezone.utc).isoformat()
            _check_cancelled()
            res_conv_id = self._persist_exchange(
                db_session=db_session,
                user=user,
                conversation_id=conversation_id,
                source_id=source_id,
                domain_id=domain_id,
                question=question,
                answer=answer,
                title=title,
                intent="strategy",
                sql=None,
                rows=[],
                columns=[],
                column_types={},
                visualization=vis_type,
                follow_up_questions=follow_ups,
                row_count=0,
                data_truncated=False,
                execution_time_ms=0.0,
            )

            return {
                "success": True,
                "intent": "strategy",
                "conversation_id": res_conv_id,
                "question": question,
                "answer": answer,
                "answer_markdown": answer,
                "summary": answer,
                "sql": None,
                "data": [],
                "rows": [],
                "result_data": [],
                "columns": [],
                "column_types": {},
                "row_count": 0,
                "column_count": 0,
                "data_truncated": False,
                "visualization": vis_type,
                "title": title,
                "charts": charts,
                "recommended_visualization": {
                    "visualization": vis_type,
                    "title": title,
                },
                "follow_up_questions": follow_ups,
                "execution_time_ms": 0.0,
                "generated_at": generated_at,
                "database": db_name,
            }


        # 4. Route broad overview, strategy, and schema-gap questions
        # directly to grounded text analysis instead of Text-to-SQL.
        q_lower = " ".join(question.lower().split())

        direct_analysis_phrases = (
            "what kind of analytics",
            "what analytics",
            "what can we build",
            "what can be analyzed",
            "what can we analyze",
            "what data do we have",
            "what tables",
            "explain database",
            "explain the database",
            "overview of database",
            "overview of the database",
            "database overview",
            "schema overview",
            "give me a detailed database overview",
            "give me a detailed schema overview",
            "provide a detailed business analysis",
            "provide a detailed strategic analysis",
            "create a detailed business report",
            "create a detailed action plan",
        )

        data_indicators = (
            "chart", "graph", "plot", "by", "top", "per", "trend",
            "sales", "revenue", "count", "sum", "average", "orders", "breakdown"
        )
        has_data_indicator = any(
            re.search(rf"\b{re.escape(term)}\b", q_lower)
            for term in data_indicators
        )

        # Only route to text-only analysis if there are NO specific data or charting requests
        is_direct_analysis = any(
            phrase in q_lower
            for phrase in direct_analysis_phrases
        ) and not has_data_indicator

        if is_direct_analysis:
            # Include all connected tables in a compact format.
            # Broad questions should not rely on only the top Chroma matches.
            schema_inventory = "\n".join(
                (
                    f"- {table.schema_name}.{table.table_name}: "
                    + ", ".join(
                        column.column_name
                        for column in table.columns
                        if column.is_active
                    )
                )
                for table in source_tables
            )

            analysis_prompt = f"""You are an evidence-grounded data analyst.

Analyze the connected schema and answer the user's question directly using ONLY the provided tables and columns.
REQUIRED FORMAT:
Executive Summary:
[1-2 sentences summarizing which analytics this source supports based on available tables and columns]
Analytics We Can Build:
- [Bullet points of specific analytics, rankings, aggregations, or trends strictly supported by available columns]

Data Limitations:
[State that revenue/growth/sales analyses are unsupported unless those fields physically exist in the schema]
RULES:
1. Ground every point strictly in the SCHEMA INVENTORY. Do NOT invent tables or columns.
2. Do NOT provide speculative business advice, sales consulting, or unrequested action plans.

DATABASE:
{db_name}

SCHEMA INVENTORY:
{schema_inventory}

USER QUESTION:
{question}
""".strip()


            _check_cancelled()
            direct_answer = self.llm_provider.generate_text(
                prompt=analysis_prompt,
                max_tokens=512,
                timeout=300,
            )

            direct_follow_ups = ChatRecommender.recommend(
                intent=decision.intent,
                question=question,
                columns=[],
                schema_inventory=schema_inventory,
            )

            _check_cancelled()
            res_conv_id = self._persist_exchange(
                db_session=db_session,
                user=user,
                conversation_id=conversation_id,
                source_id=source_id,
                domain_id=domain_id,
                question=question,
                answer=direct_answer,
                title="Business and Data Analysis",
                intent=decision.intent,
                sql=None,
                rows=[],
                columns=[],
                column_types={},
                visualization="text",
                follow_up_questions=direct_follow_ups,
                row_count=0,
                data_truncated=False,
                execution_time_ms=0.0,
            )

            generated_at = datetime.now(timezone.utc).isoformat()

            return {
                "success": True,
                "intent": decision.intent,
                "conversation_id": res_conv_id,
                "question": question,
                "summary": direct_answer,
                "answer": direct_answer,
                "answer_markdown": direct_answer,
                "sql": None,
                "result_data": [],
                "rows": [],
                "columns": [],
                "row_count": 0,
                "column_count": 0,
                "visualization": "text",
                "title": "Business and Data Analysis",
                "profile": None,
                "statistics": {
                    "row_count": 0,
                    "column_count": 0,
                    "execution_time_ms": 0,
                },
                "recommended_visualization": {
                    "visualization": "text",
                    "title": "Business and Data Analysis",
                },
                "follow_up_questions": direct_follow_ups,
                "execution_time_ms": 0,
                "generated_at": generated_at,
                "database": db_name,
                "column_types": {},
            }

        source_dialect = (active_source.type or "postgres").lower()

        # Check if question is a multi-domain pattern question
        pattern_triggers = [
            "unusual pattern",
            "patterns",
            "outliers across",
            "cross-domain",
            "anomalies across",
            "overview across",
        ]
        is_pattern_question = any(term in question.lower() for term in pattern_triggers) or decision.intent == "hybrid"

        if is_pattern_question:
            _check_cancelled()
            multi_plan = self.llm_provider.plan_multi_queries(
                question=question,
                schema_text=schema_text,
                dialect=source_dialect,
            )
            if multi_plan:
                multi_results = {}
                for item in multi_plan:
                    sub_title = item.get("title", "Analysis")
                    sub_sql = item.get("sql", "")
                    sub_val = self.sql_validator.validate_sql(sub_sql, catalog=catalog, dialect=source_dialect)
                    if sub_val != "UNANSWERABLE":
                        _check_cancelled()
                        r_data, _, _, _, r_err, _ = self.sql_executor.execute_query(sub_val, source=active_source)
                        if not r_err and r_data:
                            multi_results[sub_title] = r_data

                if multi_results:
                    _check_cancelled()
                    multi_answer = self.answer_synthesizer.synthesize_multi_query_answer(
                        question=question,
                        multi_results=multi_results,
                        domain_context=domain_context_str,
                    )
                    rec_follow_ups = ChatRecommender.recommend(
                        intent="hybrid",
                        question=question,
                        columns=[],
                        schema_inventory=schema_inventory,
                    )
                    generated_at = datetime.now(timezone.utc).isoformat()
                    first_table_rows = list(multi_results.values())[0] if multi_results else []
                    first_table_cols = list(first_table_rows[0].keys()) if first_table_rows else []
                    from app.engine.chart_recommender import ChartRecommender
                    dynamic_title = ChartRecommender.infer_title(
                        rows=first_table_rows,
                        columns=first_table_cols,
                        question=question,
                    )

                    _check_cancelled()
                    res_conv_id = self._persist_exchange(
                        db_session=db_session,
                        user=user,
                        conversation_id=conversation_id,
                        source_id=source_id,
                        domain_id=domain_id,
                        question=question,
                        answer=multi_answer,
                        title=dynamic_title,
                        intent="hybrid",
                        sql=";\n\n".join([item["sql"] for item in multi_plan if "sql" in item]),
                        rows=first_table_rows,
                        columns=first_table_cols,
                        column_types={},
                        visualization="table",
                        follow_up_questions=rec_follow_ups,
                        row_count=sum(len(v) for v in multi_results.values()),
                        data_truncated=False,
                        execution_time_ms=0.0,
                    )
                    return {
                        "success": True,
                        "intent": "hybrid",
                        "conversation_id": str(res_conv_id),
                        "question": question,
                        "summary": multi_answer,
                        "answer": multi_answer,
                        "answer_markdown": multi_answer,
                        "data": first_table_rows,
                        "result_data": first_table_rows,
                        "rows": first_table_rows,
                        "columns": first_table_cols,
                        "column_types": {},
                        "row_count": sum(len(v) for v in multi_results.values()),
                        "column_count": len(first_table_cols),
                        "visualization": "table",
                        "title": dynamic_title,
                        "recommended_visualization": {
                            "visualization": "table",
                            "title": dynamic_title,
                        },
                        "follow_up_questions": rec_follow_ups,
                        "sql": ";\n\n".join([item["sql"] for item in multi_plan if "sql" in item]),
                        "execution_time_ms": 0.0,
                        "generated_at": generated_at,
                        "database": db_name,
                    }
        # Extract top matching approved golden queries (if any were retrieved)
        approved_examples = [
            ex[0] for ex in getattr(retrieval, "approved_examples", [])[:3]
        ] if 'retrieval' in locals() else []

        # 4b. Build a SQL prompt only when the question requires SQL.
        prompt = self.prompt_builder.build_prompt(
            question=question,
            schema_text=schema_text,
            database_name=db_name,
            domain_context=context_layer_str,
            conversation_context=conversation_context,
            dialect=source_dialect,
            approved_examples=approved_examples,
        )
        # 4b. Generate the initial SQL draft
        try:
            _check_cancelled()
            raw_sql = self.llm_provider.generate_sql(
                prompt=prompt,
                question=question,
                dialect=source_dialect,
            )

        except (LLMTimeoutError, LLMUnavailableError, LLMProviderError):
            raise

        except Exception as exc:
            raise LLMProviderError(
                f"SQL generation failed through the configured LLM provider: {exc}"
            ) from exc

        # 5. Deterministically validate the generated SQL.
        validation = self.sql_validator.validate_sql_detailed(
            raw_sql,
            catalog=catalog,
            dialect=source_dialect,
        )

        if validation.code == "unauthorized_table":
            from app.audit import audit
            audit(
                db_session,
                tenant_id=user.tenant_id,
                entity_type="sql_query",
                entity_id=None,
                action="UNAUTHORIZED_TABLE_ACCESS_BLOCKED",
                actor=user.email,
                after={"question": question, "raw_sql": raw_sql, "error": validation.message},
            )
            db_session.commit()

            denied_msg = f"{validation.message}"
            _check_cancelled()
            res_conv_id = self._persist_exchange(
                db_session=db_session,
                user=user,
                conversation_id=conversation_id,
                source_id=source_id,
                domain_id=domain_id,
                question=question,
                answer=denied_msg,
                title="Access Denied",
                intent="data",
            )
            return {
                "answer": denied_msg,
                "conversation_id": res_conv_id,
                "sql": None,
                "data": [],
                "columns": [],
                "visualization": "text",
                "title": "Access Denied",
                "statistics": {"row_count": 0, "column_count": 0, "execution_time_ms": 0},
                "recommended_visualization": {"visualization": "text", "title": "Access Denied"},
                "follow_up_questions": [],
                "execution_time_ms": 0,
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "database": db_name,
                "column_types": {},
            }

        draft_sql = validation.sql if validation.valid else "UNANSWERABLE"


        # Attempt correction when Ollama returned SQL but static validation
        # rejected it. Do not correct an intentional UNANSWERABLE response.
        if (
            draft_sql == "UNANSWERABLE"
            and raw_sql.strip().upper() != "UNANSWERABLE"
        ):
            _check_cancelled()
            corrected_raw_sql = self.llm_provider.refine_sql(
                question=question,
                failed_sql=raw_sql,
                error_message=(
                    f"Validation error [{validation.code}]: "
                    f"{validation.message}"
                ),
                schema_text=schema_text,
                conversation_context=conversation_context,
                dialect=source_dialect,
            )

            draft_sql = self.sql_validator.validate_sql(
                corrected_raw_sql,
                catalog=catalog,
                dialect=source_dialect,
            )

        validated_sql = draft_sql

        # Optional semantic review. Keep the validated draft if the reviewer
        # returns invalid SQL instead of discarding a usable query.
        if validated_sql != "UNANSWERABLE":
            _check_cancelled()
            reviewed_sql = self.llm_provider.review_sql(
                question=question,
                candidate_sql=validated_sql,
                schema_text=schema_text,
                domain_context=context_layer_str,
                conversation_context=conversation_context,
                dialect=source_dialect,
            )

            reviewed_validated_sql = self.sql_validator.validate_sql(
                reviewed_sql,
                catalog=catalog,
                dialect=source_dialect,
            )

            if reviewed_validated_sql != "UNANSWERABLE":
                validated_sql = reviewed_validated_sql
            else:
                log.warning(
                    "sql_review_rejected_using_validated_draft"
                )

        # Preflight the reviewed SQL and allow one correction attempt.
        if validated_sql != "UNANSWERABLE":
            attempted_sql: list[str] = []
            candidate_sql = validated_sql
            last_error: str | None = None

            for attempt_number in range(2):
                attempted_sql.append(candidate_sql)

                preflight_error = self.sql_executor.preflight_query(
                    candidate_sql,
                    source=active_source,
                )

                if preflight_error is None:
                    break

                last_error = preflight_error

                if attempt_number == 1:
                    candidate_sql = "UNANSWERABLE"
                    break

                corrected_sql = self.llm_provider.refine_sql(
                    question=question,
                    failed_sql=candidate_sql,
                    error_message=(
                        f"{preflight_error}\n\n"
                        "Previously rejected queries:\n"
                        + "\n---\n".join(attempted_sql)
                    ),
                    schema_text=schema_text,
                    conversation_context=conversation_context,
                    dialect=source_dialect,
                )

                candidate_sql = self.sql_validator.validate_sql(
                    corrected_sql,
                    catalog=catalog,
                    dialect=source_dialect,
                )

                if candidate_sql == "UNANSWERABLE":
                    break

            validated_sql = candidate_sql

            if validated_sql == "UNANSWERABLE":
                log.warning(
                    "sql_preflight_failed_after_correction",
                    error=last_error,
                    attempted_sql_count=len(attempted_sql),
                )

        # Handle genuinely UNANSWERABLE queries
        if validated_sql == "UNANSWERABLE":
            if "VERIFIED UPLOADED DOMAIN DOCUMENTS:" in (domain_context_str or ""):
                doc_prompt = (
                    "You are an evidence-grounded business analyst.\n"
                    "The structured database schema could not directly answer this via SQL alone, "
                    "so answer using ONLY the verified domain documents below.\n"
                    "Cite exact document names/sections and never invent facts.\n\n"
                    f"DOMAIN CONTEXT:\n{domain_context_str[:12000]}\n\n"
                    f"USER QUESTION:\n{question}\n"
                )
                try:
                    doc_answer = self.llm_provider.generate_text(prompt=doc_prompt, max_tokens=768)
                    if doc_answer and doc_answer.strip():
                        _check_cancelled()
                        doc_follow_ups = ChatRecommender.recommend(
                            intent="hybrid",
                            question=question,
                            columns=[],
                            schema_inventory=schema_inventory,
                        )
                        res_conv_id = self._persist_exchange(
                            db_session=db_session,
                            user=user,
                            conversation_id=conversation_id,
                            source_id=source_id,
                            domain_id=domain_id,
                            question=question,
                            answer=doc_answer.strip(),
                            title="Domain Document Insights",
                            intent="hybrid",
                            sql=None,
                            rows=[],
                            columns=[],
                            column_types={},
                            visualization="text",
                            follow_up_questions=doc_follow_ups,
                            row_count=0,
                            data_truncated=False,
                            execution_time_ms=0.0,
                        )
                        return {
                            "success": True,
                            "intent": "hybrid",
                            "conversation_id": res_conv_id,
                            "question": question,
                            "summary": doc_answer.strip(),
                            "answer": doc_answer.strip(),
                            "answer_markdown": doc_answer.strip(),
                            "sql": None,
                            "rows": [],
                            "result_data": [],
                            "columns": [],
                            "row_count": 0,
                            "column_count": 0,
                            "data_truncated": False,
                            "visualization": "text",
                            "title": "Domain Document Insights",
                            "statistics": {"row_count": 0, "column_count": 0, "execution_time_ms": 0},
                            "recommended_visualization": {"visualization": "text", "title": "Domain Document Insights"},
                            "follow_up_questions": doc_follow_ups,
                            "execution_time_ms": 0,
                            "generated_at": datetime.now(timezone.utc).isoformat(),
                            "database": db_name,
                            "column_types": {},
                        }
                except Exception as doc_synth_err:
                    log.warning("domain_doc_fallback_synthesis_failed", error=str(doc_synth_err))

            log.info("sql_genuinely_unanswerable", question=question, database=db_name)

            fallback_answer = (
                f"This question cannot be answered using the tables and columns available in **{db_name}**.\n\n"
                f"The database does not contain fields or operational indicators related to this request.\n\n"
                "**To query this data:**\n"
                "- Ensure your question refers to concepts present in your database tables.\n"
                "- Or define a custom metric/synonym in your **Business Glossary** "
                "to connect this term to specific database columns."
            )
            title = "Query Cannot Be Answered"
            intent_type = "data"

            rec_follow_ups = ChatRecommender.recommend(
                intent=intent_type,
                question=question,
                columns=[],
                schema_inventory=schema_inventory,
            )

            generated_at = datetime.now(timezone.utc).isoformat()
            _check_cancelled()
            res_conv_id = self._persist_exchange(
                db_session=db_session,
                user=user,
                conversation_id=conversation_id,
                source_id=source_id,
                domain_id=domain_id,
                question=question,
                answer=fallback_answer,
                title=title,
                intent=intent_type,
                sql=None,
                rows=[],
                columns=[],
                column_types={},
                visualization="text",
                follow_up_questions=rec_follow_ups,
                row_count=0,
                data_truncated=False,
                execution_time_ms=0.0,
            )

            return {
                "success": True,
                "intent": intent_type,
                "conversation_id": res_conv_id,
                "question": question,
                "summary": fallback_answer,
                "answer": fallback_answer,
                "answer_markdown": fallback_answer,
                "sql": None,
                "rows": [],
                "result_data": [],
                "columns": [],
                "column_types": {},
                "row_count": 0,
                "column_count": 0,
                "data_truncated": False,
                "visualization": "text",
                "title": title,
                "recommended_visualization": {"visualization": "text", "title": title},
                "follow_up_questions": rec_follow_ups,
                "execution_time_ms": 0.0,
                "generated_at": generated_at,
                "database": db_name,
            }


        # 6. Execute reviewed and validated SQL
        _check_cancelled()
        (
            result_data,
            row_count,
            execution_time_ms,
            columns,
            execution_error,
            result_truncated,
        ) = self.sql_executor.execute_query(
            validated_sql,
            source=active_source,
        )

        # 6b. One error-driven Ollama correction attempt
        if execution_error:
            log.warning(
                "sql_execution_failed_triggering_refinement",
                failed_sql=validated_sql,
                error=execution_error,
            )

            _check_cancelled()
            refined_raw_sql = self.llm_provider.refine_sql(
                question=question,
                failed_sql=validated_sql,
                error_message=execution_error,
                schema_text=schema_text,
                conversation_context=conversation_context,
                dialect=source_dialect,
            )
            refined_sql = self.sql_validator.validate_sql(
                refined_raw_sql,
                catalog=catalog,
                dialect=source_dialect,
            )
            if refined_sql == "UNANSWERABLE":
                raise RuntimeError(
                    "The SQL could not be corrected from the available schema. "
                    f"Original database error: {execution_error}"
                )

            _check_cancelled()
            (
                retry_data,
                retry_row_count,
                retry_time_ms,
                retry_columns,
                retry_error,
                retry_truncated,
            ) = self.sql_executor.execute_query(
                refined_sql,
                source=active_source,
            )

            execution_time_ms += retry_time_ms

            if retry_error:
                raise RuntimeError(
                    "SQL execution failed after one correction attempt. "
                    f"Database error: {retry_error}"
                )
            validated_sql = refined_sql
            result_data = retry_data
            row_count = retry_row_count
            columns = retry_columns
            result_truncated = retry_truncated

            log.info(
                "refined_sql_execution_succeeded",
                refined_sql=validated_sql,
                row_count=row_count,
            )

        # 7. Synthesize an answer from verified query results
        _check_cancelled()
        answer = self.answer_synthesizer.synthesize_answer(
            question=question,
            result_data=result_data,
            sql=validated_sql,
            domain_context=domain_context_str,
            result_truncated=result_truncated,
            force_strategy_format=False,
            conversation_context=conversation_context,
        )

        # 8. Recommend Visualization Type (KPI Card, Detail Card, Bar/Line/Pie Chart, Table)
        from app.engine.chart_recommender import ChartRecommender
        vis_payload = ChartRecommender.recommend_visualization(
            rows=result_data,
            columns=columns,
            question=question,
            sql=validated_sql
        )
        vis_type = vis_payload.get("visualization", "table")
        title = vis_payload.get("title", question[:40] if question else "Query Results")

        follow_ups = ChatRecommender.recommend(
            intent=decision.intent,
            question=question,
            columns=columns,
            schema_inventory=schema_inventory,
            sql=validated_sql,
            domain_context=domain_context_str,
        )

        generated_at = datetime.now(timezone.utc).strftime("%d %b %Y, %I:%M %p")

        log.info(
            "chat_sql_processed",
            database=db_name,
            question=question[:50],
            row_count=row_count,
            column_count=len(columns),
            vis_type=vis_type,
            title=title,
            execution_time_ms=execution_time_ms
        )

        # 9. Persist the successful user/assistant exchange.
        column_types = (
            vis_payload.get("profile", {}).get(
                "column_types",
                {},
            )
        )

        _check_cancelled()
        res_conv_id = self._persist_exchange(
            db_session=db_session,
            user=user,
            conversation_id=conversation_id,
            source_id=source_id,
            domain_id=domain_id,
            question=question,
            answer=answer,
            title=title,
            intent=decision.intent,
            sql=validated_sql,
            rows=result_data,
            columns=columns,
            column_types=column_types,
            visualization=vis_type,
            follow_up_questions=follow_ups,
            row_count=row_count,
            data_truncated=result_truncated,
            execution_time_ms=execution_time_ms,
        )

        result_payload = {
            "success": True,
            "intent": decision.intent,
            "conversation_id": res_conv_id,
            "question": question,
            "summary": answer,
            "answer": answer,
            "answer_markdown": answer,
            "sql": validated_sql,
            "result_data": result_data,
            "rows": result_data,
            "columns": columns,
            "row_count": row_count,
            "column_count": len(columns),
            "data_truncated": result_truncated,
            "visualization": vis_type,
            "title": title,
            "profile": vis_payload.get("profile"),
            "statistics": {
                "row_count": row_count,
                "column_count": len(columns),
                "execution_time_ms": execution_time_ms,
            },
            "recommended_visualization": vis_payload,
            "follow_up_questions": follow_ups,
            "execution_time_ms": execution_time_ms,
            "generated_at": generated_at,
            "database": db_name,
            "column_types": column_types,
        }

        # Cache verified result in Redis with 1-hour TTL (3600 seconds)
        if getattr(self, "redis_client", None) and not conversation_context:
            try:
                if validated_sql and validated_sql != "UNANSWERABLE" and row_count > 0:
                    self.redis_client.setex(
                        cache_key,
                        3600,
                        json.dumps(result_payload, default=str),
                    )
                    log.info("chat_sql_cached_in_redis", key=cache_key)
            except Exception as exc:
                log.warning("redis_cache_write_failed", error=str(exc))

        return result_payload

