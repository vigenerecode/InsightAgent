from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field, model_validator


class ColumnDefinition(BaseModel):
    name: str
    type: str
    description: str
    synonyms: list[str] = Field(default_factory=list)


class ModelDefinition(BaseModel):
    name: str
    table: str
    description: str
    primary_key: str
    columns: list[ColumnDefinition]

    @model_validator(mode="after")
    def validate_primary_key(self) -> "ModelDefinition":
        column_names = {column.name for column in self.columns}
        if self.primary_key not in column_names:
            raise ValueError(f"Model {self.name} primary_key {self.primary_key} is not a column")
        if len(column_names) != len(self.columns):
            raise ValueError(f"Model {self.name} has duplicate columns")
        return self

    def column_names(self) -> set[str]:
        return {column.name for column in self.columns}


class RelationshipDefinition(BaseModel):
    name: str
    from_model: str
    from_column: str
    to_model: str
    to_column: str
    type: str
    description: str = ""


class MetricDefinition(BaseModel):
    name: str
    expression: str
    models: list[str]
    grain: str
    description: str
    synonyms: list[str] = Field(default_factory=list)
    default_time_column: str | None = None


class SemanticLayer(BaseModel):
    project: dict[str, Any]
    models: dict[str, ModelDefinition]
    relationships: list[RelationshipDefinition] = Field(default_factory=list)
    metrics: dict[str, MetricDefinition]
    synonyms: dict[str, list[str]] = Field(default_factory=dict)
    business_rules: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_references(self) -> "SemanticLayer":
        for relationship in self.relationships:
            if relationship.from_model not in self.models:
                raise ValueError(f"Relationship {relationship.name} references unknown model {relationship.from_model}")
            if relationship.to_model not in self.models:
                raise ValueError(f"Relationship {relationship.name} references unknown model {relationship.to_model}")
            if relationship.from_column not in self.models[relationship.from_model].column_names():
                raise ValueError(
                    f"Relationship {relationship.name} references unknown column "
                    f"{relationship.from_model}.{relationship.from_column}"
                )
            if relationship.to_column not in self.models[relationship.to_model].column_names():
                raise ValueError(
                    f"Relationship {relationship.name} references unknown column "
                    f"{relationship.to_model}.{relationship.to_column}"
                )

        for metric in self.metrics.values():
            unknown = [model for model in metric.models if model not in self.models]
            if unknown:
                raise ValueError(f"Metric {metric.name} references unknown models: {unknown}")
        return self

    @property
    def allowed_tables(self) -> set[str]:
        return {model.table for model in self.models.values()}

    @property
    def default_row_limit(self) -> int:
        return int(self.project.get("row_limit", 200))

    def model_by_table(self, table: str) -> ModelDefinition | None:
        table_lower = table.lower()
        for model in self.models.values():
            if model.table.lower() == table_lower:
                return model
        return None

    def prompt_context(self, selected: list[str] | None = None) -> str:
        selected_set = {item.lower() for item in selected or []}
        parts: list[str] = []
        for model in self.models.values():
            include = not selected_set or model.name.lower() in selected_set or model.table.lower() in selected_set
            if include:
                columns = ", ".join(f"{column.name}({column.type})" for column in model.columns)
                parts.append(f"Model {model.name} -> table {model.table}: {model.description}. Columns: {columns}.")
        for metric in self.metrics.values():
            include = not selected_set or metric.name.lower() in selected_set
            if include:
                parts.append(
                    f"Metric {metric.name}: {metric.description}. Expression: {metric.expression}. "
                    f"Models: {', '.join(metric.models)}."
                )
        if self.business_rules:
            parts.append("Business rules: " + " ".join(self.business_rules))
        return "\n".join(parts)


def _coerce_named_list(items: list[dict[str, Any]], label: str) -> dict[str, Any]:
    by_name: dict[str, Any] = {}
    for item in items:
        name = item.get("name")
        if not name:
            raise ValueError(f"{label} item is missing name")
        if name in by_name:
            raise ValueError(f"Duplicate {label} name: {name}")
        by_name[name] = item
    return by_name


def _build_semantic_layer(raw: dict[str, Any]) -> SemanticLayer:
    required = {"project", "models", "metrics"}
    missing = required - set(raw)
    if missing:
        raise ValueError(f"semantic.yml missing required top-level keys: {sorted(missing)}")

    models = {
        name: ModelDefinition.model_validate(value)
        for name, value in _coerce_named_list(raw.get("models", []), "model").items()
    }
    metrics = {
        name: MetricDefinition.model_validate(value)
        for name, value in _coerce_named_list(raw.get("metrics", []), "metric").items()
    }
    relationships = [
        RelationshipDefinition.model_validate(item) for item in raw.get("relationships", [])
    ]
    return SemanticLayer(
        project=raw["project"],
        models=models,
        relationships=relationships,
        metrics=metrics,
        synonyms=raw.get("synonyms", {}),
        business_rules=raw.get("business_rules", []),
    )


@lru_cache(maxsize=8)
def load_semantic_layer(path: str | Path = "semantic_layer/semantic.yml") -> SemanticLayer:
    semantic_path = Path(path)
    if not semantic_path.exists():
        raise FileNotFoundError(f"Semantic layer file not found: {semantic_path}")
    raw = yaml.safe_load(semantic_path.read_text(encoding="utf-8")) or {}
    return _build_semantic_layer(raw)
