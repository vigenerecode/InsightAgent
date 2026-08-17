from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from app.memory.schemas import DatasourceProfileCard, SessionMetadata
from app.model_providers import ModelProviderConfig


class ChatRequest(BaseModel):
    question: str = Field(..., min_length=2)
    session_id: str | None = None
    datasource_id: str = "duckdb-local"
    session_metadata: SessionMetadata = Field(default_factory=SessionMetadata)
    profile_card: DatasourceProfileCard | None = None
    model_provider: ModelProviderConfig | None = Field(default=None, exclude=True)


class QueryTrace(BaseModel):
    retrieved_context: list[str] = Field(default_factory=list)
    memory_context: list[str] = Field(default_factory=list)
    memory: dict[str, Any] = Field(default_factory=dict)
    generated_sql: str = ""
    validation_result: dict[str, Any] = Field(default_factory=dict)
    repair_attempts: int = 0
    model_label: str = "离线模板 planner"


class ChartSpec(BaseModel):
    chart_type: str = "table"
    x: str | None = None
    y: str | None = None
    color: str | None = None
    title: str = ""


class ChatResponse(BaseModel):
    answer: str
    sql: str
    rows: list[dict[str, Any]]
    chart_spec: ChartSpec
    insights: list[str]
    warnings: list[str] = Field(default_factory=list)
    confidence: float = 0.0
    trace_id: str
    trace: QueryTrace


class ReportInterpretRequest(BaseModel):
    csv_text: str = Field(..., min_length=5)
    report_name: str = "uploaded_report"


class CsvDatasourceRequest(BaseModel):
    csv_text: str = Field(..., min_length=5)
    report_name: str = "uploaded_report"
    session_id: str = "frontend-session"
    model_provider: ModelProviderConfig | None = Field(default=None, exclude=True)


class CsvDatasourceResponse(BaseModel):
    datasource_id: str
    report_name: str
    row_count: int
    column_count: int
    columns: list[str]
    preview_rows: list[dict[str, Any]]
    profile_card: DatasourceProfileCard
    profile_warnings: list[str] = Field(default_factory=list)


class ConfirmProfileCardRequest(BaseModel):
    profile_card: DatasourceProfileCard


class GenerateProfileCardRequest(BaseModel):
    csv_text: str = Field(..., min_length=5)
    report_name: str = "uploaded_report"
    datasource_id: str
    session_id: str = "frontend-session"
    model_provider: ModelProviderConfig | None = Field(default=None, exclude=True)


class GenerateProfileCardResponse(BaseModel):
    profile_card: DatasourceProfileCard
    profile_warnings: list[str] = Field(default_factory=list)


class ReportInterpretResponse(BaseModel):
    summary: str
    insights: list[str]
    anomalies: list[str]
    next_steps: list[str]
    chart_spec: ChartSpec


class SemanticSummaryResponse(BaseModel):
    models: list[dict[str, Any]]
    metrics: list[dict[str, Any]]
    relationships: list[dict[str, Any]]
    business_rules: list[str]
