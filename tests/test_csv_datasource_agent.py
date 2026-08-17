from __future__ import annotations

from pathlib import Path
from uuid import uuid4

from app.agents.nl2sql_agent import NL2SQLAgent
from app.api.schemas import ChatRequest


TEST_DATA_DIR = Path(".pytest_cache") / "csv_datasource_tests"


def write_test_csv(content: str) -> Path:
    TEST_DATA_DIR.mkdir(parents=True, exist_ok=True)
    csv_path = TEST_DATA_DIR / f"sample-{uuid4().hex}.csv"
    csv_path.write_text(
        content,
        encoding="utf-8",
    )
    return csv_path


def test_agent_filters_uploaded_csv_columns_with_spaces() -> None:
    csv_path = write_test_csv(
        "\n".join(
            [
                "Country,Postal Code,Sales",
                "United States,42420,10.5",
                "United States,90036,20.0",
                "United States,42420,30.0",
                "Canada,42420,40.0",
            ]
        )
    )

    question = (
        "\u4f7f\u7528SQL\u67e5\u627e\u201cCountry\u201d\u4e3a"
        "\u201cUnited States\u201d\u7684\u6570\u636e\u4e2d\uff0c"
        "\u201cPostal Code\u201d\u4e3a\u201c42420\u201d\u7684\u6570\u636e"
    )
    agent = NL2SQLAgent.from_csv(csv_path, db_dir=TEST_DATA_DIR, use_default_env=False)
    response = agent.answer(ChatRequest(question=question))

    assert response.trace.validation_result["valid"]
    assert response.sql.startswith("SELECT * FROM uploaded_data")
    assert len(response.rows) == 2
    assert all(row["country"] == "United States" for row in response.rows)
    assert all(row["postal_code"] == "42420" for row in response.rows)


def test_country_filter_is_not_misread_as_count() -> None:
    csv_path = write_test_csv(
        "\n".join(["Country,Postal Code", "United States,42420"]),
    )

    agent = NL2SQLAgent.from_csv(csv_path, db_dir=TEST_DATA_DIR, use_default_env=False)
    response = agent.answer(
        ChatRequest(question='"Country" equals "United States" and "Postal Code" equals "42420"')
    )

    assert "COUNT(*)" not in response.sql
    assert len(response.rows) == 1
