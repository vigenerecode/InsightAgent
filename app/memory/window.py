from __future__ import annotations

from typing import Any


def trim_message_window(messages: list[dict[str, Any]], max_chars: int = 12_000) -> list[dict[str, Any]]:
    """Drop oldest chat messages until the current-context window fits the budget."""

    trimmed = list(messages)
    while len(trimmed) > 1 and _messages_size(trimmed) > max_chars:
        trimmed.pop(0)
    return trimmed


def _messages_size(messages: list[dict[str, Any]]) -> int:
    total = 0
    for message in messages:
        total += len(str(message.get("role", "")))
        if "content" in message:
            total += len(str(message["content"]))
        response = message.get("response")
        if response is not None:
            answer = getattr(response, "answer", "")
            sql = getattr(response, "sql", "")
            insights = getattr(response, "insights", [])
            total += len(str(answer)) + len(str(sql)) + len(str(insights))
    return total
