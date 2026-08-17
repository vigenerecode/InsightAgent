from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator


AMBIGUOUS_TERMS = {
    "maybe",
    "probably",
    "possibly",
    "unclear",
    "unknown",
    "not sure",
    "might",
    "may be",
    "大概",
    "可能",
    "也许",
    "疑似",
    "不确定",
    "不清楚",
    "未知",
    "似乎",
}


class SessionMetadata(BaseModel):
    """Ephemeral request/session metadata that is never written to long-term memory."""

    session_id: str | None = None
    device_type: str | None = None
    timezone: str | None = None
    locale: str | None = None
    app_surface: str | None = None

    def prompt_context(self) -> str:
        items = {
            key: value
            for key, value in self.model_dump().items()
            if value not in {None, ""}
        }
        if not items:
            return ""
        pairs = ", ".join(f"{key}={value}" for key, value in sorted(items.items()))
        return f"Session metadata (ephemeral, do not store): {pairs}."


class ColumnProfile(BaseModel):
    original_header: str
    sql_column: str
    type: str
    semantic_role: Literal[
        "identifier",
        "dimension",
        "measure",
        "date",
        "timestamp",
        "boolean",
        "text",
        "unknown",
    ] = "unknown"
    meaning: str
    synonyms: list[str] = Field(default_factory=list)
    date_format: str | None = None
    sample_values: list[str] = Field(default_factory=list, max_length=5)

    @field_validator("meaning")
    @classmethod
    def meaning_must_be_precise(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Column meaning cannot be empty")
        lowered = cleaned.casefold()
        matches = [term for term in AMBIGUOUS_TERMS if term in lowered]
        if matches:
            raise ValueError(f"Column meaning is ambiguous: {', '.join(sorted(matches))}")
        return cleaned

    @field_validator("synonyms")
    @classmethod
    def normalize_synonyms(cls, value: list[str]) -> list[str]:
        return list(dict.fromkeys(item.strip() for item in value if item and item.strip()))

    def prompt_context(self) -> str:
        aliases = f"; aliases: {', '.join(self.synonyms)}" if self.synonyms else ""
        date_format = f"; date_format: {self.date_format}" if self.date_format else ""
        return (
            f"- {self.sql_column} ({self.type}, {self.semantic_role}) maps from "
            f"'{self.original_header}': {self.meaning}{aliases}{date_format}"
        )


class DatasourceProfileCard(BaseModel):
    card_id: str
    session_id: str
    datasource_id: str
    source_name: str
    table_name: str
    row_count: int
    column_count: int
    column_mapping: dict[str, str]
    columns: list[ColumnProfile]
    dataset_description: str = ""
    confirmed: bool = False
    generated_by: Literal["llm", "rules", "user"] = "rules"
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    @model_validator(mode="after")
    def validate_card(self) -> "DatasourceProfileCard":
        sql_columns = [column.sql_column for column in self.columns]
        if len(sql_columns) != len(set(sql_columns)):
            raise ValueError("Profile card contains duplicate SQL columns")
        if self.column_count != len(self.columns):
            raise ValueError("column_count must match the number of column profiles")
        mapped_columns = set(self.column_mapping.values())
        missing = set(sql_columns) - mapped_columns
        if missing:
            raise ValueError(f"Profile card columns missing from column_mapping: {sorted(missing)}")
        if self.confirmed:
            for column in self.columns:
                ColumnProfile.model_validate(column.model_dump())
        return self

    def confirmed_copy(self, columns: list[ColumnProfile] | None = None) -> "DatasourceProfileCard":
        payload = self.model_dump()
        payload.update(
            {
                "columns": [column.model_dump() for column in columns or self.columns],
                "confirmed": True,
                "generated_by": "user",
                "updated_at": datetime.now(timezone.utc),
            }
        )
        return DatasourceProfileCard.model_validate(payload)

    def prompt_context(self) -> str:
        status = "confirmed" if self.confirmed else "draft"
        description = f" Description: {self.dataset_description}" if self.dataset_description else ""
        lines = [
            (
                f"Datasource profile card ({status}) for {self.datasource_id}: "
                f"table {self.table_name}, source '{self.source_name}', "
                f"{self.row_count} rows, {self.column_count} columns.{description}"
            ),
            "Use these exact SQL column names and meanings before generating SQL:",
            *[column.prompt_context() for column in self.columns],
        ]
        return "\n".join(lines)


class ConversationTopicSummary(BaseModel):
    session_id: str
    topics: list[str] = Field(default_factory=list)
    referenced_tables: list[str] = Field(default_factory=list)
    referenced_columns: list[str] = Field(default_factory=list)
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    @field_validator("topics", "referenced_tables", "referenced_columns")
    @classmethod
    def dedupe_values(cls, value: list[str]) -> list[str]:
        return list(dict.fromkeys(item.strip() for item in value if item and item.strip()))

    def prompt_context(self) -> str:
        parts: list[str] = []
        if self.topics:
            parts.append("Recent topics: " + ", ".join(self.topics[-8:]))
        if self.referenced_tables:
            parts.append("Recently referenced tables: " + ", ".join(self.referenced_tables[-8:]))
        if self.referenced_columns:
            parts.append("Recently referenced columns: " + ", ".join(self.referenced_columns[-20:]))
        if not parts:
            return ""
        return "Conversation topic summary (no raw message text): " + " ".join(parts)

    def updated_with(
        self,
        topics: list[str],
        tables: list[str],
        columns: list[str],
        max_topics: int = 12,
        max_columns: int = 40,
    ) -> "ConversationTopicSummary":
        return self.model_copy(
            update={
                "topics": list(dict.fromkeys([*self.topics, *topics]))[-max_topics:],
                "referenced_tables": list(dict.fromkeys([*self.referenced_tables, *tables]))[-max_topics:],
                "referenced_columns": list(dict.fromkeys([*self.referenced_columns, *columns]))[-max_columns:],
                "updated_at": datetime.now(timezone.utc),
            }
        )


class AgentMemorySnapshot(BaseModel):
    session_metadata: SessionMetadata = Field(default_factory=SessionMetadata)
    profile_card: DatasourceProfileCard | None = None
    topic_summary: ConversationTopicSummary | None = None

    def prompt_context_parts(self) -> list[str]:
        parts = [
            self.session_metadata.prompt_context(),
            self.profile_card.prompt_context() if self.profile_card else "",
            self.topic_summary.prompt_context() if self.topic_summary else "",
        ]
        return [part for part in parts if part]

    def trace_dict(self) -> dict[str, Any]:
        return {
            "session_metadata_keys": [
                key
                for key, value in self.session_metadata.model_dump().items()
                if value not in {None, ""}
            ],
            "profile_card_id": self.profile_card.card_id if self.profile_card else None,
            "profile_card_confirmed": self.profile_card.confirmed if self.profile_card else False,
            "topic_count": len(self.topic_summary.topics) if self.topic_summary else 0,
            "referenced_columns_count": (
                len(self.topic_summary.referenced_columns) if self.topic_summary else 0
            ),
        }
