from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd

from app.memory.schemas import ColumnProfile, DatasourceProfileCard
from app.semantic_layer.loader import ColumnDefinition, MetricDefinition, ModelDefinition, SemanticLayer


RESERVED_IDENTIFIERS = {
    "all",
    "and",
    "by",
    "case",
    "desc",
    "from",
    "group",
    "limit",
    "order",
    "select",
    "table",
    "where",
}

IDENTIFIER_HINTS = ("id", "code", "postal", "zip")


@dataclass(frozen=True)
class CsvDataSource:
    db_path: Path
    semantic: SemanticLayer
    table_name: str
    column_mapping: dict[str, str]
    datasource_id: str
    profile_card: DatasourceProfileCard | None = None


def prepare_csv_datasource(
    csv_path: str | Path,
    db_dir: str | Path = "data/csv_sources",
    table_name: str = "uploaded_data",
    profile_card: DatasourceProfileCard | None = None,
) -> CsvDataSource:
    path = Path(csv_path)
    df = pd.read_csv(path)
    fingerprint = hashlib.sha256(path.read_bytes()).hexdigest()[:12]
    db_path = Path(db_dir) / f"{path.stem}-{fingerprint}.duckdb"
    datasource_id = profile_card.datasource_id if profile_card is not None else f"csv:{fingerprint}"
    return prepare_dataframe_datasource(
        df,
        path.name,
        db_path,
        table_name=table_name,
        datasource_id=datasource_id,
        profile_card=profile_card,
    )


def prepare_dataframe_datasource(
    df: pd.DataFrame,
    source_name: str,
    db_path: str | Path,
    table_name: str = "uploaded_data",
    datasource_id: str | None = None,
    profile_card: DatasourceProfileCard | None = None,
) -> CsvDataSource:
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)

    sql_df, mapping = normalize_dataframe_for_sql(df)
    if not db_path.exists():
        with duckdb.connect(str(db_path)) as connection:
            connection.register("_uploaded_df", sql_df)
            connection.execute(f"CREATE TABLE {table_name} AS SELECT * FROM _uploaded_df")
            connection.unregister("_uploaded_df")

    if datasource_id is None:
        datasource_id = f"csv:{hashlib.sha256(pd.util.hash_pandas_object(df, index=True).values).hexdigest()[:12]}"

    semantic = build_csv_semantic(
        sql_df,
        source_name,
        table_name,
        mapping,
        datasource_id=datasource_id,
        profile_card=profile_card,
    )
    return CsvDataSource(
        db_path=db_path,
        semantic=semantic,
        table_name=table_name,
        column_mapping=mapping,
        datasource_id=datasource_id,
        profile_card=profile_card,
    )


def normalize_dataframe_for_sql(df: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, str]]:
    mapping: dict[str, str] = {}
    used: set[str] = set()
    normalized = pd.DataFrame(index=df.index)

    for original in df.columns:
        safe = _unique_identifier(_sanitize_identifier(str(original)), used)
        mapping[str(original)] = safe
        series = df[original]
        if _looks_identifier_column(str(original)):
            normalized[safe] = series.map(_format_identifier_value)
        else:
            normalized[safe] = series
    return normalized, mapping


