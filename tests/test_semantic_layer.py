from __future__ import annotations

import pytest

from app.semantic_layer.loader import _build_semantic_layer, load_semantic_layer
from app.semantic_layer.retriever import SemanticRetriever


def test_load_semantic_layer_has_expected_metrics() -> None:
    semantic = load_semantic_layer("semantic_layer/semantic.yml")
    assert {"gmv", "order_count", "active_user_count", "aov", "refund_rate"} <= set(semantic.metrics)
    assert "orders" in semantic.allowed_tables


def test_semantic_layer_rejects_missing_required_keys() -> None:
    with pytest.raises(ValueError, match="missing required"):
        _build_semantic_layer({"project": {}, "models": []})


def test_semantic_layer_rejects_invalid_relationship() -> None:
    raw = {
        "project": {"name": "bad"},
        "models": [
            {
                "name": "orders",
                "table": "orders",
                "description": "orders",
                "primary_key": "order_id",
                "columns": [{"name": "order_id", "type": "INTEGER", "description": "id"}],
            }
        ],
        "metrics": [
            {
                "name": "order_count",
                "expression": "COUNT(*)",
                "models": ["orders"],
                "grain": "order_id",
                "description": "orders",
            }
        ],
        "relationships": [
            {
                "name": "bad",
                "from_model": "orders",
                "from_column": "missing",
                "to_model": "orders",
                "to_column": "order_id",
                "type": "many_to_one",
            }
        ],
    }
    with pytest.raises(ValueError, match="unknown column"):
        _build_semantic_layer(raw)


def test_retriever_maps_revenue_synonyms_to_gmv() -> None:
    semantic = load_semantic_layer("semantic_layer/semantic.yml")
    retriever = SemanticRetriever(semantic)
    docs = retriever.search("营收 销售额 GMV", top_k=3)
    assert docs
    assert docs[0].key == "gmv"
