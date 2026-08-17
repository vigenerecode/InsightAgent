from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.api import routes
from app.main import app
from app.memory import build_csv_profile_card
from app.memory.store import JsonMemoryStore

TEST_UPLOAD_DIR = Path(".pytest_cache") / "frontend_uploads"


def test_frontend_index_is_served() -> None:
    client = TestClient(app)

    response = client.get("/")

    assert response.status_code == 200
    assert "InsightAgent" in response.text
    assert "/assets/app.js" in response.text


def test_csv_datasource_registration(monkeypatch) -> None:
    TEST_UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(routes, "UPLOAD_DIR", TEST_UPLOAD_DIR)
    monkeypatch.setattr(routes, "JsonMemoryStore", lambda: JsonMemoryStore(TEST_UPLOAD_DIR / "memory"))

    def rules_profile(df, source_name, datasource_id, table_name, mapping, session_id, **_kwargs):
        return build_csv_profile_card(
            df,
            source_name,
            datasource_id,
            table_name,
            mapping,
            session_id,
            use_default_env=False,
        )

    monkeypatch.setattr(routes, "build_csv_profile_card", rules_profile)
    client = TestClient(app)

    response = client.post(
        "/api/datasources/csv",
        json={
            "report_name": "unit test.csv",
            "csv_text": "Country,Sales\nUnited States,10\nCanada,20\n",
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["datasource_id"].startswith("csv:")
    assert payload["row_count"] == 2
    assert payload["column_count"] == 2
    assert payload["columns"] == ["Country", "Sales"]
    assert payload["preview_rows"][0]["Country"] == "United States"
    assert payload["profile_card"]["confirmed"] is False
    assert payload["profile_card"]["columns"][0]["original_header"] == "Country"


def test_confirm_profile_card_persists(monkeypatch) -> None:
    TEST_UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    store = JsonMemoryStore(TEST_UPLOAD_DIR / "confirm_memory")
    monkeypatch.setattr(routes, "JsonMemoryStore", lambda: store)
    monkeypatch.setattr(
        routes,
        "build_csv_profile_card",
        lambda df, source_name, datasource_id, table_name, mapping, session_id, **_kwargs: build_csv_profile_card(
            df,
            source_name,
            datasource_id,
            table_name,
            mapping,
            session_id,
            use_default_env=False,
        ),
    )
    client = TestClient(app)

    datasource = client.post(
        "/api/datasources/csv",
        json={
            "report_name": "unit test.csv",
            "csv_text": "Country,Sales\nUnited States,10\nCanada,20\n",
            "session_id": "profile-session",
        },
    ).json()

    card = datasource["profile_card"]
    card["columns"][0]["meaning"] = "Customer country used for grouping and exact filters."
    response = client.post("/api/datasources/profile-card/confirm", json={"profile_card": card})

    assert response.status_code == 200
    confirmed = response.json()
    assert confirmed["confirmed"] is True
    loaded = store.load_profile_card("profile-session", confirmed["datasource_id"])
    assert loaded is not None
    assert loaded.columns[0].meaning == "Customer country used for grouping and exact filters."

    alias_response = client.post("/api/datasources/profile_card/confirm", json={"profile_card": card})
    assert alias_response.status_code == 200
    assert alias_response.json()["confirmed"] is True


def test_generate_profile_card_accepts_custom_semantic_model(monkeypatch) -> None:
    seen: dict[str, str] = {}

    def capture_profile(df, source_name, datasource_id, table_name, mapping, session_id, **kwargs):
        seen["model_name"] = kwargs["model_provider"].model_name
        seen["base_url"] = kwargs["model_provider"].base_url
        return build_csv_profile_card(
            df,
            source_name,
            datasource_id,
            table_name,
            mapping,
            session_id,
            use_default_env=False,
        )

    monkeypatch.setattr(routes, "build_csv_profile_card", capture_profile)
    client = TestClient(app)

    response = client.post(
        "/api/datasources/profile-card/generate",
        json={
            "report_name": "unit test.csv",
            "csv_text": "Country,Sales\nUnited States,10\nCanada,20\n",
            "datasource_id": "csv:data/uploads/unit-test.csv",
            "session_id": "profile-session",
            "model_provider": {
                "provider_name": "MiniMax",
                "note": "CSV Semantic",
                "api_key": "test-key",
                "base_url": "https://api.minimax.com/v1",
                "model_name": "MiniMax-M2.7",
                "timeout_seconds": 60,
            },
        },
    )

    assert response.status_code == 200
    assert seen["model_name"] == "MiniMax-M2.7"
    assert seen["base_url"] == "https://api.minimaxi.com/v1"
    payload = response.json()
    assert payload["profile_card"]["datasource_id"] == "csv:data/uploads/unit-test.csv"
    assert payload["profile_card"]["columns"][1]["original_header"] == "Sales"

    alias_response = client.post(
        "/api/datasources/profile_card/generate",
        json={
            "report_name": "unit test.csv",
            "csv_text": "Country,Sales\nUnited States,10\nCanada,20\n",
            "datasource_id": "csv:data/uploads/unit-test.csv",
            "session_id": "profile-session",
            "model_provider": {
                "provider_name": "MiniMax",
                "api_key": "test-key",
                "base_url": "https://api.minimax.com/v1",
                "model_name": "MiniMax-M2.7",
                "timeout_seconds": 60,
            },
        },
    )
    assert alias_response.status_code == 200
