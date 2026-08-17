from __future__ import annotations

from app.semantic_layer.loader import load_semantic_layer
from app.tools.sql_guard import SQLGuard


def guard() -> SQLGuard:
    semantic = load_semantic_layer("semantic_layer/semantic.yml")
    return SQLGuard(semantic.allowed_tables, row_limit=25)


def test_sql_guard_accepts_select_and_adds_limit() -> None:
    result = guard().validate("SELECT order_id FROM orders")
    assert result.valid
    assert "LIMIT 25" in result.normalized_sql


def test_sql_guard_rejects_dangerous_statements() -> None:
    result = guard().validate("DROP TABLE orders")
    assert not result.valid
    assert any("Forbidden" in error or "Only SELECT" in error for error in result.errors)


def test_sql_guard_rejects_multi_statement() -> None:
    result = guard().validate("SELECT * FROM orders; SELECT * FROM users")
    assert not result.valid
    assert "Only one SQL statement is allowed" in result.errors


def test_sql_guard_rejects_unknown_table() -> None:
    result = guard().validate("SELECT * FROM secret_table")
    assert not result.valid
    assert any("Unknown" in error for error in result.errors)
