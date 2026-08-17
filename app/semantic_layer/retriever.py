from __future__ import annotations

import math
import re
from dataclasses import dataclass

from app.semantic_layer.loader import SemanticLayer


TOKEN_RE = re.compile(r"[A-Za-z0-9_]+|[\u4e00-\u9fff]+")


def normalize_text(text: str) -> str:
    return text.casefold().replace("，", " ").replace("？", " ").replace("。", " ")


def tokenize(text: str) -> list[str]:
    normalized = normalize_text(text)
    tokens = TOKEN_RE.findall(normalized)
    extras: list[str] = []
    for token in tokens:
        if len(token) > 2 and re.search(r"[\u4e00-\u9fff]", token):
            extras.extend(token[index : index + 2] for index in range(len(token) - 1))
    return tokens + extras


@dataclass(frozen=True)
class SearchDocument:
    key: str
    kind: str
    text: str
    context: str
    tokens: set[str]


class SemanticRetriever:
    """Small local retrieval index for schema, metric, and business-rule context."""

    def __init__(self, semantic: SemanticLayer) -> None:
        self.semantic = semantic
        self.documents = self._build_documents()
        self.idf = self._compute_idf()

    def _build_documents(self) -> list[SearchDocument]:
        documents: list[SearchDocument] = []
        for model in self.semantic.models.values():
            text = " ".join(
                [
                    model.name,
                    model.table,
                    model.description,
                    " ".join(column.name for column in model.columns),
                    " ".join(column.description for column in model.columns),
                    " ".join(alias for column in model.columns for alias in column.synonyms),
                ]
            )
            columns = ", ".join(f"{column.name}: {column.description}" for column in model.columns)
            documents.append(
                SearchDocument(
                    key=model.name,
                    kind="model",
                    text=text,
                    context=f"Table {model.table} ({model.name}): {model.description}. Columns: {columns}.",
                    tokens=set(tokenize(text)),
                )
            )

        for metric in self.semantic.metrics.values():
            aliases = metric.synonyms + self.semantic.synonyms.get(metric.name, [])
            text = " ".join(
                [
                    metric.name,
                    metric.description,
                    metric.expression,
                    " ".join(metric.models),
                    " ".join(aliases),
                ]
            )
            documents.append(
                SearchDocument(
                    key=metric.name,
                    kind="metric",
                    text=text,
                    context=(
                        f"Metric {metric.name}: {metric.description}. Expression: {metric.expression}. "
                        f"Models: {', '.join(metric.models)}."
                    ),
                    tokens=set(tokenize(text)),
                )
            )

        for index, rule in enumerate(self.semantic.business_rules):
            documents.append(
                SearchDocument(
                    key=f"business_rule_{index}",
                    kind="business_rule",
                    text=rule,
                    context=f"Business rule: {rule}",
                    tokens=set(tokenize(rule)),
                )
            )
        return documents

    def _compute_idf(self) -> dict[str, float]:
        total = max(len(self.documents), 1)
        frequencies: dict[str, int] = {}
        for document in self.documents:
            for token in document.tokens:
                frequencies[token] = frequencies.get(token, 0) + 1
        return {token: math.log((1 + total) / (1 + freq)) + 1 for token, freq in frequencies.items()}

    def search(self, query: str, top_k: int = 6) -> list[SearchDocument]:
        query_tokens = set(tokenize(query))
        if not query_tokens:
            return []

        scored: list[tuple[float, SearchDocument]] = []
        query_lower = normalize_text(query)
        for document in self.documents:
            overlap = query_tokens & document.tokens
            score = sum(self.idf.get(token, 1.0) for token in overlap)
            if document.key.casefold() in query_lower:
                score += 3.0
            for alias in self.semantic.synonyms.get(document.key, []):
                if normalize_text(alias) in query_lower:
                    score += 4.0
            if score > 0:
                scored.append((score, document))

        scored.sort(key=lambda item: item[0], reverse=True)
        return [document for _, document in scored[:top_k]]

    def context_for_question(self, question: str, top_k: int = 6) -> list[str]:
        return [document.context for document in self.search(question, top_k=top_k)]
