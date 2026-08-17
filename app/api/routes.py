from __future__ import annotations

import hashlib
import io
import re
from pathlib import Path

import pandas as pd
from fastapi import APIRouter, HTTPException

from app.agents.nl2sql_agent import NL2SQLAgent
from app.api.schemas import (
    ChatRequest,
    ChatResponse,
    ConfirmProfileCardRequest,
    CsvDatasourceRequest,
    CsvDatasourceResponse,
    GenerateProfileCardRequest,
    GenerateProfileCardResponse,
    ReportInterpretRequest,
    ReportInterpretResponse,
    SemanticSummaryResponse,
)
from app.config import get_settings
from app.memory import build_csv_profile_card
from app.memory.schemas import DatasourceProfileCard
from app.memory.store import JsonMemoryStore
from app.semantic_layer.loader import load_semantic_layer
from app.tools.charting import recommend_chart
from app.tools.csv_datasource import prepare_csv_datasource, prepare_dataframe_datasource
from app.tools.database import DuckDBClient
from app.tools.insight_writer import InsightWriter

router = APIRouter()
UPLOAD_DIR = Path("data/uploads")


@router.post("/chat", response_model=ChatResponse)
def chat(request: ChatRequest) -> ChatResponse:
    settings = get_settings()
    memory_store = JsonMemoryStore()
    csv_path = _resolve_csv_datasource(request.datasource_id)
    if csv_path is not None:
        datasource = prepare_csv_datasource(csv_path)
        session_id = request.session_id or request.session_metadata.session_id or "default"
        profile_card = (
            memory_store.load_profile_card(session_id, request.datasource_id)
            or memory_store.load_profile_card(session_id, datasource.datasource_id)
        )
        if profile_card is not None:
            datasource = prepare_csv_datasource(csv_path, profile_card=profile_card)
        agent = NL2SQLAgent(
            datasource.semantic,
            DuckDBClient(datasource.db_path),
            model_provider=request.model_provider,
            memory_store=memory_store,
            profile_card=profile_card,
            require_confirmed_profile=True,
        )
    else:
        agent = NL2SQLAgent.from_paths(
            settings.semantic_path,
            settings.db_path,
            model_provider=request.model_provider,
            memory_store=memory_store,
        )
    try:
        return agent.answer(request)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _resolve_csv_datasource(datasource_id: str) -> Path | None:
    if datasource_id == "duckdb-local":
        return None
    raw_path = datasource_id.removeprefix("csv:")
    candidate = Path(raw_path)
    if candidate.suffix.casefold() != ".csv":
        raise ValueError("Unsupported datasource_id. Use 'duckdb-local' or 'csv:<path-to-csv>'.")
    if not candidate.is_absolute():
        candidate = Path.cwd() / candidate
    candidate = candidate.resolve()
    root = Path.cwd().resolve()
    if not candidate.is_relative_to(root):
        raise ValueError("CSV datasource must be inside the project workspace.")
    if not candidate.exists():
        raise FileNotFoundError(f"CSV datasource not found: {candidate}")
    return candidate


@router.post("/datasources/csv", response_model=CsvDatasourceResponse)
def create_csv_datasource(request: CsvDatasourceRequest) -> CsvDatasourceResponse:
    try:
        df = pd.read_csv(io.StringIO(request.csv_text))
    except Exception as exc:  # pragma: no cover - defensive API boundary
        raise HTTPException(status_code=400, detail=f"Unable to parse CSV: {exc}") from exc

    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    fingerprint = hashlib.sha256(request.csv_text.encode("utf-8")).hexdigest()[:12]
    safe_name = _safe_report_stem(request.report_name)
    csv_path = UPLOAD_DIR / f"{safe_name}-{fingerprint}.csv"
    if not csv_path.exists():
        csv_path.write_text(request.csv_text, encoding="utf-8")
    datasource_id = f"csv:{csv_path.as_posix()}"
    datasource = prepare_dataframe_datasource(
        df,
        request.report_name,
        Path("data/csv_sources") / f"{safe_name}-{fingerprint}.duckdb",
        datasource_id=datasource_id,
    )
    profile_card, _ = build_csv_profile_card(
        df,
        request.report_name,
        datasource_id,
        datasource.table_name,
        datasource.column_mapping,
        request.session_id,
        use_default_env=False,
    )
    profile_warnings: list[str] = []

    return CsvDatasourceResponse(
        datasource_id=datasource_id,
        report_name=request.report_name,
        row_count=len(df),
        column_count=len(df.columns),
        columns=[str(column) for column in df.columns],
        preview_rows=df.head(50).astype(object).where(pd.notna(df), None).to_dict(orient="records"),
        profile_card=profile_card,
        profile_warnings=profile_warnings,
    )


