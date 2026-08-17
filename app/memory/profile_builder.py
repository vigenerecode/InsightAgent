from __future__ import annotations

import json
import re
import socket
import urllib.error
import urllib.request
from hashlib import sha256
from os import getenv
from typing import Any

import pandas as pd

from app.config import get_settings
from app.memory.schemas import ColumnProfile, DatasourceProfileCard
from app.model_providers import ModelProviderConfig


def build_csv_profile_card(
    df: pd.DataFrame,
    source_name: str,
    datasource_id: str,
    table_name: str,
    mapping: dict[str, str],
    session_id: str,
    model_provider: ModelProviderConfig | None = None,
    use_default_env: bool = True,
) -> tuple[DatasourceProfileCard, list[str]]:
    """Create a draft CSV profile card with optional LLM-written column meanings."""

    fallback = _rules_profile_card(df, source_name, datasource_id, table_name, mapping, session_id)
    provider = model_provider or _env_model_provider() if use_default_env else model_provider
    if provider is None:
        return fallback, ["未配置可用模型，已使用规则生成表头含义草稿。"]

    payload, warning = _request_llm_profile(df, source_name, mapping, provider)
    if warning:
        return fallback, [warning, "已使用规则生成表头含义草稿。"]
    if not payload:
        return fallback, ["模型未返回可解析的 JSON，已使用规则生成表头含义草稿。"]

    try:
        card = _card_from_llm_payload(
            payload,
            df,
            source_name,
            datasource_id,
            table_name,
            mapping,
            session_id,
        )
    except Exception as exc:
        return fallback, [f"模型生成的档案卡未通过结构校验：{exc}", "已使用规则生成表头含义草稿。"]
    return card, []


def _env_model_provider() -> ModelProviderConfig | None:
    settings = get_settings()
    api_key = settings.minimax_api_key or getenv("MINIMAX_API_KEY")
    if not api_key or not settings.use_llm_planner:
        return None
    return ModelProviderConfig(
        provider_name="MiniMax",
        note="环境变量",
        api_key=api_key,
        base_url=settings.minimax_base_url,
        model_name=settings.llm_model,
        timeout_seconds=settings.minimax_timeout_seconds,
    )