def build_csv_semantic(
    df: pd.DataFrame,
    source_name: str,
    table_name: str,
    mapping: dict[str, str],
    datasource_id: str | None = None,
    profile_card: DatasourceProfileCard | None = None,
) -> SemanticLayer:
    reverse_mapping = {safe: original for original, safe in mapping.items()}
    column_profiles = (
        {column.sql_column: column for column in profile_card.columns}
        if profile_card is not None
        else {}
    )
    columns = [
        ColumnDefinition(
            name=safe,
            type=_infer_semantic_type(df[safe]),
            description=_column_description(reverse_mapping[safe], df[safe], column_profiles.get(safe)),
            synonyms=_column_synonyms(reverse_mapping[safe], safe, column_profiles.get(safe)),
        )
        for safe in df.columns
    ]
    primary_key = "row_id" if "row_id" in df.columns else str(df.columns[0])
    metrics = [
        MetricDefinition(
            name="row_count",
            expression=f"COUNT(*)",
            models=["uploaded_data"],
            grain=primary_key,
            description="Number of rows in the uploaded CSV table.",
            synonyms=["count", "row count", "rows", "数量", "行数", "多少条"],
        )
    ]
    for column in columns:
        if column.type in {"INTEGER", "DOUBLE"}:
            metrics.append(
                MetricDefinition(
                    name=f"sum_{column.name}",
                    expression=f"SUM({column.name})",
                    models=["uploaded_data"],
                    grain=primary_key,
                    description=f"Sum of {column.name}.",
                    synonyms=[f"{column.name} total", f"{column.name} sum", "合计", "总和"],
                )
            )

    model = ModelDefinition(
        name="uploaded_data",
        table=table_name,
        description=(
            f"Uploaded CSV report '{source_name}'. Use this table for questions about the uploaded file. "
            f"Column mapping: {_format_mapping(mapping)}."
            + (" Column meanings are confirmed in the datasource profile card." if profile_card else "")
        ),
        primary_key=primary_key,
        columns=columns,
    )
    return SemanticLayer(
        project={
            "name": f"Uploaded CSV - {source_name}",
            "dialect": "duckdb",
            "row_limit": 200,
            "description": f"Auto-generated semantic layer for uploaded CSV file {source_name}.",
            "source": "csv",
            "datasource_id": datasource_id or (profile_card.datasource_id if profile_card else None),
        },
        models={"uploaded_data": model},
        relationships=[],
        metrics={metric.name: metric for metric in metrics},
        synonyms={
            safe: _column_synonyms(original, safe, column_profiles.get(safe))
            for original, safe in mapping.items()
        },
        business_rules=[
            f"Use table {table_name} for the uploaded CSV.",
            "Use SQL column names from the semantic layer, not the original CSV labels with spaces.",
            "Use the confirmed datasource profile card column meanings before writing SQL.",
            "For exact filters, use equality predicates. Quote string literals with single quotes.",
        ],
    )


def _sanitize_identifier(value: str) -> str:
    safe = re.sub(r"[^0-9a-zA-Z]+", "_", value.strip().casefold()).strip("_")
    if not safe:
        safe = "column"
    if safe[0].isdigit():
        safe = f"col_{safe}"
    if safe in RESERVED_IDENTIFIERS:
        safe = f"{safe}_col"
    return safe


def _unique_identifier(identifier: str, used: set[str]) -> str:
    candidate = identifier
    index = 2
    while candidate in used:
        candidate = f"{identifier}_{index}"
        index += 1
    used.add(candidate)
    return candidate


def _looks_identifier_column(name: str) -> bool:
    normalized = _sanitize_identifier(name)
    return any(hint in normalized.split("_") or normalized.endswith(f"_{hint}") for hint in IDENTIFIER_HINTS)


def _format_identifier_value(value: Any) -> str | None:
    if pd.isna(value):
        return None
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _infer_semantic_type(series: pd.Series) -> str:
    if pd.api.types.is_bool_dtype(series):
        return "BOOLEAN"
    if pd.api.types.is_integer_dtype(series):
        return "INTEGER"
    if pd.api.types.is_float_dtype(series):
        return "DOUBLE"
    if pd.api.types.is_datetime64_any_dtype(series):
        return "TIMESTAMP"
    return "VARCHAR"


def _column_description(
    original: str,
    series: pd.Series,
    profile: ColumnProfile | None = None,
) -> str:
    if profile is not None:
        samples = f" Sample values: {', '.join(profile.sample_values)}." if profile.sample_values else ""
        return f"Original CSV column '{original}'. Meaning: {profile.meaning}.{samples}"
    samples = [
        str(value)
        for value in series.dropna().astype(str).head(3).tolist()
        if str(value).strip()
    ]
    suffix = f" Sample values: {', '.join(samples)}." if samples else ""
    return f"Original CSV column '{original}'.{suffix}"


def _column_synonyms(original: str, safe: str, profile: ColumnProfile | None = None) -> list[str]:
    variants = [
        original,
        original.casefold(),
        safe,
        safe.replace("_", " "),
        original.replace(" ", "_").casefold(),
    ]
    if profile is not None:
        variants.extend(profile.synonyms)
    return list(dict.fromkeys(item for item in variants if item))


def _format_mapping(mapping: dict[str, str]) -> str:
    return ", ".join(f"{original} -> {safe}" for original, safe in mapping.items())
