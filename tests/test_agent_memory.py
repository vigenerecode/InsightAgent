from __future__ import annotations

from pathlib import Path
from uuid import uuid4

import pandas as pd
import pytest

from app.agents.nl2sql_agent import NL2SQLAgent
from app.api.schemas import ChatRequest
from app.memory import ColumnProfile, JsonMemoryStore, SessionMetadata, build_csv_profile_card
from app.memory.schemas import ConversationTopicSummary
from app.memory.window import trim_message_window
from app.tools.csv_datasource import prepare_csv_datasource
from app.tools.database import DuckDBClient


TEST_DATA_DIR = Path(".pytest_cache") / "agent_memory_tests"


def write_csv(content: str) -> Path:
    TEST_DATA_DIR.mkdir(parents=True, exist_ok=True)
    csv_path = TEST_DATA_DIR / f"memory-{uuid4().hex}.csv"
    csv_path.write_text(content, encoding="utf-8")
    return csv_path


def test_column_profile_rejects_ambiguous_meaning() -> None:
    with pytest.raises(ValueError, match="ambiguous"):
        ColumnProfile(
            original_header="Sales",
            sql_column="sales",
            type="DOUBLE",
            semantic_role="measure",
            meaning="Maybe this is sales amount.",
        )


def test_json_memory_store_overwrites_profile_without_session_metadata() -> None:
    store = JsonMemoryStore(TEST_DATA_DIR / "memory_store")
    csv_path = write_csv("Country,Sales\nUnited States,10\n")
    datasource = prepare_csv_datasource(csv_path, db_dir=TEST_DATA_DIR)
    df = pd.read_csv(csv_path)
    card, _ = build_csv_profile_card(
        df,
        csv_path.name,
        datasource.datasource_id,
        datasource.table_name,
        datasource.column_mapping,
        "session-a",
        use_default_env=False,
    )
    confirmed = card.confirmed_copy()
    store.save_profile_card(confirmed)

    updated_columns = [
        column.model_copy(update={"meaning": "Confirmed customer country for filtering."})
        if column.sql_column == "country"
        else column
        for column in confirmed.columns
    ]
    updated = confirmed.confirmed_copy(updated_columns)
    store.save_profile_card(updated)

    loaded = store.load_profile_card("session-a", datasource.datasource_id)
    assert loaded is not None
    assert loaded.columns[0].meaning == "Confirmed customer country for filtering."
    assert "timezone" not in loaded.model_dump()


def test_strict_csv_agent_requires_confirmed_profile_card() -> None:
    csv_path = write_csv("Country,Postal Code,Sales\nUnited States,42420,10\n")
    datasource = prepare_csv_datasource(csv_path, db_dir=TEST_DATA_DIR)
    agent = NL2SQLAgent(
        datasource.semantic,
        DuckDBClient(datasource.db_path),
        use_default_env=False,
        memory_store=JsonMemoryStore(TEST_DATA_DIR / "empty_memory"),
        require_confirmed_profile=True,
    )

    response = agent.answer(
        ChatRequest(
            question='"Country" equals "United States"',
            session_id="profile-required",
            datasource_id=datasource.datasource_id,
        )
    )

    assert not response.sql
    assert "档案卡" in response.answer


def test_confirmed_profile_card_is_injected_before_sql_and_updates_summary() -> None:
    store = JsonMemoryStore(TEST_DATA_DIR / "confirmed_memory")
    csv_path = write_csv(
        "\n".join(
            [
                "Country,Postal Code,Sales",
                "United States,42420,10.5",
                "United States,90036,20.0",
                "Canada,42420,40.0",
            ]
        )
    )
    datasource = prepare_csv_datasource(csv_path, db_dir=TEST_DATA_DIR)
    df = pd.read_csv(csv_path)
    card, _ = build_csv_profile_card(
        df,
        csv_path.name,
        datasource.datasource_id,
        datasource.table_name,
        datasource.column_mapping,
        "profile-session",
        use_default_env=False,
    )
    confirmed = card.confirmed_copy()
    store.save_profile_card(confirmed)
    datasource = prepare_csv_datasource(csv_path, db_dir=TEST_DATA_DIR, profile_card=confirmed)
    agent = NL2SQLAgent(
        datasource.semantic,
        DuckDBClient(datasource.db_path),
        use_default_env=False,
        memory_store=store,
        require_confirmed_profile=True,
    )

    response = agent.answer(
        ChatRequest(
            question='"Country" equals "United States" and "Postal Code" equals "42420"',
            session_id="profile-session",
            datasource_id=datasource.datasource_id,
            session_metadata=SessionMetadata(timezone="Asia/Shanghai", device_type="desktop"),
        )
    )

    assert response.trace.validation_result["valid"]
    assert len(response.rows) == 1
    assert response.trace.memory["profile_card_confirmed"] is True
    assert any("Datasource profile card" in item for item in response.trace.memory_context)
    assert any("Session metadata" in item for item in response.trace.memory_context)
    summary = store.load_topic_summary("profile-session")
    assert summary is not None
    assert summary.referenced_columns
    assert response.trace.memory["session_metadata_keys"] == [
        "session_id",
        "device_type",
        "timezone",
    ]


def test_topic_summary_and_sliding_window_do_not_keep_raw_messages() -> None:
    summary = ConversationTopicSummary(session_id="s1").updated_with(
        ["uploaded_data: country, sales"],
        ["uploaded_data"],
        ["country", "sales"],
    )
    assert "What was my exact question?" not in summary.model_dump_json()

    messages = [
        {"role": "user", "content": "old" * 2000},
        {"role": "assistant", "content": "old answer" * 2000},
        {"role": "user", "content": "new question"},
    ]
    trimmed = trim_message_window(messages, max_chars=100)
    assert trimmed == [{"role": "user", "content": "new question"}]
