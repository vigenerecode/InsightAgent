from __future__ import annotations

from pathlib import Path

from app.agents.nl2sql_agent import NL2SQLAgent
from app.api.schemas import ChatRequest
from scripts.build_demo_data import main as build_demo_data


ROOT = Path(__file__).resolve().parents[1]


def ensure_demo_db() -> None:
    if not (ROOT / "data" / "insightagent.duckdb").exists():
        build_demo_data()


def test_agent_answers_gmv_question() -> None:
    ensure_demo_db()
    agent = NL2SQLAgent.from_paths(ROOT / "semantic_layer" / "semantic.yml", ROOT / "data" / "insightagent.duckdb")
    response = agent.answer(ChatRequest(question="上个月 GMV 和环比是多少？"))
    assert response.rows
    assert "last_month_gmv" in response.rows[0]
    assert response.trace.validation_result["valid"]


def test_agent_clarifies_vague_question_without_sql() -> None:
    ensure_demo_db()
    agent = NL2SQLAgent.from_paths(ROOT / "semantic_layer" / "semantic.yml", ROOT / "data" / "insightagent.duckdb")
    response = agent.answer(ChatRequest(question="最近表现怎么样？"))
    assert not response.sql
    assert response.confidence < 0.4
    assert "补充" in response.answer
