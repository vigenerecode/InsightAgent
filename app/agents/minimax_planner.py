from __future__ import annotations

import json
import re
import socket
import urllib.error
import urllib.request
from dataclasses import dataclass

from app.semantic_layer.loader import SemanticLayer


@dataclass
class MiniMaxPlannerResult:
    sql: str | None
    warning: str | None = None


class MiniMaxSQLPlanner:
    """OpenAI-compatible MiniMax SQL planner.

    This class only generates candidate SQL. All candidates must still pass
    SQLGuard before execution.
    """

    def __init__(
        self,
        semantic: SemanticLayer,
        api_key: str,
        base_url: str = "https://api.minimaxi.com/v1",
        model: str = "MiniMax-M2.7",
        timeout_seconds: int = 30,
    ) -> None:
        self.semantic = semantic
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout_seconds = timeout_seconds

    def plan(self, question: str, retrieved_context: list[str]) -> MiniMaxPlannerResult:
        prompt = self._prompt(question, retrieved_context)
        payload = {
            "model": self.model,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "You are a data analyst SQL planner. Return only DuckDB-compatible SELECT SQL. "
                        "Do not include markdown fences, explanations, comments, DDL, DML, PRAGMA, or multiple statements. "
                        "Use only tables present in the provided semantic layer. If the question is ambiguous, return CLARIFY."
                    ),
                },
                {"role": "user", "content": prompt},
            ],
            "temperature": 0.1,
        }
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
                raw = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            return MiniMaxPlannerResult(sql=None, warning=f"MiniMax planner HTTP {exc.code}: {body[:240]}")
        except (TimeoutError, socket.timeout) as exc:
            return MiniMaxPlannerResult(
                sql=None,
                warning=(
                    f"MiniMax 请求超过 {self.timeout_seconds} 秒未返回，已自动回退到离线 planner。"
                    "这通常是网络波动、模型排队或请求地址/API key 配置问题导致的。"
                ),
            )
        except Exception as exc:
            return MiniMaxPlannerResult(
                sql=None,
                warning=f"MiniMax planner 暂不可用，已自动回退到离线 planner。原因：{exc}",
            )

        try:
            content = raw["choices"][0]["message"]["content"].strip()
        except (KeyError, IndexError, TypeError) as exc:
            return MiniMaxPlannerResult(sql=None, warning=f"Unexpected MiniMax response shape: {exc}")

        content = self._clean_model_output(content)
        if self._is_clarification(content):
            return MiniMaxPlannerResult(sql=None, warning="MiniMax planner requested clarification.")
        sql = self._extract_sql(content)
        if self._is_clarification(sql):
            return MiniMaxPlannerResult(sql=None, warning="MiniMax planner requested clarification.")
        if not self._looks_like_sql(sql):
            return MiniMaxPlannerResult(
                sql=None,
                warning="MiniMax planner returned non-SQL text, falling back to the offline planner.",
            )
        return MiniMaxPlannerResult(sql=sql)

    def _prompt(self, question: str, retrieved_context: list[str]) -> str:
        context = "\n".join(retrieved_context) or self.semantic.prompt_context()
        return f"""
Question:
{question}

Relevant semantic context:
{context}

Available tables:
{", ".join(sorted(self.semantic.allowed_tables))}

Business rules:
{" ".join(self.semantic.business_rules)}

Generate one DuckDB SELECT query. Always exclude cancelled orders for GMV/order_count unless the question asks about cancellations.
Use the dataset max date for relative dates like recent 30 days or last month.
If a datasource profile card is provided, treat its column meanings and SQL column mappings as authoritative.
""".strip()

    @staticmethod
    def _extract_sql(content: str) -> str:
        fence = re.search(r"```(?:sql)?\s*(.*?)```", content, re.DOTALL | re.IGNORECASE)
        if fence:
            content = fence.group(1)
        return content.strip().rstrip(";")

    @staticmethod
    def _clean_model_output(content: str) -> str:
        content = re.sub(r"\x1b\[[0-9;?]*[ -/]*[@-~]", "", content)
        content = re.sub(r"<think\b[^>]*>.*?</think>", "", content, flags=re.IGNORECASE | re.DOTALL)
        return content.strip()

    @staticmethod
    def _is_clarification(content: str) -> bool:
        normalized = content.strip().casefold().strip('"').strip("'")
        return normalized.startswith("clarify") or normalized == "需要澄清"

    @staticmethod
    def _looks_like_sql(content: str) -> bool:
        return bool(re.match(r"^\s*(select|with)\b", content, flags=re.IGNORECASE))
