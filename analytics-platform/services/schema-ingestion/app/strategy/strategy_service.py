"""Strategy Service — Generates strategic insights from data."""

import re
import uuid
from typing import Any

import structlog
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.models import User

log = structlog.get_logger(__name__)


class StrategyResponse(BaseModel):
    """Response from strategy analysis."""
    insights: list[str]
    summary: str
    charts: list[dict]
    data_summary: dict


class StrategyService:
    """Generates strategic insights from database data."""

    SUMMARY_QUERIES = {
        "revenue": "SELECT SUM(revenue) as total_revenue FROM orders",
        "customer_count": "SELECT COUNT(DISTINCT customer_id) FROM orders",
        "top_customers": (
            "SELECT customer_id, SUM(revenue) as rev FROM orders "
            "GROUP BY customer_id ORDER BY rev DESC LIMIT 5"
        ),
        "product_performance": (
            "SELECT product_id, SUM(revenue) as rev FROM orders "
            "GROUP BY product_id ORDER BY rev DESC LIMIT 5"
        ),
        "monthly_trend": (
            "SELECT DATE_TRUNC('month', order_date) as month, SUM(revenue) as rev "
            "FROM orders GROUP BY month ORDER BY month"
        ),
    }

    @staticmethod
    def _load_schema_profile(db: Session, source_id: uuid.UUID) -> dict:
        """
        Load schema profile from metadata DB.

        Returns:
            {
                "tables": [TableMeta objects],
                "columns": [ColumnMeta objects],
                "relationships": [Relationship objects],
                "metrics": [ColumnMeta objects],  # numeric/measures
                "dimensions": [ColumnMeta objects],  # categorical
                "time_columns": [ColumnMeta objects],  # date/timestamp
            }
        """
        from app.models import ColumnMeta, Relationship, TableMeta

        # Query tables for this source
        tables = db.query(TableMeta).filter(
            TableMeta.source_id == source_id,
            TableMeta.is_active
        ).all()

        # Query columns for these tables
        columns = db.query(ColumnMeta).join(TableMeta).filter(
            TableMeta.source_id == source_id,
            ColumnMeta.is_active
        ).all()

        # Query relationships
        relationships = db.query(Relationship).join(ColumnMeta).join(TableMeta).filter(
            TableMeta.source_id == source_id
        ).all()

        # Identify metrics (numeric columns with measure role or aggregation)
        metrics = [
            col for col in columns
            if col.role == "measure" or
               col.data_type in ["integer", "numeric", "decimal", "float", "bigint"] or
               col.aggregation in ["SUM", "AVG", "COUNT", "MIN", "MAX"]
        ]

        # Identify dimensions (categorical columns)
        dimensions = [
            col for col in columns
            if col.role == "dimension" or
               col.data_type in ["text", "varchar", "character varying", "enum"]
        ]

        # Identify time columns
        time_columns = [
            col for col in columns
            if col.data_type in ["date", "timestamp", "datetime", "timestamptz", "time"] or
               col.role == "time"
        ]

        return {
            "tables": tables,
            "columns": columns,
            "relationships": relationships,
            "metrics": metrics,
            "dimensions": dimensions,
            "time_columns": time_columns,
        }

    @staticmethod
    def _quote_identifier(name: str) -> str:
        if not name:
            raise ValueError("SQL identifier cannot be empty")
        return '"' + str(name).replace('"', '""') + '"'

    @staticmethod
    def _generate_schema_queries(schema_profile: dict) -> dict[str, str]:
        """
        Generate SQL queries based on schema metadata.

        Returns:
            {
                "query_name": "SELECT ...",
                ...
            }
        """
        queries = {}
        tables = {t.id: t.table_name for t in schema_profile["tables"]}
        metrics = schema_profile["metrics"]
        dimensions = schema_profile["dimensions"]
        time_columns = schema_profile["time_columns"]
        quote = StrategyService._quote_identifier

        # Helper: Get table name for a column
        def get_table_name(column):
            return tables.get(column.table_id)

        # 1. Time-series queries (metric over time)
        for time_col in time_columns:
            table_name = get_table_name(time_col)
            if not table_name:
                continue

            # Find metrics in same table
            table_metrics = [m for m in metrics if m.table_id == time_col.table_id]

            for metric in table_metrics[:2]:  # Top 2 metrics per time column
                query_name = f"{table_name}_{metric.column_name}_trend"
                total_alias = f"total_{metric.column_name}"

                queries[query_name] = f"""
                    SELECT DATE_TRUNC('month', {quote(time_col.column_name)}) as month,
                           SUM({quote(metric.column_name)}) as {quote(total_alias)}
                    FROM {quote(table_name)}
                    GROUP BY month
                    ORDER BY month
                """  # noqa: S608

        # 2. Top-N queries (top dimensions by metric)
        for dim in dimensions:
            table_name = get_table_name(dim)
            if not table_name:
                continue

            # Find metrics in same table
            table_metrics = [m for m in metrics if m.table_id == dim.table_id]

            for metric in table_metrics[:1]:  # Top 1 metric per dimension
                query_name = f"top_{dim.column_name}_by_{metric.column_name}"

                queries[query_name] = f"""
                    SELECT {quote(dim.column_name)},
                           SUM({quote(metric.column_name)}) as total
                    FROM {quote(table_name)}
                    GROUP BY {quote(dim.column_name)}
                    ORDER BY total DESC
                    LIMIT 10
                """  # noqa: S608

        # 3. Distribution queries (count by dimension)
        for dim in dimensions:
            table_name = get_table_name(dim)
            if not table_name:
                continue

            query_name = f"{table_name}_count_by_{dim.column_name}"
            queries[query_name] = f"""
                SELECT {quote(dim.column_name)}, COUNT(*) as count
                FROM {quote(table_name)}
                GROUP BY {quote(dim.column_name)}
                ORDER BY count DESC
            """  # noqa: S608

        # 4. Summary queries (totals)
        allowed_aggregations = {"SUM", "AVG", "COUNT", "MIN", "MAX"}
        for metric in metrics:
            table_name = get_table_name(metric)
            if not table_name:
                continue

            query_name = f"{table_name}_{metric.column_name}_total"
            aggregation = (metric.aggregation or "SUM").upper()
            if aggregation not in allowed_aggregations:
                aggregation = "SUM"

            queries[query_name] = f"""
                SELECT {aggregation}({quote(metric.column_name)}) as total
                FROM {quote(table_name)}
            """  # noqa: S608

        return queries

    @staticmethod
    def _execute_schema_queries(
        source_id: uuid.UUID,
        queries: dict[str, str],
        user: User,
        db: Session,
    ) -> dict[str, Any]:
        """
        Execute generated queries against customer database.

        Security:
        - Read-only enforcement
        - Statement timeout
        - Error handling

        Returns:
            {
                "query_name": [results],
                ...
            }
        """
        from sqlalchemy import select, text

        from app.connectors.factory import build_engine
        from app.models import DataSource

        # Get source using SQLAlchemy 2.0 style
        stmt = select(DataSource).where(DataSource.id == source_id)
        source = db.execute(stmt).scalar_one_or_none()

        if not source:
            log.error("strategy_source_not_found", source_id=str(source_id))
            return {}

        # Build engine
        engine = build_engine(source)

        results = {}

        with engine.connect() as conn:
            # Set statement timeout (30 seconds)
            try:
                conn.execute(text("SET statement_timeout = '30s'"))
            except Exception as e:
                log.warning("strategy_timeout_set_failed", error=str(e))

            for query_name, sql in queries.items():
                try:
                    # Security: Check for write operations
                    sql_upper = sql.upper()
                    write_keywords = (
                        "INSERT", "UPDATE", "DELETE", "DROP", "CREATE", "ALTER"
                    )
                    if any(keyword in sql_upper for keyword in write_keywords):
                        log.error("strategy_write_query_blocked", query=query_name)
                        continue

                    # Execute query
                    result = conn.execute(text(sql))
                    rows = result.fetchall()

                    # Convert to list of dicts
                    results[query_name] = [
                        dict(row._mapping) for row in rows
                    ]

                    log.info("strategy_query_executed", query=query_name, rows=len(rows))

                except Exception as e:
                    log.warning("strategy_query_failed", query=query_name, error=str(e))
                    results[query_name] = []  # Return empty on failure

        return results

    @staticmethod
    def _calculate_trend_stats(data: dict[str, Any]) -> dict[str, Any]:
        """
        Calculate statistical trend metrics.

        Returns:
            {
                "query_name": {
                    "trend_pct": float,
                    "volatility": float,
                    "r_squared": float,
                    "p_value": float,
                }
            }
        """
        import numpy as np
        from scipy import stats

        trend_stats = {}

        for key, value in data.items():
            if "_trend" in key and isinstance(value, list) and len(value) >= 3:
                # Extract values
                values = []
                for item in value:
                    if isinstance(item, dict):
                        # Find numeric value
                        for col, val in item.items():
                            if isinstance(val, (int, float)) and col != "month":
                                values.append(val)
                                break
                    elif isinstance(item, (int, float)):
                        values.append(item)

                if len(values) >= 3:
                    # Linear regression for trend
                    x = np.arange(len(values))
                    y = np.array(values)

                    slope, intercept, r_value, p_value, std_err = stats.linregress(x, y)

                    # Calculate trend percentage
                    if len(values) > 1 and values[0] != 0:
                        trend_pct = (values[-1] - values[0]) / values[0]
                    else:
                        trend_pct = 0

                    # Calculate volatility (coefficient of variation)
                    mean = np.mean(values)
                    std = np.std(values)
                    volatility = std / mean if mean != 0 else 0

                    trend_stats[key] = {
                        "trend_pct": trend_pct,
                        "slope": slope,
                        "r_squared": r_value ** 2,
                        "p_value": p_value,
                        "volatility": volatility,
                        "mean": mean,
                        "std": std,
                    }

        return trend_stats

    @staticmethod
    def _detect_anomalies(data: dict[str, Any]) -> list[str]:
        """
        Detect statistical anomalies using z-score.

        Returns:
            List of anomaly descriptions
        """
        import numpy as np

        anomalies = []

        for key, value in data.items():
            if "_trend" in key and isinstance(value, list) and len(value) >= 5:
                # Extract values
                values = []
                for item in value:
                    if isinstance(item, dict):
                        for col, val in item.items():
                            if isinstance(val, (int, float)) and col != "month":
                                values.append(val)
                                break
                    elif isinstance(item, (int, float)):
                        values.append(item)

                if len(values) >= 5:
                    mean = np.mean(values)
                    std = np.std(values)

                    if std > 0:
                        # Calculate z-scores
                        z_scores = [(v - mean) / std for v in values]

                        # Find outliers (> 2 std dev)
                        outliers = [
                            (i, v, z)
                            for i, (v, z) in enumerate(zip(values, z_scores, strict=False))
                            if abs(z) > 2
                        ]

                        if outliers:
                            anomaly_count = len(outliers)
                            max_z = max(abs(z) for _, _, z in outliers)
                            anomalies.append(
                                f"{key}: {anomaly_count} statistical outlier(s) detected "
                                f"(max z-score={max_z:.1f}, >2 std dev from mean)"
                            )

        return anomalies

    @staticmethod
    def _calculate_correlations(data: dict[str, Any]) -> list[str]:
        """
        Calculate correlations between metrics.

        Returns:
            List of correlation descriptions
        """
        import pandas as pd

        correlations = []

        # Collect all numeric series
        all_series = {}
        for key, value in data.items():
            if isinstance(value, list) and value and isinstance(value[0], dict):
                for col in value[0].keys():
                    if isinstance(value[0][col], (int, float)):
                        series = [item.get(col, 0) for item in value if isinstance(item, dict)]
                        if len(series) > 1:
                            all_series[f"{key}_{col}"] = series

        # Calculate correlations
        metric_names = list(all_series.keys())
        for i in range(len(metric_names)):
            for j in range(i + 1, len(metric_names)):
                m1 = all_series[metric_names[i]]
                m2 = all_series[metric_names[j]]

                if len(m1) == len(m2) and len(m1) > 1:
                    # Calculate Pearson correlation
                    corr = pd.Series(m1).corr(pd.Series(m2))

                    if abs(corr) > 0.7:  # Strong correlation threshold
                        direction = "positive" if corr > 0 else "negative"
                        correlations.append(
                            f"{metric_names[i]} and {metric_names[j]} are strongly {direction} "
                            f"correlated (r={corr:.2f})"
                        )

        return correlations

    @staticmethod
    def _detect_seasonality(data: dict[str, Any]) -> list[str]:
        """
        Detect seasonality patterns (simplified).

        Returns:
            List of seasonality descriptions
        """
        seasonality = []

        for key, value in data.items():
            if "_trend" in key and isinstance(value, list) and len(value) >= 12:
                # Need at least 12 months for yearly seasonality
                values = []
                for item in value:
                    if isinstance(item, dict):
                        for col, val in item.items():
                            if isinstance(val, (int, float)) and col != "month":
                                values.append(val)
                                break
                    elif isinstance(item, (int, float)):
                        values.append(item)

                if len(values) >= 12:
                    # Simple seasonality check: compare quarters
                    q1 = sum(values[0:3]) / 3
                    q2 = sum(values[3:6]) / 3
                    q3 = sum(values[6:9]) / 3
                    q4 = sum(values[9:12]) / 3

                    quarters = {"Q1": q1, "Q2": q2, "Q3": q3, "Q4": q4}
                    max_q = max(quarters, key=quarters.get)
                    min_q = min(quarters, key=quarters.get)

                    if quarters[max_q] > quarters[min_q] * 1.3:  # 30% difference
                        ratio = quarters[max_q] / quarters[min_q]
                        seasonality.append(
                            f"{key}: Seasonal pattern detected — {max_q} is "
                            f"{ratio:.1f}x higher than {min_q}"
                        )

        return seasonality

    @staticmethod
    def _generate_llm_insights(
        data: dict[str, Any],
        question: str,
        statistical_insights: list[str],
    ) -> list[str]:
        """
        Generate insights using LLM for natural language explanations.

        Args:
            data: Query results
            question: User's question
            statistical_insights: Insights from statistical analysis

        Returns:
            List of LLM-generated insights
        """
        import json

        from app.chat_sql.llm_provider import LLMProvider

        # Prepare data summary for LLM
        summary = {
            "question": question,
            "statistical_insights": statistical_insights,
            "key_metrics": {},
            "data_sample": {}
        }

        # Extract key metrics (totals, averages)
        for key, value in data.items():
            if "total" in key or "count" in key:
                if isinstance(value, list) and value:
                    # Get first row (summary queries return single row)
                    if value and isinstance(value[0], dict):
                        summary["key_metrics"][key] = value[0]
            elif "_trend" in key:
                # Include trend data summary
                if isinstance(value, list) and len(value) > 0:
                    summary["data_sample"][key] = {
                        "first": value[0],
                        "last": value[-1],
                        "count": len(value),
                    }

        # Build prompt
        prompt = f"""You are a business analyst. Based ONLY on the statistical analysis
and data summary below, provide 3-5 strategic insights about growth, risks, and opportunities.

Question: {question}

Statistical Insights:
{chr(10).join(f"- {i}" for i in statistical_insights)}

Data Summary:
{json.dumps(summary, indent=2)}

Rules:
- Return ONLY a valid JSON array of strings.
- No markdown, no code fences, no explanations.
- Maximum 5 insights.
- Each insight must be one sentence, under 240 characters.
- Every insight must reference a metric, number, or field that exists in Statistical Insights or Data Summary.
- Do not invent customers, revenue, dates, percentages, causes, or outcomes.
- Do not use words like "guarantee", "definitely", "certainly", "always", or "never".

Example format:
["Revenue shows a significant upward trend.", "Top customer concentration exceeds 50%."]"""

        # Call LLM
        try:
            llm = LLMProvider()
            response = llm.generate_text(prompt=prompt, max_tokens=600, timeout=120)
        except Exception as e:
            log.warning("llm_insights_failed", error=str(e))
            return []

        cleaned = (response or "").strip()
        cleaned = re.sub(
            r"^```(?:json)?\s*|\s*```$",
            "",
            cleaned,
            flags=re.IGNORECASE,
        ).strip()

        start = cleaned.find("[")
        end = cleaned.rfind("]")
        if start == -1 or end == -1 or end <= start:
            return [cleaned[:300]] if cleaned else []

        try:
            parsed = json.loads(cleaned[start:end + 1])
        except json.JSONDecodeError:
            return [cleaned[:300]]

        if not isinstance(parsed, list):
            return [str(parsed)[:300]]

        insights = []
        seen = set()
        for item in parsed[:5]:
            text = str(item).strip()
            if not text or text.lower() in seen:
                continue
            seen.add(text.lower())
            insights.append(text[:300])

        return insights

    @staticmethod
    def _validate_llm_insights(
        llm_insights: list[str],
        data: dict,
        statistical_insights: list[str] | None = None,
    ) -> list[str]:
        """
        Validate LLM insights against actual query/statistical data.

        Drops insights that contain ungrounded numbers, overclaims,
        or text that does not reference known fields/query terms.
        """
        def numbers_from_text(text: str) -> list[float]:
            values = []
            for raw in re.findall(r"-?\d[\d,]*(?:\.\d+)?%?", text):
                token = raw.replace(",", "").rstrip("%")
                try:
                    values.append(float(token))
                except ValueError:
                    continue
            return values

        def numbers_from_data(obj: Any) -> list[float]:
            values: list[float] = []
            if isinstance(obj, dict):
                for value in obj.values():
                    values.extend(numbers_from_data(value))
            elif isinstance(obj, (list, tuple)):
                for value in obj:
                    values.extend(numbers_from_data(value))
            elif isinstance(obj, bool):
                return values
            elif isinstance(obj, (int, float)):
                values.append(float(obj))
            elif isinstance(obj, str):
                values.extend(numbers_from_text(obj))
            return values

        corpus_numbers = numbers_from_data(data)
        for insight in statistical_insights or []:
            corpus_numbers.extend(numbers_from_text(insight))

        base_numbers = list(corpus_numbers)
        corpus_numbers.extend(n * 100 for n in base_numbers if abs(n) <= 1)
        corpus_numbers.extend(n / 100 for n in base_numbers if abs(n) > 1)

        corpus_parts = [str(key).lower() for key in data.keys()]
        corpus_parts.extend(statistical_insights or [])
        for rows in data.values():
            if isinstance(rows, list):
                for row in rows[:5]:
                    if isinstance(row, dict):
                        corpus_parts.extend(str(key).lower() for key in row.keys())

        corpus_text = " ".join(corpus_parts)
        corpus_terms = {
            term
            for term in re.findall(r"[a-zA-Z_][a-zA-Z0-9_]{2,}", corpus_text)
            if len(term) > 3
        }

        validated: list[str] = []
        overclaim_words = (
            "guarantee",
            "definitely",
            "certainly",
            "always",
            "never",
        )

        for insight in llm_insights:
            if not isinstance(insight, str):
                continue

            text = insight.strip()
            lowered = text.lower()

            if not text or len(text) < 20 or len(text) > 400:
                log.info(
                    "strategy_llm_insight_dropped",
                    reason="length",
                    insight=text[:120],
                )
                continue

            if any(word in lowered for word in overclaim_words):
                log.info(
                    "strategy_llm_insight_dropped",
                    reason="overclaim",
                    insight=text[:120],
                )
                continue

            claim_numbers = numbers_from_text(text)
            if claim_numbers:
                grounded = False
                for claim in claim_numbers:
                    for corpus in corpus_numbers:
                        tolerance = max(0.51, abs(corpus) * 0.02)
                        if abs(claim - corpus) <= tolerance:
                            grounded = True
                            break
                    if grounded:
                        break

                if not grounded:
                    log.info(
                        "strategy_llm_insight_dropped",
                        reason="ungrounded_number",
                        insight=text[:120],
                        claims=claim_numbers[:5],
                    )
                    continue
            else:
                if not any(term in lowered for term in corpus_terms):
                    log.info(
                        "strategy_llm_insight_dropped",
                        reason="ungrounded_text",
                        insight=text[:120],
                    )
                    continue

            validated.append(text)

        return validated[:5]

    @staticmethod
    def _recommend_charts(data: dict[str, Any]) -> list[dict]:
        """
        Recommend charts based on available data.

        Returns:
            List of chart configurations
        """
        charts = []

        # 1. Line charts for time-series data
        for key, value in data.items():
            if "_trend" in key and isinstance(value, list) and len(value) > 1:
                if value and isinstance(value[0], dict):
                    # Find time and numeric columns
                    time_col = None
                    numeric_col = None

                    for col in value[0].keys():
                        if "month" in col.lower() or "date" in col.lower() or "time" in col.lower():
                            time_col = col
                        elif isinstance(value[0][col], (int, float)):
                            numeric_col = col

                    if time_col and numeric_col:
                        charts.append({
                            "type": "line",
                            "title": f"{key.replace('_', ' ').title()} Trend",
                            "data_key": key,
                            "x_axis": time_col,
                            "y_axis": numeric_col,
                        })

        # 2. Bar charts for top-N data
        for key, value in data.items():
            if key.startswith("top_") and isinstance(value, list) and len(value) > 1:
                if value and isinstance(value[0], dict):
                    # Find categorical and numeric columns
                    cat_col = None
                    num_col = None

                    for col in value[0].keys():
                        if isinstance(value[0][col], str):
                            cat_col = col
                        elif isinstance(value[0][col], (int, float)):
                            num_col = col

                    if cat_col and num_col:
                        charts.append({
                            "type": "bar",
                            "title": f"{key.replace('_', ' ').title()}",
                            "data_key": key,
                            "x_axis": cat_col,
                            "y_axis": num_col,
                        })

        # 3. Pie charts for distributions
        for key, value in data.items():
            if "count_by" in key or "distribution" in key:
                if isinstance(value, list) and len(value) > 1:
                    if value and isinstance(value[0], dict):
                        cat_col = None
                        num_col = None

                        for col in value[0].keys():
                            if isinstance(value[0][col], str):
                                cat_col = col
                            elif isinstance(value[0][col], (int, float)):
                                num_col = col

                        if cat_col and num_col:
                            charts.append({
                                "type": "pie",
                                "title": f"{key.replace('_', ' ').title()}",
                                "data_key": key,
                                "name_key": cat_col,
                                "value_key": num_col,
                            })

        return charts

    @staticmethod
    def _execute_summary_queries(
        source_id: uuid.UUID,
        user: User,
        db: Session,
    ) -> dict[str, Any]:
        """
        Execute summary queries against customer database.
        Returns dict with query_name -> results.
        """
        # TODO: Build engine, connect to customer DB, execute queries
        # For now, return mock data
        return {
            "revenue": {"total_revenue": 1200000},
            "customer_count": {"count": 500},
            "top_customers": [
                {"customer_id": "C001", "rev": 150000},
                {"customer_id": "C002", "rev": 120000},
                {"customer_id": "C003", "rev": 100000},
            ],
            "product_performance": [
                {"product_id": "P001", "rev": 300000},
                {"product_id": "P002", "rev": 250000},
                {"product_id": "P003", "rev": 200000},
            ],
            "monthly_trend": [
                {"month": "2025-09", "rev": 100000},
                {"month": "2025-10", "rev": 110000},
                {"month": "2025-11", "rev": 105000},
                {"month": "2025-12", "rev": 120000},
            ],
        }

    @staticmethod
    def _calculate_growth_rate(monthly_trend: list[dict]) -> float | None:
        """
        Calculate month-over-month growth rate from monthly trend data.
        Returns percentage as decimal (e.g., 0.15 for 15%).
        """
        if len(monthly_trend) < 2:
            return None

        # Get last two months
        last_month = monthly_trend[-1]["rev"]
        prev_month = monthly_trend[-2]["rev"]

        if prev_month == 0:
            return None

        return (last_month - prev_month) / prev_month

    @staticmethod
    def _calculate_customer_concentration(top_customers: list[dict], total_revenue: float) -> float | None:
        """
        Calculate what % of total revenue comes from top 5 customers.
        Returns percentage as decimal (e.g., 0.55 for 55%).
        """
        if total_revenue == 0 or not top_customers:
            return None

        top_5_revenue = sum(c["rev"] for c in top_customers[:5])
        return top_5_revenue / total_revenue

    @staticmethod
    def _generate_insights_from_data(data: dict[str, Any]) -> list[str]:
        """
        Apply rule-based heuristics to generate insights from data summary.
        """
        insights = []

        # Rule 1: Revenue growth/decline
        monthly_trend = data.get("monthly_trend", [])
        growth_rate = StrategyService._calculate_growth_rate(monthly_trend)
        if growth_rate is not None:
            if growth_rate > 0.05:
                insights.append(f"Revenue grew {growth_rate*100:.1f}% in the last month — positive momentum.")
            elif growth_rate < -0.05:
                insights.append(f"Revenue declined {abs(growth_rate)*100:.1f}% in the last month — investigate causes.")
            else:
                insights.append(f"Revenue was stable ({growth_rate*100:.1f}% change) in the last month.")

        # Rule 2: Customer concentration risk
        top_customers = data.get("top_customers", [])
        revenue_data = data.get("revenue", {})
        total_revenue = revenue_data.get("total_revenue", 0)
        concentration = StrategyService._calculate_customer_concentration(top_customers, total_revenue)
        if concentration is not None:
            pct = concentration * 100
            if concentration > 0.50:
                insights.append(
                    f"High concentration risk: Top 5 customers account for {pct:.1f}% of total revenue."
                )
            elif concentration > 0.30:
                insights.append(
                    f"Moderate concentration: Top 5 customers account for {pct:.1f}% of total revenue."
                )
            else:
                insights.append(
                    f"Healthy customer distribution: Top 5 customers account for {pct:.1f}% of total revenue."
                )

        # Rule 3: Product performance concentration
        product_perf = data.get("product_performance", [])
        if product_perf:
            top_product_rev = product_perf[0]["rev"]
            if total_revenue > 0:
                top_product_pct = top_product_rev / total_revenue
                pct = top_product_pct * 100
                if top_product_pct > 0.40:
                    insights.append(
                        f"Product concentration risk: Top product accounts for {pct:.1f}% of revenue."
                    )
                elif top_product_pct < 0.20:
                    insights.append(
                        f"Product diversification is healthy: Top product accounts for only {pct:.1f}% of revenue."
                    )

        # Rule 4: Customer count trend (if available)
        customer_data = data.get("customer_count", {})
        customer_count = customer_data.get("count", 0)
        if customer_count > 1000:
            insights.append(f"Large customer base: {customer_count:,} customers. Focus on retention and upselling.")
        elif customer_count < 100:
            insights.append(f"Small customer base: Only {customer_count} customers. Prioritize customer acquisition.")

        # If no insights generated, add a default
        if not insights:
            insights.append(
                "Insufficient data for detailed strategic analysis. "
                "Consider adding more metrics or time periods."
            )

        return insights

    @staticmethod
    def generate_insights(
        source_id: uuid.UUID,
        question: str,
        user: User,
        db: Session,
    ) -> StrategyResponse:
        """
        Generate complete strategy response with all analysis steps.

        Steps:
        1. Load schema profile
        2. Generate dynamic queries
        3. Execute queries
        4. Statistical analysis
        5. LLM insights
        6. Chart recommendations
        """
        try:
            # Step 1: Load schema profile
            schema_profile = StrategyService._load_schema_profile(db, source_id)

            if not schema_profile["tables"]:
                return StrategyResponse(
                    insights=["No tables found for this source."],
                    summary="Unable to analyze: no schema data available.",
                    charts=[],
                    data_summary={},
                )

            # Step 2: Generate queries
            queries = StrategyService._generate_schema_queries(schema_profile)

            if not queries:
                return StrategyResponse(
                    insights=["No analyzable metrics found in schema."],
                    summary="Unable to generate insights: no metrics detected.",
                    charts=[],
                    data_summary={},
                )

            # Step 3: Execute queries
            data = StrategyService._execute_schema_queries(source_id, queries, user, db)

            if not data:
                return StrategyResponse(
                    insights=["Query execution failed or returned no data."],
                    summary="Unable to analyze: queries returned no data.",
                    charts=[],
                    data_summary={},
                )

            # Step 4: Statistical analysis
            trend_stats = StrategyService._calculate_trend_stats(data)
            anomalies = StrategyService._detect_anomalies(data)
            correlations = StrategyService._calculate_correlations(data)
            seasonality = StrategyService._detect_seasonality(data)

            # Step 5: Generate insights from statistics
            statistical_insights = []

            # Trend insights
            for key, stats in trend_stats.items():
                if stats["p_value"] < 0.05:
                    direction = "upward" if stats["slope"] > 0 else "downward"
                    statistical_insights.append(
                        f"{key}: Statistically significant {direction} trend "
                        f"({stats['trend_pct']*100:.1f}% change, p={stats['p_value']:.3f})"
                    )

            # Anomaly insights
            statistical_insights.extend(anomalies)

            # Correlation insights
            statistical_insights.extend(correlations)

            # Seasonality insights
            statistical_insights.extend(seasonality)

            # Step 6: LLM insights
            llm_insights = StrategyService._generate_llm_insights(
                data=data,
                question=question,
                statistical_insights=statistical_insights,
            )

            # Validate LLM insights
            validated_llm_insights = StrategyService._validate_llm_insights(
                llm_insights,
                data,
                statistical_insights,
            )

            # Combine all insights
            all_insights = statistical_insights + validated_llm_insights

            # Step 7: Chart recommendations
            charts = StrategyService._recommend_charts(data)

            # Step 8: Generate summary
            summary = (
                f"Based on analysis of {len(data)} metrics across "
                f"{len(schema_profile['tables'])} tables, "
                f"here are {len(all_insights)} strategic insights."
            )

            return StrategyResponse(
                insights=all_insights,
                summary=summary,
                charts=charts,
                data_summary=data,
            )

        except Exception as e:
            log.error("strategy_generation_failed", error=str(e), exc_info=True)
            return StrategyResponse(
                insights=[f"Strategy analysis failed: {str(e)}"],
                summary="Unable to complete strategy analysis due to an error.",
                charts=[],
                data_summary={},
            )
