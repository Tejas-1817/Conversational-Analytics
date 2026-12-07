"""Result Inspector — Dataset Profiling & Column Type Classification Engine."""
import re
from typing import Any, Dict, List


class ResultInspector:
    """Profiles query result datasets and classifies column data types."""

    @staticmethod
    def profile_dataset(rows: List[Dict[str, Any]], columns: List[str] = None, sql: str = "") -> Dict[str, Any]:
        """Profiles rows and column data types into NUMERIC, CATEGORICAL, TIME_SERIES, PERCENTAGE."""
        rc = len(rows) if isinstance(rows, list) else 0
        cols = columns or (list(rows[0].keys()) if rc > 0 and isinstance(rows[0], dict) else [])
        cc = len(cols)

        column_types: Dict[str, str] = {}
        numeric_cols: List[str] = []
        categorical_cols: List[str] = []
        time_cols: List[str] = []
        percentage_cols: List[str] = []

        sql_upper = (sql or "").upper()
        is_top_n = "ORDER BY" in sql_upper and "LIMIT" in sql_upper
        is_aggregate = any(fn in sql_upper for fn in ["COUNT(", "SUM(", "AVG(", "MAX(", "MIN("])

        for col in cols:
            sample_vals = [r.get(col) for r in rows[:10] if r.get(col) is not None]
            col_lower = col.lower()

            # Check for percentage / share / rate (only when sample values are actually numeric)
            from decimal import Decimal
            def _is_num_or_pct_val(val: Any) -> bool:
                if isinstance(val, bool):
                    return False
                if isinstance(val, (int, float, Decimal)):
                    return True
                if isinstance(val, str):
                    cleaned = val.strip().rstrip("%").strip()
                    return bool(cleaned) and cleaned.replace(".", "", 1).replace("-", "", 1).isdigit()
                return False

            all_pct_or_num = bool(sample_vals) and all(_is_num_or_pct_val(v) for v in sample_vals)
            has_percent_symbol = all_pct_or_num and any(isinstance(v, str) and "%" in v for v in sample_vals)
            is_pct_col_name = bool(re.search(r"(?:^|_)(percentage|percent|pct|share|rate|ratio)(?:_|$)", col_lower))
            if all_pct_or_num and (has_percent_symbol or is_pct_col_name):
                column_types[col] = "PERCENTAGE"
                percentage_cols.append(col)
                numeric_cols.append(col)
                continue

            # Check for date / time / timestamp / month / year using token boundaries (avoids "quarter" matching "headquarters")
            is_date_col = bool(re.search(r"(?:^|_)(date|time|timestamp|month|year|day|quarter|week)(?:_|$)", col_lower))
            sample_date_str = any(isinstance(v, str) and (re.search(r"^\d{4}-\d{2}", v) or re.search(r"^(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)", v, re.IGNORECASE)) for v in sample_vals)
            if is_date_col or sample_date_str:
                column_types[col] = "TIME_SERIES"
                time_cols.append(col)
                continue

            # Check for numeric (Exclude IDs/codes/booleans from plottable metrics)
            from decimal import Decimal
            is_id_or_code = bool(re.search(r"(_id|^id|_pk|_fk|_uuid|_code|code|_sku|sku)$", col_lower))
            all_numeric = (not is_id_or_code) and sample_vals and all(
                not isinstance(v, bool) and (
                    isinstance(v, (int, float, Decimal))
                    or (isinstance(v, str) and v.replace(".", "", 1).replace("-", "", 1).isdigit())
                )
                for v in sample_vals
            )
            if all_numeric:
                column_types[col] = "NUMERIC"
                numeric_cols.append(col)
                continue


            # Categorical default
            column_types[col] = "CATEGORICAL"
            categorical_cols.append(col)

        return {
            "row_count": rc,
            "column_count": cc,
            "columns": cols,
            "column_types": column_types,
            "numeric_columns": numeric_cols,
            "categorical_columns": categorical_cols,
            "time_columns": time_cols,
            "percentage_columns": percentage_cols,
            "is_top_n": is_top_n,
            "is_aggregate": is_aggregate
        }