def _request_llm_profile(
    df: pd.DataFrame,
    source_name: str,
    mapping: dict[str, str],
    provider: ModelProviderConfig,
) -> tuple[dict[str, Any] | None, str | None]:
    prompt = _profile_prompt(df, source_name, mapping)
    request = urllib.request.Request(
        f"{provider.base_url.rstrip('/')}/chat/completions",
        data=json.dumps(
            {
                "model": provider.model_name,
                "messages": [
                    {
                        "role": "system",
                        "content": (
                            "You write precise data dictionary JSON for uploaded CSV files. "
                            "Return JSON only. Never use ambiguous wording such as maybe, probably, unknown, unclear, 可能, 大概, 不确定."
                        ),
                    },
                    {"role": "user", "content": prompt},
                ],
                "temperature": 0,
            }
        ).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {provider.api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=provider.timeout_seconds) as response:
            raw = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        return None, f"表头理解模型 HTTP {exc.code}: {body[:200]}"
    except (TimeoutError, socket.timeout):
        return None, f"表头理解模型超过 {provider.timeout_seconds} 秒未返回。"
    except Exception as exc:
        return None, f"表头理解模型暂不可用：{exc}"

    try:
        content = raw["choices"][0]["message"]["content"]
        return json.loads(_extract_json(content)), None
    except Exception as exc:
        return None, f"表头理解模型返回内容不是合法 JSON：{exc}"


def _profile_prompt(df: pd.DataFrame, source_name: str, mapping: dict[str, str]) -> str:
    fields = []
    for original, sql_column in mapping.items():
        series = df[original]
        fields.append(
            {
                "original_header": original,
                "sql_column": sql_column,
                "pandas_dtype": str(series.dtype),
                "non_null_count": int(series.notna().sum()),
                "sample_values": _sample_values(series),
            }
        )
    return json.dumps(
        {
            "task": "Explain every uploaded CSV header for reliable DuckDB SQL generation.",
            "source_name": source_name,
            "row_count": int(len(df)),
            "fields": fields,
            "required_json_schema": {
                "dataset_description": "one precise sentence",
                "columns": [
                    {
                        "original_header": "must match input",
                        "meaning": "precise business meaning; no ambiguous wording",
                        "semantic_role": "identifier|dimension|measure|date|timestamp|boolean|text|unknown",
                        "synonyms": ["optional aliases users may type"],
                        "date_format": "null unless the sample values reveal one exact date format",
                    }
                ],
            },
        },
        ensure_ascii=False,
    )


def _card_from_llm_payload(
    payload: dict[str, Any],
    df: pd.DataFrame,
    source_name: str,
    datasource_id: str,
    table_name: str,
    mapping: dict[str, str],
    session_id: str,
) -> DatasourceProfileCard:
    fallback_columns = {
        column.original_header: column
        for column in _rules_profile_card(
            df, source_name, datasource_id, table_name, mapping, session_id
        ).columns
    }
    llm_columns = {
        str(item.get("original_header", "")): item
        for item in payload.get("columns", [])
        if isinstance(item, dict)
    }

    columns: list[ColumnProfile] = []
    for original, sql_column in mapping.items():
        llm = llm_columns.get(original, {})
        fallback = fallback_columns[original]
        columns.append(
            ColumnProfile(
                original_header=original,
                sql_column=sql_column,
                type=fallback.type,
                semantic_role=llm.get("semantic_role") or fallback.semantic_role,
                meaning=llm.get("meaning") or fallback.meaning,
                synonyms=[*fallback.synonyms, *[str(item) for item in llm.get("synonyms", [])]],
                date_format=llm.get("date_format") or fallback.date_format,
                sample_values=fallback.sample_values,
            )
        )

    return DatasourceProfileCard(
        card_id=_card_id(session_id, datasource_id),
        session_id=session_id,
        datasource_id=datasource_id,
        source_name=source_name,
        table_name=table_name,
        row_count=int(len(df)),
        column_count=len(mapping),
        column_mapping=mapping,
        columns=columns,
        dataset_description=payload.get("dataset_description")
        or f"Uploaded CSV file {source_name}.",
        confirmed=False,
        generated_by="llm",
    )


def _rules_profile_card(
    df: pd.DataFrame,
    source_name: str,
    datasource_id: str,
    table_name: str,
    mapping: dict[str, str],
    session_id: str,
) -> DatasourceProfileCard:
    columns = []
    for original, sql_column in mapping.items():
        series = df[original]
        columns.append(
            ColumnProfile(
                original_header=original,
                sql_column=sql_column,
                type=_semantic_type(series),
                semantic_role=_semantic_role(original, series),
                meaning=(
                    f"CSV column '{original}' from {source_name}; use SQL column "
                    f"{sql_column} when the user refers to this header."
                ),
                synonyms=_synonyms(original, sql_column),
                date_format=_date_format_hint(series),
                sample_values=_sample_values(series),
            )
        )
    return DatasourceProfileCard(
        card_id=_card_id(session_id, datasource_id),
        session_id=session_id,
        datasource_id=datasource_id,
        source_name=source_name,
        table_name=table_name,
        row_count=int(len(df)),
        column_count=len(mapping),
        column_mapping=mapping,
        columns=columns,
        dataset_description=f"Uploaded CSV file {source_name}.",
        confirmed=False,
        generated_by="rules",
    )


def _semantic_type(series: pd.Series) -> str:
    if pd.api.types.is_bool_dtype(series):
        return "BOOLEAN"
    if pd.api.types.is_integer_dtype(series):
        return "INTEGER"
    if pd.api.types.is_float_dtype(series):
        return "DOUBLE"
    if pd.api.types.is_datetime64_any_dtype(series):
        return "TIMESTAMP"
    return "VARCHAR"


def _semantic_role(original: str, series: pd.Series) -> str:
    name = original.casefold()
    if pd.api.types.is_bool_dtype(series):
        return "boolean"
    if "date" in name or "time" in name:
        return "date"
    if any(hint in name for hint in ["id", "code", "编号", "编码"]):
        return "identifier"
    if pd.api.types.is_numeric_dtype(series):
        return "measure"
    unique_ratio = series.nunique(dropna=True) / max(len(series), 1)
    if unique_ratio <= 0.5:
        return "dimension"
    return "text"


def _date_format_hint(series: pd.Series) -> str | None:
    sample = next((str(value).strip() for value in series.dropna().head(10) if str(value).strip()), "")
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", sample):
        return "YYYY-MM-DD"
    return None


def _sample_values(series: pd.Series) -> list[str]:
    values = []
    for value in series.dropna().astype(str).head(5).tolist():
        cleaned = value.strip()
        if cleaned:
            values.append(cleaned[:80])
    return values


def _synonyms(original: str, sql_column: str) -> list[str]:
    variants = [original, original.casefold(), sql_column, sql_column.replace("_", " ")]
    return list(dict.fromkeys(item for item in variants if item))


def _extract_json(content: str) -> str:
    content = re.sub(r"<think\b[^>]*>.*?</think>", "", content, flags=re.IGNORECASE | re.DOTALL)
    fence = re.search(r"```(?:json)?\s*(.*?)```", content, re.DOTALL | re.IGNORECASE)
    if fence:
        return fence.group(1).strip()
    first = content.find("{")
    last = content.rfind("}")
    if first != -1 and last != -1 and first < last:
        return content[first : last + 1]
    return content.strip()


def _card_id(session_id: str, datasource_id: str) -> str:
    digest = sha256(f"{session_id}:{datasource_id}".encode("utf-8")).hexdigest()[:16]
    return f"profile-{digest}"
