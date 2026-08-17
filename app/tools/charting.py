from __future__ import annotations

from typing import Any

import pandas as pd

from app.api.schemas import ChartSpec


def recommend_chart(rows: list[dict[str, Any]], title: str = "") -> ChartSpec:
    if not rows:
        return ChartSpec(chart_type="table", title=title or "No data")

    df = pd.DataFrame(rows)
    if df.empty:
        return ChartSpec(chart_type="table", title=title or "No data")

    columns = list(df.columns)
    date_candidates = [
        column
        for column in columns
        if "date" in column.lower() or "month" in column.lower() or "day" in column.lower()
    ]
    numeric_columns = [
        column
        for column in columns
        if pd.api.types.is_numeric_dtype(df[column]) and not column.lower().endswith("_id")
    ]
    category_columns = [
        column
        for column in columns
        if column not in numeric_columns and column not in date_candidates
    ]

    if date_candidates and numeric_columns:
        return ChartSpec(
            chart_type="line",
            x=date_candidates[0],
            y=numeric_columns[0],
            title=title or f"{numeric_columns[0]} trend",
        )
    if category_columns and numeric_columns:
        return ChartSpec(
            chart_type="bar",
            x=category_columns[0],
            y=numeric_columns[0],
            title=title or f"{numeric_columns[0]} by {category_columns[0]}",
        )
    if len(numeric_columns) >= 2:
        return ChartSpec(
            chart_type="scatter",
            x=numeric_columns[0],
            y=numeric_columns[1],
            title=title or f"{numeric_columns[1]} vs {numeric_columns[0]}",
        )
    return ChartSpec(chart_type="table", title=title or "Query result")
