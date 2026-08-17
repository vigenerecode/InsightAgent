from __future__ import annotations

from app.agents.minimax_planner import MiniMaxSQLPlanner


def test_clean_model_output_removes_think_block_and_ansi() -> None:
    raw = "\x1b[4m<think>\x1b[0mreasoning that should not become SQL</think>\nSELECT MAX(order_id) FROM orders;"
    cleaned = MiniMaxSQLPlanner._clean_model_output(raw)
    sql = MiniMaxSQLPlanner._extract_sql(cleaned)
    assert "<think>" not in cleaned
    assert "reasoning" not in cleaned
    assert sql == "SELECT MAX(order_id) FROM orders"


def test_clarify_after_think_is_not_sql() -> None:
    raw = "<think>The requested invoiceID column is unavailable.</think>\nCLARIFY"
    cleaned = MiniMaxSQLPlanner._clean_model_output(raw)
    assert MiniMaxSQLPlanner._is_clarification(cleaned)
    assert not MiniMaxSQLPlanner._looks_like_sql(cleaned)