@router.post("/datasources/profile-card/generate", response_model=GenerateProfileCardResponse)
def generate_profile_card(request: GenerateProfileCardRequest) -> GenerateProfileCardResponse:
    try:
        df = pd.read_csv(io.StringIO(request.csv_text))
    except Exception as exc:  # pragma: no cover - defensive API boundary
        raise HTTPException(status_code=400, detail=f"Unable to parse CSV: {exc}") from exc

    datasource = prepare_dataframe_datasource(
        df,
        request.report_name,
        Path("data/csv_sources") / f"{_safe_report_stem(request.report_name)}-semantic-preview.duckdb",
        datasource_id=request.datasource_id,
    )
    profile_card, profile_warnings = build_csv_profile_card(
        df,
        request.report_name,
        request.datasource_id,
        datasource.table_name,
        datasource.column_mapping,
        request.session_id,
        model_provider=request.model_provider,
        use_default_env=request.model_provider is None,
    )
    return GenerateProfileCardResponse(
        profile_card=profile_card,
        profile_warnings=profile_warnings,
    )


@router.post("/datasources/profile_card/generate", response_model=GenerateProfileCardResponse)
def generate_profile_card_alias(request: GenerateProfileCardRequest) -> GenerateProfileCardResponse:
    return generate_profile_card(request)


@router.post("/datasources/profile-card/confirm", response_model=DatasourceProfileCard)
def confirm_profile_card(request: ConfirmProfileCardRequest) -> DatasourceProfileCard:
    try:
        confirmed = request.profile_card.confirmed_copy()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    JsonMemoryStore().save_profile_card(confirmed)
    return confirmed


@router.post("/datasources/profile_card/confirm", response_model=DatasourceProfileCard)
def confirm_profile_card_alias(request: ConfirmProfileCardRequest) -> DatasourceProfileCard:
    return confirm_profile_card(request)


def _safe_report_stem(value: str) -> str:
    stem = Path(value).stem or "uploaded_report"
    safe = re.sub(r"[^0-9A-Za-z_-]+", "_", stem).strip("_")
    return safe[:48] or "uploaded_report"


@router.post("/report/interpret", response_model=ReportInterpretResponse)
def interpret_report(request: ReportInterpretRequest) -> ReportInterpretResponse:
    try:
        df = pd.read_csv(io.StringIO(request.csv_text))
    except Exception as exc:  # pragma: no cover - defensive API boundary
        raise HTTPException(status_code=400, detail=f"Unable to parse CSV: {exc}") from exc

    writer = InsightWriter()
    chart = recommend_chart(df.to_dict(orient="records"), title=request.report_name)
    interpretation = writer.interpret_dataframe(df, request.report_name)
    return ReportInterpretResponse(chart_spec=chart, **interpretation)


@router.get("/semantic/summary", response_model=SemanticSummaryResponse)
def semantic_summary() -> SemanticSummaryResponse:
    semantic = load_semantic_layer(get_settings().semantic_path)
    return SemanticSummaryResponse(
        models=[
            {
                "name": model.name,
                "description": model.description,
                "columns": [column.model_dump() for column in model.columns],
            }
            for model in semantic.models.values()
        ],
        metrics=[metric.model_dump() for metric in semantic.metrics.values()],
        relationships=[relationship.model_dump() for relationship in semantic.relationships],
        business_rules=semantic.business_rules,
    )
